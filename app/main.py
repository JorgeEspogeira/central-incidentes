"""Central de Incidentes — arranque da aplicação e API.

Organização do código:
  * main.py         -> arranque, chave da API e rotas da API (/api/...)
  * paginas.py      -> páginas web para os técnicos (login, painel, tickets, fecho)
  * autenticacao.py -> utilizadores, passwords, sessão e proteção CSRF
  * consultas.py    -> consultas à base de dados partilhadas pela API e pelas páginas
  * ingestao.py     -> entrada de todos os eventos (grava e chama o motor)
  * motor.py        -> decide se um evento abre ticket, é anexado ou só fica registado
  * adaptadores/    -> um adaptador por fonte de alertas (API genérica, Wazuh, ...)

Quem usa a API:
  * sistemas de monitorização: enviam eventos com a chave no cabeçalho "X-API-Key";
  * leitura (GET /api/...): com a chave ou com a sessão de um técnico.
A documentação interativa da API fica em /docs (botão "Authorize" para pôr a chave).
"""

import logging
import os
import re
import secrets
from contextlib import asynccontextmanager
from typing import Literal, Optional

import psycopg
from fastapi import Body, Depends, FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.security import APIKeyHeader
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.sessions import SessionMiddleware

import analise
import consultas
import importacao
import paginas
from adaptadores import alertmanager, generico, wazuh
from autenticacao import LoginNecessario
from bd import criar_tabelas, ligar_bd
from ingestao import ServicoDesconhecido, registar_evento
from verificacoes import ConfiguracaoInvalida, validar


@asynccontextmanager
async def arranque(app):
    # Corre uma vez quando a aplicação arranca: cria/atualiza as tabelas e os utilizadores de demonstração.
    criar_tabelas()
    yield


# docs_url=None: a página /docs é definida mais abaixo, com o Swagger UI servido pela própria app.
app = FastAPI(title="Central de Incidentes", lifespan=arranque, docs_url=None, redoc_url=None)

# Sessão dos técnicos: cookie assinado com a SECRET_KEY, só acessível por HTTP (não por JavaScript),
# não enviado por outros sites (same_site=lax) e válido durante um turno (8 horas).
app.add_middleware(SessionMiddleware, secret_key=os.environ["SECRET_KEY"], session_cookie="sessao_central",
                   max_age=8 * 3600, same_site="lax", https_only=os.environ.get("COOKIE_SEGURO") == "1")

# Ficheiros estáticos (estilo e Swagger UI, para /docs funcionar sem internet).
app.mount("/static", StaticFiles(directory="static"), name="static")
app.include_router(paginas.router)


@app.exception_handler(LoginNecessario)
def ir_para_login(request: Request, exc: LoginNecessario):
    return RedirectResponse("/login", status_code=303)


@app.get("/docs", include_in_schema=False)
def documentacao():
    return get_swagger_ui_html(
        openapi_url=app.openapi_url,
        title="Central de Incidentes — API",
        swagger_js_url="/static/swagger/swagger-ui-bundle.js",
        swagger_css_url="/static/swagger/swagger-ui.css",
        swagger_favicon_url="data:,",   # sem ícone externo
    )


# ----------------------------------------------------------------------------- chave da API

cabecalho_chave = APIKeyHeader(name="X-API-Key", auto_error=False)


def chave_valida(chave: Optional[str]) -> bool:
    esperada = os.environ.get("API_KEY", "")
    # compare_digest compara em tempo constante (não dá pistas a quem tenta adivinhar).
    return bool(esperada and chave and secrets.compare_digest(chave, esperada))


def exigir_chave(chave: Optional[str] = Depends(cabecalho_chave)):
    """Escrita pela API: só com a chave configurada em API_KEY."""
    if not chave_valida(chave):
        raise HTTPException(status_code=401, detail="Chave da API em falta ou errada.")


def exigir_chave_webhook(request: Request, cabecalho: Optional[str] = Depends(cabecalho_chave),
                         chave: Optional[str] = Query(default=None, include_in_schema=False)):
    """Integrações por webhook. A chave pode vir:
      * no cabeçalho X-API-Key (o preferido);
      * no cabeçalho "Authorization: Bearer <chave>" (o que o Alertmanager envia);
      * no URL ...?chave=<chave> (para integrações sem cabeçalhos, ex.: a "shuffle" do Wazuh)."""
    autorizacao = request.headers.get("authorization", "")
    portador = autorizacao[7:].strip() if autorizacao.lower().startswith("bearer ") else None
    exigir_chave(cabecalho or portador or chave)


