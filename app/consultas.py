"""Consultas à base de dados usadas pela API e pelas páginas (para não repetir SQL)."""

from typing import Optional


def listar_servicos(conn):
    """Serviços com o último estado conhecido (só eventos de estado contam para isso)."""
    return conn.execute("""
        SELECT s.id, s.nome, s.criticidade, s.politica, s.criado_por,
               ultimo.estado AS ultimo_estado, ultimo.recebido_em AS ultimo_evento
        FROM servicos s
        LEFT JOIN LATERAL (
            SELECT estado, recebido_em FROM eventos e
            WHERE e.servico_id = s.id AND e.tipo = 'estado' ORDER BY recebido_em DESC LIMIT 1
        ) ultimo ON true
        ORDER BY s.nome""").fetchall()


def listar_eventos(conn, servico: Optional[str] = None, limite: int = 50):
    limite = max(1, min(limite, 500))   # nunca devolver demasiadas linhas de uma vez
    return conn.execute("""
        SELECT e.id, s.nome AS servico, e.tipo, e.estado, e.severidade, e.chave, e.detalhe,
               e.origem, e.ticket_id, e.recebido_em
        FROM eventos e JOIN servicos s ON s.id = e.servico_id
        WHERE %(servico)s::text IS NULL OR s.nome = %(servico)s
        ORDER BY e.recebido_em DESC, e.id DESC
        LIMIT %(limite)s""", {"servico": servico, "limite": limite}).fetchall()


COLUNAS_TICKET = """t.id, s.nome AS servico, t.titulo, t.tipo, t.severidade, t.chave, t.estado,
                    t.politica, t.motivo, t.aberto_em, t.fechado_em,
                    t.classificacao, t.nota_fecho, t.fechado_por, t.recuperado_em, t.reaberturas"""

# Filtros de estado dos tickets: "ativo" = ainda não fechado (aberto ou recuperado).
FILTROS_TICKETS = {
    "ativo": "t.estado <> 'fechado'",
    "aberto": "t.estado = 'aberto'",
    "recuperado": "t.estado = 'recuperado'",
    "fechado": "t.estado = 'fechado'",
    None: "true",
}


def listar_tickets(conn, estado: Optional[str] = None):
    condicao = FILTROS_TICKETS[estado]     # texto fixo do dicionário acima (nunca vem do utilizador)
    return conn.execute(f"""
        SELECT {COLUNAS_TICKET},
               (SELECT count(*) FROM eventos e WHERE e.ticket_id = t.id) AS n_eventos
        FROM tickets t JOIN servicos s ON s.id = t.servico_id
        WHERE {condicao}
        ORDER BY t.aberto_em DESC""").fetchall()


def obter_ticket(conn, ticket_id: int):
    """Um ticket com os eventos anexados, ou None se não existir."""
    ticket = conn.execute(
        f"SELECT {COLUNAS_TICKET} FROM tickets t JOIN servicos s ON s.id = t.servico_id WHERE t.id = %s",
        (ticket_id,),
    ).fetchone()
    if ticket is None:
        return None
    ticket["eventos"] = conn.execute(
        """SELECT id, tipo, estado, severidade, detalhe, origem, recebido_em
           FROM eventos WHERE ticket_id = %s ORDER BY recebido_em, id""",
        (ticket_id,),
    ).fetchall()
    return ticket


CLASSIFICACOES = {"real": "Problema real", "falso_alerta": "Falso alerta"}


class FechoInvalido(ValueError):
    pass


def fechar_ticket(conn, ticket_id: int, classificacao: str, nota: str, utilizador: str):
    """Fecha um ticket aberto. A classificação (real / falso alerta) é o que, mais tarde,
    permite à aplicação aprender que alertas de cada serviço costumam ser falsos."""
    nota = (nota or "").strip()
    if classificacao not in CLASSIFICACOES:
        raise FechoInvalido("Escolha se foi um problema real ou um falso alerta.")
    if not 5 <= len(nota) <= 2000:
        raise FechoInvalido("Escreva um resumo do que foi feito (entre 5 e 2000 caracteres).")
    # "AND estado <> 'fechado'": se duas pessoas fecharem ao mesmo tempo, só a primeira conta.
    linha = conn.execute(
        """UPDATE tickets SET estado = 'fechado', fechado_em = now(), classificacao = %s,
                              nota_fecho = %s, fechado_por = %s
           WHERE id = %s AND estado <> 'fechado' RETURNING id""",
        (classificacao, nota, utilizador, ticket_id),
    ).fetchone()
    if linha is None:
        raise FechoInvalido("Este ticket já estava fechado (ou não existe).")


def listar_verificacoes(conn):
    return conn.execute("""
        SELECT v.id, s.nome AS servico, s.criticidade, s.politica, v.tipo, v.alvo, v.intervalo_s, v.timeout_s,
               v.limite_ms, v.texto_esperado, v.dias_aviso, v.ativa, v.ultima_em, v.ultimo_estado, v.ultimo_detalhe
        FROM verificacoes v JOIN servicos s ON s.id = v.servico_id
        ORDER BY s.nome, v.tipo""").fetchall()
