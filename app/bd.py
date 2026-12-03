"""Acesso à base de dados: ligação e criação/atualização das tabelas."""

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


# Este script corre em todos os arranques. Usa sempre "IF NOT EXISTS" para:
#   * criar as tabelas numa base de dados nova;
#   * atualizar uma base de dados de uma fase anterior SEM apagar dados.
TABELAS = """
-- Serviços / origens dos alertas (um site, um servidor, um agente do Wazuh, ...)
CREATE TABLE IF NOT EXISTS servicos (
    id          serial PRIMARY KEY,
    nome        text NOT NULL UNIQUE,
    -- A criticidade decide quão depressa um alerta de estado vira ticket.
    criticidade text NOT NULL DEFAULT 'normal'
                CHECK (criticidade IN ('critico', 'normal', 'baixo')),
    criado_em   timestamptz NOT NULL DEFAULT now()
);
-- Quem criou o serviço: 'manual' (pela API) ou o nome da integração (ex.: 'wazuh'),
-- porque os agentes do Wazuh aparecem sem ninguém os registar antes.
ALTER TABLE servicos ADD COLUMN IF NOT EXISTS criado_por text NOT NULL DEFAULT 'manual';

-- Eventos recebidos de qualquer fonte, já traduzidos para o formato interno.
CREATE TABLE IF NOT EXISTS eventos (
    id          bigserial PRIMARY KEY,
    servico_id  integer NOT NULL REFERENCES servicos(id) ON DELETE CASCADE,
    estado      text CHECK (estado IN ('ok', 'falha')),
    detalhe     text,
    origem      text NOT NULL DEFAULT 'api',     -- fonte: api, sonda, wazuh, alertmanager, ...
    recebido_em timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS eventos_servico_data ON eventos (servico_id, recebido_em DESC);

-- Dois tipos de evento:
--   'estado'     -> algo está "ok" ou em "falha" (sonda, Prometheus, ...): há recuperação.
--   'ocorrencia' -> algo aconteceu (alerta do Wazuh, do Suricata, ...): não há um "ok" depois.
ALTER TABLE eventos ADD COLUMN IF NOT EXISTS tipo text NOT NULL DEFAULT 'estado'
    CHECK (tipo IN ('estado', 'ocorrencia'));
-- Severidade comum a todas as fontes (cada adaptador converte a escala da sua fonte).
ALTER TABLE eventos ADD COLUMN IF NOT EXISTS severidade text NOT NULL DEFAULT 'media'
    CHECK (severidade IN ('baixa', 'media', 'alta', 'critica'));
-- O que agrupa eventos no mesmo ticket ('' = o serviço todo; ex.: 'regra 86601 | 203.0.113.7').
ALTER TABLE eventos ADD COLUMN IF NOT EXISTS chave text NOT NULL DEFAULT '';
-- Identificador do alerta na fonte (para não contar duas vezes o mesmo alerta).
ALTER TABLE eventos ADD COLUMN IF NOT EXISTS id_externo text;
-- O alerta original completo, tal como chegou (consulta e auditoria).
ALTER TABLE eventos ADD COLUMN IF NOT EXISTS dados jsonb;
-- Um evento de estado tem sempre "ok"/"falha"; uma ocorrência não tem.
ALTER TABLE eventos ALTER COLUMN estado DROP NOT NULL;
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'eventos_tipo_estado') THEN
        ALTER TABLE eventos ADD CONSTRAINT eventos_tipo_estado CHECK (
            (tipo = 'estado' AND estado IS NOT NULL) OR (tipo = 'ocorrencia' AND estado IS NULL));
    END IF;
END $$;
-- Fase 8: "ok" definitivo (a fonte disse que o problema ficou resolvido; ex.: Alertmanager "resolved").
ALTER TABLE eventos ADD COLUMN IF NOT EXISTS definitivo boolean NOT NULL DEFAULT false;
CREATE UNIQUE INDEX IF NOT EXISTS eventos_sem_repetidos ON eventos (origem, id_externo)
    WHERE id_externo IS NOT NULL;
CREATE INDEX IF NOT EXISTS eventos_servico_chave_data ON eventos (servico_id, chave, recebido_em DESC);

-- Tickets: o que o técnico de turno acompanha, em vez de olhar para alertas.
CREATE TABLE IF NOT EXISTS tickets (
    id          serial PRIMARY KEY,
    servico_id  integer NOT NULL REFERENCES servicos(id) ON DELETE CASCADE,
    titulo      text NOT NULL,
    estado      text NOT NULL DEFAULT 'aberto' CHECK (estado IN ('aberto', 'fechado')),
    politica    text NOT NULL,          -- regra que decidiu abrir o ticket
    motivo      text NOT NULL,          -- explicação da decisão, em texto
    aberto_em   timestamptz NOT NULL DEFAULT now(),
    fechado_em  timestamptz
);
ALTER TABLE tickets ADD COLUMN IF NOT EXISTS tipo text NOT NULL DEFAULT 'estado'
    CHECK (tipo IN ('estado', 'ocorrencia'));
ALTER TABLE tickets ADD COLUMN IF NOT EXISTS chave text NOT NULL DEFAULT '';
ALTER TABLE tickets ADD COLUMN IF NOT EXISTS severidade text NOT NULL DEFAULT 'media'
    CHECK (severidade IN ('baixa', 'media', 'alta', 'critica'));

-- Garantia na própria base de dados: no máximo UM ticket não fechado por serviço e chave.
-- (Na fase 3 era só por serviço; agora o mesmo servidor pode ter um ticket de
--  "scan de portas de X" e outro de "logins SSH falhados" ao mesmo tempo.)
DROP INDEX IF EXISTS tickets_um_ativo_por_servico;
CREATE UNIQUE INDEX IF NOT EXISTS tickets_um_ativo_por_chave
    ON tickets (servico_id, chave) WHERE estado <> 'fechado';

-- Cada evento pode ficar ligado ao ticket a que pertence (histórico do ticket).
ALTER TABLE eventos ADD COLUMN IF NOT EXISTS ticket_id integer REFERENCES tickets(id) ON DELETE SET NULL;

-- Fecho do ticket (fase 4): quem fechou, o que foi feito e se era um problema real ou um falso alerta.
-- A classificação é a base do que torna a app diferente: aprender com o fecho dos tickets.
ALTER TABLE tickets ADD COLUMN IF NOT EXISTS classificacao text CHECK (classificacao IN ('real', 'falso_alerta'));
ALTER TABLE tickets ADD COLUMN IF NOT EXISTS nota_fecho text;
ALTER TABLE tickets ADD COLUMN IF NOT EXISTS fechado_por text;
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'tickets_fecho_completo') THEN
        -- Um ticket fechado tem sempre classificação, resumo, data e autor.
        ALTER TABLE tickets ADD CONSTRAINT tickets_fecho_completo CHECK (
            estado <> 'fechado' OR (classificacao IS NOT NULL AND nota_fecho IS NOT NULL
                                    AND fechado_em IS NOT NULL AND fechado_por IS NOT NULL));
    END IF;
END $$;

-- Fase 5: cada serviço tem a sua política (A, B, C ou H). Por omissão H (conforme a criticidade).
ALTER TABLE servicos ADD COLUMN IF NOT EXISTS politica text NOT NULL DEFAULT 'H'
    CHECK (politica IN ('A', 'B', 'C', 'H'));

-- Fase 5: um ticket de estado pode ficar "recuperado" (3 verificações ok seguidas), mas continua
-- à espera que uma pessoa o feche. Se voltar a falhar, é reaberto (não se cria outro ticket).
ALTER TABLE tickets DROP CONSTRAINT IF EXISTS tickets_estado_check;
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'tickets_estado_valido') THEN
        ALTER TABLE tickets ADD CONSTRAINT tickets_estado_valido
            CHECK (estado IN ('aberto', 'recuperado', 'fechado'));
    END IF;
END $$;
ALTER TABLE tickets ADD COLUMN IF NOT EXISTS recuperado_em timestamptz;
ALTER TABLE tickets ADD COLUMN IF NOT EXISTS reaberturas integer NOT NULL DEFAULT 0;

-- Fase 6: verificações feitas pela sonda (de fora, sem agente no servidor verificado).
-- Cada verificação gera eventos de estado do serviço, com a chave igual ao tipo (http, tcp, tls).
CREATE TABLE IF NOT EXISTS verificacoes (
    id              serial PRIMARY KEY,
    servico_id      integer NOT NULL REFERENCES servicos(id) ON DELETE CASCADE,
    tipo            text NOT NULL CHECK (tipo IN ('http', 'tcp', 'tls')),
    alvo            text NOT NULL,                        -- URL (http) ou host:porta (tcp, tls)
    intervalo_s     integer NOT NULL DEFAULT 30 CHECK (intervalo_s BETWEEN 10 AND 3600),
    timeout_s       integer NOT NULL DEFAULT 5 CHECK (timeout_s BETWEEN 1 AND 30),
    limite_ms       integer CHECK (limite_ms BETWEEN 50 AND 60000),   -- http: acima disto é "lento"
    texto_esperado  text,                                 -- http: a página tem de conter este texto
    dias_aviso      integer NOT NULL DEFAULT 14 CHECK (dias_aviso BETWEEN 1 AND 365),   -- tls
    ativa           boolean NOT NULL DEFAULT true,
    ultima_em       timestamptz,
    ultimo_estado   text CHECK (ultimo_estado IN ('ok', 'falha')),
    ultimo_detalhe  text,
    criada_em       timestamptz NOT NULL DEFAULT now(),
    UNIQUE (servico_id, tipo)                              -- uma verificação de cada tipo por serviço
);

-- Fase 7: decisões sobre as políticas sugeridas pela app (aprovadas ou rejeitadas por uma pessoa).
CREATE TABLE IF NOT EXISTS decisoes_politica (
    id                 serial PRIMARY KEY,
    servico_id         integer NOT NULL REFERENCES servicos(id) ON DELETE CASCADE,
    politica_anterior  text NOT NULL,
    politica_sugerida  text NOT NULL CHECK (politica_sugerida IN ('A', 'B', 'C')),
    decisao            text NOT NULL CHECK (decisao IN ('aprovada', 'rejeitada')),
    motivo             text NOT NULL,           -- a explicação que a app mostrou
    metricas           jsonb NOT NULL,          -- os números em que a sugestão se baseou
    nota               text,
    decidida_por       text NOT NULL,
    decidida_em        timestamptz NOT NULL DEFAULT now()
);

-- Fase 9: responsável, notas e passagem de turno.
ALTER TABLE tickets ADD COLUMN IF NOT EXISTS responsavel text;
CREATE TABLE IF NOT EXISTS ticket_notas (
    id         serial PRIMARY KEY,
    ticket_id  integer NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
    tipo       text NOT NULL DEFAULT 'nota' CHECK (tipo IN ('nota', 'passagem')),
    autor      text NOT NULL,
    texto      text NOT NULL CHECK (length(texto) BETWEEN 2 AND 2000),
    criada_em  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ticket_notas_ticket ON ticket_notas (ticket_id, criada_em);

-- Fase 9: runbooks (procedimentos da equipa), sugeridos nos tickets cujo serviço e chave encaixam nos padrões.
CREATE TABLE IF NOT EXISTS runbooks (
    id              serial PRIMARY KEY,
    titulo          text NOT NULL,
    servico_padrao  text NOT NULL DEFAULT '*',
    chave_padrao    text NOT NULL DEFAULT '*',
    tipo            text NOT NULL DEFAULT 'qualquer' CHECK (tipo IN ('qualquer', 'estado', 'ocorrencia')),
    conteudo        text NOT NULL,
    atualizado_por  text NOT NULL,
    atualizado_em   timestamptz NOT NULL DEFAULT now()
);

-- Utilizadores das páginas web (técnicos de turno).
CREATE TABLE IF NOT EXISTS utilizadores (
    username   text PRIMARY KEY,
    nome       text NOT NULL,
    pw_salt    text NOT NULL,
    pw_hash    text NOT NULL,
    criado_em  timestamptz NOT NULL DEFAULT now()
);
"""


def criar_tabelas():
    from autenticacao import criar_utilizadores_demo   # aqui dentro para evitar import circular
    with ligar_bd() as conn:
        conn.execute(TABELAS)
        criar_utilizadores_demo(conn)
        criar_runbooks_exemplo(conn)


def criar_runbooks_exemplo(conn):
    """Runbooks de exemplo (genéricos), criados só se a tabela estiver vazia."""
    from runbooks import EXEMPLOS
    if conn.execute("SELECT count(*) AS n FROM runbooks").fetchone()["n"] > 0:
        return
    for titulo, servico, chave, tipo, conteudo in EXEMPLOS:
        conn.execute("""INSERT INTO runbooks (titulo, servico_padrao, chave_padrao, tipo, conteudo, atualizado_por)
                        VALUES (%s, %s, %s, %s, %s, 'exemplo')""", (titulo, servico, chave, tipo, conteudo))
