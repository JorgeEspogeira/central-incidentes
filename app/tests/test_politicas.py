from politicas import politica_a


def test_politica_a_abre_a_primeira_falha():
    assert politica_a(["falha", "ok", "ok"])[0] is True


def test_politica_a_nao_abre_se_a_ultima_foi_ok():
    assert politica_a(["ok", "falha", "falha"])[0] is False
    assert politica_a([])[0] is False
