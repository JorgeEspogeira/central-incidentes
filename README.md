# Central de Incidentes

Projeto do M2 de **Tópicos Avançados de Computação** (UMAIA, 2026/27).

Recebe alertas de qualquer sistema de monitorização e transforma-os automaticamente em tickets,
para que quem está de turno siga tickets em vez de olhar para alertas.

## O que a torna diferente

A app **aprende com o fecho dos tickets** e sugere, para cada serviço, a política que teria funcionado
melhor no seu histórico real. Página **Recomendações** (`app/recomendacao.py` e `app/analise.py`).

1. **O técnico ensina a app.** Ao fechar um ticket, indica se era um **problema real** ou um **falso alerta**.
2. **Episódios.** O histórico ok/falha de cada serviço (últimos 7 dias) é dividido em episódios de falha:
   um episódio começa numa falha e acaba com 3 verificações ok seguidas, ou com um "ok" definitivo
   da fonte (ex.: "resolved" do Alertmanager) — a regra da recuperação.
3. **Rótulos.** Cada episódio é **real** ou **falso**:
   - pela classificação do técnico, se o episódio pertence a um ticket fechado;
   - sem classificação, automaticamente: esteve **até 2 minutos em falha** e recuperou sozinho → falso;
     mais tempo em falha (ou ainda a falhar) → real, por prudência. O "tempo em falha" é a soma, para
     cada falha, do tempo até à verificação seguinte, por isso a regra vale igual com verificações de
     15 s, de 1 minuto ou com o "resolved" do Alertmanager.
4. **Repetição do histórico.** Para cada política (A, B, C) a app calcula em que episódios teria aberto
   ticket: falsos alertas, problemas reais detetados e perdidos, atraso médio a detetar.
5. **Sugestão**, com três regras:
   - **segurança**: só entram as políticas que não perdem mais problemas reais do que a melhor possível;
   - entre essas, a que abre **menos falsos alertas**; em empate, a que deteta **mais cedo**;
   - só com dados suficientes: pelo menos 5 episódios, 2 deles classificados por técnicos.
6. **Decisão humana.** A sugestão só é aplicada quando alguém a **aprova**. Antes de aplicar, a análise
   é recalculada (se entretanto chegaram dados que mudam a sugestão, a aprovação é recusada).
   Aprovações e rejeições ficam registadas com o motivo, os números e quem decidiu.
   Uma sugestão rejeitada só volta a aparecer quando houver novos tickets fechados nesse serviço.

Exemplo (testado): um serviço "normal" (política H → C) com 5 falhas aos pares e uma avaria de 3 minutos.
A política C abriu 6 tickets; o técnico fechou 5 como falso alerta e 1 como real. A app mostra que a
política B teria aberto só 1 ticket (o real), sem perder nenhum problema, detetando-o 15 s mais tarde,
e sugere B. Depois de aprovada, novas falhas aos pares já não abrem tickets.

A página tem um seletor de período (1, 7, 30 ou 90 dias) e uma **comparação global**: o que cada política
teria feito somando todos os serviços, e o que a configuração atual fez.

### Importar histórico (CSV)

Para comparar as políticas com dados do passado (ex.: exportados de outra ferramenta), na página
**Importar** ou em `POST /api/importar`. Formato: `quando,servico,estado,detalhe` (ISO 8601; sem fuso
horário = hora de Portugal). O histórico importado **não abre tickets**, só entra na análise.
Importação tudo-ou-nada (com erros, nada é importado e indicam-se as linhas) e sem duplicados.

Histórico fictício de exemplo (3 dias, 3 serviços), na pasta do projeto (PowerShell 7):

```powershell
docker compose exec app python exemplos/gerar_historico.py > historico.csv
$h = @{ "X-API-Key" = "chave-lab-2026" }
Invoke-RestMethod -Method Post http://localhost:8080/api/importar -Headers $h -Form @{ ficheiro = Get-Item historico.csv } | ConvertTo-Json
```

Ou gerar o ficheiro e escolhê-lo na página **Importar**. Como não há tickets classificados por técnicos
nesse histórico, a página mostra a comparação mas não faz sugestões (é preciso que técnicos classifiquem).

Quando um ticket é reaberto várias vezes antes de ser fechado, a classificação do técnico vale para
todos os episódios desse ticket.

### Porque não usa IA para decidir

Decisão do projeto: as sugestões são calculadas com regras e dados, não com um modelo de IA.
Com os mesmos dados a resposta é sempre a mesma, cada sugestão pode ser verificada com os números
que a acompanham, e nada é aplicado sem aprovação humana.

