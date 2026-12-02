"""Recomendação de política por serviço — o que torna a Central de Incidentes diferente.

Ideia: o técnico ensina a app ao fechar tickets ("problema real" / "falso alerta"); a app repete o
histórico real de cada serviço com cada política (A, B, C) e mostra o que teria acontecido; se outra
política tivesse dado menos falsos alertas SEM perder nenhum problema real, sugere a mudança.
A mudança só é aplicada quando uma pessoa a aprova.

Tudo aqui são funções sem base de dados: com os mesmos dados dão sempre a mesma resposta.

Passos:
  1. episódios  — o histórico ok/falha é dividido em episódios de falha: um episódio começa numa falha
                  e acaba com 3 verificações ok seguidas, ou com um "ok" definitivo da fonte (ex.: "resolved"
                  do Alertmanager) — a mesma regra da recuperação dos tickets.
  2. rótulos    — cada episódio é "real" ou "falso":
                  * pelo técnico: se algum evento do episódio pertence a um ticket fechado com classificação;
                  * automático (quando não há classificação): esteve no máximo 2 minutos em falha e
                    recuperou sozinho -> falso; mais tempo em falha (ou ainda a falhar) -> real (por prudência).
                    "Tempo em falha" = soma, para cada falha, do tempo até à verificação seguinte; assim a
                    regra não depende do intervalo entre verificações (15 s, 1 min, ou o "resolved" do Alertmanager).
  3. simulação  — para cada política, em que episódios teria aberto ticket e com que atraso.
  4. sugestão   — entre as políticas que perdem menos problemas reais, a que abre menos falsos alertas;
                  em empate, a mais rápida a detetar; em empate, a atual (não mudar sem ganho).
"""

from collections import deque
from dataclasses import dataclass, field

from politicas import JANELA, POLITICAS, H_POR_CRITICIDADE

OKS_PARA_RECUPERAR = 3
FALSO_ATE_S = 120                    # rótulo automático: até 2 minutos em falha e recuperou sozinho -> falso
MIN_EPISODIOS = 5                    # dados mínimos para sugerir uma mudança
MIN_CLASSIFICADOS = 2                # ... dos quais classificados por técnicos (o técnico ensina a app)
CANDIDATAS = ("A", "B", "C")         # H é só uma escolha entre A, B e C conforme a criticidade


@dataclass
class Episodio:
    inicio: int                      # índice do 1.º evento (falha) do episódio
    fim: int                         # índice do último evento (a 3.ª verificação ok, ou o último se em curso)
    em_curso: bool
    falhas: int
    duracao_s: float                 # tempo em falha: soma, por falha, do tempo até à verificação seguinte
    rotulo: str = ""                 # "real" ou "falso"
    origem_rotulo: str = ""          # "tecnico" ou "automatico"


@dataclass
class Resultado:
    politica: str
    tickets: int = 0
    falsos: int = 0                  # tickets que teria aberto em episódios falsos
    reais_detetados: int = 0
    reais_perdidos: int = 0
    atrasos_s: list = field(default_factory=list)

    @property
    def atraso_medio_s(self):
        return round(sum(self.atrasos_s) / len(self.atrasos_s)) if self.atrasos_s else None

    def resumo(self):
        return {"politica": self.politica, "tickets": self.tickets, "falsos": self.falsos,
                "reais_detetados": self.reais_detetados, "reais_perdidos": self.reais_perdidos,
                "atraso_medio_s": self.atraso_medio_s}


def dividir_episodios(eventos):
    """eventos: lista por ordem cronológica de dicts com "estado", "quando" (datetime)
    e, opcional, "definitivo" (ok explícito da fonte)."""
    episodios, atual, oks = [], None, 0
    for i, e in enumerate(eventos):
        if e["estado"] == "falha":
            if atual is None:
                atual = {"inicio": i, "falhas": 0, "ultima_falha": i}
            atual["falhas"] += 1
            atual["ultima_falha"] = i
            oks = 0
        elif atual is not None:
            oks += 1
            if oks == OKS_PARA_RECUPERAR or e.get("definitivo"):
                episodios.append(fechar_episodio(eventos, atual, i, em_curso=False))
                atual, oks = None, 0
    if atual is not None:
        episodios.append(fechar_episodio(eventos, atual, len(eventos) - 1, em_curso=True))
    return episodios


def fechar_episodio(eventos, atual, fim, em_curso):
    duracao = sum((eventos[i + 1]["quando"] - eventos[i]["quando"]).total_seconds()
                  for i in range(atual["inicio"], min(fim, len(eventos) - 1) + 1)
                  if eventos[i]["estado"] == "falha" and i + 1 < len(eventos))
    return Episodio(inicio=atual["inicio"], fim=fim, em_curso=em_curso, falhas=atual["falhas"], duracao_s=duracao)


def rotular(episodios, eventos, classificacao_ticket):
    """classificacao_ticket: {ticket_id: "real" | "falso_alerta"} dos tickets fechados."""
    for ep in episodios:
        do_tecnico = {classificacao_ticket.get(eventos[i].get("ticket_id"))
                      for i in range(ep.inicio, ep.fim + 1)} - {None}
        if do_tecnico:
            ep.rotulo = "real" if "real" in do_tecnico else "falso"
            ep.origem_rotulo = "tecnico"
        elif ep.em_curso or ep.duracao_s > FALSO_ATE_S:
            ep.rotulo, ep.origem_rotulo = "real", "automatico"
        else:
            ep.rotulo, ep.origem_rotulo = "falso", "automatico"
    return episodios


