# Central de Incidentes

Projeto do M2 de **Tópicos Avançados de Computação** (UMAIA, 2026/27).

Recebe alertas de qualquer sistema de monitorização e transforma-os automaticamente em tickets,
para que quem está de turno siga tickets em vez de olhar para alertas.

## O que a torna diferente

A app **aprende com o fecho dos tickets**:

1. Ao fechar um ticket, o técnico indica se era um **problema real** ou um **falso alerta**.
   A app regista também sinais automáticos (ex.: o ticket recuperou sozinho em poucos minutos).
2. Para cada serviço, a app repete o histórico real de alertas com cada política (A, B, C, H)
   e mostra o que teria acontecido: tickets falsos evitados, atraso na deteção, problemas reais perdidos.
3. Com dados suficientes, **sugere** a melhor política para esse serviço. Um humano aprova ou rejeita,
   e a decisão fica registada.

Regra de segurança: nunca é sugerida uma política que, no histórico, teria deixado passar um problema real.

### Porque não usa IA para decidir

Decisão do projeto: as sugestões são calculadas com regras e dados, não com um modelo de IA.
Com os mesmos dados a resposta é sempre a mesma, cada sugestão pode ser verificada com os números
que a acompanham, e nada é aplicado sem aprovação humana.

## Plano

Até 17/12 (caminho principal):

- [x] Fase 1 — Estrutura: Docker Compose com PostgreSQL e uma aplicação FastAPI mínima
- [ ] Fase 2 — Serviços e alertas: tabelas e API que recebe eventos "ok/falha"
- [ ] Fase 3 — Motor: a política A (1.ª falha) cria um ticket, sem duplicados
- [ ] Fase 4 — Interface web: login, lista e detalhe de tickets; fecho com "real / falso alerta"
- [ ] Fase 5 — Políticas B, C e H; recuperação e reabertura de tickets
- [ ] Fase 6 — Recomendação de política por serviço (repetição do histórico + fechos)

Até 30/12:

- [ ] Fase 7 — Sonda própria e laboratório de serviços de teste
- [ ] Fase 8 — Importação CSV e comparação global de políticas
- [ ] Fase 9 — Passagem de turno, resumo de resolução e sugestões de runbook
- [ ] Fase 10 — Severidade que sobe com o tempo
- [ ] Fase 11 — Dashboard Grafana
- [ ] Fase 12 — Gestão de utilizadores
- [ ] Fase 13 — Testes, segurança e documentação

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
