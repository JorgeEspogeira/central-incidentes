"""Formato interno único dos eventos.

Cada fonte de alertas (API genérica, Wazuh, Prometheus, sonda, ...) tem um adaptador
que traduz o formato dela para um EventoNormalizado. O resto da aplicação (motor,
tickets, recomendações) só conhece este formato e nunca sabe de onde veio o evento.
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

TIPOS = ("estado", "ocorrencia")
SEVERIDADES = ("baixa", "media", "alta", "critica")   # da menos para a mais grave

# Severidade de um evento de estado quando a fonte não a indica: depende do serviço.
SEVERIDADE_POR_CRITICIDADE = {"critico": "alta", "normal": "media", "baixo": "baixa"}


@dataclass
class EventoNormalizado:
    servico: str                          # nome do serviço / origem (ex.: "site-loja", agente "web01")
    tipo: str                             # "estado" ou "ocorrencia"
    origem: str                           # fonte: "api", "wazuh", ...
    estado: Optional[str] = None          # "ok"/"falha" (só eventos de estado)
    severidade: Optional[str] = None      # None = usar a criticidade do serviço
    chave: str = ""                       # o que agrupa eventos no mesmo ticket
    detalhe: Optional[str] = None         # texto curto para o técnico
    id_externo: Optional[str] = None      # id do alerta na fonte (evita repetidos)
    dados: Optional[dict] = field(default=None, repr=False)   # alerta original
    # True quando a fonte diz explicitamente que o problema ficou resolvido (ex.: "resolved" do
    # Alertmanager): o ticket recupera logo, sem esperar 3 verificações ok seguidas.
    definitivo: bool = False
    quando: Optional[datetime] = None     # hora do evento na fonte (None = agora)

    def __post_init__(self):
        # Validação do formato interno: um adaptador com erros falha aqui, não na base de dados.
        if self.tipo not in TIPOS:
            raise ValueError(f"tipo inválido: {self.tipo}")
        if self.tipo == "estado" and self.estado not in ("ok", "falha"):
            raise ValueError("um evento de estado tem de ser 'ok' ou 'falha'")
        if self.tipo == "ocorrencia" and self.estado is not None:
            raise ValueError("uma ocorrência não tem estado ok/falha")
        if self.severidade is not None and self.severidade not in SEVERIDADES:
            raise ValueError(f"severidade inválida: {self.severidade}")
        if self.definitivo and self.estado != "ok":
            raise ValueError("só um evento 'ok' pode ser definitivo")
        if not self.servico or len(self.servico) > 100:
            raise ValueError("nome do serviço em falta ou demasiado longo")