def exigir_leitura(request: Request, chave: Optional[str] = Depends(cabecalho_chave)):
    """Leitura pela API: com a chave ou com a sessão de um técnico (os dados não são públicos)."""
    if not (chave_valida(chave) or request.session.get("utilizador")):
        raise HTTPException(status_code=401, detail="Precisa da chave da API ou de sessão iniciada.")


class EsconderChaveNosLogs(logging.Filter):
    """Os logs de acesso mostram o URL de cada pedido; isto troca o valor de ?chave= por ***."""
    padrao = re.compile(r"(chave=)[^&\s]+")

    def filter(self, record):
        if isinstance(record.args, tuple):
            record.args = tuple(self.padrao.sub(r"\1***", a) if isinstance(a, str) else a for a in record.args)
        return True


logging.getLogger("uvicorn.access").addFilter(EsconderChaveNosLogs())


# ----------------------------------------------------------------------------- formatos dos pedidos
# O Pydantic valida os dados recebidos: se algo vier mal, a API responde 422 com o motivo.

class NovoServico(BaseModel):
    nome: str = Field(min_length=1, max_length=100, examples=["site-loja"])
    criticidade: Literal["critico", "normal", "baixo"] = "normal"
    politica: Literal["A", "B", "C", "H"] = "H"


class AlterarServico(BaseModel):
    """Só os campos enviados são alterados."""
    criticidade: Optional[Literal["critico", "normal", "baixo"]] = None
    politica: Optional[Literal["A", "B", "C", "H"]] = None


class NovoEvento(BaseModel):
    servico: str = Field(min_length=1, max_length=100, examples=["site-loja"])
    estado: Literal["ok", "falha"]
    detalhe: Optional[str] = Field(default=None, max_length=500, examples=["HTTP 503"])


# ----------------------------------------------------------------------------- API: serviços

@app.post("/api/servicos", status_code=201, dependencies=[Depends(exigir_chave)])
def criar_servico(dados: NovoServico):
    nome = dados.nome.strip()
    try:
        with ligar_bd() as conn:
            linha = conn.execute(
                """INSERT INTO servicos (nome, criticidade, politica) VALUES (%s, %s, %s)
                   RETURNING id, nome, criticidade, politica""",
                (nome, dados.criticidade, dados.politica),
            ).fetchone()
    except psycopg.errors.UniqueViolation:
        raise HTTPException(status_code=409, detail=f"Já existe o serviço '{nome}'.")
    return linha


@app.patch("/api/servicos/{nome}", dependencies=[Depends(exigir_chave)])
def alterar_servico(nome: str, dados: AlterarServico):
    """Muda a criticidade e/ou a política de um serviço (vale para os próximos eventos)."""
    with ligar_bd() as conn:
        linha = conn.execute(
            """UPDATE servicos SET criticidade = COALESCE(%s, criticidade), politica = COALESCE(%s, politica)
               WHERE nome = %s RETURNING id, nome, criticidade, politica""",
            (dados.criticidade, dados.politica, nome),
        ).fetchone()
    if linha is None:
        raise HTTPException(status_code=404, detail=f"O serviço '{nome}' não existe.")
    return linha


@app.get("/api/servicos", dependencies=[Depends(exigir_leitura)])
def listar_servicos():
    """Lista os serviços com o último estado conhecido de cada um."""
    with ligar_bd() as conn:
        return consultas.listar_servicos(conn)


# ----------------------------------------------------------------------------- API: eventos

@app.post("/api/eventos", status_code=201, dependencies=[Depends(exigir_chave)])
def receber_evento(dados: NovoEvento):
    """Recebe o resultado de uma verificação (vindo de qualquer sistema de monitorização)
    e devolve a decisão do motor: ticket criado, anexado a um ticket aberto, ou só registado."""
    evento = generico.traduzir(dados.servico, dados.estado, dados.detalhe)
    # Tudo dentro de uma transação: ou fica tudo gravado (evento + decisão), ou nada.
    with ligar_bd() as conn:
        try:
            return registar_evento(conn, evento, criar_servico=False)
        except ServicoDesconhecido:
            raise HTTPException(status_code=404, detail=f"O serviço '{dados.servico}' não existe. Crie-o primeiro.")


