# Central de Incidentes

Projeto do M2 de **Tópicos Avançados de Computação** (UMAIA, 2026/27).

Recebe alertas de qualquer sistema de monitorização e transforma-os automaticamente em tickets,
para que quem está de turno siga tickets em vez de olhar para alertas.

## Estado

Em desenvolvimento, por fases. Cada fase corresponde a um ou mais commits.

- [x] Fase 1 — Estrutura: Docker Compose com PostgreSQL e uma aplicação FastAPI mínima

## Como correr

Requisitos: Docker Desktop (ou Docker Engine com o plugin Compose).

```
docker compose up -d --build
```

- Aplicação: http://localhost:8080
- Verificação de saúde: http://localhost:8080/saude

Para parar: `docker compose down` (os dados ficam no volume `dados-bd`).

Para mudar a porta ou a password da base de dados, copie `.env.example` para `.env` e altere os valores
antes do primeiro arranque.

## Estrutura

```
docker-compose.yml   serviços: db (PostgreSQL 16) e app (FastAPI)
app/Dockerfile       imagem da aplicação
app/main.py          código da aplicação
```

## Registo de utilização de IA

_(a preencher)_