## Plano

Até 17/12 (caminho principal):

- [x] Fase 1 — Estrutura: Docker Compose com PostgreSQL e uma aplicação FastAPI mínima
- [x] Fase 2 — Serviços e alertas: tabelas e API que recebe eventos "ok/falha"
- [x] Fase 3 — Motor: a política A (1.ª falha) cria um ticket, sem duplicados
- [x] Fase 3b — Modelo de eventos para várias fontes: estado e ocorrência, adaptadores, Wazuh (com Suricata)
- [x] Fase 4 — Interface web: login, lista e detalhe de tickets; fecho com "real / falso alerta"
- [x] Fase 5 — Políticas B, C e H; recuperação e reabertura de tickets
- [x] Fase 6 — Sonda própria (HTTP, tempo de resposta, conteúdo, porta TCP, certificado) e laboratório de testes
- [x] Fase 7 — Recomendação de política por serviço (repetição do histórico + fechos)

Até 30/12:

- [x] Fase 8a — Integração com Prometheus/Alertmanager (CPU, memória, disco)
- [x] Fase 8b — Importação CSV de histórico e comparação global de políticas
- [x] Fase 9 — Passagem de turno, resumo de resolução e sugestões de runbook
- [ ] Fase 10 — Severidade que sobe com o tempo
- [ ] Fase 11 — Dashboard Grafana
- [ ] Fase 12 — Gestão de utilizadores
- [ ] Fase 13 — Testes, segurança e documentação

## Como correr

Requisitos: Docker Desktop (ou Docker Engine com o plugin Compose).

```
docker compose up -d --build
```

- Aplicação: http://localhost:8080 — utilizadores de demonstração **ines** e **sara**, password **Turno-2026**
  (mudar em `DEMO_PASSWORD` no `.env` antes do primeiro arranque)
- Verificação de saúde: http://localhost:8080/saude

- Documentação da API: http://localhost:8080/docs
- Laboratório de testes (só neste computador): http://localhost:9000/estado

Para parar: `docker compose down` (os dados ficam no volume `dados-bd`).

Para mudar a porta ou a password da base de dados, copie `.env.example` para `.env` e altere os valores
antes do primeiro arranque.

## Como um alerta vira ticket

Cada evento recebido passa pelo motor de decisão (`app/motor.py`), que faz duas perguntas:

1. **Já existe um ticket aberto para este serviço e esta chave?** Se sim, o evento é anexado a esse ticket.
2. **Se não, deve abrir-se um ticket?**
   - eventos de **estado**: a política recebe as últimas 5 verificações do serviço
     (`app/politicas.py`) e devolve a decisão e o motivo;
   - **ocorrências**: severidade alta ou crítica abre logo; as outras só quando houver
     5 iguais (mesma chave) em 10 minutos.

A resposta da API diz sempre o que foi decidido e porquê (`decisao.acao` e `decisao.motivo`).

Não há tickets duplicados, por duas razões:

- a base de dados só aceita **um ticket não fechado por serviço e chave** (índice único parcial);
- o serviço é bloqueado (`SELECT ... FOR UPDATE`) enquanto o evento é decidido, por isso
  dois alertas que chegam ao mesmo tempo são tratados um de cada vez
  (testado com 20 alertas em paralelo: 1 ticket, 20 eventos anexados).

### Políticas (eventos de estado)

Cada serviço tem a sua política (por omissão **H**). As políticas são funções sem base de dados
(`app/politicas.py`): com os mesmos dados dão sempre a mesma resposta.

| Política | Abre ticket quando… | Bom para |
|----------|---------------------|----------|
| **A** | a última verificação falhou | serviços críticos: reage logo, mas abre mais falsos alertas |
| **B** | há 3 falhas seguidas | serviços pouco importantes ou muito instáveis: ignora falhas soltas |
| **C** | há 2 falhas nas últimas 5 (e a última é falha) | meio-termo: apanha serviços que falham de forma intermitente |
| **H** | conforme a criticidade: crítico → A, normal → C, baixo → B | ponto de partida razoável para todos |

A política e a criticidade de um serviço mudam-se com `PATCH /api/servicos/{nome}`.

### Recuperação e reabertura

- Um ticket de estado com **3 verificações "ok" seguidas** passa a **recuperado**. Não fecha sozinho:
  continua à espera que uma pessoa o feche e o classifique (real / falso alerta).
