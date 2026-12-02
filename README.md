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
- [x] Fase 2 — Serviços e alertas: tabelas e API que recebe eventos "ok/falha"
- [x] Fase 3 — Motor: a política A (1.ª falha) cria um ticket, sem duplicados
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

- Documentação da API: http://localhost:8080/docs

Para parar: `docker compose down` (os dados ficam no volume `dados-bd`).

Para mudar a porta ou a password da base de dados, copie `.env.example` para `.env` e altere os valores
antes do primeiro arranque.

## Como um alerta vira ticket

Cada evento recebido passa pelo motor de decisão (`app/motor.py`), que faz duas perguntas:

1. **Já existe um ticket aberto para este serviço?** Se sim, o evento é anexado a esse ticket.
2. **Se não, a política manda abrir?** A política recebe as últimas 5 verificações do serviço
   (`app/politicas.py`) e devolve a decisão e o motivo. Se for para abrir, é criado o ticket.

A resposta da API diz sempre o que foi decidido e porquê (`decisao.acao` e `decisao.motivo`).

Não há tickets duplicados, por duas razões:

- a base de dados só aceita **um ticket não fechado por serviço** (índice único parcial);
- o serviço é bloqueado (`SELECT ... FOR UPDATE`) enquanto o evento é decidido, por isso
  dois alertas que chegam ao mesmo tempo são tratados um de cada vez.

Políticas disponíveis por agora: **A** (abre à primeira falha).

## Experimentar a API

As rotas que escrevem dados pedem o cabeçalho `X-API-Key` (por omissão `chave-lab-2026`, ver `.env.example`).

Pelo browser: abrir http://localhost:8080/docs, clicar em **Authorize**, pôr a chave e usar **Try it out**.

Pelo PowerShell 7 (`pwsh`, o terminal do VS Code), um comando de cada vez:

```powershell
$h = @{ "X-API-Key" = "chave-lab-2026" }

# Registar um serviço
Invoke-RestMethod -Method Post http://localhost:8080/api/servicos -Headers $h -ContentType "application/json" -Body '{"nome":"site-loja","criticidade":"critico"}' | ConvertTo-Json

# Enviar um evento de falha (a resposta mostra a decisão do motor)
Invoke-RestMethod -Method Post http://localhost:8080/api/eventos -Headers $h -ContentType "application/json" -Body '{"servico":"site-loja","estado":"falha","detalhe":"HTTP 503"}' | ConvertTo-Json

# Ver os tickets abertos
Invoke-RestMethod "http://localhost:8080/api/tickets?estado=aberto" | ConvertTo-Json
```

| Rota | Método | O que faz |
|------|--------|-----------|
| `/api/servicos` | POST | Regista um serviço (`nome`, `criticidade`: critico / normal / baixo) |
| `/api/servicos` | GET | Lista os serviços com o último estado |
| `/api/eventos` | POST | Recebe um evento (`servico`, `estado`: ok / falha, `detalhe`) |
| `/api/eventos` | GET | Últimos eventos (`?servico=...&limite=...`) |
| `/api/tickets` | GET | Lista os tickets (`?estado=aberto` ou `fechado`) |
| `/api/tickets/{id}` | GET | Um ticket com os eventos anexados |
| `/saude` | GET | Verifica a aplicação e a base de dados |

## Estrutura

```
docker-compose.yml   serviços: db (PostgreSQL 16) e app (FastAPI)
app/Dockerfile       imagem da aplicação
app/main.py          rotas da API e páginas
app/bd.py            ligação à base de dados e criação das tabelas
app/motor.py         motor de decisão: o que fazer com cada evento
app/politicas.py     políticas de alerta (por agora, a política A)
```

## Registo de utilização de IA

_(a preencher)_
