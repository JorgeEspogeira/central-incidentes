from autenticacao import gerar_hash, password_certa


def test_password_certa_e_errada():
    salt, digest = gerar_hash("Turno-2026")
    assert password_certa("Turno-2026", salt, digest)
    assert not password_certa("turno-2026", salt, digest)


def test_salt_diferente_para_a_mesma_password():
    # A mesma password dá hashes diferentes (cada utilizador tem o seu salt).
    assert gerar_hash("igual")[1] != gerar_hash("igual")[1]