- Se um ticket recuperado **voltar a falhar**, é **reaberto** (não se cria outro) e conta-se a reabertura.
- Depois de fechado, uma nova falha segue a política e pode abrir um ticket novo.
- Os eventos que a política analisou para abrir o ticket ficam no histórico desse ticket.

## Páginas web e fecho dos tickets

Os técnicos entram em http://localhost:8080 e veem o painel (tickets abertos, serviços, últimos eventos),
a lista de tickets (abertos / fechados / todos) e o detalhe de cada ticket com os eventos anexados.

Para **fechar** um ticket é obrigatório indicar:

- se era um **problema real** ou um **falso alerta**;
- um **resumo** do que foi feito.

Fica registado quem fechou e quando. A classificação é a base da recomendação por serviço (ver "O que a torna diferente"):
é assim que a app aprende que alertas de cada serviço costumam ser falsos.

Segurança das páginas:

- passwords guardadas com PBKDF2-SHA256 (310 000 iterações, salt por utilizador), nunca em texto;
- mensagem de erro de login igual para utilizador inexistente e password errada;
- sessão num cookie assinado com a `SECRET_KEY` (HttpOnly, SameSite=Lax, 8 horas);
- todos os formulários com token CSRF;
- todo o texto vindo de fora (nomes, detalhes dos alertas) é escapado pelo Jinja2 (sem XSS);
- dois técnicos a fechar o mesmo ticket ao mesmo tempo: só o primeiro fecho conta.

## Cenário de demonstração

Para mostrar a recomendação sem esperar horas por histórico, há um cenário com dados **fictícios**:

```
docker compose exec app python exemplos/cenario_demo.py
```

Cria o serviço `demo-crm` (normal, política H → C) e passa pelo motor cerca de 20 minutos de verificações
(com horas no passado): 5 falhas aos pares e uma avaria de 3 minutos. Cada ticket é fechado quando recupera
por um técnico fictício (`tecnico-demo`): as falhas aos pares como falso alerta, a avaria como problema real.
Na página Recomendações aparece a sugestão de mudar o `demo-crm` para a política B (menos 5 falsos alertas,
nenhum problema real perdido, 15 s mais tarde a detetar). Só corre uma vez por base de dados.

## Passagem de turno, notas, runbooks e relatório

- **Responsável e notas.** Em cada ticket por fechar, um técnico pode **assumi-lo** e acrescentar **notas**
  (o que viu, o que tentou); uma nota pode ser marcada como **passagem de turno**.
- **Passagem de turno** (página própria): resumo das últimas 8 horas e todos os tickets por fechar, com
  responsável e última nota, e um campo para deixar a nota ao próximo turno.
- **Sugestões no ticket**, sem IA (regras simples, sempre a mesma resposta):
  - **runbooks** da equipa cujo padrão encaixa no serviço e na chave do ticket (`*` e `?`; os mais
    específicos primeiro). Vêm 5 runbooks genéricos de exemplo (certificado, disco, serviço web,
    porta de base de dados, scan do Suricata), que se editam na página **Runbooks**;
  - **da última vez**: os tickets iguais (mesmo serviço e chave) já resolvidos, com o que se fez.
- **Relatório do incidente**: texto montado a partir dos dados do ticket (abertura e motivo, eventos,
  responsável, recuperação, notas, fecho e resolução), pronto a copiar.
- Depois de fechado, o ticket não aceita mais notas (o registo fica como estava).

## Sonda e laboratório de testes

A **sonda** (contentor `sonda`, `app/sonda.py`) verifica os serviços **de fora**, como um utilizador os veria,
sem instalar nada nos servidores. Cada resultado é um evento ok/falha (fonte `sonda`) que passa pelo motor
e pela política do serviço. A chave do evento é o tipo de verificação, por isso um serviço pode ter um ticket
de HTTP e outro de certificado ao mesmo tempo.

| Tipo | O que verifica | Falha quando… |
|------|----------------|---------------|
| `http` | um URL http/https | não responde, responde 4xx/5xx, demora mais que `limite_ms`, ou não tem o `texto_esperado` |
| `tcp` | `host:porta` (ex.: base de dados, SSH, SMTP) | a porta não aceita ligações |
| `tls` | o certificado de `host:porta` | é inválido ou expira em menos de `dias_aviso` dias |

O que a sonda **não** vê: CPU, memória, disco, processos. Isso precisa de um agente no servidor
(ex.: Prometheus node_exporter, Zabbix, Wazuh), que envia os alertas para a API (ver Prometheus, abaixo).

