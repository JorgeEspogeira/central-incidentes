"""Adaptador do Alertmanager (Prometheus).

O Prometheus avalia regras de alerta (ex.: "disco acima de 90 % durante 5 minutos") sobre as métricas
recolhidas pelos agentes (ex.: node_exporter: CPU, memória, disco). Quando um alerta dispara ou fica
resolvido, o Alertmanager envia-o por webhook (formato "version 4"):

    {"version": "4", "status": "firing", "alerts": [
        {"status": "firing", "labels": {"alertname": "DiscoQuaseCheio", "instance": "srv-web:9100",
         "severity": "critical"}, "annotations": {"summary": "..."}, "startsAt": "...", "fingerprint": "..."}]}

Tradução para o formato interno (um evento de ESTADO por alerta):
  * serviço  = label "instance" sem a porta (ex.: "srv-web"); sem "instance", o label "job";
  * chave    = "alertname" (o mesmo servidor pode ter um ticket de disco e outro de CPU);
  * firing   -> "falha";  resolved -> "ok" DEFINITIVO (o ticket recupera logo, sem esperar 3 ok);
  * severity -> critical: crítica, high: alta, warning: média, info: baixa (outros: criticidade do serviço);
  * id na fonte = fingerprint + início + estado: as repetições do mesmo alerta (repeat_interval)
    não contam como falhas novas.
"""

import hashlib
import json

from modelo import EventoNormalizado

SEVERIDADES = {"critical": "critica", "critica": "critica", "page": "critica", "high": "alta", "alta": "alta",
               "warning": "media", "aviso": "media", "media": "media", "info": "baixa", "low": "baixa",
               "baixa": "baixa"}
MAX_ALERTAS = 1000


class PedidoInvalido(ValueError):
    pass


def servico_da_instancia(labels: dict) -> str:
    instancia = (labels.get("instance") or "").strip()
    if instancia.startswith("["):                       # [::1]:9100
        instancia = instancia[1:].split("]")[0]
    elif instancia.count(":") == 1 and instancia.rsplit(":", 1)[1].isdigit():
        instancia = instancia.rsplit(":", 1)[0]          # srv-web:9100 -> srv-web
    return (instancia or labels.get("job") or "prometheus")[:100]


def traduzir(corpo: dict) -> list:
    if not isinstance(corpo, dict) or not isinstance(corpo.get("alerts"), list):
        raise PedidoInvalido("Formato do Alertmanager esperado: um objeto com a lista 'alerts'.")
    if len(corpo["alerts"]) > MAX_ALERTAS:
        raise PedidoInvalido(f"Demasiados alertas num só pedido (máximo {MAX_ALERTAS}).")
    eventos = []
    for alerta in corpo["alerts"]:
        if not isinstance(alerta, dict):
            raise PedidoInvalido("Cada alerta tem de ser um objeto.")
        labels = alerta.get("labels") or {}
        anotacoes = alerta.get("annotations") or {}
        nome = labels.get("alertname")
        estado = alerta.get("status")
        if not nome or estado not in ("firing", "resolved"):
            raise PedidoInvalido("Cada alerta precisa de labels.alertname e status firing/resolved.")
        impressao = alerta.get("fingerprint") or hashlib.sha256(
            json.dumps(labels, sort_keys=True).encode()).hexdigest()[:16]
        resumo = anotacoes.get("summary") or anotacoes.get("description") or nome
        eventos.append(EventoNormalizado(
            servico=servico_da_instancia(labels),
            tipo="estado",
            origem="alertmanager",
            estado="falha" if estado == "firing" else "ok",
            definitivo=(estado == "resolved"),
            severidade=SEVERIDADES.get(str(labels.get("severity", "")).lower()) if estado == "firing" else None,
            chave=str(nome)[:200],
            detalhe=(resumo if estado == "firing" else f"resolvido: {resumo}")[:500],
            id_externo=f"{impressao}:{alerta.get('startsAt', '')}:{estado}"[:300],
            dados=alerta,
        ))
    return eventos
