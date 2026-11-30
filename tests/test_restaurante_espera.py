"""Tela de espera na emissão fiscal do restaurante: Fechar e Emitir NFC-e avisam que a nota está sendo emitida."""

import uuid
from types import SimpleNamespace


def _botoes(estado, movimento_id=None):
    from mooduo.web import app as _app  # noqa: F401  (o app carrega os roteadores antes; evita import circular)
    from mooduo.web import restaurante_web as RW

    return RW.botoes(SimpleNamespace(id=uuid.uuid4(), estado=estado, movimento_id=movimento_id))


def test_fechar_comanda_avisa_que_emite_a_nfce():
    fechar = [b for b in _botoes("aberta") if b["label"] == "Fechar"][0]
    assert fechar["url"].endswith("/fechar")
    assert "NFC-e" in fechar["emitindo"]


def test_emitir_nfce_avisa_e_so_aparece_com_fatura():
    sem_fatura = _botoes("fechada", None)
    assert not any(b["label"] == "Emitir NFC-e" for b in sem_fatura)
    com_fatura = _botoes("fechada", uuid.uuid4())
    nfce = [b for b in com_fatura if b["label"] == "Emitir NFC-e"][0]
    assert nfce["emitindo"].startswith("Emitindo a NFC-e")


def test_botoes_sem_emissao_nao_pedem_tela_de_espera():
    for b in _botoes("aberta"):
        if b["label"] != "Fechar":
            assert "emitindo" not in b
