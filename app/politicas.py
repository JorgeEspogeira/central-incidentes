"""Políticas de alerta: decidem, a partir das últimas verificações, se se abre um ticket.

Cada política recebe a lista dos estados mais recentes de um serviço,
do mais recente para o mais antigo, por exemplo:

    ["falha", "ok", "ok", "falha", "ok"]
      ^ última verificação

e devolve (abrir_ticket, motivo).

São funções simples, sem base de dados: com os mesmos dados dão sempre a mesma resposta,
o que permite testá-las e, mais tarde, repetir o histórico de um serviço com cada uma
para comparar qual teria funcionado melhor (fase 7).

Resumo:
  A — à primeira falha                 (reage logo; mais falsos alertas)
  B — 3 falhas seguidas                (ignora falhas soltas; reage mais tarde)
  C — 2 falhas nas últimas 5           (meio-termo; apanha serviços instáveis)
  H — híbrida, conforme a criticidade  (crítico → A, normal → C, baixo → B)
"""

# Quantas verificações o motor vai buscar à base de dados para as políticas analisarem.
JANELA = 5


def politica_a(estados, criticidade=None):
    """A — abrir ticket à primeira falha."""
    if estados[:1] == ["falha"]:
        return True, "Política A: a última verificação falhou."
    return False, "Política A: a última verificação não falhou."


def politica_b(estados, criticidade=None):
    """B — abrir só com 3 falhas seguidas."""
    seguidas = 0
    for estado in estados:
        if estado != "falha":
            break
        seguidas += 1
    if seguidas >= 3:
        return True, f"Política B: {seguidas} falhas seguidas (mínimo 3)."
    return False, f"Política B: {seguidas} falha(s) seguida(s), são precisas 3."


def politica_c(estados, criticidade=None):
    """C — abrir com 2 falhas nas últimas 5 verificações (desde que a última seja falha)."""
    ultimas = estados[:JANELA]
    falhas = ultimas.count("falha")
    # Só abre se a última verificação falhou: não faz sentido abrir um ticket com o serviço a responder.
    if ultimas[:1] == ["falha"] and falhas >= 2:
        return True, f"Política C: {falhas} falhas nas últimas {len(ultimas)} verificações (mínimo 2)."
    return False, f"Política C: {falhas} falha(s) nas últimas {len(ultimas)} verificações."


# Na política H, a criticidade do serviço escolhe a política a aplicar.
H_POR_CRITICIDADE = {"critico": "A", "normal": "C", "baixo": "B"}


def politica_h(estados, criticidade="normal"):
    """H — híbrida: serviços críticos reagem logo, os pouco importantes esperam mais."""
    escolhida = H_POR_CRITICIDADE.get(criticidade, "C")
    abrir, motivo = POLITICAS[escolhida](estados, criticidade)
    nome = {"critico": "crítico"}.get(criticidade, criticidade)
    return abrir, f"Política H (serviço {nome} → {escolhida}): {motivo.split(': ', 1)[1]}"


POLITICAS = {
    "A": politica_a,
    "B": politica_b,
    "C": politica_c,
    "H": politica_h,
}
NOMES_POLITICAS = {
    "A": "A — à primeira falha",
    "B": "B — 3 falhas seguidas",
    "C": "C — 2 falhas nas últimas 5",
    "H": "H — conforme a criticidade",
}
