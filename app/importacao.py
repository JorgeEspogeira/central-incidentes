"""Importação de histórico em CSV (ex.: exportado de outra ferramenta de monitorização).

Formato (cabeçalho obrigatório; separador vírgula ou ponto e vírgula; UTF-8):

    quando,servico,estado,detalhe
    2026-12-01T10:00:00Z,crm,ok,
    2026-12-01 10:01:00,crm,falha,HTTP 503

  * quando  — data/hora ISO 8601; sem fuso horário, considera-se a hora de Portugal;
  * servico — nome do serviço (é criado se não existir);
  * estado  — ok ou falha;  detalhe — opcional.

O histórico entra só como HISTÓRICO: não passa pelo motor e não abre tickets (seriam tickets antigos que
ninguém vai tratar). Serve para a página Recomendações comparar as políticas com dados reais do passado.
Importação "tudo ou nada": se alguma linha tiver erro, não se importa nada e mostram-se as linhas com erro.
Importar o mesmo ficheiro duas vezes não duplica dados (cada linha tem um id: serviço + data/hora).
"""

import csv
import io
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

FUSO = ZoneInfo("Europe/Lisbon")
MAX_BYTES = 5 * 1024 * 1024
MAX_LINHAS = 200_000
COLUNAS = ("quando", "servico", "estado")


class ImportacaoInvalida(ValueError):
    def __init__(self, mensagem, erros=()):
        super().__init__(mensagem)
        self.erros = list(erros)


def ler_quando(texto):
    valor = datetime.fromisoformat(texto.strip().replace("Z", "+00:00"))
    if valor.tzinfo is None:
        valor = valor.replace(tzinfo=FUSO)
    return valor


def ler_csv(conteudo: bytes):
    """Valida o ficheiro e devolve a lista de linhas (dicts). Lança ImportacaoInvalida com os erros."""
    if len(conteudo) > MAX_BYTES:
        raise ImportacaoInvalida(f"Ficheiro demasiado grande (máximo {MAX_BYTES // (1024 * 1024)} MB).")
    try:
        texto = conteudo.decode("utf-8-sig")          # aceita UTF-8 com ou sem BOM (Excel)
    except UnicodeDecodeError:
        raise ImportacaoInvalida("O ficheiro tem de estar em UTF-8.")
    primeira = texto.split("\n", 1)[0]
    separador = ";" if primeira.count(";") > primeira.count(",") else ","
    leitor = csv.DictReader(io.StringIO(texto), delimiter=separador)
    cabecalho = [c.strip().lower() for c in (leitor.fieldnames or [])]
    if not all(c in cabecalho for c in COLUNAS):
        raise ImportacaoInvalida("O cabeçalho tem de ter as colunas quando, servico e estado (detalhe é opcional).")
    leitor.fieldnames = cabecalho

    agora = datetime.now(timezone.utc) + timedelta(minutes=5)
    linhas, erros = [], []
    for n, linha in enumerate(leitor, start=2):       # a linha 1 é o cabeçalho
        if len(linhas) + len(erros) >= MAX_LINHAS:
            raise ImportacaoInvalida(f"Demasiadas linhas (máximo {MAX_LINHAS}).")
        servico = (linha.get("servico") or "").strip()
        estado = (linha.get("estado") or "").strip().lower()
        detalhe = (linha.get("detalhe") or "").strip()[:500] or None
        try:
            quando = ler_quando(linha.get("quando") or "")
        except ValueError:
            erros.append(f"linha {n}: data/hora inválida «{(linha.get('quando') or '')[:40]}»")
            continue
        if not servico or len(servico) > 100:
            erros.append(f"linha {n}: serviço em falta ou com mais de 100 caracteres")
        elif estado not in ("ok", "falha"):
            erros.append(f"linha {n}: estado tem de ser ok ou falha (veio «{estado[:20]}»)")
        elif quando > agora:
            erros.append(f"linha {n}: data/hora no futuro")
        else:
            linhas.append({"quando": quando, "servico": servico, "estado": estado, "detalhe": detalhe})
    if erros:
        raise ImportacaoInvalida(f"{len(erros)} linha(s) com erro; nada foi importado.", erros[:20])
    if not linhas:
        raise ImportacaoInvalida("O ficheiro não tem linhas para importar.")
    return linhas


def importar(conn, linhas):
    """Grava as linhas como eventos de estado (origem "csv"). Devolve contagens."""
    servicos = {}
    novos = 0
    for nome in sorted({l["servico"] for l in linhas}):
        linha = conn.execute(
            """INSERT INTO servicos (nome, criado_por) VALUES (%s, 'csv') ON CONFLICT (nome) DO NOTHING
               RETURNING id""", (nome,)).fetchone()
        if linha:
            novos += 1
        servicos[nome] = linha["id"] if linha else conn.execute(
            "SELECT id FROM servicos WHERE nome = %s", (nome,)).fetchone()["id"]
    antes = conn.execute("SELECT count(*) AS n FROM eventos WHERE origem = 'csv'").fetchone()["n"]
    with conn.cursor() as cur:
        cur.executemany(
            """INSERT INTO eventos (servico_id, tipo, estado, severidade, detalhe, origem, id_externo, recebido_em)
               VALUES (%s, 'estado', %s, 'media', %s, 'csv', %s, %s)
               ON CONFLICT (origem, id_externo) WHERE id_externo IS NOT NULL DO NOTHING""",
            [(servicos[l["servico"]], l["estado"], l["detalhe"], f"{l['servico']}@{l['quando'].isoformat()}",
              l["quando"]) for l in linhas],
        )
    depois = conn.execute("SELECT count(*) AS n FROM eventos WHERE origem = 'csv'").fetchone()["n"]
    return {"linhas": len(linhas), "importadas": depois - antes, "repetidas": len(linhas) - (depois - antes),
            "servicos": len(servicos), "servicos_novos": novos}
