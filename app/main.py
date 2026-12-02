"""Central de Incidentes — rotas da API e página inicial.

O que a aplicação faz até agora:
  * guarda serviços e eventos recebidos de várias fontes (fase 2);
  * cada fonte tem um adaptador (pasta adaptadores/) que traduz o formato dela para o
    formato interno (modelo.py); a entrada é sempre feita por ingestao.py;
  * cada evento passa pelo motor de decisão (motor.py), que abre um ticket quando deve,
    sem nunca criar tickets duplicados (fase 3);
  * dois tipos de evento: "estado" (ok/falha) e "ocorrência" (ex.: alertas do Wazuh/Suricata).

As rotas que escrevem dados (POST) pedem uma chave no cabeçalho "X-API-Key".
A documentação interativa da API fica em /docs (botão "Authorize" para pôr a chave).
"""

import logging
import os
import re
import secrets
from contextlib import asynccontextmanager
from html import escape
from typing import Literal, Optional

import psycopg
from fastapi import Body, Depends, FastAPI, HTTPException, Query
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.security import APIKeyHeader
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from adaptadores import generico, wazuh
from bd import criar_tabelas, ligar_bd
from ingestao import ServicoDesconhecido, registar_evento


@asynccontextmanager
async def arranque(app):
    # Corre uma vez quando a aplicação arranca: garante que as tabelas existem.
    criar_tabelas()
    yield


# docs_url=None: a página /docs é definida mais abaixo, com o Swagger UI servido pela própria app.
app = FastAPI(title="Central de Incidentes", lifespan=arranque, docs_url=None, redoc_url=None)

# Ficheiros estáticos (o Swagger UI está em static/swagger, para /docs funcionar sem internet).
app.mount("/static", StaticFiles(directory="static"), name="static")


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


def exigir_chave(chave: Optional[str] = Depends(cabecalho_chave)):
    """Recusa o pedido se a chave não for a configurada em API_KEY."""
    esperada = os.environ.get("API_KEY", "")
    # compare_digest compara em tempo constante (não dá pistas a quem tenta adivinhar).
    if not esperada or not chave or not secrets.compare_digest(chave, esperada):
        raise HTTPException(status_code=401, detail="Chave da API em falta ou errada.")


def exigir_chave_webhook(cabecalho: Optional[str] = Depends(cabecalho_chave),
                         chave: Optional[str] = Query(default=None, include_in_schema=False)):
    """Para integrações que não deixam pôr cabeçalhos (ex.: a integração "shuffle" do Wazuh),
    a chave também é aceite no URL: ...?chave=<API_KEY>. O cabeçalho continua a ser o preferido."""
    exigir_chave(cabecalho or chave)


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
                "INSERT INTO servicos (nome, criticidade) VALUES (%s, %s) RETURNING id, nome, criticidade",
                (nome, dados.criticidade),
            ).fetchone()
    except psycopg.errors.UniqueViolation:
        raise HTTPException(status_code=409, detail=f"Já existe o serviço '{nome}'.")
    return linha


@app.get("/api/servicos")
def listar_servicos():
    """Lista os serviços com o último estado conhecido de cada um."""
    with ligar_bd() as conn:
        return conn.execute("""
            SELECT s.id, s.nome, s.criticidade, s.criado_por,
                   ultimo.estado AS ultimo_estado, ultimo.recebido_em AS ultimo_evento
            FROM servicos s
            LEFT JOIN LATERAL (
                SELECT estado, recebido_em FROM eventos e
                WHERE e.servico_id = s.id AND e.tipo = 'estado' ORDER BY recebido_em DESC LIMIT 1
            ) ultimo ON true
            ORDER BY s.nome""").fetchall()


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


@app.get("/api/eventos")
def listar_eventos(servico: Optional[str] = None, limite: int = 50):
    limite = max(1, min(limite, 500))   # nunca devolver demasiadas linhas de uma vez
    with ligar_bd() as conn:
        return conn.execute("""
            SELECT e.id, s.nome AS servico, e.tipo, e.estado, e.severidade, e.chave, e.detalhe,
                   e.origem, e.ticket_id, e.recebido_em
            FROM eventos e JOIN servicos s ON s.id = e.servico_id
            WHERE %(servico)s::text IS NULL OR s.nome = %(servico)s
            ORDER BY e.recebido_em DESC, e.id DESC
            LIMIT %(limite)s""", {"servico": servico, "limite": limite}).fetchall()


# ----------------------------------------------------------------------------- API: tickets

@app.get("/api/tickets")
def listar_tickets(estado: Optional[Literal["aberto", "fechado"]] = None):
    with ligar_bd() as conn:
        return conn.execute("""
            SELECT t.id, s.nome AS servico, t.titulo, t.tipo, t.severidade, t.chave, t.estado,
                   t.politica, t.motivo, t.aberto_em, t.fechado_em,
                   (SELECT count(*) FROM eventos e WHERE e.ticket_id = t.id) AS n_eventos
            FROM tickets t JOIN servicos s ON s.id = t.servico_id
            WHERE %(estado)s::text IS NULL OR t.estado = %(estado)s
            ORDER BY t.aberto_em DESC""", {"estado": estado}).fetchall()


