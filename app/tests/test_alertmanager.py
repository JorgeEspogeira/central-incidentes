import pytest

from adaptadores import alertmanager


def pedido(*alertas):
    return {"version": "4", "status": "firing", "alerts": list(alertas)}


def alerta(estado="firing", **labels):
    labels = {"alertname": "DiscoQuaseCheio", "instance": "srv-web:9100", "severity": "critical", **labels}
    return {"status": estado, "labels": labels, "annotations": {"summary": "Disco / acima de 90 %"},
            "startsAt": "2026-12-02T10:00:00Z", "fingerprint": "abc123"}


def test_firing_e_falha_de_estado():
    ev = alertmanager.traduzir(pedido(alerta()))[0]
    assert (ev.servico, ev.tipo, ev.estado, ev.chave, ev.severidade, ev.definitivo, ev.origem) == \
        ("srv-web", "estado", "falha", "DiscoQuaseCheio", "critica", False, "alertmanager")


def test_resolved_e_ok_definitivo():
    ev = alertmanager.traduzir(pedido(alerta("resolved")))[0]
    assert ev.estado == "ok" and ev.definitivo and ev.detalhe.startswith("resolvido:")


def test_repeticao_tem_o_mesmo_id_e_resolucao_outro():
    a, b, c = (alertmanager.traduzir(pedido(x))[0].id_externo for x in (alerta(), alerta(), alerta("resolved")))
    assert a == b and a != c


@pytest.mark.parametrize("labels,servico", [({"instance": "10.0.0.5:9100"}, "10.0.0.5"), ({"instance": "[::1]:9100"}, "::1"),
                                            ({"instance": "srv-db"}, "srv-db"), ({"instance": "", "job": "node"}, "node")])
def test_servico_a_partir_da_instancia(labels, servico):
    assert alertmanager.traduzir(pedido(alerta(**labels)))[0].servico == servico


def test_severidade_desconhecida_usa_a_criticidade_do_servico():
    assert alertmanager.traduzir(pedido(alerta(severity="whatever")))[0].severidade is None


@pytest.mark.parametrize("corpo", [{}, {"alerts": "x"}, pedido({"status": "firing", "labels": {}}),
                                   pedido({"status": "talvez", "labels": {"alertname": "X"}}), pedido("texto")])
def test_pedidos_invalidos(corpo):
    with pytest.raises(alertmanager.PedidoInvalido):
        alertmanager.traduzir(corpo)
