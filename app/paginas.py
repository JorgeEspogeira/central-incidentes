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


@router.get("/tickets/{ticket_id}", response_class=HTMLResponse)
def detalhe_ticket(request: Request, ticket_id: int, utilizador=Depends(utilizador_atual)):
    with ligar_bd() as conn:
        ticket = consultas.obter_ticket(conn, ticket_id)
    if ticket is None:
        return mostrar(request, "erro.html", {"mensagem": "Ticket não encontrado."}, codigo=404)
    return mostrar(request, "ticket.html", {"ticket": ticket, "erro": None, "form": {}})


@router.post("/tickets/{ticket_id}/fechar", response_class=HTMLResponse)
def fechar(request: Request, ticket_id: int, classificacao: str = Form(""), nota: str = Form(""),
           csrf_token: str = Form(""), utilizador=Depends(utilizador_atual)):
    validar_csrf(request, csrf_token)
    with ligar_bd() as conn:
        try:
            consultas.fechar_ticket(conn, ticket_id, classificacao, nota, utilizador["username"])
        except consultas.FechoInvalido as erro:
            conn.rollback()
            ticket = consultas.obter_ticket(conn, ticket_id)
            if ticket is None:
                return mostrar(request, "erro.html", {"mensagem": "Ticket não encontrado."}, codigo=404)
            # Volta a mostrar o formulário com o que a pessoa já tinha escrito.
            return mostrar(request, "ticket.html", {"ticket": ticket, "erro": str(erro),
                                                    "form": {"classificacao": classificacao, "nota": nota[:2000]}},
                           codigo=400)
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