O **laboratório** (contentor `lab`, `app/lab.py`) tem serviços falsos que falham de propósito, para a
demonstração ser controlada e não depender da internet. Na primeira vez, a sonda cria estes serviços e
verificações (com `SONDA_LAB=1`, verificação a cada 15 s):

| Serviço | Criticidade | Comportamento |
|---------|-------------|---------------|
| `lab-site` | crítico | responde bem até alguém o deitar abaixo → **problema real** |
| `lab-base-dados` | crítico | porta TCP 9001, idem |
| `lab-api-instavel` | normal | falha ~15 % das vezes e recupera sozinho → **falsos alertas** |
| `lab-relatorios` | baixo | ~30 % das respostas demoram 2,5 s (limite 2 s) → lentidão |
| `lab-loja` | normal | responde 200, mas 2 em cada 12 vezes com uma página de erro → só a verificação de conteúdo apanha |
| `lab-certificado` | normal | certificado que expira em 10 dias (aviso a 14) → ticket de certificado |
| `lab-estavel` | baixo | responde sempre bem → nunca deve abrir ticket |

As falhas "aleatórias" usam uma semente fixa: cada arranque do laboratório repete a mesma sequência.

Controlar o laboratório na demonstração (PowerShell 7, neste computador):

```powershell
# Deitar abaixo o site e a "base de dados" (porta 9001)
Invoke-RestMethod "http://localhost:9000/controlo/site?estado=baixo"
Invoke-RestMethod "http://localhost:9000/controlo/bd?estado=baixo"

# Voltar a levantar (com 3 verificações ok seguidas, os tickets passam a "recuperado")
Invoke-RestMethod "http://localhost:9000/controlo/site?estado=cima"
Invoke-RestMethod "http://localhost:9000/controlo/bd?estado=cima"
```

As verificações e o último resultado de cada uma estão na página **Verificações**.

## Fontes de alertas

Cada fonte tem um **adaptador** (`app/adaptadores/`) que traduz o formato dela para um formato interno
único (`app/modelo.py`). O motor nunca sabe de onde veio o evento: juntar uma fonte nova é escrever
um adaptador, sem mexer no motor.

Há dois tipos de evento:

| Tipo | Exemplos | Quando abre ticket | Recuperação |
|------|----------|--------------------|-------------|
| **estado** (ok / falha) | sonda, API genérica, Prometheus/Alertmanager | a política do serviço decide (A, B, C ou H) | sim: 3 "ok" seguidos |
| **ocorrência** | Wazuh, Suricata (via Wazuh) | severidade alta/crítica: logo; senão, 5 iguais em 10 min | não: fecha sempre uma pessoa |

Todos os eventos têm: fonte, severidade (baixa / média / alta / crítica), chave de agrupamento
(o que junta eventos no mesmo ticket), id na fonte (para não contar o mesmo alerta duas vezes)
e o alerta original guardado em JSON.

Fontes disponíveis:

- **Sonda** — verificações `http`, `tcp` e `tls` (eventos de estado), configuradas em `/api/verificacoes`.
- **API genérica** — `POST /api/eventos` (eventos de estado).
- **Wazuh** — `POST /api/integracoes/wazuh` (ocorrências). O agente do Wazuh passa a ser um serviço
  (criado automaticamente). Nível do Wazuh → severidade: 0–6 baixa, 7–9 média, 10–12 alta, 13–15 crítica.
  Para alertas do Suricata (regra 86601), a chave é a assinatura + IP de origem; para os outros,
  a regra + IP de origem (se existir).

- **Prometheus / Alertmanager** — `POST /api/integracoes/alertmanager` (eventos de estado). Cada alerta:
  serviço = `instance` sem a porta, chave = `alertname`, `firing` = falha, `resolved` = ok **definitivo**
  (o ticket recupera logo, sem esperar 3 ok), `severity` critical/high/warning/info → crítica/alta/média/baixa.
  As repetições do mesmo alerta não contam como falhas novas. Os servidores são criados automaticamente
  com a política A (o alerta já vem confirmado pela regra do Prometheus).

### Exemplo: Prometheus com node_exporter (CPU, memória, disco)

O **node_exporter** é o agente do Prometheus: instala-se no servidor e mede CPU, memória, disco e rede.
O **Prometheus** recolhe essas métricas e avalia regras de alerta (`prometheus/regras.yml`: servidor sem
métricas, CPU > 90 %, memória > 90 %, disco > 90 %). O **Alertmanager** envia os alertas para a Central de
Incidentes com `Authorization: Bearer <API_KEY>` (`prometheus/alertmanager.yml`).

