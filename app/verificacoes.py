"""Verificações da sonda: testam um serviço "de fora", como um utilizador o veria.

Cada função devolve (estado, detalhe), com estado "ok" ou "falha":
  * http — o site/API responde? Com que código e em quanto tempo? Tem o texto esperado?
  * tcp  — a porta aceita ligações? (ex.: base de dados, SSH, SMTP)
  * tls  — o certificado é válido e quantos dias faltam para expirar?

Não precisam de nenhum agente instalado no servidor verificado.
"""

import socket
import ssl
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from urllib.parse import urlparse

TIPOS = ("http", "tcp", "tls")
MAX_CORPO = 1_000_000          # lê no máximo 1 MB da página (para procurar o texto esperado)


class ConfiguracaoInvalida(ValueError):
    pass


def separar_host_porta(alvo: str, porta_omissao=None):
    """'lab:9001' -> ('lab', 9001). Aceita IPv6 entre [ ]."""
    alvo = (alvo or "").strip()
    if alvo.startswith("["):                       # [::1]:443
        host, _, resto = alvo[1:].partition("]")
        porta = resto.lstrip(":") or porta_omissao
    elif alvo.count(":") == 1:
        host, porta = alvo.split(":")
    else:
        host, porta = alvo, porta_omissao
    try:
        porta = int(porta)
    except (TypeError, ValueError):
        raise ConfiguracaoInvalida("Indique a porta, por exemplo servidor:5432.")
    if not host or not 1 <= porta <= 65535:
        raise ConfiguracaoInvalida("Host ou porta inválidos.")
    return host, porta


def validar(tipo: str, alvo: str):
    """Confirma que o alvo faz sentido para o tipo de verificação (antes de a gravar)."""
    if tipo not in TIPOS:
        raise ConfiguracaoInvalida("Tipo inválido: use http, tcp ou tls.")
    if tipo == "http":
        url = urlparse((alvo or "").strip())
        if url.scheme not in ("http", "https") or not url.hostname:
            raise ConfiguracaoInvalida("Para http, o alvo tem de ser um URL http:// ou https://.")
    elif tipo == "tcp":
        separar_host_porta(alvo)
    else:
        separar_host_porta(alvo, 443)


def verificar_http(url, timeout=5, limite_ms=None, texto_esperado=None, contexto_tls=None):
    inicio = time.monotonic()
    pedido = urllib.request.Request(url, headers={"User-Agent": "central-incidentes-sonda/1.0"})
    try:
        with urllib.request.urlopen(pedido, timeout=timeout, context=contexto_tls) as resposta:
            corpo = resposta.read(MAX_CORPO).decode("utf-8", errors="replace")
            codigo = resposta.status
    except urllib.error.HTTPError as erro:          # o servidor respondeu, mas com erro (4xx / 5xx)
        return "falha", f"HTTP {erro.code}"
    except (urllib.error.URLError, OSError) as erro:
        motivo = getattr(erro, "reason", erro)
        return "falha", f"sem resposta: {descrever_erro(motivo)}"
    ms = round((time.monotonic() - inicio) * 1000)

    if texto_esperado and texto_esperado not in corpo:
        return "falha", f"HTTP {codigo} em {ms} ms, mas sem o texto esperado «{texto_esperado}»"
    if limite_ms and ms > limite_ms:
        return "falha", f"lento: HTTP {codigo} em {ms} ms (limite {limite_ms} ms)"
    return "ok", f"HTTP {codigo} em {ms} ms"


def verificar_tcp(alvo, timeout=5):
    host, porta = separar_host_porta(alvo)
    inicio = time.monotonic()
    try:
        with socket.create_connection((host, porta), timeout=timeout):
            pass
    except OSError as erro:
        return "falha", f"porta {porta} em {host}: {descrever_erro(erro)}"
    return "ok", f"porta {porta} aberta ({round((time.monotonic() - inicio) * 1000)} ms)"


def verificar_tls(alvo, timeout=5, dias_aviso=14, contexto_tls=None):
    host, porta = separar_host_porta(alvo, 443)
    contexto = contexto_tls or ssl.create_default_context()
    try:
        with socket.create_connection((host, porta), timeout=timeout) as ligacao:
            with contexto.wrap_socket(ligacao, server_hostname=host) as tls:
                certificado = tls.getpeercert()
    except ssl.SSLCertVerificationError as erro:
        return "falha", f"certificado inválido: {erro.verify_message}"
    except (ssl.SSLError, OSError) as erro:
        return "falha", f"sem ligação TLS a {host}:{porta}: {descrever_erro(erro)}"

    expira = datetime.fromtimestamp(ssl.cert_time_to_seconds(certificado["notAfter"]), tz=timezone.utc)
    dias = (expira - datetime.now(timezone.utc)).days
    if dias < dias_aviso:
        return "falha", f"certificado expira em {dias} dias ({expira:%Y-%m-%d}); aviso a {dias_aviso} dias"
    return "ok", f"certificado válido por mais {dias} dias ({expira:%Y-%m-%d})"


def descrever_erro(erro):
    if isinstance(erro, socket.timeout) or "timed out" in str(erro):
        return "tempo esgotado"
    if isinstance(erro, ConnectionRefusedError):
        return "ligação recusada"
    if isinstance(erro, socket.gaierror):
        return "nome não encontrado (DNS)"
    return str(erro)[:150]


def executar(v: dict, contexto_tls=None):
    """Corre a verificação descrita pela linha da tabela "verificacoes"."""
    if v["tipo"] == "http":
        return verificar_http(v["alvo"], v["timeout_s"], v["limite_ms"], v["texto_esperado"], contexto_tls)
    if v["tipo"] == "tcp":
        return verificar_tcp(v["alvo"], v["timeout_s"])
    return verificar_tls(v["alvo"], v["timeout_s"], v["dias_aviso"], contexto_tls)
