"""Cenário de DEMONSTRAÇÃO (dados fictícios) para mostrar a recomendação de política sem esperar horas.

    docker compose exec app python exemplos/cenario_demo.py

Cria o serviço "demo-crm" (criticidade normal, política H -> C) e passa pelo motor, com horas no passado,
cerca de 20 minutos de verificações de 15 em 15 segundos: 5 falhas aos pares (rede instável) e uma avaria
de 3 minutos. Cada ticket é fechado quando recupera, por um técnico fictício ("tecnico-demo"): as falhas aos
pares como falso alerta e a avaria como problema real.

Resultado esperado na página Recomendações: a política C abriu 6 tickets (5 falsos); a B teria aberto só 1,
sem perder o problema real, detetando-o 15 s mais tarde -> sugestão de mudar para B.

Só corre uma vez por base de dados (se o "demo-crm" já existir, não faz nada).
"""

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # para encontrar os módulos da app (/app)

import consultas  # noqa: E402
from bd import ligar_bd  # noqa: E402
from ingestao import registar_evento  # noqa: E402
from modelo import EventoNormalizado  # noqa: E402

SERVICO = "demo-crm"
TECNICO = "tecnico-demo"
SEQUENCIA = "....F.F......F.F......F.F......F.F......F.F......" + "F" * 12 + "....."
PASSO = timedelta(seconds=15)


def main():
    with ligar_bd() as conn:
        if conn.execute("SELECT 1 FROM servicos WHERE nome = %s", (SERVICO,)).fetchone():
            print(f"O serviço {SERVICO} já existe: o cenário já foi criado nesta base de dados.")
            return 1
        conn.execute("INSERT INTO servicos (nome, criticidade, criado_por) VALUES (%s, 'normal', 'demonstracao')",
                     (SERVICO,))
        inicio = datetime.now(timezone.utc) - PASSO * len(SEQUENCIA) - timedelta(minutes=30)
        seguidas, max_seguidas, criados, fechos = 0, {}, 0, {"real": 0, "falso_alerta": 0}
        for i, c in enumerate(SEQUENCIA):
            quando = inicio + PASSO * i
            evento = EventoNormalizado(servico=SERVICO, tipo="estado", origem="demonstracao",
                                       estado="falha" if c == "F" else "ok",
                                       detalhe="HTTP 503" if c == "F" else "HTTP 200", quando=quando)
            decisao = registar_evento(conn, evento)["decisao"]
            seguidas = seguidas + 1 if c == "F" else 0
            if decisao["ticket_id"]:
                max_seguidas[decisao["ticket_id"]] = max(max_seguidas.get(decisao["ticket_id"], 0), seguidas)
            if decisao["acao"] == "ticket_criado":
                criados += 1
            if decisao["acao"] == "ticket_recuperado":
                real = max_seguidas[decisao["ticket_id"]] >= 3
                classe = "real" if real else "falso_alerta"
                nota = ("[demonstração] CRM em baixo 3 minutos; serviço reiniciado." if real
                        else "[demonstração] Falha momentânea da rede; recuperou sozinho.")
                consultas.fechar_ticket(conn, decisao["ticket_id"], classe, nota, TECNICO)
                conn.execute("UPDATE tickets SET fechado_em = %s WHERE id = %s",
                             (quando + timedelta(minutes=2), decisao["ticket_id"]))
                fechos[classe] += 1
    print(f"Cenário criado: serviço {SERVICO}, {len(SEQUENCIA)} verificações, {criados} tickets "
          f"({fechos['falso_alerta']} fechados como falso alerta, {fechos['real']} como problema real).")
    print("Abra a página Recomendações.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
