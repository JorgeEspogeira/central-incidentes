"""Páginas web (para os técnicos de turno). Precisam de sessão iniciada."""

from datetime import timezone
from typing import Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

import analise
import consultas
import importacao
import runbooks as rb
from relatorio import relatorio
from politicas import NOMES_POLITICAS
from autenticacao import autenticar, iniciar_sessao, token_csrf, utilizador_atual, validar_csrf
from bd import ligar_bd

router = APIRouter()
templates = Jinja2Templates(directory="templates")   # o Jinja2 escapa o HTML automaticamente (XSS)
FUSO = ZoneInfo("Europe/Lisbon")


def hora(valor, formato="%d/%m/%Y %H:%M:%S"):
    """Mostra as datas na hora de Portugal (na base de dados estão em UTC)."""
    if valor is None:
        return "—"
    if valor.tzinfo is None:
        valor = valor.replace(tzinfo=timezone.utc)
    return valor.astimezone(FUSO).strftime(formato)


templates.env.filters["hora"] = hora
templates.env.globals["CLASSIFICACOES"] = consultas.CLASSIFICACOES
templates.env.globals["NOMES_POLITICAS"] = NOMES_POLITICAS
# Os valores na base de dados não têm acentos (mais simples de validar); aqui ficam os nomes a mostrar.
templates.env.globals["NOMES"] = {"baixa": "baixa", "media": "média", "alta": "alta", "critica": "crítica",
                                  "critico": "crítico", "normal": "normal", "baixo": "baixo"}


def mostrar(request: Request, modelo: str, contexto: dict, codigo: int = 200):
    contexto.update(utilizador=request.session.get("utilizador"), csrf=token_csrf(request),
                    aviso=request.session.pop("aviso", None))
    return templates.TemplateResponse(request, modelo, contexto, status_code=codigo)


# ----------------------------------------------------------------------------- login

@router.get("/login", response_class=HTMLResponse)
def pagina_login(request: Request):
    if request.session.get("utilizador"):
        return RedirectResponse("/", status_code=303)
    return mostrar(request, "login.html", {"erro": None, "username": ""})


@router.post("/login", response_class=HTMLResponse)
def fazer_login(request: Request, username: str = Form(""), password: str = Form(""),
                csrf_token: str = Form("")):
    validar_csrf(request, csrf_token)
    with ligar_bd() as conn:
        utilizador = autenticar(conn, username, password)
    if utilizador is None:
        # Mensagem igual para utilizador inexistente e password errada.
        return mostrar(request, "login.html", {"erro": "Utilizador ou password errados.",
                                               "username": username[:50]}, codigo=401)
    iniciar_sessao(request, utilizador)
    return RedirectResponse("/", status_code=303)


@router.post("/logout")
def sair(request: Request, csrf_token: str = Form("")):
    validar_csrf(request, csrf_token)
    request.session.clear()
    return RedirectResponse("/login", status_code=303)


# ----------------------------------------------------------------------------- painel e tickets

@router.get("/", response_class=HTMLResponse)
def painel(request: Request, utilizador=Depends(utilizador_atual)):
    with ligar_bd() as conn:
        contexto = {
            "tickets": consultas.listar_tickets(conn, estado="ativo"),
            "servicos": consultas.listar_servicos(conn),
            "eventos": consultas.listar_eventos(conn, limite=15),
        }
    return mostrar(request, "painel.html", contexto)


@router.get("/tickets", response_class=HTMLResponse)
def lista_tickets(request: Request, estado: Optional[str] = None, utilizador=Depends(utilizador_atual)):
    if estado not in consultas.FILTROS_TICKETS:
        estado = None
    with ligar_bd() as conn:
        tickets = consultas.listar_tickets(conn, estado=estado)
    return mostrar(request, "tickets.html", {"tickets": tickets, "filtro": estado})


def contexto_ticket(conn, ticket_id, erro=None, form=None):
    """Tudo o que a página de um ticket mostra (ou None se o ticket não existir)."""
    ticket = consultas.obter_ticket(conn, ticket_id)
    if ticket is None:
        return None
    notas = consultas.listar_notas(conn, ticket_id)
    return {"ticket": ticket, "notas": notas, "erro": erro, "form": form or {},
            "runbooks": rb.sugerir_runbooks(consultas.listar_runbooks(conn), ticket["servico"], ticket["chave"],
                                            ticket["tipo"]),
            "semelhantes": consultas.resolvidos_semelhantes(conn, ticket),
            "relatorio": relatorio(ticket, notas)}


@router.get("/tickets/{ticket_id}", response_class=HTMLResponse)
def detalhe_ticket(request: Request, ticket_id: int, utilizador=Depends(utilizador_atual)):
    with ligar_bd() as conn:
        contexto = contexto_ticket(conn, ticket_id)
    if contexto is None:
        return mostrar(request, "erro.html", {"mensagem": "Ticket não encontrado."}, codigo=404)
    return mostrar(request, "ticket.html", contexto)


