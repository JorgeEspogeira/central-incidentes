from datetime import datetime, timedelta, timezone

import pytest

from relatorio import duracao, relatorio
from runbooks import encaixa, sugerir_runbooks, validar


def rb(titulo, servico="*", chave="*", tipo="qualquer"):
    return {"titulo": titulo, "servico_padrao": servico, "chave_padrao": chave, "tipo": tipo}


@pytest.mark.parametrize("padrao,valor,esperado", [("*", "x", True), ("lab-*", "LAB-site", True), ("tls", "http", False),
                                                    ("DiscoQuaseCheio*", "DiscoQuaseCheioLaboratorio", True),
                                                    ("suricata *", "suricata 2009358 | 203.0.113.7", True), ("", "x", True)])
def test_padroes(padrao, valor, esperado):
    assert encaixa(padrao, valor) is esperado


def test_mais_especifico_primeiro_e_filtra_tipo():
    lista = [rb("Genérico"), rb("Certificado", chave="tls"), rb("Certificado do lab", "lab-*", "tls"),
             rb("Só ocorrências", tipo="ocorrencia")]
    assert [r["titulo"] for r in sugerir_runbooks(lista, "lab-certificado", "tls", "estado")] == \
        ["Certificado do lab", "Certificado", "Genérico"]


def test_validacao():
    assert validar(" Título ", "", "", "estado", "Passo 1: fazer.")[1:3] == ("*", "*")
    with pytest.raises(ValueError):
        validar("ab", "*", "*", "estado", "Passo 1: fazer.")
    with pytest.raises(ValueError):
        validar("Título", "*", "*", "outro", "Passo 1: fazer.")


def test_duracao():
    t = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
    assert [duracao(t, t + d) for d in (timedelta(minutes=7), timedelta(minutes=125), timedelta(hours=50))] == \
        ["7 min", "2 h 05 min", "2 d 2 h"]


def test_relatorio_de_ticket_fechado():
    t = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
    ticket = {"id": 7, "titulo": "crm em falha", "servico": "crm", "severidade": "media", "aberto_em": t,
              "motivo": "Política C: 2 falhas", "eventos": [{"estado": "falha", "tipo": "estado"}] * 2,
              "responsavel": "ines", "reaberturas": 1, "recuperado_em": t + timedelta(minutes=12),
              "estado": "fechado", "fechado_em": t + timedelta(minutes=40), "fechado_por": "ines",
              "classificacao": "real", "nota_fecho": "Reiniciado o serviço."}
    notas = [{"tipo": "passagem", "autor": "sara", "criada_em": t + timedelta(minutes=30), "texto": "Fica para a Inês."}]
    texto = relatorio(ticket, notas)
    assert "Aberto: 01/12/2026 10:00" in texto and "em falha durante 12 min" in texto
    assert "Passagem de turno (sara, 01/12/2026 10:30): Fica para a Inês." in texto
    assert "como problema real (tempo total 40 min)" in texto and texto.endswith("Resolução: Reiniciado o serviço.")
