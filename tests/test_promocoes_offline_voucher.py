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
    from tests.test_promocoes_offline import _dinheiro_padrao

    if not hasattr(os, "O_NOFOLLOW"):
        pytest.skip("Emissor isolado requer arquivo POSIX.")
    _chave(monkeypatch, tmp_path)
    local = uuid4()
    with make_env("A", rollback=False) as env:
        _, produto_id = _cenario(env)
        produto = env["core.produto"].browse(produto_id)
        caixa, _, ponto = _loja(env)
        # Este caso comita dados para outra conexão. O caixa tem depósito
        # explícito; não deixar um segundo depósito padrão para outras suites.
        ponto.write({"padrao": False})
        assert caixa.ponto_estoque_id == ponto.id
        _estoque(env, produto, ponto, 10)
        venda = _venda_com_itens(env, caixa, (produto, D(2)))
        forma = _dinheiro_padrao(env)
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
        from mooduo.addons.mooduo_pos_retail import promocoes_offline_reconciliacao as R

        payload = bytes.fromhex(candidato["payload"])
        assinatura = bytes.fromhex(candidato["assinatura"])
        doc = json.loads(payload)
        alegacao = dict(empresa=cid, autor=admin, uuid_local=local, payload=payload,
                        assinatura=assinatura, terminal_declarado=uuid4(),
                        ocorrido_em_declarado=doc["fim"], total_centavos=doc["liquido_centavos"])
        monkeypatch.delenv("MOODUO_PROMO_OFFLINE_TRIAGEM", raising=False)
        with pytest.raises(RuntimeError, match="desabilitada"):
            R.registrar(c, **alegacao)
        monkeypatch.setenv("MOODUO_PROMO_OFFLINE_TRIAGEM", "1")
        with pytest.raises(AccessError):
            R.registrar(c, **{**alegacao, "autor": uuid4()})
        with pytest.raises(ValueError, match="não encontrada"):
            R.registrar(c, **{**alegacao, "uuid_local": uuid4()})
        for cambio in ({"payload": payload + b"x"}, {"assinatura": bytes(64)}, {"total_centavos": "1"}):
            with pytest.raises(ValueError):
                R.registrar(c, **{**alegacao, **cambio})
        from concurrent.futures import ThreadPoolExecutor

        def receber(_):
            with db.connect() as independente:
                return R.registrar(independente, **alegacao)

        with ThreadPoolExecutor(2) as pool:
            recebidos = list(pool.map(receber, (1, 2)))
        assert recebidos[0] == recebidos[1]
        recibo = recebidos[0]
        assert recibo["estado"] == "pendente"
        assert not any(recibo[k] for k in ("dentro_vigencia_declarada", "tempo_comprovado",
                       "terminal_comprovado", "pagamento_comprovado", "permite_cobrar_offline"))
        assert R.registrar(c, **alegacao) == recibo
        with pytest.raises(ValueError, match="anterior divergente"):
            R.registrar(c, **{**alegacao, "terminal_declarado": uuid4()})
    with db.connect() as c, c.transaction(force_rollback=True):
        e = Environment(c, user_id=admin, company_id=cid, company_ids=[cid])
        e.apply_db_context()
        assert c.execute("SELECT count(*) FROM catalogo_promocao_offline_voucher WHERE uso_id=%s",
                         (r["uso_id"],)).fetchone()[0] == 1
        assert c.execute("SELECT count(*) FROM pos_pagamento WHERE venda_id=%s", (vid,)).fetchone()[0] == 0
        assert c.execute("SELECT estado,count(*) FROM catalogo_promocao_offline_reconciliacao "
                         "WHERE uso_id=%s GROUP BY estado", (r["uso_id"],)).fetchone() == ("pendente", 1)
        assert c.execute("SELECT estado FROM catalogo_promocao_uso WHERE id=%s",
                         (r["uso_id"],)).fetchone()[0] == "reservado"
        with pytest.raises(CheckViolation), c.transaction():
            c.execute("UPDATE catalogo_promocao_offline_reconciliacao SET terminal_declarado=%s "
                      "WHERE uso_id=%s", (uuid4(), r["uso_id"]))
        with pytest.raises(CheckViolation), c.transaction():
            c.execute("DELETE FROM catalogo_promocao_offline_reconciliacao WHERE uso_id=%s", (r["uso_id"],))
        with pytest.raises(CheckViolation), c.transaction():
            c.execute("DELETE FROM catalogo_promocao_offline_voucher WHERE uso_id=%s", (r["uso_id"],))
    with make_env("B") as env:
        assert env.conn.execute("SELECT count(*) FROM catalogo_promocao_offline_voucher WHERE uso_id=%s",
                                (r["uso_id"],)).fetchone()[0] == 0
        assert env.conn.execute("SELECT count(*) FROM catalogo_promocao_offline_reconciliacao WHERE uso_id=%s",
                                (r["uso_id"],)).fetchone()[0] == 0


