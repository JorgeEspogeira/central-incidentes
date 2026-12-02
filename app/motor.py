"""Motor de decisão: o que fazer com cada evento que chega.

Para cada evento, o motor faz duas perguntas, por esta ordem:

  1. Já existe um ticket aberto para este serviço?
     -> Sim: o evento é anexado a esse ticket (não se cria outro).
  2. Se não existe, a política diz que se deve abrir um ticket?
     -> Sim: cria o ticket e anexa-lhe o evento.
     -> Não: o evento fica só registado.
"""

from politicas import JANELA, POLITICAS

# Por agora todos os serviços usam a política A. Na fase 5 cada serviço terá a sua.
POLITICA_ATUAL = "A"


def processar_evento(conn, servico, evento_id):
    """Decide o que fazer com um evento acabado de gravar. Devolve um dicionário com a decisão.

    Tem de ser chamada dentro da mesma transação em que o serviço foi bloqueado
    (SELECT ... FOR UPDATE), para que dois eventos do mesmo serviço não sejam
    decididos ao mesmo tempo.
    """
    # Pergunta 1: há um ticket aberto?
    ticket = conn.execute(
        "SELECT id FROM tickets WHERE servico_id = %s AND estado <> 'fechado'",
        (servico["id"],),
    ).fetchone()
    if ticket:
        anexar(conn, evento_id, ticket["id"])
        return {"acao": "anexado_ao_ticket", "ticket_id": ticket["id"],
                "motivo": "Já existe um ticket aberto para este serviço."}

    # Pergunta 2: a política manda abrir?
    linhas = conn.execute(
        "SELECT estado FROM eventos WHERE servico_id = %s ORDER BY recebido_em DESC, id DESC LIMIT %s",
        (servico["id"], JANELA),
    ).fetchall()
    estados = [linha["estado"] for linha in linhas]
    abrir, motivo = POLITICAS[POLITICA_ATUAL](estados)
    if not abrir:
        return {"acao": "registado", "ticket_id": None, "motivo": motivo}

    ticket = conn.execute(
        """INSERT INTO tickets (servico_id, titulo, politica, motivo)
           VALUES (%s, %s, %s, %s) RETURNING id""",
        (servico["id"], f"{servico['nome']} em falha", POLITICA_ATUAL, motivo),
    ).fetchone()
    anexar(conn, evento_id, ticket["id"])
    return {"acao": "ticket_criado", "ticket_id": ticket["id"], "motivo": motivo}


def anexar(conn, evento_id, ticket_id):
    conn.execute("UPDATE eventos SET ticket_id = %s WHERE id = %s", (ticket_id, evento_id))
