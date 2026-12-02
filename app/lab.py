"""Laboratório de testes: serviços falsos que falham de propósito, de formas diferentes.

Serve para a demonstração ser controlada e não depender da internet. Corre num contentor próprio ("lab").

Porta 9000 (HTTP):
  /estavel   responde sempre bem                                   -> nunca deve abrir ticket
  /site      responde bem até alguém o "deitar abaixo"              -> problema real
  /instavel  falha cerca de 15 % das vezes e recupera sozinho       -> falsos alertas
  /lento     cerca de 30 % das respostas demoram 2,5 s              -> alertas de lentidão
  /loja      responde 200, mas às vezes com uma página de erro      -> só a verificação de conteúdo apanha
  /controlo/site?estado=baixo|cima   deita abaixo / levanta o /site
  /controlo/bd?estado=baixo|cima     fecha / abre a porta TCP 9001
Porta 9001 (TCP): simula uma base de dados (aceita ligações enquanto estiver "cima").
Porta 9443 (HTTPS): certificado auto-assinado que expira em LAB_CERT_DIAS dias (por omissão 10),
  para a verificação de certificado avisar. O certificado é copiado para /partilha/lab-ca.pem para a sonda confiar nele.

As falhas "aleatórias" usam uma semente fixa: cada arranque do laboratório repete a mesma sequência.
"""

import datetime
import json
import os
import random
import socket
import ssl
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

estado = {"site": "cima", "bd": "cima"}
trinco = threading.Lock()
aleatorio = {"instavel": random.Random(42), "lento": random.Random(7)}
contador_loja = 0


class Lab(BaseHTTPRequestHandler):
    def responder(self, codigo, texto, tipo="text/html; charset=utf-8"):
        corpo = texto.encode()
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)

    def do_GET(self):
        global contador_loja
        url = urlparse(self.path)
        if url.path in ("/estavel", "/saude"):
            return self.responder(200, "<h1>OK</h1>")
        if url.path == "/site":
            if estado["site"] == "baixo":
                return self.responder(503, "<h1>Serviço indisponível</h1>")
            return self.responder(200, "<h1>Site</h1>")
        if url.path == "/instavel":
            with trinco:
                falha = aleatorio["instavel"].random() < 0.15
            return self.responder(500, "<h1>Erro interno</h1>") if falha else self.responder(200, "<h1>API</h1>")
        if url.path == "/lento":
            with trinco:
                lento = aleatorio["lento"].random() < 0.30
            time.sleep(2.5 if lento else 0.1)
            return self.responder(200, "<h1>Relatórios</h1>")
        if url.path == "/loja":
            with trinco:
                contador_loja += 1
                erro = contador_loja % 12 in (10, 11)      # 2 em cada 12 pedidos
            if erro:
                return self.responder(200, "<h1>Erro: base de dados indisponível</h1>")
            return self.responder(200, "<h1>Bem-vindo à loja</h1>")
        if url.path.startswith("/controlo/"):
            nome = url.path.split("/")[-1]
            novo = parse_qs(url.query).get("estado", [""])[0]
            if nome not in estado or novo not in ("baixo", "cima"):
                return self.responder(400, json.dumps({"erro": "use /controlo/site|bd?estado=baixo|cima"}),
                                      "application/json")
            estado[nome] = novo
            if nome == "bd":
                porta_tcp.ajustar()
            return self.responder(200, json.dumps(estado), "application/json")
        if url.path == "/estado":
            return self.responder(200, json.dumps(estado), "application/json")
        return self.responder(404, "<h1>Não encontrado</h1>")

    def log_message(self, formato, *args):        # sem uma linha de log por pedido
        pass


class PortaTCP:
    """Porta 9001: aceita ligações enquanto estado["bd"] == "cima"; senão fica fechada."""

    def __init__(self, porta=9001):
        self.porta, self.socket = porta, None

    def ajustar(self):
        with trinco:
            if estado["bd"] == "cima" and self.socket is None:
                self.socket = socket.create_server(("0.0.0.0", self.porta), reuse_port=False)
                threading.Thread(target=self.aceitar, args=(self.socket,), daemon=True).start()
            elif estado["bd"] == "baixo" and self.socket is not None:
                self.socket.close()
                self.socket = None

    @staticmethod
    def aceitar(servidor):
        while True:
            try:
                cliente, _ = servidor.accept()
                cliente.close()
            except OSError:          # o socket foi fechado (bd "baixo")
                return


def criar_certificado(dias):
    """Certificado auto-assinado para o nome "lab", válido durante `dias` dias."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    chave = ec.generate_private_key(ec.SECP256R1())
    nome = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "lab")])
    agora = datetime.datetime.now(datetime.timezone.utc)
    certificado = (x509.CertificateBuilder().subject_name(nome).issuer_name(nome)
                   .public_key(chave.public_key()).serial_number(x509.random_serial_number())
                   .not_valid_before(agora - datetime.timedelta(minutes=5))
                   .not_valid_after(agora + datetime.timedelta(days=dias))
                   .add_extension(x509.SubjectAlternativeName([x509.DNSName("lab"), x509.DNSName("localhost")]),
                                  critical=False)
                   .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
                   .sign(chave, hashes.SHA256()))
    pem_cert = certificado.public_bytes(serialization.Encoding.PEM)
    pem_chave = chave.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                    serialization.NoEncryption())
    os.makedirs("/tmp/lab", exist_ok=True)
    with open("/tmp/lab/cert.pem", "wb") as f:
        f.write(pem_cert)
    with open("/tmp/lab/chave.pem", "wb") as f:
        f.write(pem_chave)
    if os.path.isdir("/partilha"):
        with open("/partilha/lab-ca.pem", "wb") as f:       # para a sonda confiar neste certificado
            f.write(pem_cert)
    return "/tmp/lab/cert.pem", "/tmp/lab/chave.pem"


def arrancar_https(porta, dias):
    cert, chave = criar_certificado(dias)
    servidor = ThreadingHTTPServer(("0.0.0.0", porta), Lab)
    contexto = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    contexto.load_cert_chain(cert, chave)
    servidor.socket = contexto.wrap_socket(servidor.socket, server_side=True)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()


porta_tcp = PortaTCP()

if __name__ == "__main__":
    porta_tcp.ajustar()
    arrancar_https(9443, int(os.environ.get("LAB_CERT_DIAS", "10")))
    print("Laboratório a correr: HTTP 9000, TCP 9001, HTTPS 9443", flush=True)
    ThreadingHTTPServer(("0.0.0.0", 9000), Lab).serve_forever()
