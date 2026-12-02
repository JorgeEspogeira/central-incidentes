"""Gera um histórico FICTÍCIO de 3 dias (uma verificação por minuto) para experimentar a importação CSV.

    docker compose exec app python exemplos/gerar_historico.py > historico.csv

Termina no minuto atual, para cair dentro do período analisado pela página Recomendações.
Usa uma semente fixa: os padrões de falha são sempre os mesmos.
  * hist-rede-instavel   — falhas aos pares várias vezes por dia + 1 avaria de 10 min por dia
  * hist-ficheiros       — quase sempre bem; 1 avaria de 20 min no 2.º dia
  * hist-impressoras     — falhas soltas frequentes, nunca mais de 1 seguida
"""

import random
import sys
from datetime import datetime, timedelta, timezone

r = random.Random(2026)
fim = datetime.now(timezone.utc).replace(second=0, microsecond=0) - timedelta(minutes=1)
inicio = fim - timedelta(days=3)
minutos = int((fim - inicio).total_seconds() // 60)


def padrao_rede(i):
    dia, m = divmod(i, 1440)
    if 600 <= m < 610:                      # avaria diária das 10:00 às 10:10 (UTC)
        return "falha", "HTTP 503"
    return ("falha", "timeout") if (m % 170 in (37, 39)) else ("ok", "")


def padrao_ficheiros(i):
    return ("falha", "ligação recusada") if 1440 + 900 <= i < 1440 + 920 else ("ok", "")


def padrao_impressoras(i):
    return ("falha", "sem resposta") if r.random() < 0.04 and i % 7 else ("ok", "")


saida = sys.stdout
saida.write("quando,servico,estado,detalhe\n")
for i in range(minutos + 1):
    quando = (inicio + timedelta(minutes=i)).strftime("%Y-%m-%dT%H:%M:%SZ")
    for servico, padrao in (("hist-rede-instavel", padrao_rede), ("hist-ficheiros", padrao_ficheiros),
                            ("hist-impressoras", padrao_impressoras)):
        estado, detalhe = padrao(i)
        saida.write(f"{quando},{servico},{estado},{detalhe}\n")
