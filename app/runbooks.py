"""Runbooks: procedimentos escritos pela equipa ("o que fazer quando ...") e sugestões para cada ticket.

Para cada ticket a app sugere duas coisas, sem IA (regras simples, sempre a mesma resposta):
  1. runbooks cujo padrão encaixa no ticket — padrões com * e ? (ex.: serviço "lab-*", chave "tls"
     ou "DiscoQuaseCheio*"), sem distinguir maiúsculas; os mais específicos aparecem primeiro;
  2. tickets parecidos já resolvidos (mesmo serviço e mesma chave): o que se fez da última vez.
"""

from fnmatch import fnmatchcase

TIPOS = ("qualquer", "estado", "ocorrencia")

# Runbooks de exemplo, criados se a tabela estiver vazia (genéricos; cada equipa escreve os seus).
EXEMPLOS = [
    ("Certificado TLS a expirar", "*", "tls", "estado",
     "1. Confirmar a data de expiração: abrir o site no browser (cadeado) ou openssl s_client.\n"
     "2. Renovar o certificado (ex.: certbot renew, ou pedir ao fornecedor).\n"
     "3. Instalar o novo certificado e recarregar o servidor web (nginx -s reload).\n"
     "4. Confirmar na página Verificações que a verificação voltou a ok."),
    ("Disco quase cheio", "*", "DiscoQuaseCheio*", "estado",
     "1. Ver o que ocupa espaço: df -h e du -xh / --max-depth=1 | sort -h.\n"
     "2. Limpar logs antigos (journalctl --vacuum-time=7d) e ficheiros temporários.\n"
     "3. Se for crescimento normal, planear aumento do disco.\n"
     "4. Registar no fecho o que foi apagado ou aumentado."),
    ("Serviço web não responde", "*", "http", "estado",
     "1. Abrir o URL no browser e confirmar o código de erro.\n"
     "2. Ver os logs do serviço e do proxy (ex.: nginx error.log).\n"
     "3. Reiniciar o serviço se estiver parado; confirmar espaço em disco e memória.\n"
     "4. Se recuperou sozinho em poucos minutos, fechar como falso alerta e explicar."),
    ("Porta de base de dados fechada", "*", "tcp", "estado",
     "1. Confirmar se o serviço da base de dados está a correr.\n"
     "2. Ver os logs da base de dados (falta de espaço, crash, manutenção).\n"
     "3. Confirmar firewall entre a sonda e o servidor.\n"
     "4. Avisar as equipas das aplicações que dependem desta base de dados."),
    ("Scan de portas detetado (Suricata)", "*", "suricata *", "ocorrencia",
     "1. Ver o IP de origem na chave do ticket e se é interno ou externo.\n"
     "2. Se for externo e insistente, bloquear na firewall.\n"
     "3. Se for interno, identificar a máquina (pode ser inventário legítimo ou comprometimento).\n"
     "4. Se for ruído conhecido, fechar como falso alerta: a app aprende com isso."),
]


def encaixa(padrao: str, valor: str) -> bool:
    return fnmatchcase((valor or "").lower(), (padrao or "*").strip().lower() or "*")


def especificidade(runbook) -> int:
    """Padrões mais concretos primeiro: '*' vale 0; cada letra que não é * nem ? vale 1."""
    return sum(len(p) - p.count("*") - p.count("?") for p in (runbook["servico_padrao"], runbook["chave_padrao"]))


def sugerir_runbooks(runbooks, servico, chave, tipo):
    escolhidos = [r for r in runbooks
                  if r["tipo"] in ("qualquer", tipo)
                  and encaixa(r["servico_padrao"], servico)
                  and encaixa(r["chave_padrao"], chave)]
    return sorted(escolhidos, key=lambda r: (-especificidade(r), r["titulo"]))


def validar(titulo, servico_padrao, chave_padrao, tipo, conteudo):
    titulo, conteudo = (titulo or "").strip(), (conteudo or "").strip()
    if not 3 <= len(titulo) <= 120:
        raise ValueError("O título tem de ter entre 3 e 120 caracteres.")
    if not 10 <= len(conteudo) <= 10_000:
        raise ValueError("O procedimento tem de ter entre 10 e 10 000 caracteres.")
    if tipo not in TIPOS:
        raise ValueError("Tipo inválido.")
    servico_padrao = (servico_padrao or "").strip() or "*"
    chave_padrao = (chave_padrao or "").strip() or "*"
    if len(servico_padrao) > 100 or len(chave_padrao) > 200:
        raise ValueError("Padrão demasiado longo.")
    return titulo, servico_padrao, chave_padrao, tipo, conteudo
