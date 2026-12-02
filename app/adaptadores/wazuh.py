"""Adaptador do Wazuh.

Aceita os dois formatos em que um alerta do Wazuh pode chegar:
  * o alerta tal como está no alerts.json do Wazuh;
  * o envelope enviado pela integração oficial "shuffle" do Wazuh
    ({"severity", "title", "rule_id", "id", "all_fields": <alerta>}), que permite ligar o Wazuh
    à Central de Incidentes sem escrever nenhum script.

Exemplo do caso Wazuh + Suricata: o Suricata escreve no eve.json, o agente Wazuh lê esse ficheiro
e o Wazuh gera um alerta com a regra 86601 ("Suricata: Alert - <assinatura>").
"""

from modelo import EventoNormalizado


class AlertaInvalido(ValueError):
    """O conteúdo recebido não é um alerta do Wazuh que se consiga interpretar."""


def severidade_do_nivel(nivel: int) -> str:
    """Converte o nível do Wazuh (0 a 15) para a severidade comum da aplicação."""
    if nivel >= 13:
        return "critica"
    if nivel >= 10:
        return "alta"
    if nivel >= 7:
        return "media"
    return "baixa"


def traduzir(corpo: dict) -> EventoNormalizado:
    if not isinstance(corpo, dict):
        raise AlertaInvalido("O alerta tem de ser um objeto JSON.")
    alerta = corpo.get("all_fields", corpo)     # envelope da integração "shuffle" ou alerta direto
    if not isinstance(alerta, dict):
        raise AlertaInvalido("Campo all_fields inválido.")

    regra = alerta.get("rule") or {}
    agente = alerta.get("agent") or {}
    dados = alerta.get("data") or {}
    try:
        nivel = int(regra["level"])
        regra_id = str(regra["id"])
    except (KeyError, TypeError, ValueError):
        raise AlertaInvalido("Faltam rule.level ou rule.id, ou não são válidos.")
    if not 0 <= nivel <= 15:
        raise AlertaInvalido("rule.level tem de estar entre 0 e 15.")

    # O serviço é o agente que gerou o alerta (ou o próprio servidor Wazuh, se não houver agente).
    servico = agente.get("name") or (alerta.get("manager") or {}).get("name") or "wazuh"

    # Chave de agrupamento: regra + IP de origem do ataque (quando existe).
    # Para o Suricata, a assinatura identifica melhor o alerta do que a regra 86601 (que é sempre a mesma).
    ip_origem = dados.get("src_ip") or dados.get("srcip")
    alerta_ids = dados.get("alert") if isinstance(dados.get("alert"), dict) else {}
    if alerta_ids.get("signature_id"):
        identificador = f"suricata {alerta_ids['signature_id']}"
    else:
        identificador = f"regra {regra_id}"
    chave = f"{identificador} | {ip_origem}" if ip_origem else identificador

    detalhe = regra.get("description") or "Alerta do Wazuh"
    if ip_origem:
        detalhe = f"{detalhe} (origem {ip_origem})"

    return EventoNormalizado(
        servico=str(servico)[:100],
        tipo="ocorrencia",
        origem="wazuh",
        severidade=severidade_do_nivel(nivel),
        chave=chave[:200],
        detalhe=detalhe[:500],
        id_externo=str(alerta["id"]) if alerta.get("id") else None,
        dados=alerta,
    )