@app.post("/api/integracoes/wazuh", status_code=201, dependencies=[Depends(exigir_chave_webhook)])
def receber_alerta_wazuh(corpo: dict = Body(examples=[{
        "id": "1733150000.12345", "timestamp": "2026-12-02T10:00:00.000+0000",
        "rule": {"id": "86601", "level": 3, "description": "Suricata: Alert - ET SCAN Nmap Scripting Engine",
                 "groups": ["ids", "suricata"]},
        "agent": {"id": "001", "name": "web01"},
        "data": {"event_type": "alert", "src_ip": "203.0.113.7", "dest_ip": "192.0.2.10",
                 "alert": {"signature_id": "2009358", "signature": "ET SCAN Nmap Scripting Engine"}}}])):
    """Recebe um alerta do Wazuh (direto ou no formato da integração "shuffle" do Wazuh).
    O agente do Wazuh passa a ser um serviço (criado automaticamente se ainda não existir)."""
    try:
        evento = wazuh.traduzir(corpo)
    except ValueError as erro:      # AlertaInvalido ou erro de validação do formato interno
        raise HTTPException(status_code=422, detail=str(erro))
    with ligar_bd() as conn:
        return registar_evento(conn, evento, criar_servico=True)


@app.post("/api/integracoes/alertmanager", status_code=201, dependencies=[Depends(exigir_chave_webhook)])
def receber_alertmanager(corpo: dict = Body(examples=[{
        "version": "4", "status": "firing", "receiver": "central-incidentes",
        "alerts": [{"status": "firing", "fingerprint": "a1b2c3d4",
                    "labels": {"alertname": "DiscoQuaseCheio", "instance": "srv-web:9100", "severity": "critical"},
                    "annotations": {"summary": "Disco / acima de 90 %"},
                    "startsAt": "2026-12-02T10:00:00Z"}]}])):
    """Recebe os alertas do Alertmanager (Prometheus). Cada alerta é um evento de estado:
    "firing" = falha, "resolved" = ok definitivo. Serviço = instance (sem a porta); chave = alertname."""
    try:
        eventos = alertmanager.traduzir(corpo)
    except ValueError as erro:
        raise HTTPException(status_code=422, detail=str(erro))
    decisoes = []
    with ligar_bd() as conn:
        for evento in eventos:
            resultado = registar_evento(conn, evento, criar_servico=True)
            decisoes.append({"servico": evento.servico, "alerta": evento.chave, "estado": evento.estado,
                             **resultado["decisao"]})
    return {"recebidos": len(eventos), "decisoes": decisoes}


@app.get("/api/eventos", dependencies=[Depends(exigir_leitura)])
def listar_eventos(servico: Optional[str] = None, limite: int = 50):
    with ligar_bd() as conn:
        return consultas.listar_eventos(conn, servico, limite)


# ----------------------------------------------------------------------------- API: verificações da sonda

class NovaVerificacao(BaseModel):
    servico: str = Field(min_length=1, max_length=100, examples=["site-loja"])
    tipo: Literal["http", "tcp", "tls"]
    alvo: str = Field(min_length=3, max_length=500, examples=["https://exemplo.pt/"])
    intervalo_s: int = Field(default=30, ge=10, le=3600)
    timeout_s: int = Field(default=5, ge=1, le=30)
    limite_ms: Optional[int] = Field(default=None, ge=50, le=60000, description="http: acima disto é 'lento'")
    texto_esperado: Optional[str] = Field(default=None, max_length=200, description="http: texto que a página tem de ter")
    dias_aviso: int = Field(default=14, ge=1, le=365, description="tls: avisar quando faltarem menos dias")


@app.post("/api/verificacoes", status_code=201, dependencies=[Depends(exigir_chave)])
def criar_verificacao(dados: NovaVerificacao):
    """Pede à sonda para verificar um serviço (já registado) de X em X segundos."""
    try:
        validar(dados.tipo, dados.alvo)
    except ConfiguracaoInvalida as erro:
        raise HTTPException(status_code=422, detail=str(erro))
    with ligar_bd() as conn:
        servico = conn.execute("SELECT id FROM servicos WHERE nome = %s", (dados.servico.strip(),)).fetchone()
        if servico is None:
            raise HTTPException(status_code=404, detail=f"O serviço '{dados.servico}' não existe. Crie-o primeiro.")
        try:
            return conn.execute(
                """INSERT INTO verificacoes (servico_id, tipo, alvo, intervalo_s, timeout_s, limite_ms,
                                             texto_esperado, dias_aviso)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id, tipo, alvo, intervalo_s""",
                (servico["id"], dados.tipo, dados.alvo.strip(), dados.intervalo_s, dados.timeout_s,
                 dados.limite_ms, dados.texto_esperado, dados.dias_aviso),
            ).fetchone()
        except psycopg.errors.UniqueViolation:
            raise HTTPException(status_code=409, detail=f"O serviço já tem uma verificação {dados.tipo}.")