@router.post("/tickets/{ticket_id}/fechar", response_class=HTMLResponse)
def fechar(request: Request, ticket_id: int, classificacao: str = Form(""), nota: str = Form(""),
           csrf_token: str = Form(""), utilizador=Depends(utilizador_atual)):
    validar_csrf(request, csrf_token)
    with ligar_bd() as conn:
        try:
            consultas.fechar_ticket(conn, ticket_id, classificacao, nota, utilizador["username"])
        except consultas.FechoInvalido as erro:
            conn.rollback()
            # Volta a mostrar o formulário com o que a pessoa já tinha escrito.
            contexto = contexto_ticket(conn, ticket_id, str(erro), {"classificacao": classificacao, "nota": nota[:2000]})
            if contexto is None:
                return mostrar(request, "erro.html", {"mensagem": "Ticket não encontrado."}, codigo=404)
            return mostrar(request, "ticket.html", contexto, codigo=400)
    request.session["aviso"] = f"Ticket #{ticket_id} fechado."
    return RedirectResponse(f"/tickets/{ticket_id}", status_code=303)


@router.get("/verificacoes", response_class=HTMLResponse)
def pagina_verificacoes(request: Request, utilizador=Depends(utilizador_atual)):
    with ligar_bd() as conn:
        verificacoes = consultas.listar_verificacoes(conn)
    return mostrar(request, "verificacoes.html", {"verificacoes": verificacoes})


# ----------------------------------------------------------------------------- recomendações (fase 7)

@router.get("/recomendacoes", response_class=HTMLResponse)
def pagina_recomendacoes(request: Request, dias: int = analise.DIAS_ANALISE, utilizador=Depends(utilizador_atual)):
    if dias not in analise.DIAS_PERMITIDOS:
        dias = analise.DIAS_ANALISE
    with ligar_bd() as conn:
        analises = analise.analisar_todos(conn, dias)
        contexto = {"analises": analises, "global": analise.comparacao_global(analises),
                    "decisoes": analise.historico_decisoes(conn), "dias": dias,
                    "dias_permitidos": analise.DIAS_PERMITIDOS}
    return mostrar(request, "recomendacoes.html", contexto)


@router.post("/recomendacoes/{servico_id}")
def decidir_recomendacao(request: Request, servico_id: int, decisao: str = Form(""),
                         politica_sugerida: str = Form(""), nota: str = Form(""), csrf_token: str = Form(""),
                         dias: int = Form(analise.DIAS_ANALISE), utilizador=Depends(utilizador_atual)):
    validar_csrf(request, csrf_token)
    if dias not in analise.DIAS_PERMITIDOS:
        dias = analise.DIAS_ANALISE
    if decisao not in ("aprovar", "rejeitar"):
        request.session["aviso"] = "Escolha aprovar ou rejeitar."
        return RedirectResponse("/recomendacoes", status_code=303)
    with ligar_bd() as conn:
        try:
            nome = analise.decidir(conn, servico_id, decisao == "aprovar", politica_sugerida,
                                   utilizador["username"], nota, dias)
        except analise.DecisaoInvalida as erro:
            conn.rollback()
            request.session["aviso"] = str(erro)
            return RedirectResponse(f"/recomendacoes?dias={dias}", status_code=303)
    request.session["aviso"] = (f"{nome}: política {politica_sugerida} aplicada." if decisao == "aprovar"
                                else f"{nome}: sugestão rejeitada.")
    return RedirectResponse(f"/recomendacoes?dias={dias}", status_code=303)


# ----------------------------------------------------------------------------- importação CSV (fase 8b)

@router.get("/importar", response_class=HTMLResponse)
def pagina_importar(request: Request, utilizador=Depends(utilizador_atual)):
    return mostrar(request, "importar.html", {"erro": None, "erros": [], "resultado": None})


@router.post("/importar", response_class=HTMLResponse)
async def importar_csv(request: Request, ficheiro: UploadFile = File(...), csrf_token: str = Form(""),
                       utilizador=Depends(utilizador_atual)):
    validar_csrf(request, csrf_token)
    conteudo = await ficheiro.read(importacao.MAX_BYTES + 1)
    try:
        linhas = importacao.ler_csv(conteudo)
    except importacao.ImportacaoInvalida as erro:
        return mostrar(request, "importar.html", {"erro": str(erro), "erros": erro.erros, "resultado": None},
                       codigo=400)
    with ligar_bd() as conn:
        resultado = importacao.importar(conn, linhas)
    return mostrar(request, "importar.html", {"erro": None, "erros": [], "resultado": resultado})


# ----------------------------------------------------------------------------- notas, responsável e passagem (fase 9)

@router.post("/tickets/{ticket_id}/notas")
def nova_nota(request: Request, ticket_id: int, texto: str = Form(""), tipo: str = Form("nota"),
              voltar: str = Form("ticket"), csrf_token: str = Form(""), utilizador=Depends(utilizador_atual)):
    validar_csrf(request, csrf_token)
    with ligar_bd() as conn:
        try:
            consultas.adicionar_nota(conn, ticket_id, texto, utilizador["username"], tipo)
            request.session["aviso"] = ("Passagem de turno registada." if tipo == "passagem" else "Nota acrescentada.") \
                + f" (ticket #{ticket_id})"
        except consultas.NotaInvalida as erro:
            conn.rollback()
            request.session["aviso"] = f"Ticket #{ticket_id}: {erro}"
    return RedirectResponse("/passagem" if voltar == "passagem" else f"/tickets/{ticket_id}", status_code=303)