Há um perfil **opcional** do Docker Compose com os três (binários oficiais do GitHub, verificados por SHA-256):

```
docker compose --profile prometheus up -d --build
```

- Prometheus: http://localhost:9090 · Alertmanager: http://localhost:9093 (só neste computador)
- O "servidor" chama-se `srv-lab`. Para a demonstração há uma métrica controlada à mão
  (`lab_disco_usado_percent`, regra `DiscoQuaseCheioLaboratorio`, alerta acima de 90):

```powershell
# Disco do laboratório a 95 %: em ~30 s aparece o ticket "srv-lab em falha (DiscoQuaseCheioLaboratorio)"
docker compose --profile prometheus exec node-exporter sh -c "echo 'lab_disco_usado_percent 95' > /textfile/lab.prom"

# Voltar a 40 %: o Alertmanager envia "resolved" e o ticket passa a recuperado em ~30 s
docker compose --profile prometheus exec node-exporter sh -c "echo 'lab_disco_usado_percent 40' > /textfile/lab.prom"
```

Testado de ponta a ponta com Prometheus 3.5.0, Alertmanager 0.28.1 e node_exporter 1.9.1.
Para ligar um servidor real, instala-se lá o node_exporter e acrescenta-se o seu endereço em
`prometheus/prometheus.yml` (`scrape_configs`).

### Exemplo: Wazuh com agentes e Suricata

O Suricata (IDS de rede) escreve os alertas no `eve.json`; o agente Wazuh lê esse ficheiro;
o Wazuh gera um alerta (regra 86601, nível 3) e envia-o para a Central de Incidentes.
Como o nível 3 é severidade baixa, um alerta isolado só fica registado; 5 iguais (mesma assinatura e
mesmo IP de origem) em 10 minutos abrem um ticket.

O ficheiro `app/exemplos/wazuh_suricata_alerta.json` é um alerta fictício no formato do Wazuh 4.x.

Ligação do Wazuh à Central de Incidentes, usando a integração `shuffle` que já vem com o Wazuh
(envia cada alerta por webhook). No `ossec.conf` do Wazuh manager:

```xml
<integration>
  <name>shuffle</name>
  <hook_url>http://ENDERECO-DA-CENTRAL:8080/api/integracoes/wazuh?chave=A-SUA-API_KEY</hook_url>
  <level>3</level>
  <alert_format>json</alert_format>
</integration>
```

A integração `shuffle` não deixa pôr cabeçalhos, por isso a chave vai no URL (`?chave=`);
os logs da aplicação mostram `chave=***` em vez do valor.

O que foi testado: o script oficial `integrations/shuffle.py` do Wazuh 4.14.11, a correr com um
alerta deste formato, entregou-o à Central de Incidentes sem alterações. O Wazuh manager completo
(a chamar o script automaticamente) não foi testado neste projeto.

## Experimentar a API

A API pede o cabeçalho `X-API-Key` (por omissão `chave-lab-2026`, ver `.env.example`):
para enviar eventos, sempre; para ler (GET), a chave ou uma sessão iniciada nas páginas web.

Pelo browser: abrir http://localhost:8080/docs, clicar em **Authorize**, pôr a chave e usar **Try it out**.

Pelo PowerShell 7 (`pwsh`, o terminal do VS Code), um comando de cada vez:

```powershell
$h = @{ "X-API-Key" = "chave-lab-2026" }

# Registar um serviço
Invoke-RestMethod -Method Post http://localhost:8080/api/servicos -Headers $h -ContentType "application/json" -Body '{"nome":"site-loja","criticidade":"critico"}' | ConvertTo-Json

# Enviar um evento de falha (a resposta mostra a decisão do motor)
Invoke-RestMethod -Method Post http://localhost:8080/api/eventos -Headers $h -ContentType "application/json" -Body '{"servico":"site-loja","estado":"falha","detalhe":"HTTP 503"}' | ConvertTo-Json

# Ver os tickets ativos (abertos e recuperados)
Invoke-RestMethod "http://localhost:8080/api/tickets?estado=ativo" -Headers $h | ConvertTo-Json

# Enviar o alerta de exemplo do Wazuh/Suricata (na pasta do projeto).
# A 1.ª vez fica "registado"; repetir o mesmo ficheiro dá "repetido" (é o mesmo alerta).
Invoke-RestMethod -Method Post http://localhost:8080/api/integracoes/wazuh -Headers $h -ContentType "application/json" -InFile app/exemplos/wazuh_suricata_alerta.json | ConvertTo-Json
```

