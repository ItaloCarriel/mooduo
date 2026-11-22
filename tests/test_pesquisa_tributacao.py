"""Tributação pesquisada por NCM (RO, AC, MT) como dado padrão de instalação: carga do JSONL com o fundamento legal de cada
definição, sem atropelar o que já existe, e vínculo CEST x NCM por UF."""

from __future__ import annotations

import json
import uuid

import pytest

from mooduo.addons.mooduo_catalogo import fiscal_dados as FD

NCM = "12345679"
CEST = "9988776"

LINHA = {
    "ncm": NCM,
    "federal": {"campos": {"pis_cst_saida": "01", "cofins_cst_saida": "01", "pis_percentual_saida": 1.65,
                           "cofins_percentual_saida": 7.6, "ipi_cst_saida": "50"},
                "base_legal": "TIPI, Decreto 11.158/2022, posição de teste", "fonte": "https://exemplo.gov.br/tipi"},
    "icms": {"RO": {"campos": {"icms_cst_csosn": "00", "icms_aliquota": "17,5", "cfop_saida": "5102"},
                    "base_legal": "RICMS/RO, anexo de teste, item 1", "fonte": "https://exemplo.gov.br/ro"},
             "AC": {"campos": {"icms_cst_csosn": "00", "icms_aliquota": "19"},
                    "base_legal": "RICMS/AC, anexo de teste", "fonte": "https://exemplo.gov.br/ac"}},
    "cests": [{"cest": CEST, "descricao": "CEST de teste", "segmento": "Teste", "base_legal": "Convênio ICMS 142/2018, anexo de teste",
               "fonte": "https://exemplo.gov.br/conv142",
               "vinculo": {"RO": {"base_legal": "Convênio ICMS 142/2018, item 1", "fonte": "https://exemplo.gov.br/conv142"},
                           "AC": {"base_legal": "RICMS/AC, anexo ST, item 1", "fonte": "https://exemplo.gov.br/ac-st"}},
               "icms": {"RO": {"campos": {"icms_cst_csosn": "60", "icms_aliquota": "FF", "apuracao_icms": "st", "mva_original": 35,
                                          "mva_4": 60.99},
                               "base_legal": "RICMS/RO, Anexo VI, Parte 2, item 1.0", "fonte": "https://exemplo.gov.br/ro-st"}}}],
}


@pytest.fixture()
def arquivo(tmp_path, monkeypatch):
    p = tmp_path / "pesquisa.jsonl"
    p.write_text(json.dumps(LINHA, ensure_ascii=False) + "\n", encoding="utf-8")
    monkeypatch.setattr(FD, "_PESQUISA", p)
    return p


def _preparar(env):
    env.conn.execute("UPDATE core_company SET uf = 'RO'")
    env.conn.execute("DELETE FROM fiscal_pesquisa_carga") if env.conn.execute(
        "SELECT to_regclass('fiscal_pesquisa_carga')").fetchone()[0] else None
    nid = uuid.uuid4()
    env.conn.execute("INSERT INTO fiscal_ncm (id, company_id, codigo, descricao, hlc, sync_status) VALUES (%s, NULL, %s, 'NCM de teste', "
                     "'teste', 'synced')", (nid, NCM))
    return nid


