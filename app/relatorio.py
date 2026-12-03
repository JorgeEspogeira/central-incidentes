"""Relatório automático de um incidente: um texto pronto a copiar (email, passagem de turno, auditoria),
montado a partir dos dados do ticket. Sem IA: com os mesmos dados, o texto é sempre o mesmo."""

from datetime import timezone
from zoneinfo import ZoneInfo

FUSO = ZoneInfo("Europe/Lisbon")
CLASSIFICACOES = {"real": "problema real", "falso_alerta": "falso alerta"}


def hora(valor):
    if valor.tzinfo is None:
        valor = valor.replace(tzinfo=timezone.utc)
    return valor.astimezone(FUSO).strftime("%d/%m/%Y %H:%M")


def duracao(inicio, fim):
    minutos = int((fim - inicio).total_seconds() // 60)
    if minutos < 60:
        return f"{minutos} min"
    horas, minutos = divmod(minutos, 60)
    if horas < 24:
        return f"{horas} h {minutos:02d} min"
    dias, horas = divmod(horas, 24)
    return f"{dias} d {horas} h"


def relatorio(ticket, notas):
    """ticket: dict com os campos de consultas.obter_ticket; notas: lista por ordem cronológica."""
    linhas = [f"Ticket #{ticket['id']} — {ticket['titulo']}",
              f"Serviço: {ticket['servico']} · severidade {ticket['severidade']}",
              f"Aberto: {hora(ticket['aberto_em'])} ({ticket['motivo']})"]
    falhas = sum(1 for e in ticket["eventos"] if e["estado"] == "falha" or e["tipo"] == "ocorrencia")
    linhas.append(f"Eventos: {len(ticket['eventos'])} ({falhas} de falha/ocorrência)")
    if ticket.get("responsavel"):
        linhas.append(f"Responsável: {ticket['responsavel']}")
    if ticket["reaberturas"]:
        linhas.append(f"Reaberto {ticket['reaberturas']} vez(es) por voltar a falhar")
    if ticket["recuperado_em"]:
        linhas.append(f"Recuperou: {hora(ticket['recuperado_em'])} "
                      f"(em falha durante {duracao(ticket['aberto_em'], ticket['recuperado_em'])})")
    for n in notas:
        rotulo = "Passagem de turno" if n["tipo"] == "passagem" else "Nota"
        linhas.append(f"{rotulo} ({n['autor']}, {hora(n['criada_em'])}): {n['texto']}")
    if ticket["estado"] == "fechado":
        linhas.append(f"Fechado: {hora(ticket['fechado_em'])} por {ticket['fechado_por']} como "
                      f"{CLASSIFICACOES[ticket['classificacao']]} "
                      f"(tempo total {duracao(ticket['aberto_em'], ticket['fechado_em'])})")
        linhas.append(f"Resolução: {ticket['nota_fecho']}")
    else:
        linhas.append(f"Estado: {ticket['estado']} (por fechar)")
    return "\n".join(linhas)
