"""Motor de decisão: o que fazer com cada evento que chega.

Para cada evento, o motor faz duas perguntas, por esta ordem:

  1. Já existe um ticket ativo (aberto ou recuperado) para este serviço e esta chave?
     -> Sim: o evento é anexado a esse ticket (não se cria outro). Nos eventos de estado:
          * 3 "ok" seguidos num ticket aberto  -> o ticket passa a "recuperado";
          * uma "falha" num ticket recuperado  -> o ticket é reaberto ("voltou a falhar").
        O ticket nunca é fechado automaticamente: fechar é sempre de uma pessoa.
  2. Se não existe, deve abrir-se um ticket?
     -> Eventos de ESTADO (ok/falha): decide a política do serviço (A, B, C ou H).
     -> OCORRÊNCIAS (Wazuh, Suricata, ...): decide a severidade e a quantidade num intervalo de tempo.
"""

from politicas import JANELA, POLITICAS

# Nomes a mostrar no título do ticket para as chaves das verificações da sonda.
NOMES_CHAVES = {"http": "HTTP", "tcp": "porta TCP", "tls": "certificado"}

# Quantos "ok" seguidos são precisos para considerar um serviço recuperado.
OKS_PARA_RECUPERAR = 3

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
    # Pergunta 1: há um ticket ativo para este serviço e esta chave?
    ticket = conn.execute(
        "SELECT id, estado FROM tickets WHERE servico_id = %s AND chave = %s AND estado <> 'fechado'",
        (servico["id"], evento["chave"]),
    ).fetchone()
    if ticket:
        anexar(conn, evento["id"], ticket["id"])
        if evento["tipo"] == "estado":
            mudanca = atualizar_ticket_de_estado(conn, servico, ticket, evento)
            if mudanca:
                return mudanca
        return {"acao": "anexado_ao_ticket", "ticket_id": ticket["id"],
                "motivo": "Já existe um ticket ativo para este serviço e este alerta."}

    # Pergunta 2: deve abrir-se um ticket?
    if evento["tipo"] == "estado":
        abrir, regra, motivo = decidir_estado(conn, servico, evento)
        titulo = f"{servico['nome']} em falha"
        if evento["chave"]:      # ex.: verificação da sonda -> "lab-certificado em falha (certificado)"
            titulo += f" ({NOMES_CHAVES.get(evento['chave'], evento['chave'])})"
    else:
        abrir, regra, motivo = decidir_ocorrencia(conn, servico, evento)
        titulo = f"{servico['nome']}: {evento['detalhe'] or evento['chave']}"[:200]

    if not abrir:
        return {"acao": "registado", "ticket_id": None, "motivo": motivo}

    ticket = conn.execute(
        """INSERT INTO tickets (servico_id, titulo, politica, motivo, tipo, chave, severidade, aberto_em)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
        (servico["id"], titulo, regra, motivo, evento["tipo"], evento["chave"], evento["severidade"],
         evento["recebido_em"]),
    ).fetchone()
    if evento["tipo"] == "ocorrencia":
        # Anexa ao ticket todas as ocorrências desta chave que contaram para a decisão
        # (ex.: as 5 que atingiram o limite), não só a última.
        conn.execute(
            """UPDATE eventos SET ticket_id = %s
               WHERE servico_id = %s AND chave = %s AND tipo = 'ocorrencia' AND ticket_id IS NULL
                 AND recebido_em >= %s - make_interval(mins => %s)""",
            (ticket["id"], servico["id"], evento["chave"], evento["recebido_em"], JANELA_MINUTOS),
        )
    else:
        # Anexa as falhas que a política analisou (ex.: as 2 falhas da política C), para o histórico
        # do ticket mostrar porque abriu. As que já pertencem a outro ticket ficam onde estão.
        conn.execute(
            """UPDATE eventos SET ticket_id = %s
               WHERE ticket_id IS NULL AND estado = 'falha' AND id IN (
                   SELECT id FROM eventos WHERE servico_id = %s AND tipo = 'estado' AND chave = %s
                   ORDER BY recebido_em DESC, id DESC LIMIT %s)""",
            (ticket["id"], servico["id"], evento["chave"], JANELA),
        )
    return {"acao": "ticket_criado", "ticket_id": ticket["id"], "motivo": motivo}


def ultimos_estados(conn, servico, chave, quantos):
    """Os últimos estados ok/falha do serviço, do mais recente para o mais antigo."""
    linhas = conn.execute(
        """SELECT estado FROM eventos WHERE servico_id = %s AND tipo = 'estado' AND chave = %s
           ORDER BY recebido_em DESC, id DESC LIMIT %s""",
        (servico["id"], chave, quantos),
    ).fetchall()
    return [linha["estado"] for linha in linhas]


def decidir_estado(conn, servico, evento):
    """Eventos ok/falha: a política do serviço analisa as últimas verificações."""
    estados = ultimos_estados(conn, servico, evento["chave"], JANELA)
    politica = servico["politica"]
    abrir, motivo = POLITICAS[politica](estados, servico["criticidade"])
    return abrir, politica, motivo


def atualizar_ticket_de_estado(conn, servico, ticket, evento):
    """Recuperação e reabertura de um ticket de estado. Devolve a decisão, ou None se nada mudou."""
    if ticket["estado"] == "aberto" and evento["estado"] == "ok":
        ultimos = ultimos_estados(conn, servico, evento["chave"], OKS_PARA_RECUPERAR)
        if evento["definitivo"] or ultimos == ["ok"] * OKS_PARA_RECUPERAR:
            conn.execute("UPDATE tickets SET estado = 'recuperado', recuperado_em = %s WHERE id = %s",
                         (evento["recebido_em"], ticket["id"]))
            porque = ("A fonte indicou que o problema ficou resolvido." if evento["definitivo"]
                      else f"{OKS_PARA_RECUPERAR} verificações ok seguidas.")
            return {"acao": "ticket_recuperado", "ticket_id": ticket["id"],
                    "motivo": f"{porque} O ticket continua à espera de ser fechado por uma pessoa."}
    if ticket["estado"] == "recuperado" and evento["estado"] == "falha":
        conn.execute("""UPDATE tickets SET estado = 'aberto', recuperado_em = NULL, reaberturas = reaberturas + 1
                        WHERE id = %s""", (ticket["id"],))
        return {"acao": "ticket_reaberto", "ticket_id": ticket["id"],
                "motivo": "O serviço voltou a falhar depois de ter recuperado."}
    return None


def decidir_ocorrencia(conn, servico, evento):
    """Ocorrências: severidade alta/crítica abre logo; as outras só a partir de um limite."""
    if evento["severidade"] in SEVERIDADES_IMEDIATAS:
        return True, "ocorrencias", f"Ocorrência de severidade {evento['severidade']}: abre ticket de imediato."

    quantas = conn.execute(
        """SELECT count(*) AS n FROM eventos
           WHERE servico_id = %s AND chave = %s AND tipo = 'ocorrencia'
             AND recebido_em BETWEEN %s - make_interval(mins => %s) AND %s""",
        (servico["id"], evento["chave"], evento["recebido_em"], JANELA_MINUTOS, evento["recebido_em"]),
    ).fetchone()["n"]
    if quantas >= LIMITE_OCORRENCIAS:
        return True, "ocorrencias", (f"{quantas} ocorrências iguais em {JANELA_MINUTOS} min "
                                     f"(limite {LIMITE_OCORRENCIAS}).")
    return False, "ocorrencias", (f"{quantas} de {LIMITE_OCORRENCIAS} ocorrências iguais em "
                                  f"{JANELA_MINUTOS} min: ainda não abre ticket.")


def anexar(conn, evento_id, ticket_id):
    conn.execute("UPDATE eventos SET ticket_id = %s WHERE id = %s", (ticket_id, evento_id))
