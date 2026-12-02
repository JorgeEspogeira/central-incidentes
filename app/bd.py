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

-- Tickets: o que o técnico de turno acompanha, em vez de olhar para alertas.
CREATE TABLE IF NOT EXISTS tickets (
    id          serial PRIMARY KEY,
    servico_id  integer NOT NULL REFERENCES servicos(id) ON DELETE CASCADE,
    titulo      text NOT NULL,
    estado      text NOT NULL DEFAULT 'aberto' CHECK (estado IN ('aberto', 'fechado')),
    politica    text NOT NULL,          -- política que decidiu abrir o ticket (A, B, C ou H)
    motivo      text NOT NULL,          -- explicação da decisão, em texto
    aberto_em   timestamptz NOT NULL DEFAULT now(),
    fechado_em  timestamptz
);

-- Garantia na própria base de dados: no máximo UM ticket não fechado por serviço.
-- Mesmo que cheguem dois alertas ao mesmo tempo, nunca há tickets duplicados.
CREATE UNIQUE INDEX IF NOT EXISTS tickets_um_ativo_por_servico
    ON tickets (servico_id) WHERE estado <> 'fechado';

-- Cada evento pode ficar ligado ao ticket a que pertence (histórico do ticket).
-- ADD COLUMN IF NOT EXISTS: atualiza bases de dados criadas na fase 2 sem as apagar.
ALTER TABLE eventos ADD COLUMN IF NOT EXISTS ticket_id integer REFERENCES tickets(id) ON DELETE SET NULL;
"""


def criar_tabelas():
    with ligar_bd() as conn:
        conn.execute(TABELAS)