| Rota | Método | O que faz |
|------|--------|-----------|
| `/login`, `/`, `/tickets`, `/tickets/{id}` | — | Páginas web (login, painel, lista e detalhe de tickets, fecho) |
| `/api/servicos` | POST | Regista um serviço (`nome`, `criticidade`: critico / normal / baixo, `politica`: A / B / C / H) |
| `/api/servicos/{nome}` | PATCH | Muda a `criticidade` e/ou a `politica` (A / B / C / H) |
| `/api/servicos` | GET | Lista os serviços com o último estado |
| `/api/eventos` | POST | Recebe um evento (`servico`, `estado`: ok / falha, `detalhe`) |
| `/api/eventos` | GET | Últimos eventos (`?servico=...&limite=...`) |
| `/api/verificacoes` | POST | Nova verificação da sonda (`servico`, `tipo`: http / tcp / tls, `alvo`, `intervalo_s`, `limite_ms`, `texto_esperado`, `dias_aviso`) |
| `/api/verificacoes` | GET | Verificações e último resultado de cada uma |
| `/api/verificacoes/{id}` | PATCH / DELETE | Ligar/desligar (`{"ativa": false}`) ou apagar uma verificação |
| `/api/integracoes/alertmanager` | POST | Recebe os alertas do Alertmanager (webhook "version 4") |
| `/api/integracoes/wazuh` | POST | Recebe um alerta do Wazuh (direto ou no formato da integração `shuffle`) |
| `/passagem` | — | Página: passagem de turno |
| `/runbooks` | — | Páginas: lista, criar, editar e apagar runbooks |
| `/recomendacoes` | — | Página: análise por serviço, aprovar / rejeitar sugestões, decisões |
| `/api/recomendacoes` | GET | A mesma análise em JSON, com a comparação global (`?dias=1`, `7`, `30` ou `90`) |
| `/importar` | — | Página: importar histórico CSV |
| `/api/importar` | POST | Importa histórico CSV (campo `ficheiro`, multipart) |
| `/api/tickets` | GET | Lista os tickets (`?estado=ativo`, `aberto`, `recuperado` ou `fechado`) |
| `/api/tickets/{id}` | GET | Um ticket com os eventos anexados e as notas |
| `/saude` | GET | Verifica a aplicação e a base de dados |

## Estrutura

```
docker-compose.yml   serviços: db (PostgreSQL 16), app (FastAPI), sonda e lab
app/Dockerfile       imagem da aplicação
app/main.py          arranque, chave da API e rotas da API
app/paginas.py       páginas web (login, painel, tickets, fecho)
app/autenticacao.py  utilizadores, passwords, sessão e CSRF
app/consultas.py     consultas partilhadas pela API e pelas páginas
app/templates/       modelos HTML (Jinja2)
app/static/          estilo e Swagger UI
app/bd.py            ligação à base de dados, criação e atualização das tabelas
app/modelo.py        formato interno único dos eventos
app/adaptadores/     um adaptador por fonte (generico.py, wazuh.py, alertmanager.py)
app/ingestao.py      entrada de todos os eventos (grava e chama o motor)
app/motor.py         motor de decisão: eventos de estado e ocorrências
app/politicas.py     políticas de alerta A, B, C e H
app/recomendacao.py  recomendação: episódios, rótulos, repetição do histórico, sugestão (sem base de dados)
app/analise.py       liga a recomendação aos dados de cada serviço; comparação global; aprovar / rejeitar
app/importacao.py    importação de histórico CSV (validação, tudo-ou-nada, sem duplicados)
app/runbooks.py      runbooks: padrões, sugestão por ticket, exemplos
app/relatorio.py     relatório automático de um incidente
app/verificacoes.py  verificações da sonda: http, tcp, tls
app/sonda.py         sonda (contentor próprio): corre as verificações e envia os resultados ao motor
app/lab.py           laboratório de testes (contentor próprio): serviços que falham de propósito
app/tests/           testes automáticos (pytest)
prometheus/          perfil opcional: Prometheus, Alertmanager, node_exporter e as regras de alerta
app/exemplos/        alerta de exemplo do Wazuh com Suricata; gerador de histórico fictício (CSV)
```

## Testes automáticos

Com a aplicação a correr:

```
docker compose exec app python -m pytest
```

## Registo de utilização de IA

_(a preencher)_