@router.post("/tickets/{ticket_id}/responsavel")
def responsavel(request: Request, ticket_id: int, acao: str = Form(""), voltar: str = Form("ticket"),
                csrf_token: str = Form(""), utilizador=Depends(utilizador_atual)):
    validar_csrf(request, csrf_token)
    with ligar_bd() as conn:
        try:
            consultas.definir_responsavel(conn, ticket_id, utilizador["username"] if acao == "assumir" else None)
            request.session["aviso"] = (f"Ficou responsável pelo ticket #{ticket_id}." if acao == "assumir"
                                        else f"Largou o ticket #{ticket_id}.")
        except consultas.NotaInvalida as erro:
            conn.rollback()
            request.session["aviso"] = str(erro)
    return RedirectResponse("/passagem" if voltar == "passagem" else f"/tickets/{ticket_id}", status_code=303)


@router.get("/passagem", response_class=HTMLResponse)
def passagem_de_turno(request: Request, utilizador=Depends(utilizador_atual)):
    """Tudo o que o próximo turno precisa de saber: tickets por fechar, quem os tem, a última nota."""
    with ligar_bd() as conn:
        tickets = consultas.listar_tickets(conn, estado="ativo")
        for t in tickets:
            notas = consultas.listar_notas(conn, t["id"])
            t["ultima_nota"] = notas[-1] if notas else None
        contexto = {"tickets": tickets, "resumo": consultas.resumo_turno(conn), "horas": 8}
    return mostrar(request, "passagem.html", contexto)


# ----------------------------------------------------------------------------- runbooks (fase 9)

@router.get("/runbooks", response_class=HTMLResponse)
def lista_runbooks(request: Request, utilizador=Depends(utilizador_atual)):
    with ligar_bd() as conn:
        lista = consultas.listar_runbooks(conn)
    return mostrar(request, "runbooks.html", {"runbooks": lista})


@router.get("/runbooks/novo", response_class=HTMLResponse)
def novo_runbook(request: Request, utilizador=Depends(utilizador_atual)):
    return mostrar(request, "runbook.html", {"runbook": {"servico_padrao": "*", "chave_padrao": "*", "tipo": "qualquer"},
                                             "erro": None})


@router.get("/runbooks/{runbook_id}", response_class=HTMLResponse)
def editar_runbook(request: Request, runbook_id: int, utilizador=Depends(utilizador_atual)):
    with ligar_bd() as conn:
        runbook = consultas.obter_runbook(conn, runbook_id)
    if runbook is None:
        return mostrar(request, "erro.html", {"mensagem": "Runbook não encontrado."}, codigo=404)
    return mostrar(request, "runbook.html", {"runbook": runbook, "erro": None})


@router.post("/runbooks", response_class=HTMLResponse)
@router.post("/runbooks/{runbook_id}", response_class=HTMLResponse)
def gravar_runbook(request: Request, runbook_id: Optional[int] = None, titulo: str = Form(""),
                   servico_padrao: str = Form("*"), chave_padrao: str = Form("*"), tipo: str = Form("qualquer"),
                   conteudo: str = Form(""), csrf_token: str = Form(""), utilizador=Depends(utilizador_atual)):
    validar_csrf(request, csrf_token)
    try:
        dados = rb.validar(titulo, servico_padrao, chave_padrao, tipo, conteudo)
    except ValueError as erro:
        escrito = {"id": runbook_id, "titulo": titulo[:120], "servico_padrao": servico_padrao[:100],
                   "chave_padrao": chave_padrao[:200], "tipo": tipo, "conteudo": conteudo[:10000]}
        return mostrar(request, "runbook.html", {"runbook": escrito, "erro": str(erro)}, codigo=400)
    with ligar_bd() as conn:
        gravado = consultas.gravar_runbook(conn, runbook_id, dados, utilizador["username"])
    if gravado is None:
        return mostrar(request, "erro.html", {"mensagem": "Runbook não encontrado."}, codigo=404)
    request.session["aviso"] = f"Runbook «{dados[0]}» gravado."
    return RedirectResponse("/runbooks", status_code=303)


@router.post("/runbooks/{runbook_id}/apagar")
def apagar_runbook(request: Request, runbook_id: int, csrf_token: str = Form(""), utilizador=Depends(utilizador_atual)):
    validar_csrf(request, csrf_token)
    with ligar_bd() as conn:
        apagado = conn.execute("DELETE FROM runbooks WHERE id = %s RETURNING titulo", (runbook_id,)).fetchone()
    request.session["aviso"] = f"Runbook «{apagado['titulo']}» apagado." if apagado else "Runbook não encontrado."
    return RedirectResponse("/runbooks", status_code=303)
