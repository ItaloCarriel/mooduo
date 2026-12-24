"""Chaves efêmeras, cestas sintéticas e verificação interoperável Python/JS."""
import copy
import hashlib
import json
import os
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
from pathlib import Path
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from mooduo.addons.mooduo_catalogo import promocoes_offline as O, promocoes_offline_voucher as V, promocoes_uso as U
from mooduo.addons.mooduo_catalogo.promocoes import Contexto, Item
from mooduo.addons.mooduo_pos_retail import promocoes_offline_emissor as E


def _chave(monkeypatch, tmp_path):
    chave = Ed25519PrivateKey.generate()
    raw = chave.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption())
    pub = chave.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    caminho = tmp_path / "efemera"
    caminho.write_bytes(raw)
    caminho.chmod(0o600)
    monkeypatch.setenv(V._PUB, pub.hex())
    monkeypatch.setenv(V._KEY, str(caminho))
    monkeypatch.setenv(V._FLAG, "1")
    return chave, pub, caminho


def _uso():
    agora = datetime(2026, 12, 24, 12, tzinfo=timezone.utc)
    ids = {k: str(uuid4()) for k in ("caixa", "sessao", "venda", "uuid_local", "forma")}
    d = {"tipo": "cota_offline_v1", **ids, "emitida_em": O._instante(agora),
         "expira_em": O._instante(agora + timedelta(minutes=30))}
    ctx = Contexto(str(uuid4()), "pdv", agora, formas_pagamento=frozenset({ids["forma"]}))
    item = Item(str(uuid4()), str(uuid4()), "", D(2), D(50), D("17.13"))
    regra = str(uuid4())
    imp, _ = U._impressao_documento([item], ctx, D(90), d)
    uso = {"id": str(uuid4()), "company_id": ctx.empresa, "canal": "pdv",
           "referencia": "offline:" + ids["uuid_local"], "estado": "reservado",
           "reservado_em": agora, "impressao": imp, "bruto": D(100), "liquido": D(90),
           "snapshot": {"documento": d, "linhas": U._linhas([item]),
                        "totais_itens": {item.id: "90.00"},
                        "descontos": [{"regra": regra, "item": item.id, "quantidade": "2", "desconto": "10.00"}]}}
    return uso, [(regra, item.id, D(2), D(10))], agora


def test_payload_assinado_nao_expoe_custo_e_recusa_alteracoes(monkeypatch, tmp_path):
    chave, pub, _ = _chave(monkeypatch, tmp_path)
    uso, ledger, agora = _uso()
    fp = hashlib.sha256(pub).hexdigest()
    payload = V._payload(uso, ledger, fp, agora)
    assert b"17.13" not in payload and b"custo" not in payload
    sig = chave.sign(V.DOMINIO + payload)
    assert V.verificar(payload, sig, esperado=payload) == {
        "assinatura_verificada": True, "permite_cobrar_offline": False}
    for bytes_, assinatura in ((payload+b"x", sig), (payload, bytes(64))):
        with pytest.raises(ValueError):
            V.verificar(bytes_, assinatura, esperado=payload)
    with pytest.raises(ValueError, match="Ledger"):
        V._payload(uso, [], fp, agora)
    with pytest.raises(ValueError, match="vigência"):
        V._payload(uso, ledger, fp, agora + timedelta(minutes=30))
    adulterado = copy.deepcopy(uso)
    adulterado["snapshot"]["linhas"][0]["custo_unitario"] = "1"
    with pytest.raises(ValueError, match="Impressão"):
        V._payload(adulterado, ledger, fp, agora)
    adulterado = copy.deepcopy(uso)
    adulterado["snapshot"]["totais_itens"][ledger[0][1]] = "89.00"
    with pytest.raises(ValueError, match="Total do item"):
        V._payload(adulterado, ledger, fp, agora)


def test_chave_protegida_e_default_desabilitado(monkeypatch, tmp_path):
    if not hasattr(os, "O_NOFOLLOW"):
        pytest.skip("Emissor isolado requer arquivo POSIX.")
    chave, pub, caminho = _chave(monkeypatch, tmp_path)
    assert V._credencial()[1] == hashlib.sha256(pub).hexdigest()
    caminho.chmod(0o644)
    with pytest.raises(RuntimeError, match="protegida"):
        V._credencial()
    caminho.chmod(0o600)
    link = tmp_path / "link"
    link.symlink_to(caminho)
    monkeypatch.setenv(V._KEY, str(link))
    with pytest.raises(RuntimeError, match="protegida"):
        V._credencial()
    monkeypatch.setenv(V._KEY, str(caminho))
    monkeypatch.setenv(V._PUB, Ed25519PrivateKey.generate().public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex())
    with pytest.raises(RuntimeError, match="não corresponde"):
        V._credencial()
    monkeypatch.delenv(V._FLAG)
    with pytest.raises(RuntimeError, match="desabilitado"):
        V._credencial()
    assert chave


