# Imagem da aplicação: Python + as bibliotecas do requirements.txt + o nosso código.
FROM python:3.12-slim

# Não criar ficheiros .pyc e mostrar os logs logo (sem buffer).
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Instalar primeiro as dependências: assim o Docker reaproveita esta camada
# quando só mudamos o código.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY *.py pytest.ini ./
COPY adaptadores ./adaptadores
COPY static ./static
COPY templates ./templates
COPY tests ./tests
COPY exemplos ./exemplos

# Correr com um utilizador sem privilégios (nunca como root).
# /partilha: pasta onde o laboratório deixa o seu certificado para a sonda.
RUN useradd --system --uid 10001 central && mkdir /partilha && chown 10001 /partilha
USER 10001

EXPOSE 8000
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
