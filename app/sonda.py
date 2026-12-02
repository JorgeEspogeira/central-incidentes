"""Sonda: corre as verificações registadas e envia o resultado para o motor, como qualquer outra fonte.

Corre num contentor próprio ("sonda"), separado da aplicação web:
  * a cada segundo procura as verificações cujo intervalo já passou;
  * corre-as em paralelo (várias ao mesmo tempo, para uma lenta não atrasar as outras);
  * cada resultado entra pela mesma porta que os outros eventos (ingestao.registar_evento).

Com SONDA_LAB=1, na primeira vez cria serviços e verificações para o laboratório de testes (lab.py).
"""

import logging
import os
import ssl
import time
from concurrent.futures import ThreadPoolExecutor

from bd import ligar_bd
from ingestao import registar_evento
from modelo import EventoNormalizado
from verificacoes import executar

logging.basicConfig(level=logging.INFO, format="%(asctime)s sonda %(levelname)s %(message)s")
log = logging.getLogger("sonda")

# Serviços do laboratório: (nome, criticidade, tipo, alvo, extras)
LAB = [
    ("lab-site",        "critico", "http", "http://lab:9000/site",     {}),
    ("lab-api-instavel", "normal", "http", "http://lab:9000/instavel", {}),
    ("lab-relatorios",  "baixo",   "http", "http://lab:9000/lento",    {"limite_ms": 2000}),
    ("lab-loja",        "normal",  "http", "http://lab:9000/loja",     {"texto_esperado": "Bem-vindo"}),
    ("lab-base-dados",  "critico", "tcp",  "lab:9001",                 {}),
    ("lab-certificado", "normal",  "tls",  "lab:9443",                 {"dias_aviso": 14}),
    ("lab-estavel",     "baixo",   "http", "http://lab:9000/estavel",  {}),
]


def criar_laboratorio(conn):
    if conn.execute("SELECT count(*) AS n FROM verificacoes").fetchone()["n"] > 0:
        return
    intervalo = int(os.environ.get("SONDA_INTERVALO_LAB", "15"))
    for nome, criticidade, tipo, alvo, extras in LAB:
        servico = conn.execute(
            """INSERT INTO servicos (nome, criticidade, criado_por) VALUES (%s, %s, 'laboratorio')
               ON CONFLICT (nome) DO UPDATE SET nome = EXCLUDED.nome RETURNING id""",
            (nome, criticidade),
        ).fetchone()
        conn.execute(
            """INSERT INTO verificacoes (servico_id, tipo, alvo, intervalo_s, limite_ms, texto_esperado, dias_aviso)
               VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING""",
            (servico["id"], tipo, alvo, intervalo, extras.get("limite_ms"), extras.get("texto_esperado"),
             extras.get("dias_aviso", 14)),
        )
    log.info("Criadas %d verificações do laboratório.", len(LAB))


def contexto_tls():
    """Contexto TLS normal; se existir, confia também no certificado do laboratório (SONDA_CA_EXTRA)."""
    contexto = ssl.create_default_context()
    extra = os.environ.get("SONDA_CA_EXTRA")
    if extra and os.path.exists(extra):
        contexto.load_verify_locations(extra)
    return contexto


def verificacoes_a_correr(conn):
    """Escolhe as verificações cujo intervalo já passou e marca-as logo como "em curso"
    (ultima_em = agora), para não serem escolhidas outra vez no segundo seguinte."""
    return conn.execute("""
        UPDATE verificacoes v SET ultima_em = now()
        FROM servicos s
        WHERE s.id = v.servico_id AND v.ativa
          AND (v.ultima_em IS NULL OR v.ultima_em + make_interval(secs => v.intervalo_s) <= now())
        RETURNING v.id, v.tipo, v.alvo, v.timeout_s, v.limite_ms, v.texto_esperado, v.dias_aviso,
                  s.nome AS servico""").fetchall()


def correr_e_registar(v):
    estado, detalhe = executar(v, contexto_tls())
    evento = EventoNormalizado(servico=v["servico"], tipo="estado", origem="sonda", estado=estado,
                               chave=v["tipo"], detalhe=detalhe[:500])
    with ligar_bd() as conn:
        decisao = registar_evento(conn, evento)["decisao"]
        conn.execute("UPDATE verificacoes SET ultimo_estado = %s, ultimo_detalhe = %s WHERE id = %s",
                     (estado, detalhe[:500], v["id"]))
    if decisao["acao"] != "registado" or estado == "falha":
        log.info("%s [%s] %s: %s -> %s", v["servico"], v["tipo"], estado, detalhe, decisao["acao"])


def esperar_tabelas():
    """A aplicação web cria as tabelas; a sonda espera por elas no arranque."""
    while True:
        try:
            with ligar_bd() as conn:
                conn.execute("SELECT 1 FROM verificacoes LIMIT 1")
                return
        except Exception as erro:          # base de dados ainda a arrancar ou tabelas por criar
            log.info("À espera da base de dados: %s", str(erro)[:100])
            time.sleep(2)


def main():
    esperar_tabelas()
    if os.environ.get("SONDA_LAB") == "1":
        with ligar_bd() as conn:
            criar_laboratorio(conn)
    log.info("Sonda a correr.")
    with ThreadPoolExecutor(max_workers=10) as executor:
        while True:
            try:
                with ligar_bd() as conn:
                    a_correr = verificacoes_a_correr(conn)
                for futuro in [executor.submit(correr_e_registar, v) for v in a_correr]:
                    try:
                        futuro.result()
                    except Exception:
                        log.exception("Erro numa verificação")
            except Exception:
                log.exception("Erro no ciclo da sonda")
            time.sleep(1)


if __name__ == "__main__":
    main()