@app.get("/api/tickets/{ticket_id}")
def ver_ticket(ticket_id: int):
    """Um ticket com todos os eventos que lhe foram anexados."""
    with ligar_bd() as conn:
        ticket = conn.execute("""
            SELECT t.id, s.nome AS servico, t.titulo, t.tipo, t.severidade, t.chave, t.estado,
                   t.politica, t.motivo, t.aberto_em, t.fechado_em
            FROM tickets t JOIN servicos s ON s.id = t.servico_id WHERE t.id = %s""", (ticket_id,)).fetchone()
        if ticket is None:
            raise HTTPException(status_code=404, detail="Ticket não encontrado.")
        ticket["eventos"] = conn.execute(
            """SELECT id, tipo, estado, severidade, detalhe, origem, recebido_em
               FROM eventos WHERE ticket_id = %s ORDER BY recebido_em, id""",
            (ticket_id,),
        ).fetchall()
    return ticket


# ----------------------------------------------------------------------------- páginas

def bd_disponivel():
    """Devolve a versão do PostgreSQL, ou None se não for possível ligar."""
    try:
        with ligar_bd() as conn:
            versao = conn.execute("SELECT version() AS v").fetchone()["v"]
            return " ".join(versao.split()[:2])   # ex.: "PostgreSQL 16.4"
    except psycopg.Error:
        return None


@app.get("/", response_class=HTMLResponse)
def pagina_inicial():
    versao = bd_disponivel()
    if not versao:
        return "<h1>Central de Incidentes</h1><p style='color:red'>Sem ligação à base de dados.</p>"

    tickets = listar_tickets(estado="aberto")
    servicos = listar_servicos()
    eventos = listar_eventos(limite=15)

    # escape() evita que um nome ou detalhe com HTML seja interpretado pelo browser (XSS).
    linhas_servicos = "".join(
        f"<tr><td>{escape(s['nome'])}</td><td>{s['criticidade']}</td><td>{escape(s['criado_por'])}</td>"
        f"<td>{cor_estado(s['ultimo_estado'])}</td></tr>" for s in servicos
    ) or "<tr><td colspan='4'>Ainda não há serviços.</td></tr>"
    linhas_tickets = "".join(
        f"<tr><td>#{t['id']}</td><td>{escape(t['titulo'])}</td><td>{t['severidade']}</td>"
        f"<td>{t['aberto_em']:%d/%m %H:%M:%S}</td><td>{t['n_eventos']}</td><td>{escape(t['motivo'])}</td></tr>"
        for t in tickets
    ) or "<tr><td colspan='6'>Nenhum ticket aberto.</td></tr>"
    linhas_eventos = "".join(
        f"<tr><td>{e['recebido_em']:%d/%m %H:%M:%S}</td><td>{escape(e['servico'])}</td><td>{e['origem']}</td>"
        f"<td>{cor_estado(e['estado']) if e['tipo'] == 'estado' else 'ocorrência'}</td><td>{e['severidade']}</td>"
        f"<td>{escape(e['detalhe'] or '')}</td></tr>" for e in eventos
    ) or "<tr><td colspan='6'>Ainda não há eventos.</td></tr>"

    return f"""<!doctype html>
<html lang="pt">
<head><meta charset="utf-8"><title>Central de Incidentes</title>
<style>
  body {{ font-family: sans-serif; max-width: 64rem; margin: 2rem auto; padding: 0 1rem; }}
  table {{ border-collapse: collapse; width: 100%; margin-bottom: 2rem; }}
  th, td {{ border-bottom: 1px solid #ddd; padding: .4rem; text-align: left; }}
</style></head>
<body>
  <h1>Central de Incidentes</h1>
  <p style="color:green">Base de dados ligada ({versao}).</p>
  <h2>Tickets abertos</h2>
  <table><tr><th>N.º</th><th>Título</th><th>Severidade</th><th>Aberto em (UTC)</th><th>Eventos</th><th>Motivo</th></tr>{linhas_tickets}</table>
  <h2>Serviços</h2>
  <table><tr><th>Serviço</th><th>Criticidade</th><th>Criado por</th><th>Último estado</th></tr>{linhas_servicos}</table>
  <h2>Últimos eventos</h2>
  <table><tr><th>Quando (UTC)</th><th>Serviço</th><th>Fonte</th><th>Tipo / estado</th><th>Severidade</th><th>Detalhe</th></tr>{linhas_eventos}</table>
  <p><small>Fase 3: motor de decisão (política A) e eventos de várias fontes (API genérica e Wazuh). Documentação da API em <a href="/docs">/docs</a>.</small></p>
</body>
</html>"""


def cor_estado(estado):
    if estado == "ok":
        return "<span style='color:green'>ok</span>"
    if estado == "falha":
        return "<span style='color:red'>falha</span>"
    return "—"


@app.get("/saude")
def saude():
    """Rota de verificação: 200 se tudo está bem, 503 se a base de dados não responde."""
    versao = bd_disponivel()
    if versao is None:
        return JSONResponse(status_code=503, content={"app": "ok", "base_de_dados": "erro"})
    return {"app": "ok", "base_de_dados": "ok", "postgres": versao}
