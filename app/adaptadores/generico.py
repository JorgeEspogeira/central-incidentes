"""Adaptador da API genérica (/api/eventos): {"servico", "estado", "detalhe"}."""

from modelo import EventoNormalizado


def traduzir(servico: str, estado: str, detalhe=None) -> EventoNormalizado:
    return EventoNormalizado(
        servico=servico.strip(),
        tipo="estado",
        origem="api",
        estado=estado,
        detalhe=detalhe,
        # severidade=None: é a criticidade do serviço que a define.
    )