@app.get("/api/verificacoes", dependencies=[Depends(exigir_leitura)])
def listar_verificacoes():
    with ligar_bd() as conn:
        return consultas.listar_verificacoes(conn)


class AlterarVerificacao(BaseModel):
    ativa: bool


@app.patch("/api/verificacoes/{verificacao_id}", dependencies=[Depends(exigir_chave)])
def ativar_verificacao(verificacao_id: int, dados: AlterarVerificacao):
    """Liga ou desliga uma verificação (ex.: durante uma manutenção planeada)."""
    with ligar_bd() as conn:
        linha = conn.execute("UPDATE verificacoes SET ativa = %s WHERE id = %s RETURNING id, ativa",
                             (dados.ativa, verificacao_id)).fetchone()
    if linha is None:
        raise HTTPException(status_code=404, detail="Verificação não encontrada.")
    return linha


@app.delete("/api/verificacoes/{verificacao_id}", status_code=204, dependencies=[Depends(exigir_chave)])
def apagar_verificacao(verificacao_id: int):
    with ligar_bd() as conn:
        if conn.execute("DELETE FROM verificacoes WHERE id = %s RETURNING id", (verificacao_id,)).fetchone() is None:
            raise HTTPException(status_code=404, detail="Verificação não encontrada.")


# ----------------------------------------------------------------------------- API: tickets

@app.get("/api/tickets", dependencies=[Depends(exigir_leitura)])
def listar_tickets(estado: Optional[Literal["ativo", "aberto", "recuperado", "fechado"]] = None):
    """estado=ativo: abertos e recuperados (ainda por fechar)."""
    with ligar_bd() as conn:
        return consultas.listar_tickets(conn, estado)


@app.get("/api/tickets/{ticket_id}", dependencies=[Depends(exigir_leitura)])
def ver_ticket(ticket_id: int):
    """Um ticket com todos os eventos que lhe foram anexados."""
    with ligar_bd() as conn:
        ticket = consultas.obter_ticket(conn, ticket_id)
        if ticket is not None:
            ticket["notas"] = consultas.listar_notas(conn, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket não encontrado.")
    return ticket


# ----------------------------------------------------------------------------- API: importação CSV

@app.post("/api/importar", status_code=201, dependencies=[Depends(exigir_chave)])
async def importar_historico(ficheiro: UploadFile = File(...)):
    """Importa histórico em CSV (quando, servico, estado, detalhe) só como histórico: não abre tickets.
    Tudo ou nada: com erros, não importa nada e devolve as linhas com erro."""
    conteudo = await ficheiro.read(importacao.MAX_BYTES + 1)
    try:
        linhas = importacao.ler_csv(conteudo)
    except importacao.ImportacaoInvalida as erro:
        raise HTTPException(status_code=422, detail={"mensagem": str(erro), "erros": erro.erros})
    with ligar_bd() as conn:
        return importacao.importar(conn, linhas)


# ----------------------------------------------------------------------------- API: recomendações

@app.get("/api/recomendacoes", dependencies=[Depends(exigir_leitura)])
def listar_recomendacoes(dias: int = analise.DIAS_ANALISE):
    """Para cada serviço: o que cada política teria feito no histórico e a sugestão (se houver),
    e a comparação global. Aprovar ou rejeitar faz-se nas páginas web, por uma pessoa.
    dias: 1, 7, 30 ou 90."""
    if dias not in analise.DIAS_PERMITIDOS:
        raise HTTPException(status_code=422, detail="dias tem de ser 1, 7, 30 ou 90.")
    with ligar_bd() as conn:
        analises = analise.analisar_todos(conn, dias)
    return {"dias": dias, "global": analise.comparacao_global(analises), "servicos": analises}


# ----------------------------------------------------------------------------- saúde

@app.get("/saude")
def saude():
    """Rota de verificação (pública): 200 se tudo está bem, 503 se a base de dados não responde."""
    try:
        with ligar_bd() as conn:
            versao = conn.execute("SELECT version() AS v").fetchone()["v"]
    except psycopg.Error:
        return JSONResponse(status_code=503, content={"app": "ok", "base_de_dados": "erro"})
    return {"app": "ok", "base_de_dados": "ok", "postgres": " ".join(versao.split()[:2])}
