"""Testes dos adaptadores e do formato interno (sem base de dados)."""

import json
from pathlib import Path

import pytest

from adaptadores import generico, wazuh
from modelo import EventoNormalizado

EXEMPLO = Path(__file__).resolve().parent.parent / "exemplos" / "wazuh_suricata_alerta.json"


def alerta_suricata():
    return json.loads(EXEMPLO.read_text(encoding="utf-8"))


def test_generico_e_evento_de_estado():
    ev = generico.traduzir(" site-loja ", "falha", "HTTP 503")
    assert (ev.servico, ev.tipo, ev.estado, ev.origem, ev.chave) == ("site-loja", "estado", "falha", "api", "")
    assert ev.severidade is None          # vem da criticidade do serviço


@pytest.mark.parametrize("nivel,esperada", [(0, "baixa"), (3, "baixa"), (6, "baixa"), (7, "media"),
                                            (9, "media"), (10, "alta"), (12, "alta"), (13, "critica"), (15, "critica")])
def test_niveis_do_wazuh(nivel, esperada):
    assert wazuh.severidade_do_nivel(nivel) == esperada


def test_alerta_suricata_via_wazuh():
    ev = wazuh.traduzir(alerta_suricata())
    assert ev.tipo == "ocorrencia" and ev.estado is None and ev.origem == "wazuh"
    assert ev.servico == "web01"                                  # o agente
    assert ev.severidade == "baixa"                               # regra 86601 tem nível 3
    assert ev.chave == "suricata 2009358 | 203.0.113.7"           # assinatura + IP de origem
    assert "ET SCAN Nmap" in ev.detalhe and "203.0.113.7" in ev.detalhe
    assert ev.id_externo == "1764669600.123456"


def test_envelope_da_integracao_shuffle_e_igual_ao_alerta_direto():
    alerta = alerta_suricata()
    envelope = {"severity": 1, "pretext": "WAZUH Alert", "title": alerta["rule"]["description"],
                "rule_id": alerta["rule"]["id"], "id": alerta["id"], "all_fields": alerta}
    assert wazuh.traduzir(envelope) == wazuh.traduzir(alerta)


def test_alerta_sem_ip_agrupa_pela_regra():
    ev = wazuh.traduzir({"id": "1", "rule": {"id": "5710", "level": 5, "description": "sshd: utilizador inexistente"},
                         "agent": {"name": "srv-a"}})
    assert ev.chave == "regra 5710"


@pytest.mark.parametrize("corpo", [{}, {"rule": {"level": "x", "id": "1"}}, {"rule": {"level": 20, "id": "1"}},
                                   {"rule": {"id": "1"}}, ["lista"], {"all_fields": "texto"}])
def test_alertas_invalidos(corpo):
    with pytest.raises(wazuh.AlertaInvalido):
        wazuh.traduzir(corpo)


def test_formato_interno_recusa_combinacoes_impossiveis():
    with pytest.raises(ValueError):
        EventoNormalizado(servico="x", tipo="estado", origem="api")                      # estado sem ok/falha
    with pytest.raises(ValueError):
        EventoNormalizado(servico="x", tipo="ocorrencia", origem="wazuh", estado="ok")    # ocorrência com estado
    with pytest.raises(ValueError):
        EventoNormalizado(servico="x", tipo="estado", origem="api", estado="ok", severidade="enorme")
