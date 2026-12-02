"""Testes da recomendação com históricos sintéticos (sem base de dados)."""

from datetime import datetime, timedelta, timezone

from recomendacao import avaliar, dividir_episodios, rotular, sugerir

T0 = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)


def historico(sequencia, passo_s=15, tickets=None):
    """'..F..' -> eventos de 15 em 15 s ('.' = ok, 'F' = falha). tickets: {índice: ticket_id}."""
    tickets = tickets or {}
    return [{"estado": "falha" if c == "F" else "ok", "quando": T0 + timedelta(seconds=i * passo_s),
             "ticket_id": tickets.get(i)} for i, c in enumerate(sequencia)]


def test_episodios_acabam_com_3_ok():
    eps = dividir_episodios(historico("..F.F...F..F"))
    assert [(e.inicio, e.falhas, e.em_curso) for e in eps] == [(2, 2, False), (8, 2, True)]


def test_rotulo_automatico_pela_duracao():
    ev = historico("F..." + "F" * 10 + "...")          # blip curto; depois 10 falhas (~2,25 min)
    eps = rotular(dividir_episodios(ev), ev, {})
    assert [(e.rotulo, e.origem_rotulo) for e in eps] == [("falso", "automatico"), ("real", "automatico")]


def test_rotulo_do_tecnico_tem_prioridade():
    ev = historico("F" * 12 + "...", tickets={0: 7})     # longo, mas o técnico disse "falso alerta"
    eps = rotular(dividir_episodios(ev), ev, {7: "falso_alerta"})
    assert (eps[0].rotulo, eps[0].origem_rotulo) == ("falso", "tecnico")


def servico_instavel():
    # 6 falhas soltas (falsos alertas) + 1 avaria a sério de 12 verificações (3 min).
    seq = "....F......F.....F......F.....F......F....." + "F" * 12 + "....."
    return historico(seq)


def test_simulacao_instavel():
    _, r = avaliar(servico_instavel(), {}, "normal")
    assert (r["A"].falsos, r["A"].reais_detetados, r["A"].reais_perdidos) == (6, 1, 0)
    assert (r["B"].falsos, r["B"].reais_detetados, r["B"].reais_perdidos) == (0, 1, 0)
    assert r["A"].atraso_medio_s == 0 and r["B"].atraso_medio_s == 30      # B espera 3 falhas (2 x 15 s)


def test_sugere_c_para_falhas_soltas():
    # Falhas soltas: C (2 em 5) e B (3 seguidas) não abrem nenhum falso; C deteta a avaria mais cedo.
    eps, r = avaliar(servico_instavel(), {}, "normal")
    assert (r["C"].falsos, r["C"].atraso_medio_s) == (0, 15)
    politica, motivo = sugerir(r, "A", "normal", n_episodios=len(eps), n_classificados=2)
    assert politica == "C" and "menos 6 falso(s) alerta(s)" in motivo and "15 s mais tarde" in motivo


def test_sugere_b_para_falhas_aos_pares():
    # Falhas aos pares (F.F) enganam a política C; só a B (3 seguidas) as ignora.
    seq = "....F.F......F.F......F.F......F.F......F.F......" + "F" * 12 + "....."
    ev = historico(seq)
    eps, r = avaliar(ev, {}, "normal")
    assert (r["A"].falsos, r["C"].falsos, r["B"].falsos) == (5, 5, 0)
    politica, motivo = sugerir(r, "C", "normal", n_episodios=len(eps), n_classificados=2)
    assert politica == "B" and "menos 5 falso(s) alerta(s)" in motivo


def test_nunca_sugere_politica_que_perde_problemas_reais():
    # Avaria real curta de 2 falhas, classificada pelo técnico: B (3 seguidas) perdê-la-ia.
    seq = "....F......F......F......F......FF....."
    ev = historico(seq, tickets={32: 9, 33: 9})
    eps, r = avaliar(ev, {9: "real"}, "normal")
    assert r["B"].reais_perdidos == 1
    politica, _ = sugerir(r, "A", "normal", n_episodios=len(eps), n_classificados=2)
    assert politica != "B"


def test_sem_dados_suficientes_nao_sugere():
    eps, r = avaliar(servico_instavel(), {}, "normal")
    politica, motivo = sugerir(r, "A", "normal", n_episodios=len(eps), n_classificados=1)
    assert politica is None and "dados suficientes" in motivo


def test_mantem_a_atual_quando_ja_e_a_melhor():
    eps, r = avaliar(servico_instavel(), {}, "normal")
    assert sugerir(r, "C", "normal", n_episodios=len(eps), n_classificados=3)[0] is None
    # H num serviço normal já é C: também não sugere
    assert sugerir(r, "H", "normal", n_episodios=len(eps), n_classificados=3)[0] is None


def test_determinista():
    a = avaliar(servico_instavel(), {}, "normal")[1]
    b = avaliar(servico_instavel(), {}, "normal")[1]
    assert {p: x.resumo() for p, x in a.items()} == {p: x.resumo() for p, x in b.items()}


def test_episodio_em_curso_nao_conta_como_perdido():
    # Só 1 falha até agora (ex.: certificado a expirar acabado de detetar): B e C ainda não tiveram tempo.
    _, r = avaliar(historico("....F"), {}, "normal")
    assert r["A"].reais_detetados == 1
    assert r["B"].reais_perdidos == 0 and r["C"].reais_perdidos == 0


def test_ok_definitivo_fecha_o_episodio_logo():
    # Alertmanager: "firing" e depois "resolved" (um só ok, definitivo) 5 minutos depois.
    ev = [{"estado": "falha", "quando": T0}, {"estado": "ok", "quando": T0 + timedelta(minutes=5), "definitivo": True},
          {"estado": "falha", "quando": T0 + timedelta(minutes=9)}, {"estado": "ok", "quando": T0 + timedelta(minutes=9, seconds=40), "definitivo": True}]
    eps = rotular(dividir_episodios(ev), ev, {})
    assert [(e.em_curso, e.duracao_s, e.rotulo) for e in eps] == [(False, 300, "real"), (False, 40, "falso")]


def test_tempo_em_falha_nao_depende_do_intervalo():
    # Verificações de minuto a minuto: falhas aos pares (2 min em falha) são falsas; 3 seguidas (3 min) são reais.
    ev = historico("..F.F......F..F......FFF.....", passo_s=60)
    eps = rotular(dividir_episodios(ev), ev, {})
    assert [(e.duracao_s, e.rotulo) for e in eps] == [(120, "falso"), (120, "falso"), (180, "real")]
