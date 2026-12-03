"""Testes das políticas (listas do estado mais recente para o mais antigo)."""

import pytest

from politicas import politica_a, politica_b, politica_c, politica_h

F, O = "falha", "ok"


@pytest.mark.parametrize("estados,abre", [([F], True), ([F, O, O], True), ([O, F, F], False), ([], False)])
def test_politica_a(estados, abre):
    assert politica_a(estados)[0] is abre


@pytest.mark.parametrize("estados,abre", [
    ([F, F, F], True), ([F, F, F, O], True), ([F, F], False), ([F, F, O, F], False), ([O, F, F, F], False)])
def test_politica_b_precisa_de_3_seguidas(estados, abre):
    assert politica_b(estados)[0] is abre


@pytest.mark.parametrize("estados,abre", [
    ([F, O, F], True),            # 2 falhas em 3
    ([F, O, O, O, F], True),      # 2 falhas em 5
    ([F, O, O, O, O, F], False),  # a 2.ª falha já está fora da janela de 5
    ([F], False),                 # só 1 falha
    ([O, F, F], False),           # a última foi ok: não abre
])
def test_politica_c(estados, abre):
    assert politica_c(estados)[0] is abre


def test_politica_h_segue_a_criticidade():
    assert politica_h([F], "critico")[0] is True          # crítico usa A
    assert politica_h([F], "normal")[0] is False          # normal usa C (precisa de 2)
    assert politica_h([F, O, F], "normal")[0] is True
    assert politica_h([F, F], "baixo")[0] is False        # baixo usa B (precisa de 3)
    assert politica_h([F, F, F], "baixo")[0] is True
    assert "serviço crítico → A" in politica_h([F], "critico")[1]


def test_mesmos_dados_mesma_resposta():
    # Determinismo: é isto que permite repetir o histórico e comparar políticas.
    assert all(politica_c([F, O, F]) == politica_c([F, O, F]) for _ in range(100))
