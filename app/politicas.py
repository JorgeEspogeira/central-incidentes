"""Políticas de alerta: decidem, a partir das últimas verificações, se se abre um ticket.

Cada política recebe a lista dos estados mais recentes de um serviço,
do mais recente para o mais antigo, por exemplo:

    ["falha", "ok", "ok", "falha", "ok"]
      ^ última verificação

e devolve (abrir_ticket, motivo).

São funções simples, sem base de dados: com os mesmos dados dão sempre a mesma resposta,
o que permite testá-las e, mais tarde, repetir o histórico de um serviço com cada uma.
"""

# Quantas verificações o motor vai buscar à base de dados para as políticas analisarem.
JANELA = 5


def politica_a(estados):
    """Política A — abrir ticket à primeira falha."""
    if estados and estados[0] == "falha":
        return True, "Política A: a última verificação falhou."
    return False, "Política A: a última verificação não falhou."


# Nas próximas fases entram aqui as políticas B, C e H.
POLITICAS = {
    "A": politica_a,
}
