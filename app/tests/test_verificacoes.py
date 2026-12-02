"""Testes das verificações da sonda contra servidores locais criados no próprio teste."""

import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from verificacoes import ConfiguracaoInvalida, separar_host_porta, validar, verificar_http, verificar_tcp


class Pagina(BaseHTTPRequestHandler):
    def do_GET(self):
        codigo = 503 if self.path == "/erro" else 200
        corpo = b"<h1>Bem-vindo</h1>"
        if self.path == "/lento":
            import time
            time.sleep(0.3)
        self.send_response(codigo)
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)

    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def servidor():
    s = ThreadingHTTPServer(("127.0.0.1", 0), Pagina)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_port}"
    s.shutdown()


def test_http_ok(servidor):
    estado, detalhe = verificar_http(servidor + "/")
    assert estado == "ok" and detalhe.startswith("HTTP 200")


def test_http_erro(servidor):
    assert verificar_http(servidor + "/erro") == ("falha", "HTTP 503")


def test_http_texto_em_falta(servidor):
    estado, detalhe = verificar_http(servidor + "/", texto_esperado="Loja")
    assert estado == "falha" and "texto esperado" in detalhe


def test_http_lento(servidor):
    estado, detalhe = verificar_http(servidor + "/lento", limite_ms=100)
    assert estado == "falha" and detalhe.startswith("lento")


def test_tcp_aberta_e_fechada():
    escuta = socket.create_server(("127.0.0.1", 0))
    porta = escuta.getsockname()[1]
    assert verificar_tcp(f"127.0.0.1:{porta}", timeout=2)[0] == "ok"
    escuta.close()
    estado, detalhe = verificar_tcp(f"127.0.0.1:{porta}", timeout=2)
    assert estado == "falha" and "recusada" in detalhe


@pytest.mark.parametrize("alvo,esperado", [("lab:9001", ("lab", 9001)), ("[::1]:443", ("::1", 443))])
def test_host_porta(alvo, esperado):
    assert separar_host_porta(alvo) == esperado


@pytest.mark.parametrize("tipo,alvo", [("http", "ftp://x"), ("http", "sem-esquema"), ("tcp", "lab"),
                                       ("tcp", "lab:99999"), ("ping", "lab")])
def test_configuracoes_invalidas(tipo, alvo):
    with pytest.raises(ConfiguracaoInvalida):
        validar(tipo, alvo)
