"""Central de Incidentes — fase 1.

Nesta fase a aplicação só faz duas coisas:
  1. mostra uma página inicial;
  2. verifica se consegue falar com a base de dados (rota /saude).

Serve para confirmar que a estrutura (Docker, FastAPI e PostgreSQL) está a funcionar
antes de começarmos a guardar serviços, alertas e tickets.
"""

import os

import psycopg
from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse

app = FastAPI(title="Central de Incidentes")


def ligar_bd():
    """Abre uma ligação à base de dados com os dados que vêm do docker-compose.yml."""
    return psycopg.connect(
        host=os.environ["DB_HOST"],
        dbname=os.environ["DB_NAME"],
        user=os.environ["DB_USER"],
        password=os.environ["DB_PASSWORD"],
        connect_timeout=3,
    )


def bd_disponivel():
    """Devolve a versão do PostgreSQL, ou None se não for possível ligar."""
    try:
        with ligar_bd() as conn:
            linha = conn.execute("SELECT version()").fetchone()
            return " ".join(linha[0].split()[:2])   # ex.: "PostgreSQL 16.4"
    except psycopg.Error:
        return None


@app.get("/", response_class=HTMLResponse)
def pagina_inicial():
    versao = bd_disponivel()
    if versao:
        estado = f"<p style='color:green'>Base de dados ligada ({versao}).</p>"
    else:
        estado = "<p style='color:red'>Sem ligação à base de dados.</p>"
    return f"""<!doctype html>
<html lang="pt">
<head><meta charset="utf-8"><title>Central de Incidentes</title></head>
<body style="font-family: sans-serif; max-width: 40rem; margin: 3rem auto;">
  <h1>Central de Incidentes</h1>
  <p>Transforma alertas de qualquer sistema em tickets.</p>
  {estado}
  <p><small>Fase 1: estrutura do projeto.</small></p>
</body>
</html>"""


@app.get("/saude")
def saude():
    """Rota de verificação: 200 se tudo está bem, 503 se a base de dados não responde."""
    versao = bd_disponivel()
    if versao is None:
        # Não mostramos o erro técnico ao utilizador; só que a base de dados falhou.
        return JSONResponse(status_code=503, content={"app": "ok", "base_de_dados": "erro"})
    return {"app": "ok", "base_de_dados": "ok", "postgres": versao}
