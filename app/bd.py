"""Acesso à base de dados: ligação e criação das tabelas."""

import os

import psycopg
from psycopg.rows import dict_row


def ligar_bd():
    """Abre uma ligação à base de dados com os dados que vêm do docker-compose.yml.

    row_factory=dict_row faz com que cada linha venha como dicionário
    (ex.: linha["nome"]) em vez de tuplo (linha[0]).
    """
    return psycopg.connect(
        host=os.environ["DB_HOST"],
        dbname=os.environ["DB_NAME"],
        user=os.environ["DB_USER"],
        password=os.environ["DB_PASSWORD"],
        connect_timeout=3,
        row_factory=dict_row,
    )


# "IF NOT EXISTS": pode correr em todos os arranques sem apagar dados.
TABELAS = """
-- Serviços monitorizados (um site, um servidor, uma base de dados, ...)
CREATE TABLE IF NOT EXISTS servicos (
    id          serial PRIMARY KEY,
    nome        text NOT NULL UNIQUE,
    -- A criticidade vai decidir mais tarde quão depressa um alerta vira ticket.
    criticidade text NOT NULL DEFAULT 'normal'
                CHECK (criticidade IN ('critico', 'normal', 'baixo')),
    criado_em   timestamptz NOT NULL DEFAULT now()
);

-- Cada verificação de um serviço: correu bem ("ok") ou falhou ("falha").
CREATE TABLE IF NOT EXISTS eventos (
    id          bigserial PRIMARY KEY,
    servico_id  integer NOT NULL REFERENCES servicos(id) ON DELETE CASCADE,
    estado      text NOT NULL CHECK (estado IN ('ok', 'falha')),
    detalhe     text,
    origem      text NOT NULL DEFAULT 'api',
    recebido_em timestamptz NOT NULL DEFAULT now()
);

-- Para encontrar depressa os últimos eventos de um serviço.
CREATE INDEX IF NOT EXISTS eventos_servico_data ON eventos (servico_id, recebido_em DESC);
"""


def criar_tabelas():
    with ligar_bd() as conn:
        conn.execute(TABELAS)