def simular(eventos, episodios, politica, criticidade):
    """Repete o histórico com uma política: em que evento de cada episódio teria aberto o ticket?
    Devolve {índice do episódio: índice do evento de abertura}."""
    funcao = POLITICAS[politica]
    aberturas, recentes = {}, deque(maxlen=JANELA)       # recentes: do mais recente para o mais antigo
    por_indice = {}
    for n, ep in enumerate(episodios):
        for i in range(ep.inicio, ep.fim + 1):
            por_indice[i] = n
    for i, e in enumerate(eventos):
        recentes.appendleft(e["estado"])
        n = por_indice.get(i)
        if n is None or n in aberturas or e["estado"] != "falha":
            continue
        if funcao(list(recentes), criticidade)[0]:
            aberturas[n] = i
    return aberturas


def avaliar(eventos, classificacao_ticket, criticidade):
    """Analisa o histórico de um serviço: episódios e o resultado de cada política candidata."""
    episodios = rotular(dividir_episodios(eventos), eventos, classificacao_ticket)
    resultados = {}
    for politica in CANDIDATAS:
        r = Resultado(politica)
        aberturas = simular(eventos, episodios, politica, criticidade)
        for n, ep in enumerate(episodios):
            if n in aberturas:
                r.tickets += 1
                if ep.rotulo == "falso":
                    r.falsos += 1
                else:
                    r.reais_detetados += 1
                    r.atrasos_s.append((eventos[aberturas[n]]["quando"] - eventos[ep.inicio]["quando"]).total_seconds())
            elif ep.rotulo == "real" and not ep.em_curso:
                # Um episódio ainda a decorrer não conta como "perdido": a política pode ainda vir a abrir.
                r.reais_perdidos += 1
        resultados[politica] = r
    return episodios, resultados


def juntar(resultados_por_chave):
    """Um serviço pode ter vários históricos (ex.: HTTP e certificado); a política é do serviço, por isso somam-se."""
    total = {p: Resultado(p) for p in CANDIDATAS}
    for resultados in resultados_por_chave:
        for p, r in resultados.items():
            t = total[p]
            t.tickets += r.tickets
            t.falsos += r.falsos
            t.reais_detetados += r.reais_detetados
            t.reais_perdidos += r.reais_perdidos
            t.atrasos_s += r.atrasos_s
    return total


def efetiva(politica, criticidade):
    """A política que realmente se aplica (H escolhe conforme a criticidade)."""
    return H_POR_CRITICIDADE.get(criticidade, "C") if politica == "H" else politica


def sugerir(resultados, politica_atual, criticidade, n_episodios, n_classificados):
    """Devolve (politica_sugerida ou None, motivo)."""
    if n_episodios < MIN_EPISODIOS or n_classificados < MIN_CLASSIFICADOS:
        return None, (f"Ainda não há dados suficientes: {n_episodios} de {MIN_EPISODIOS} episódios de falha, "
                      f"{n_classificados} de {MIN_CLASSIFICADOS} classificados por técnicos.")
    atual = efetiva(politica_atual, criticidade)
    menos_perdidos = min(r.reais_perdidos for r in resultados.values())
    seguras = [r for r in resultados.values() if r.reais_perdidos == menos_perdidos]
    # Regra de segurança: só entram políticas que não perdem mais problemas reais do que a melhor possível.
    melhor = min(seguras, key=lambda r: (r.falsos, r.atraso_medio_s if r.atraso_medio_s is not None else 0,
                                         r.politica != atual))
    ra = resultados[atual]
    if melhor.politica == atual:
        return None, f"A política atual ({atual}) já é a melhor para este histórico."
    ganhos = []
    if melhor.reais_perdidos < ra.reais_perdidos:
        ganhos.append(f"perde menos {ra.reais_perdidos - melhor.reais_perdidos} problema(s) real(is)")
    if melhor.falsos < ra.falsos:
        ganhos.append(f"abre menos {ra.falsos - melhor.falsos} falso(s) alerta(s)")
    if not ganhos:
        if (melhor.atraso_medio_s or 0) < (ra.atraso_medio_s or 0):
            ganhos.append(f"deteta os problemas reais {ra.atraso_medio_s - melhor.atraso_medio_s} s mais cedo")
        else:
            return None, f"A política atual ({atual}) já é a melhor para este histórico."
    custo = ""
    if melhor.atraso_medio_s is not None and ra.atraso_medio_s is not None and melhor.atraso_medio_s > ra.atraso_medio_s:
        custo = f"; em troca, deteta os problemas reais {melhor.atraso_medio_s - ra.atraso_medio_s} s mais tarde"
    aviso = (f" Atenção: nenhuma política deteta todos os problemas reais deste histórico "
             f"({menos_perdidos} perdido(s) na melhor).") if menos_perdidos else ""
    return melhor.politica, (f"Com a política {melhor.politica}, este serviço {' e '.join(ganhos)}, "
                             f"sem perder mais problemas reais{custo}.{aviso}")