def test_triagem_valida_candidato_sem_reprecificar_nem_confiar_horario(monkeypatch, tmp_path):
    from mooduo.addons.mooduo_pos_retail import promocoes_offline_reconciliacao as R

    chave, pub, _ = _chave(monkeypatch, tmp_path)
    uso, ledger, agora = _uso()
    fp = hashlib.sha256(pub).hexdigest()
    payload = V._payload(uso, ledger, fp, agora)
    assinatura = chave.sign(V.DOMINIO + payload)
    fim = V._hora(json.loads(payload)["fim"])
    voucher = (uso["impressao"], fp, payload, hashlib.sha256(payload).hexdigest(), assinatura, agora, fim)
    # Prova do candidato emitido, não data ou efetivação da venda.
    doc = R._conferir(uso, ledger, voucher, payload, assinatura, 9000)
    assert doc["permite_cobrar_offline"] is False
    for dados, sig, total in ((payload + b"x", assinatura, 9000), (payload, bytes(64), 9000),
                              (payload, assinatura, 8999)):
        with pytest.raises(ValueError):
            R._conferir(uso, ledger, voucher, dados, sig, total)
    for v in (0, "00", "-1", "1.00", "1"*17):
        with pytest.raises(ValueError, match="centavos"):
            R._campos(payload, assinatura, str(uuid4()), O._instante(fim), v)
    for instante in ("2026-12-24T12:00:00", "2026-12-24T12:00:00.000000-04:00"):
        with pytest.raises(ValueError, match="Vigência"):
            R._campos(payload, assinatura, str(uuid4()), instante, "9000")


