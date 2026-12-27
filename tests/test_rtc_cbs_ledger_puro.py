from uuid import uuid4

import httpx
import pytest

from mooduo.addons.mooduo_rtc_cbs.servico import CodecCBS, RepositorioCBS, ServicoCBS
from mooduo.integrations.apuracao_cbs import AmbienteCBS, EscopoCBS, FalhaCBS


def test_cifra_vincula_empresa_credencial_ambiente_e_finalidade():
    codec = CodecCBS("mestra-ficticia-isolada-de-laboratorio-2026")
    esc = EscopoCBS(uuid4(), "12345678")
    uid = uuid4()
    dado = b"credencial-ficticia"
    enc = codec.cifrar(esc, uid, "credencial", dado)
    assert dado not in enc and codec.decifrar(esc, uid, "credencial", enc) == dado
    for e, i, f in [
        (EscopoCBS(uuid4(), esc.cnpj_base), uid, "credencial"),
        (EscopoCBS(esc.empresa_id, "12345679"), uid, "credencial"),
        (EscopoCBS(esc.empresa_id, esc.cnpj_base, AmbienteCBS.PRODUCAO), uid, "credencial"),
        (esc, uuid4(), "credencial"), (esc, uid, "arquivo"),
    ]:
        with pytest.raises(FalhaCBS, match="CIFRA_INDISPONIVEL"):
            codec.decifrar(e, i, f, enc)
    assert codec.fingerprint("client-id", "id") == codec.fingerprint("client-id", "id")
    assert codec.fingerprint("client-id", "id") != codec.fingerprint("tiquete", "id")


def test_desativado_por_padrao_e_sem_transporte_real(monkeypatch):
    monkeypatch.delenv("MOODUO_RTC_CBS_LAB", raising=False)
    def conectar():
        raise AssertionError("não conectar fora do lab")
    repo = RepositorioCBS(escopo=EscopoCBS(uuid4(), "12345678"), ator=uuid4(), intencao=uuid4(),
                         conectar=conectar, codec=CodecCBS("x" * 32))
    with pytest.raises(FalhaCBS, match="LAB_DESATIVADO"):
        repo.status_credencial()
    with pytest.raises(FalhaCBS, match="LAB_SEM_REDE_REAL"):
        ServicoCBS(repo, transport=httpx.HTTPTransport(), download_hosts=frozenset())

