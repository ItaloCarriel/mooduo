"""Etapa 11a do plano contábil (risco 20): número do lançamento único entre nós. Valores de EXEMPLO.

Os dois nós e a instalação central rodam no mesmo banco de teste, numa transação desfeita no fim: o nó é
trocado pelo cache de ``mooduo.db`` (id e código de numeração) e o relay fala com o receptor em processo.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import uuid
from decimal import Decimal as D
from pathlib import Path

import httpx
import pytest

from mooduo import db
from mooduo.addons.mooduo_fatura import servico as F
from mooduo.addons.mooduo_financeiro import plano_padrao
from mooduo.addons.mooduo_financeiro import regras_contabeis as R
from mooduo.addons.mooduo_settings import sequencia as S
from mooduo.addons.mooduo_sync import models as sync
from mooduo.addons.mooduo_sync_receptor.receptor import receber_lote
from tests.contabil_asserts import assert_reversivel

RAIZ = Path(__file__).resolve().parents[1] / "mooduo" / "addons"
MIG_SEQ = RAIZ / "mooduo_settings" / "migrations" / "0011_sequencia_movimento_no.sql"
REV_SEQ = RAIZ / "mooduo_settings" / "migrations_reverso" / "0011_reverso.sql"
MIG_NO = RAIZ / "mooduo_core" / "migrations" / "0017_no_codigo_numeracao.sql"
DIA = dt.date(2026, 6, 10)
NO_A, NO_B = uuid.UUID("01936b2e-7c4a-7d10-9a3e-00000000a001"), uuid.UUID("01936b2e-7c4a-7d10-9a3e-00000000b002")


def _todas(conn):
    conn.execute("SELECT set_config('mooduo.allowed_company_ids', coalesce((SELECT '{' || string_agg(id::text, ',') "
                 "|| '}' FROM core_company), '{}'), true)")


@contextlib.contextmanager
def _no(node_id, codigo):
    """Faz o processo agir como o nó ``node_id`` com o código ``codigo`` (o cache de mooduo.db)."""
    antes_no, antes_cod = db._node, list(db._codigo)
    db._node = (node_id, "n1")
    db._codigo[:] = [codigo]
    try:
        yield
    finally:
        db._node = antes_no
        db._codigo[:] = antes_cod


def _central(conn, url_vista: list):
    def post(url, content, headers, timeout):
        import json

        url_vista.append(url)
        corpo = receber_lote(conn, json.loads(content))
        return httpx.Response(200, json=corpo, request=httpx.Request("POST", url))
    return post


def _sem_rede(*a, **k):
    raise httpx.ConnectError("sem rede")


def _lancamento(env, valor):
    banco, outra = F.conta(env, "banco"), R.conta_por_codigo(env, "1.1.02.005.002")
    mov = env["fin.movimento"].create({"tipo": "lancamento", "ref": "EXEMPLO", "data": DIA, "linha_ids": [
        ("create", {"conta_id": banco.id, "nome": "EXEMPLO", "debito": D(valor), "credito": D("0")}),
        ("create", {"conta_id": outra.id, "nome": "EXEMPLO", "debito": D("0"), "credito": D(valor)})]})
    return F.lancar(env, mov)


def _pendentes_so_do(conn, mov_ids):
    """Só os eventos destes lançamentos ficam na fila (os do banco de teste não entram no lote)."""
    _todas(conn)
    conn.execute("UPDATE sync_outbox SET next_attempt_at = now() + interval '1 day' WHERE status='pending'")
    conn.execute("UPDATE sync_outbox SET next_attempt_at = now() WHERE status='pending' "
                 "AND aggregate_type='fin.movimento' AND aggregate_id = ANY(%s)", (list(mov_ids),))


def _relay(conn, monkeypatch, post, url="http://nuvem"):
    monkeypatch.setattr(sync.httpx, "post", post)
    tot = {"acked": 0, "duplicate": 0, "rejected": 0, "erro": None}
    for _ in range(20):
        r = sync.relay_once(conn, url)
        for k in ("acked", "duplicate", "rejected"):
            tot[k] += r[k]
        tot["erro"] = tot["erro"] or r["erro"]
        if not r["enviados"]:
            break
    return tot


def _dois_nos(conn, make_env, monkeypatch, codigo_b="P2XA"):
    """Nó A e nó B, offline, 3 lançamentos cada no mesmo dia. Devolve {nó: [movimentos]}."""
    feitos = {}
    for node_id, codigo in ((NO_A, "K7QM"), (NO_B, codigo_b)):
        with _no(node_id, codigo), make_env("A", rollback=False) as env:
            plano_padrao.aplicar(env)
            # cada nó tem o próprio banco e a própria sequência: aqui os dois dividem um banco, então a série recomeça
            env.conn.execute("UPDATE settings_sequencia SET proximo = 1 WHERE codigo = 'fin.movimento.lancamento'")
            feitos[node_id] = [_lancamento(env, 10 + n) for n in range(3)]
    return feitos


def _relay_por_no(conn, monkeypatch, feitos, post, url="http://nuvem"):
    tot = {"acked": 0, "duplicate": 0, "rejected": 0, "erro": None}
    codigos = {NO_A: "K7QM"}
    for node_id, movs in feitos.items():
        codigo = codigos.get(node_id) or movs[0].nome.split("/")[1]
        _pendentes_so_do(conn, [m.id for m in movs])
        with _no(node_id, codigo):
            r = _relay(conn, monkeypatch, post, url)
        for k in ("acked", "duplicate", "rejected"):
            tot[k] += r[k]
    return tot


def _repetidos(conn):
    _todas(conn)
    return conn.execute("""SELECT payload->>'nome', count(*) FROM receptor_aggregate_state
                            WHERE aggregate_type = 'fin.movimento' GROUP BY 1 HAVING count(*) > 1""").fetchall()


def test_dois_nos_offline_sem_nome_repetido(conn, make_env, monkeypatch):
    with conn.transaction(force_rollback=True):
        feitos = _dois_nos(conn, make_env, monkeypatch)
        nomes = {n: [m.nome for m in ms] for n, ms in feitos.items()}
        assert nomes[NO_A] == [f"LCT/K7QM/2026/0000{i}" for i in (1, 2, 3)]                            # (a)
        assert nomes[NO_B] == [f"LCT/P2XA/2026/0000{i}" for i in (1, 2, 3)]
        _pendentes_so_do(conn, [m.id for ms in feitos.values() for m in ms])
        off = _relay(conn, monkeypatch, _sem_rede)
        assert off["erro"] and off["acked"] == 0
        _todas(conn)
        assert conn.execute("SELECT count(*) FROM sync_outbox WHERE status='pending'").fetchone()[0] > 0
        vistos: list = []
        tot = _relay_por_no(conn, monkeypatch, feitos, _central(conn, vistos))
        assert tot["rejected"] == 0 and tot["acked"] >= 6
        assert _repetidos(conn) == []
        _todas(conn)
        no_central = {r[0] for r in conn.execute(
            "SELECT payload->>'nome' FROM receptor_aggregate_state WHERE aggregate_type='fin.movimento'")}
        assert set(nomes[NO_A] + nomes[NO_B]) <= no_central
        with make_env("A", rollback=False) as env:                                                    # (b)
            for node_id, ms in feitos.items():
                assert [env["fin.movimento"].browse([m.id]).nome for m in ms] == nomes[node_id]
            with pytest.raises(Exception):
                env["fin.movimento"].browse([feitos[NO_A][0].id]).write({"nome": "LCT/K7QM/2026/99999"})


def test_codigo_repetido_e_nome_repetido_sao_recusados(conn, make_env, monkeypatch):
    with conn.transaction(force_rollback=True):
        feitos = _dois_nos(conn, make_env, monkeypatch, codigo_b="K7QM")     # (c) dois nós com o mesmo código
        tot = _relay_por_no(conn, monkeypatch, feitos, _central(conn, []))
        assert tot["rejected"] > 0
        _todas(conn)
        motivos = {r[0] for r in conn.execute(
            "SELECT last_error FROM sync_outbox WHERE status='rejected' AND aggregate_id = ANY(%s)",
            ([m.id for m in feitos[NO_B]],))}
        assert motivos and all("codigo_numeracao_duplicado" in (m or "") for m in motivos)
        assert _repetidos(conn) == []
        # (d) nome repetido com outro aggregate_id (simulado, direto no receptor)
        ev = conn.execute("""SELECT payload, company_id FROM receptor_aggregate_state
                              WHERE aggregate_type='fin.movimento' LIMIT 1""").fetchone()
        import hashlib

        payload = dict(ev[0])
        payload["id"] = str(uuid.uuid4())
        envelope = {"event_id": str(uuid.uuid4()), "idempotency_key": f"fin.movimento:{payload['id']}:v1",
                    "event_type": "fin.movimento.criado", "schema_version": 1, "company_id": str(ev[1]),
                    "group_id": None, "source": {"node_id": str(NO_A), "codigo_numeracao": "K7QM", "geracao": 3},
                    "aggregate": {"type": "fin.movimento", "id": payload["id"], "version": 1}, "hlc": "1-0-n1",
                    "payload": payload,
                    "payload_sha256": hashlib.sha256(sync.canonical_json(payload).encode()).hexdigest()}
        r = receber_lote(conn, {"company_id": str(ev[1]), "events": [envelope]})["results"][0]
        assert r["status"] == "rejected" and "nome_duplicado" in r["reason"]


def test_sequencia_sem_no_e_no_sem_codigo(make_env):
    with make_env("A") as env:                                                                       # (e)
        plano_padrao.aplicar(env)
        seq = S.obter(env, "fin.movimento.lancamento")
        assert "{no}" in seq.prefixo
        with pytest.raises(ValueError, match="no"):
            seq.write({"prefixo": "LCT/{ano}/"})
        env["settings.sequencia"].browse([seq.id]).write({"prefixo": "X/{ano}/{no}-"})
        with _no(NO_A, None):
            with pytest.raises(F.FaturaErro, match="código de numeração"):
                _lancamento(env, 5)


def test_migracoes(make_env):
    with make_env("A") as env:                                                                       # (f)
        conn = env.conn
        conn.execute("INSERT INTO core_node (id, nome, tag) VALUES (%s, 'EXEMPLO A', 'tA'), (%s, 'EXEMPLO B', 'tB')",
                     (NO_A, NO_B))
        conn.execute(MIG_NO.read_text(encoding="utf-8"))
        cods = dict(conn.execute("SELECT id, codigo_numeracao FROM core_node WHERE id = ANY(%s)",
                                 ([NO_A, NO_B],)).fetchall())
        assert cods[NO_A] != cods[NO_B] and cods[NO_A] == db.codigo_do_id(NO_A)
        seq = S.obter(env, "fin.movimento.lancamento")
        conn.execute("UPDATE settings_sequencia SET prefixo='LCT/{ano}/', proximo=7 WHERE id=%s", (seq.id,))
        nomes = conn.execute("SELECT id, nome FROM fin_movimento ORDER BY id").fetchall()
        sql_seq = "SELECT id, prefixo, proximo FROM settings_sequencia ORDER BY id"
        assert_reversivel(conn, MIG_SEQ, REV_SEQ, [sql_seq])
        conn.execute(MIG_SEQ.read_text(encoding="utf-8"))
        assert conn.execute("SELECT prefixo, proximo FROM settings_sequencia WHERE id=%s",
                            (seq.id,)).fetchone() == ("LCT/{no}/{ano}/", 1)
        assert conn.execute("SELECT id, nome FROM fin_movimento ORDER BY id").fetchall() == nomes


def test_estorno_offline_cita_o_numero_e_a_chave(conn, make_env, monkeypatch):
    with conn.transaction(force_rollback=True):                                                       # (g), parte da 11a
        with _no(NO_A, "K7QM"), make_env("A", rollback=False) as env:
            plano_padrao.aplicar(env)
            env.conn.execute("UPDATE settings_sequencia SET proximo = 1 WHERE codigo = 'fin.movimento.lancamento'")
            movs = [_lancamento(env, 20 + n) for n in range(2)]
            rev = F.estornar_movimento(env, movs[1], "EXEMPLO")
            assert movs[1].nome == "LCT/K7QM/2026/00002"
            assert rev.estorno_de == movs[1].id and rev.origem == movs[1].nome
        tot = _relay_por_no(conn, monkeypatch, {NO_A: movs + [rev]}, _central(conn, []))
        assert tot["rejected"] == 0
        # o Diário com "origem: lçto nº N (…)" depende do num_lancamento do fechamento: Etapa 11b
    # (h) nomes antigos repetidos entre nós: coberto por tests/test_contabil_diagnostico.py (Etapa 1)


def test_mesmo_receptor_na_nuvem_e_no_pc_comercial(conn, make_env, monkeypatch):
    resultados = []
    for url in ("http://nuvem-do-cliente", "http://pc-comercial:8090"):                              # (i)
        with conn.transaction(force_rollback=True):
            feitos = _dois_nos(conn, make_env, monkeypatch)
            vistos: list = []
            tot = _relay_por_no(conn, monkeypatch, feitos, _central(conn, vistos), url)
            assert vistos and all(v.startswith(url) for v in vistos)
            _todas(conn)
            estado = sorted(r[0] for r in conn.execute(
                "SELECT payload->>'nome' FROM receptor_aggregate_state WHERE aggregate_type='fin.movimento'"))
            resultados.append((tot["acked"], tot["rejected"], estado))
    assert resultados[0] == resultados[1]


def test_chave_e_fonte_aceitam_geracao():
    aid = uuid.UUID(int=1)
    assert sync.idempotency_key("fin.movimento", aid, 2) == f"fin.movimento:{aid}:v2"
    assert sync.idempotency_key("fin.movimento", aid, 2, 0) == f"fin.movimento:{aid}:v2"
    assert sync.idempotency_key("fin.movimento", aid, 2, 3) == f"fin.movimento:{aid}:g3:v2"
    assert sync.fonte(aid, "K7QM") == {"node_id": str(aid), "codigo_numeracao": "K7QM"}
    assert sync.fonte(aid, "K7QM", 3)["geracao"] == 3