def test_registro_indexeddb_duas_abas_e_reabertura(monkeypatch, tmp_path):
    """Chromium real com origem sintética interceptada, sem rede ou venda."""
    playwright = pytest.importorskip("playwright.sync_api")
    chromium = os.environ.get("MOODUO_TEST_CHROMIUM")
    if not chromium:
        pytest.skip("Defina MOODUO_TEST_CHROMIUM para habilitar o teste de navegador real.")
    chave, pub, _ = _chave(monkeypatch, tmp_path)
    uso, ledger, agora = _uso()
    payload = V._payload(uso, ledger, hashlib.sha256(pub).hexdigest(), agora)
    esperado = json.loads(payload)
    terminal = str(uuid4())

    def envelope(d):
        b = json.dumps(d, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        return {"uso_id": d["uso"], "payload": b.hex(), "assinatura": chave.sign(V.DOMINIO + b).hex()}

    arg = {"chave": pub.hex(), "envelope": {
        "uso_id": uso["id"], "payload": payload.hex(), "assinatura": chave.sign(V.DOMINIO + payload).hex()},
        "esperado": esperado, "agora": O._instante(agora), "terminal": terminal}
    static = Path(__file__).resolve().parent.parent / "mooduo" / "web" / "static"
    origem = "https://pdv-sintetico.test/"
    perfil = tmp_path / "perfil"

    def preparar_contexto(context):
        def responder(route):
            path = route.request.url.removeprefix(origem)
            if route.request.url == origem:
                route.fulfill(status=200, content_type="text/html", body="<!doctype html><title>PDV teste</title>")
            elif route.request.url.startswith(origem) and path in (
                    "pdv_promocao_registro.mjs", "pdv_promocao_voucher.mjs"):
                route.fulfill(status=200, content_type="text/javascript", body=(static / path).read_text())
            else:
                route.abort()

        context.route("**/*", responder)
        p = context.new_page()
        p.goto(origem)
        return p

    chamada = """async ({a, iniciar}) => {
        const m = await import('/pdv_promocao_registro.mjs');
        const fn = iniciar ? m.iniciarReconciliacao : m.registrarCandidato;
        try {return {ok: await fn(indexedDB, crypto, a.chave, a.envelope, a.esperado, a.agora, a.terminal)};}
        catch (e) {return {erro: e.message, nome: e.name};}
    }"""

    def rodar(p, a=arg, iniciar=False):
        return p.evaluate(chamada, {"a": a, "iniciar": iniciar})

    # Sincroniza as duas abas usando BroadcastChannel: cada aba chama a função
    # independentemente, e o teste não depende de ordenação das transações.
    corrida = """async ({a, chamada, iniciar, canal}) => {
        const bc = new BroadcastChannel(canal);
        window.resultadoCorrida = null;
        bc.onmessage = async e => {
            if (e.data === "vai") {
                bc.close();
                window.resultadoCorrida = await (0,eval)(chamada)({a,iniciar});
            }
        };
        window.dispararCorrida = async () => {
            bc.postMessage("vai");
            bc.close();
            window.resultadoCorrida = await (0,eval)(chamada)({a,iniciar});
        };
    }"""

    def disputar(p, q, iniciar):
        args = {"a": arg, "chamada": chamada, "iniciar": iniciar, "canal": str(uuid4())}
        p.evaluate(corrida, args)
        q.evaluate(corrida, args)
        p.evaluate("() => window.dispararCorrida()")
        q.wait_for_function("window.resultadoCorrida !== null")
        return [x.evaluate("window.resultadoCorrida") for x in (p, q)]

    with playwright.sync_playwright() as pw:
        ctx = pw.chromium.launch_persistent_context(str(perfil), executable_path=chromium,
                                                     headless=True, args=["--no-sandbox"])
        try:
            p = preparar_contexto(ctx)
            q = ctx.new_page()
            q.goto(origem)
            assert "erro" in rodar(p, iniciar=True)
            adulterado = copy.deepcopy(arg)
            adulterado["envelope"]["assinatura"] = "00" * 64
            assert "erro" in rodar(q, adulterado)
            # Sem garantia strict, não escreve; abort após o add também não
            # pode virar recibo. O mesmo candidato permanece não registrado.
            for modo in ("relaxed", "abort"):
                r = p.evaluate("""async ({a, chamada, modo}) => {
                    const proto = modo === "relaxed" ? IDBDatabase.prototype : IDBObjectStore.prototype;
                    const nome = modo === "relaxed" ? "transaction" : "add";
                    const anterior = proto[nome];
                    proto[nome] = modo === "relaxed"
                        ? function(s, m) {return anterior.call(this, s, m, {durability:"relaxed"});}
                        : function(v) {
                            const req = anterior.call(this, v);
                            req.addEventListener("success", () => this.transaction.abort());
                            return req;
                        };
                    try {return await (0,eval)(chamada)({a,iniciar:false});}
                    finally {proto[nome] = anterior;}
                }""", {"a": arg, "chamada": chamada, "modo": modo})
                assert "erro" in r
                assert "não registrado" in rodar(q, iniciar=True)["erro"]
            # Ambos registram, porém somente um cria o registro.
            rs = disputar(p, q, False)
            assert sorted(r["ok"]["repetido"] for r in rs) == [False, True]
            assert all(not r["ok"]["permite_cobrar_offline"] for r in rs)
            assert "erro" in rodar(p, {**arg, "terminal": str(uuid4())})
            outro = {**esperado, "uso": str(uuid4())}
            assert "erro" in rodar(q, {**arg, "esperado": outro, "envelope": envelope(outro)})
            # Assinatura válida com UUID diferente não permite nova reserva
            # para mesma venda ou mesmo uso.
            for d in ({**outro, "uuid_local": str(uuid4())},
                      {**esperado, "venda": str(uuid4()), "uuid_local": str(uuid4())}):
                r = rodar(p, {**arg, "esperado": d, "envelope": envelope(d)})
                assert r.get("nome") == "ConstraintError"
            rr = disputar(p, q, True)
            assert sum("ok" in r for r in rr) == 1
            assert sum("erro" in r for r in rr) == 1
            assert all(r["ok"]["estado"] == "em_reconciliacao" and not r["ok"]["permite_cobrar_offline"]
                       for r in rr if "ok" in r)
        finally:
            ctx.close()
        ctx = pw.chromium.launch_persistent_context(str(perfil), executable_path=chromium,
                                                     headless=True, args=["--no-sandbox"])
        try:
            p = preparar_contexto(ctx)
            assert rodar(p)["ok"]["estado"] == "em_reconciliacao"
            assert "reconciliação" in rodar(p, iniciar=True)["erro"]
            assert "erro" in rodar(p, {**arg, "agora": esperado["fim"]})
        finally:
            ctx.close()
