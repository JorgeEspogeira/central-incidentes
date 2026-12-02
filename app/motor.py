"""Motor de decisão: o que fazer com cada evento que chega.

Para cada evento, o motor faz duas perguntas, por esta ordem:

  1. Já existe um ticket aberto para este serviço e esta chave?
     -> Sim: o evento é anexado a esse ticket (não se cria outro).
  2. Se não existe, deve abrir-se um ticket?
     -> Eventos de ESTADO (ok/falha): decide a política (A, B, C, H) com as últimas verificações.
     -> OCORRÊNCIAS (Wazuh, Suricata, ...): decide a severidade e a quantidade num intervalo de tempo.
"""

from politicas import JANELA, POLITICAS

# Por agora todos os serviços usam a política A. Na fase 5 cada serviço terá a sua.
POLITICA_ATUAL = "A"

# Ocorrências: abre ticket logo se a severidade for alta ou crítica;
# senão, só quando houver LIMITE_OCORRENCIAS da mesma chave em JANELA_MINUTOS.
SEVERIDADES_IMEDIATAS = ("alta", "critica")
LIMITE_OCORRENCIAS = 5
JANELA_MINUTOS = 10


def processar_evento(conn, servico, evento):
    """Decide o que fazer com um evento acabado de gravar. Devolve um dicionário com a decisão.

    Tem de ser chamada dentro da mesma transação em que o serviço foi bloqueado
    (SELECT ... FOR UPDATE), para que dois eventos do mesmo serviço não sejam
    decididos ao mesmo tempo.
    """
    # Pergunta 1: há um ticket aberto para este serviço e esta chave?
    ticket = conn.execute(
        "SELECT id FROM tickets WHERE servico_id = %s AND chave = %s AND estado <> 'fechado'",
        (servico["id"], evento["chave"]),
    ).fetchone()
    if ticket:
        anexar(conn, evento["id"], ticket["id"])
        return {"acao": "anexado_ao_ticket", "ticket_id": ticket["id"],
                "motivo": "Já existe um ticket aberto para este serviço e este alerta."}

    # Pergunta 2: deve abrir-se um ticket?
    if evento["tipo"] == "estado":
        abrir, regra, motivo = decidir_estado(conn, servico, evento)
        titulo = f"{servico['nome']} em falha"
    else:
        abrir, regra, motivo = decidir_ocorrencia(conn, servico, evento)
        titulo = f"{servico['nome']}: {evento['detalhe'] or evento['chave']}"[:200]

    if not abrir:
        return {"acao": "registado", "ticket_id": None, "motivo": motivo}

    ticket = conn.execute(
        """INSERT INTO tickets (servico_id, titulo, politica, motivo, tipo, chave, severidade)
           VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id""",
        (servico["id"], titulo, regra, motivo, evento["tipo"], evento["chave"], evento["severidade"]),
    ).fetchone()
    if evento["tipo"] == "ocorrencia":
        # Anexa ao ticket todas as ocorrências desta chave que contaram para a decisão
        # (ex.: as 5 que atingiram o limite), não só a última.
        conn.execute(
            """UPDATE eventos SET ticket_id = %s
               WHERE servico_id = %s AND chave = %s AND tipo = 'ocorrencia' AND ticket_id IS NULL
                 AND recebido_em >= now() - make_interval(mins => %s)""",
            (ticket["id"], servico["id"], evento["chave"], JANELA_MINUTOS),
        )
    else:
        anexar(conn, evento["id"], ticket["id"])
    return {"acao": "ticket_criado", "ticket_id": ticket["id"], "motivo": motivo}


def decidir_estado(conn, servico, evento):
    """Eventos ok/falha: a política analisa as últimas verificações deste serviço."""
    linhas = conn.execute(
        """SELECT estado FROM eventos WHERE servico_id = %s AND tipo = 'estado' AND chave = %s
           ORDER BY recebido_em DESC, id DESC LIMIT %s""",
        (servico["id"], evento["chave"], JANELA),
    ).fetchall()
    estados = [linha["estado"] for linha in linhas]
    abrir, motivo = POLITICAS[POLITICA_ATUAL](estados)
    return abrir, POLITICA_ATUAL, motivo


def decidir_ocorrencia(conn, servico, evento):
    """Ocorrências: severidade alta/crítica abre logo; as outras só a partir de um limite."""
    if evento["severidade"] in SEVERIDADES_IMEDIATAS:
        return True, "ocorrencias", f"Ocorrência de severidade {evento['severidade']}: abre ticket de imediato."

    quantas = conn.execute(
        """SELECT count(*) AS n FROM eventos
           WHERE servico_id = %s AND chave = %s AND tipo = 'ocorrencia'
             AND recebido_em >= now() - make_interval(mins => %s)""",
        (servico["id"], evento["chave"], JANELA_MINUTOS),
    ).fetchone()["n"]
    if quantas >= LIMITE_OCORRENCIAS:
        return True, "ocorrencias", (f"{quantas} ocorrências iguais em {JANELA_MINUTOS} min "
                                     f"(limite {LIMITE_OCORRENCIAS}).")
    return False, "ocorrencias", (f"{quantas} de {LIMITE_OCORRENCIAS} ocorrências iguais em "
                                  f"{JANELA_MINUTOS} min: ainda não abre ticket.")


def anexar(conn, evento_id, ticket_id):
    conn.execute("UPDATE eventos SET ticket_id = %s WHERE id = %s", (ticket_id, evento_id))
