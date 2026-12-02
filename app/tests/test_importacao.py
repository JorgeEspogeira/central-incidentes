import pytest

from importacao import ImportacaoInvalida, ler_csv


def test_csv_valido_com_virgulas_e_bom():
    linhas = ler_csv("﻿quando,servico,estado,detalhe\n2026-12-01T10:00:00Z,crm,ok,\n2026-12-01 11:00:00,crm,FALHA,HTTP 503\n".encode())
    assert [(l["servico"], l["estado"], l["detalhe"]) for l in linhas] == [("crm", "ok", None), ("crm", "falha", "HTTP 503")]
    assert linhas[0]["quando"].isoformat() == "2026-12-01T10:00:00+00:00"
    assert linhas[1]["quando"].utcoffset().total_seconds() == 0        # dezembro: Lisboa = UTC


def test_ponto_e_virgula():
    assert len(ler_csv(b"quando;servico;estado\n2026-12-01T10:00:00Z;crm;ok\n")) == 1


def test_tudo_ou_nada_com_numeros_de_linha():
    with pytest.raises(ImportacaoInvalida) as erro:
        ler_csv(b"quando,servico,estado\n2026-12-01T10:00:00Z,crm,ok\nontem,crm,ok\n2026-12-01T10:02:00Z,crm,talvez\n2999-01-01T00:00:00Z,crm,ok\n")
    assert erro.value.erros == ["linha 3: data/hora inválida «ontem»", "linha 4: estado tem de ser ok ou falha (veio «talvez»)",
                                "linha 5: data/hora no futuro"]


@pytest.mark.parametrize("conteudo", [b"a,b,c\n1,2,3\n", b"quando,servico,estado\n", "x".encode("latin-1") + b"\xe9"])
def test_ficheiros_invalidos(conteudo):
    with pytest.raises(ImportacaoInvalida):
        ler_csv(conteudo)
