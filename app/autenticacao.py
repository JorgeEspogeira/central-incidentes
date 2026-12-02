"""Utilizadores, passwords, sessão e proteção CSRF.

Passwords: guardadas com PBKDF2-SHA256 (biblioteca padrão do Python), com um "salt" aleatório
por utilizador e 310 000 iterações. Nunca se guarda a password em texto.

Sessão: um cookie assinado (SessionMiddleware); quem não tem a SECRET_KEY não o consegue forjar.

CSRF: cada formulário leva um token secreto guardado na sessão; um site externo não o conhece,
por isso não consegue submeter formulários em nome de quem tem sessão aberta.
"""

import hashlib
import hmac
import logging
import os
import secrets

from fastapi import HTTPException, Request

ITERACOES = 310_000
log = logging.getLogger("central")

# Utilizadores de demonstração (fictícios), criados se a tabela estiver vazia.
# A gestão de utilizadores (criar, desativar, mudar password) é a fase 12.
UTILIZADORES_DEMO = (("ines", "Inês Duarte"), ("sara", "Sara Matos"))


def gerar_hash(password: str, salt: bytes = None):
    salt = salt or secrets.token_bytes(16)
    return salt.hex(), hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERACOES).hex()


def password_certa(password: str, salt_hex: str, hash_hex: str) -> bool:
    _, calculado = gerar_hash(password, bytes.fromhex(salt_hex))
    return hmac.compare_digest(calculado, hash_hex)   # comparação em tempo constante


def criar_utilizadores_demo(conn):
    if conn.execute("SELECT count(*) AS n FROM utilizadores").fetchone()["n"] > 0:
        return
    password = os.environ.get("DEMO_PASSWORD", "Turno-2026")
    for username, nome in UTILIZADORES_DEMO:
        salt, digest = gerar_hash(password)
        conn.execute("INSERT INTO utilizadores (username, nome, pw_salt, pw_hash) VALUES (%s, %s, %s, %s)",
                     (username, nome, salt, digest))
    log.warning("Criados os utilizadores de demonstração %s.", ", ".join(u for u, _ in UTILIZADORES_DEMO))


def autenticar(conn, username: str, password: str):
    """Devolve o utilizador se o username e a password estiverem certos; senão None."""
    linha = conn.execute("SELECT username, nome, pw_salt, pw_hash FROM utilizadores WHERE username = %s",
                         ((username or "").strip().lower(),)).fetchone()
    if linha is None:
        # Calcula na mesma um hash, para a resposta demorar o mesmo tempo
        # (não revela se o utilizador existe ou não).
        gerar_hash(password or "")
        return None
    if not password_certa(password or "", linha["pw_salt"], linha["pw_hash"]):
        return None
    return {"username": linha["username"], "nome": linha["nome"]}


# ----------------------------------------------------------------------------- sessão

class LoginNecessario(Exception):
    """Lançada quando uma página precisa de sessão; main.py redireciona para /login."""


def utilizador_atual(request: Request):
    """Para usar nas páginas: devolve o utilizador com sessão aberta ou manda para o login."""
    utilizador = request.session.get("utilizador")
    if not utilizador:
        raise LoginNecessario()
    return utilizador


def iniciar_sessao(request: Request, utilizador: dict):
    request.session.clear()               # nova sessão a cada login
    request.session["utilizador"] = utilizador
    request.session["csrf"] = secrets.token_urlsafe(32)


def token_csrf(request: Request) -> str:
    if "csrf" not in request.session:
        request.session["csrf"] = secrets.token_urlsafe(32)
    return request.session["csrf"]


def validar_csrf(request: Request, token: str):
    esperado = request.session.get("csrf")
    if not esperado or not token or not hmac.compare_digest(esperado, token):
        raise HTTPException(status_code=403, detail="Pedido recusado (token CSRF inválido). Recarregue a página.")