def test_verificador_js_com_assinatura_real_python(monkeypatch, tmp_path):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node não disponível.")
    chave, pub, _ = _chave(monkeypatch, tmp_path)
    uso, ledger, agora = _uso()
    payload = V._payload(uso, ledger, hashlib.sha256(pub).hexdigest(), agora)
    envelope = {"uso_id": uso["id"], "payload": payload.hex(), "assinatura": chave.sign(V.DOMINIO + payload).hex()}
    arquivo = Path(__file__).with_name("pdv_promocao_voucher_harness.mjs")
    subprocess.run([node, str(arquivo)], input=json.dumps(
        {"chave": pub.hex(), "envelope": envelope, "esperado": json.loads(payload), "agora": O._instante(agora)}),
        text=True, check=True, timeout=20)


def test_emissor_recusa_savepoint_sem_ler_chave(make_env, monkeypatch):
    with make_env("A") as env:
        monkeypatch.setattr(V, "_credencial", lambda: pytest.fail("Leu chave em transação alheia"))
        with pytest.raises(RuntimeError, match="sem savepoint"):
            E.emitir(env.conn, empresa=env.company_id, autor=uuid4(), uuid_local=uuid4())


def test_emissao_so_apos_commit_e_retry_duravel(make_env, monkeypatch, tmp_path):
    from psycopg.errors import CheckViolation

    from mooduo import db
    from mooduo.addons.mooduo_pos_retail import promocoes_offline as P
    from mooduo.orm import AccessError, Environment
    from tests.test_pdv_fluxo import _estoque, _loja, _venda_com_itens
    from tests.test_promocoes_uso import _cenario

    if not hasattr(os, "O_NOFOLLOW"):
        pytest.skip("Emissor isolado requer arquivo POSIX.")
    _chave(monkeypatch, tmp_path)
    local = uuid4()
    with make_env("A", rollback=False) as env:
        _, produto_id = _cenario(env)
        produto = env["core.produto"].browse(produto_id)
        caixa, _, ponto = _loja(env)
        _estoque(env, produto, ponto, 10)
        venda = _venda_com_itens(env, caixa, (produto, D(2)))
        forma = env["pgto.forma"].create({"nome": "Dinheiro voucher " + uuid4().hex,
                                         "tipo": "dinheiro", "ativo": True})
        admin = env.conn.execute("SELECT id FROM core_user WHERE login='admin'").fetchone()[0]
        cid, vid = env.company_id, venda.id
        r = P.preparar(env, vid, uuid_local=local, forma_id=forma.id, total_esperado=90)
        # Conexão distinta não enxerga reserva ainda não comprometida.
        with db.connect() as c, pytest.raises(ValueError, match="não encontrada"):
            E.emitir(c, empresa=cid, autor=admin, uuid_local=local)
    with db.connect() as c:
        with pytest.raises(AccessError):
            E.emitir(c, empresa=cid, autor=uuid4(), uuid_local=local)
        candidato = E.emitir(c, empresa=cid, autor=admin, uuid_local=local)
        assert candidato["uso_id"] == r["uso_id"] and not candidato["permite_cobrar_offline"]
        assert E.emitir(c, empresa=cid, autor=admin, uuid_local=local) == candidato
    with db.connect() as c, c.transaction(force_rollback=True):
        e = Environment(c, user_id=admin, company_id=cid, company_ids=[cid])
        e.apply_db_context()
        assert c.execute("SELECT count(*) FROM catalogo_promocao_offline_voucher WHERE uso_id=%s",
                         (r["uso_id"],)).fetchone()[0] == 1
        assert c.execute("SELECT count(*) FROM pos_pagamento WHERE venda_id=%s", (vid,)).fetchone()[0] == 0
        with pytest.raises(CheckViolation), c.transaction():
            c.execute("DELETE FROM catalogo_promocao_offline_voucher WHERE uso_id=%s", (r["uso_id"],))
    with make_env("B") as env:
        assert env.conn.execute("SELECT count(*) FROM catalogo_promocao_offline_voucher WHERE uso_id=%s",
                                (r["uso_id"],)).fetchone()[0] == 0