def test_carga_grava_so_o_estado_das_empresas_com_fundamento(make_env, arquivo):
    with make_env("A") as env:
        nid = _preparar(env)
        r = FD.aplicar_pesquisa(env.conn)
        assert r["ncms"] == 1 and r["cests_novos"] == 1 and r["vinculos"] == 1          # só RO: não há empresa no AC
        pis, fed, fonte = env.conn.execute("SELECT pis_cst_saida, fundamento_federal, fonte_federal FROM fiscal_ncm WHERE id=%s", (nid,)).fetchone()
        assert pis == "01" and "TIPI" in fed and fonte.startswith("https://")
        rows = env.conn.execute("SELECT uf, icms_cst_csosn, fundamento_legal, fonte_url FROM fiscal_tributacao WHERE ncm_id=%s", (nid,)).fetchall()
        assert [(u, c) for u, c, *_ in rows] == [("RO", "00")] and "RICMS/RO" in rows[0][2] and rows[0][3]
        cid, cdesc, cfund = env.conn.execute("SELECT id, descricao, fundamento_legal FROM fiscal_cest WHERE codigo=%s", (CEST,)).fetchone()
        assert cdesc == "CEST de teste" and "142/2018" in cfund
        assert env.conn.execute("SELECT 1 FROM fiscal_cest_ncm WHERE cest_id=%s AND ncm_id=%s", (cid, nid)).fetchone()
        assert [r[0] for r in env.conn.execute("SELECT uf FROM fiscal_cest_ncm_uf WHERE cest_id=%s AND ncm_id=%s", (cid, nid))] == ["RO"]
        st = env.conn.execute("SELECT mva_original, mva_4, apuracao_icms FROM fiscal_tributacao WHERE cest_id=%s AND uf='RO'", (cid,)).fetchone()
        assert (float(st[0]), float(st[1]), st[2]) == (35.0, 60.99, "st")
        assert FD.aplicar_pesquisa(env.conn) == {}                                       # mesma impressão: não relê


def test_nao_atropela_o_que_ja_existe_e_nova_empresa_traz_o_estado(make_env, arquivo):
    with make_env("A") as env:
        nid = _preparar(env)
        env.conn.execute("INSERT INTO fiscal_tributacao (id, ncm_id, uf, icms_cst_csosn, icms_aliquota) VALUES (%s, %s, 'RO', '40', 'II')",
                         (uuid.uuid4(), nid))
        env.conn.execute("UPDATE fiscal_ncm SET pis_cst_saida = '06' WHERE id=%s", (nid,))
        FD.aplicar_pesquisa(env.conn)
        cst, aliq, cfop, fund = env.conn.execute("SELECT icms_cst_csosn, icms_aliquota, cfop_saida, fundamento_legal FROM fiscal_tributacao "
                                                  "WHERE ncm_id=%s AND uf='RO'", (nid,)).fetchone()
        assert (cst, aliq) == ("40", "II") and cfop == "5102" and fund                  # o existente fica; o vazio se preenche
        assert env.conn.execute("SELECT pis_cst_saida, cofins_cst_saida FROM fiscal_ncm WHERE id=%s", (nid,)).fetchone() == ("06", "01")
        env.conn.execute("UPDATE core_company SET uf = 'AC' WHERE id = (SELECT id FROM core_company ORDER BY id LIMIT 1)")
        r = FD.aplicar_pesquisa(env.conn)                                                # estado novo: carrega de novo
        assert r["tributacoes"] >= 2
        assert env.conn.execute("SELECT count(*) FROM fiscal_tributacao WHERE ncm_id=%s AND uf='AC'", (nid,)).fetchone()[0] == 1


def test_linha_sem_fundamento_legal_nao_entra(make_env, tmp_path, monkeypatch):
    ruim = json.loads(json.dumps(LINHA))
    ruim["icms"]["RO"]["base_legal"] = ""
    ruim["federal"]["base_legal"] = ""
    p = tmp_path / "ruim.jsonl"
    p.write_text(json.dumps(ruim) + "\n", encoding="utf-8")
    monkeypatch.setattr(FD, "_PESQUISA", p)
    with make_env("A") as env:
        nid = _preparar(env)
        FD.aplicar_pesquisa(env.conn)
        assert env.conn.execute("SELECT pis_cst_saida FROM fiscal_ncm WHERE id=%s", (nid,)).fetchone()[0] is None
        assert env.conn.execute("SELECT count(*) FROM fiscal_tributacao WHERE ncm_id=%s", (nid,)).fetchone()[0] == 0


def test_arquivo_ausente_nao_quebra(make_env, tmp_path, monkeypatch):
    monkeypatch.setattr(FD, "_PESQUISA", tmp_path / "nao-existe.jsonl")
    with make_env("A") as env:
        assert FD.aplicar_pesquisa(env.conn) == {}
