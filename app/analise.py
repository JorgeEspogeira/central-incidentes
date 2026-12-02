"""Liga a recomendação (recomendacao.py, sem base de dados) aos dados reais de cada serviço."""

from collections import defaultdict

from psycopg.types.json import Jsonb

import recomendacao as rec
from politicas import NOMES_POLITICAS

DIAS_ANALISE = 7       # histórico analisado: últimos 7 dias


def analisar_servico(conn, servico):
    eventos = conn.execute(
        """SELECT estado, recebido_em AS quando, ticket_id, chave, definitivo FROM eventos
           WHERE servico_id = %s AND tipo = 'estado' AND recebido_em >= now() - make_interval(days => %s)
           ORDER BY recebido_em, id""",
        (servico["id"], DIAS_ANALISE),
    ).fetchall()
    if not eventos:
        return None
    classificacoes = {t["id"]: t["classificacao"] for t in conn.execute(
        "SELECT id, classificacao FROM tickets WHERE servico_id = %s AND estado = 'fechado'",
        (servico["id"],)).fetchall()}

    # Cada chave (ex.: HTTP e certificado) tem o seu histórico; a política é do serviço, por isso somam-se.
    por_chave = defaultdict(list)
    for e in eventos:
        por_chave[e["chave"]].append(e)
    todos_episodios, resultados_por_chave = [], []
    for lista in por_chave.values():
        episodios, resultados = rec.avaliar(lista, classificacoes, servico["criticidade"])
        todos_episodios += episodios
        resultados_por_chave.append(resultados)
    resultados = rec.juntar(resultados_por_chave)

    n_classificados = sum(1 for e in todos_episodios if e.origem_rotulo == "tecnico")
    sugestao, motivo = rec.sugerir(resultados, servico["politica"], servico["criticidade"],
                                   len(todos_episodios), n_classificados)

    # Uma sugestão rejeitada não volta a aparecer enquanto não houver novos fechos de tickets do serviço.
    suprimida = None
    if sugestao:
        rejeicao = conn.execute(
            """SELECT d.decidida_em, d.decidida_por FROM decisoes_politica d
               WHERE d.servico_id = %s AND d.politica_sugerida = %s AND d.decisao = 'rejeitada'
                 AND NOT EXISTS (SELECT 1 FROM tickets t WHERE t.servico_id = d.servico_id
                                 AND t.fechado_em > d.decidida_em)
               ORDER BY d.decidida_em DESC LIMIT 1""",
            (servico["id"], sugestao),
        ).fetchone()
        if rejeicao:
            suprimida = rejeicao

    return {
        "servico_id": servico["id"], "servico": servico["nome"], "criticidade": servico["criticidade"],
        "politica": servico["politica"], "efetiva": rec.efetiva(servico["politica"], servico["criticidade"]),
        "eventos": len(eventos), "dias": DIAS_ANALISE,
        "episodios": len(todos_episodios),
        "reais": sum(1 for e in todos_episodios if e.rotulo == "real"),
        "falsos": sum(1 for e in todos_episodios if e.rotulo == "falso"),
        "classificados": n_classificados,
        "resultados": [resultados[p].resumo() for p in rec.CANDIDATAS],
        "sugestao": None if suprimida else sugestao,
        "sugestao_suprimida": sugestao if suprimida else None,
        "suprimida_por": suprimida,
        "motivo": motivo,
    }


def analisar_todos(conn):
    servicos = conn.execute("SELECT id, nome, criticidade, politica FROM servicos ORDER BY nome").fetchall()
    analises = [a for a in (analisar_servico(conn, s) for s in servicos) if a]
    # Primeiro os que têm sugestão, depois os que têm falhas; os sem falhas aparecem no fim.
    return sorted(analises, key=lambda a: (a["sugestao"] is None, a["episodios"] == 0, a["servico"]))


class DecisaoInvalida(ValueError):
    pass


def decidir(conn, servico_id, aprovar, politica_sugerida, utilizador, nota=""):
    """Aprova ou rejeita a sugestão. Volta a calcular a análise antes de aplicar, para nunca aplicar
    uma sugestão que entretanto deixou de ser válida (ex.: chegaram dados novos)."""
    servico = conn.execute("SELECT id, nome, criticidade, politica FROM servicos WHERE id = %s FOR UPDATE",
                           (servico_id,)).fetchone()
    if servico is None:
        raise DecisaoInvalida("Serviço não encontrado.")
    analise = analisar_servico(conn, servico)
    if not analise or analise["sugestao"] != politica_sugerida:
        raise DecisaoInvalida("A sugestão mudou entretanto (chegaram dados novos). Reveja a análise.")
    conn.execute(
        """INSERT INTO decisoes_politica (servico_id, politica_anterior, politica_sugerida, decisao, motivo,
                                          metricas, nota, decidida_por)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
        (servico_id, servico["politica"], politica_sugerida, "aprovada" if aprovar else "rejeitada",
         analise["motivo"], Jsonb(analise["resultados"]), (nota or "").strip()[:1000] or None, utilizador),
    )
    if aprovar:
        conn.execute("UPDATE servicos SET politica = %s WHERE id = %s", (politica_sugerida, servico_id))
    return servico["nome"]


def historico_decisoes(conn, limite=20):
    return conn.execute(
        """SELECT d.*, s.nome AS servico FROM decisoes_politica d JOIN servicos s ON s.id = d.servico_id
           ORDER BY d.decidida_em DESC LIMIT %s""", (limite,)).fetchall()


__all__ = ["analisar_todos", "analisar_servico", "decidir", "historico_decisoes", "NOMES_POLITICAS"]
