"""Entrada de eventos: grava um EventoNormalizado e pede a decisão ao motor.

É o único sítio onde os eventos entram na base de dados, venham de que fonte vierem.
"""

from psycopg.types.json import Jsonb

from modelo import SEVERIDADE_POR_CRITICIDADE, EventoNormalizado
from motor import processar_evento


# Política dos serviços criados automaticamente por cada integração.
# Alertmanager: cada alerta já vem confirmado pela regra do Prometheus (ex.: "for: 5m"), por isso
# abre-se ticket logo (A). Se o alerta disparar e resolver muitas vezes, a recomendação pode propor C.
POLITICA_INICIAL = {"alertmanager": "A"}


class ServicoDesconhecido(LookupError):
    pass


def registar_evento(conn, ev: EventoNormalizado, criar_servico: bool = False) -> dict:
    """Grava o evento e devolve-o com a decisão do motor (em "decisao").

    criar_servico=True: se o serviço não existir, é criado (usado pelas integrações,
    porque, por exemplo, os agentes do Wazuh não são registados à mão).

    Tem de correr dentro de uma transação (with ligar_bd() as conn: ...).
    """
    if criar_servico:
        # ON CONFLICT DO NOTHING: se dois alertas de um agente novo chegarem ao mesmo
        # tempo, só um cria o serviço e o outro não dá erro.
        conn.execute(
            "INSERT INTO servicos (nome, criado_por, politica) VALUES (%s, %s, %s) ON CONFLICT (nome) DO NOTHING",
            (ev.servico, ev.origem, POLITICA_INICIAL.get(ev.origem, "H")),
        )

    # FOR UPDATE bloqueia o serviço até ao fim da transação: dois eventos do mesmo
    # serviço que cheguem ao mesmo tempo são decididos um de cada vez.
    servico = conn.execute(
        "SELECT id, nome, criticidade, politica FROM servicos WHERE nome = %s FOR UPDATE", (ev.servico,)
    ).fetchone()
    if servico is None:
        raise ServicoDesconhecido(ev.servico)

    severidade = ev.severidade or SEVERIDADE_POR_CRITICIDADE[servico["criticidade"]]

    # Se a fonte já enviou este alerta (mesmo id_externo), não é gravado outra vez.
    evento = conn.execute(
        """INSERT INTO eventos (servico_id, tipo, estado, severidade, chave, detalhe, origem, id_externo, dados,
                                definitivo, recebido_em)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, COALESCE(%s, now()))
           ON CONFLICT (origem, id_externo) WHERE id_externo IS NOT NULL DO NOTHING
           RETURNING id, tipo, estado, severidade, chave, detalhe, definitivo, recebido_em""",
        (servico["id"], ev.tipo, ev.estado, severidade, ev.chave, ev.detalhe, ev.origem,
         ev.id_externo, Jsonb(ev.dados) if ev.dados is not None else None, ev.definitivo, ev.quando),
    ).fetchone()
    if evento is None:
        return {"servico": ev.servico, "decisao": {
            "acao": "repetido", "ticket_id": None,
            "motivo": f"Este alerta ({ev.origem} {ev.id_externo}) já tinha sido recebido."}}

    evento["servico"] = servico["nome"]
    evento["decisao"] = processar_evento(conn, servico, evento)
    return evento
