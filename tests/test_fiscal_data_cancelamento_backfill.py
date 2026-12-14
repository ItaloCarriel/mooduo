"""Etapa 6a: backfill (migração 0009) e relatório da data de cancelamento (spec do Fiscal §6, critério 12 do §8).

Valores e chaves de EXEMPLO."""

from __future__ import annotations

import datetime as dt
from pathlib import Path


from mooduo.addons.mooduo_fiscal_br import relatorio_cancelamento as RC
from mooduo.addons.mooduo_fiscal_br import servico as FS

from .contabil_asserts import rodar_sql, sem_check_cancelada

PASTA = Path(FS.__file__).parent
MIG = PASTA / "migrations" / "0009_data_cancelamento_backfill.sql"
REV = PASTA / "migrations_reverso" / "0009_reverso.sql"
NS = "http://www.portalfiscal.inf.br/nfe"
NSN = "http://www.sped.fazenda.gov.br/nfse"
NSM = "http://www.portalfiscal.inf.br/mdfe"


def _nfse_xml(chave, dh):
    return (f'<evento xmlns="{NSN}" versao="1.01"><infEvento><dhProc>{dh}</dhProc></infEvento></evento>')


def _nfe_pedido(dh):
    return (f'<envEvento xmlns="{NS}" versao="1.00"><evento versao="1.00"><infEvento><dhEvento>{dh}</dhEvento>'
            f'<tpEvento>110111</tpEvento></infEvento></evento></envEvento>')


def _mdfe_encerramento(dh):
    return (f'<procEventoMDFe xmlns="{NSM}" versao="3.00"><eventoMDFe versao="3.00"><infEvento><tpEvento>110112</tpEvento>'
            f'</infEvento></eventoMDFe><retEventoMDFe versao="3.00"><infEvento><cStat>135</cStat>'
            f'<dhRegEvento>{dh}</dhRegEvento></infEvento></retEventoMDFe></procEventoMDFe>')


def _emitido(env, documento, chave, situacao, **extra):
    return env["fiscal.emitido"].create({"documento": documento, "chave": chave, "ambiente": 2, "situacao": situacao,
                                         **extra})


def _evento(env, documento, chave, tp, xml, momento):
    return env["fiscal.evento"].create({"documento": documento, "chave": chave, "tp_evento": tp, "xml": xml,
                                        "momento": momento})


def _linha(env, doc):
    return env.conn.execute("SELECT situacao, data_cancelamento, data_cancelamento_origem, atualizado_em "
                            "FROM fiscal_emitido WHERE id = %s", (doc.id,)).fetchone()


UTC = dt.timezone.utc
T_NOV = dt.datetime(2026, 11, 30, 15, 0, tzinfo=UTC)


def test_backfill_cinco_registros_e_segunda_execucao(make_env):
    with make_env("A") as env:
        sem_check_cancelada(env)
        # (a) NFS-e com dhProc no evento: retorno
        a = _emitido(env, "nfse_nacional", "A" * 50, "cancelada")
        _evento(env, "nfse_nacional", "A" * 50, "101101", _nfse_xml("A", "2026-12-02T10:00:05-04:00"), T_NOV)
        # (b) NF-e só com o pedido guardado: estimada = momento
        b = _emitido(env, "nfe", "B" * 44, "cancelada")
        momento_b = dt.datetime(2026, 12, 1, 18, 0, tzinfo=UTC)
        _evento(env, "nfe", "B" * 44, "110111", _nfe_pedido("2026-12-01T13:59:00-04:00"), momento_b)
        # (c) cancelada sem evento: fica NULL
        c = _emitido(env, "nfce", "C" * 44, "cancelada")
        # (d) autorizada: intacta
        d = _emitido(env, "nfe", "D" * 44, "autorizada")
        # (e) já preenchida: intacta
        ja = dt.datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
        e = _emitido(env, "nfe", "E" * 44, "cancelada", data_cancelamento=ja, data_cancelamento_origem="local")
        antes = {k: _linha(env, v) for k, v in dict(a=a, b=b, c=c, d=d, e=e).items()}
        contagens = env.conn.execute("SELECT (SELECT count(*) FROM fiscal_emitido), (SELECT count(*) FROM fiscal_evento)"
                                     ).fetchone()

        rodar_sql(env.conn, MIG)
        depois = {k: _linha(env, v) for k, v in dict(a=a, b=b, c=c, d=d, e=e).items()}
        assert depois["a"][1] == dt.datetime(2026, 12, 2, 14, 0, 5, tzinfo=UTC) and depois["a"][2] == "retorno"
        assert depois["b"][1] == momento_b and depois["b"][2] == "estimada"
        assert depois["c"][1] is None and depois["c"][2] is None
        assert depois["d"] == antes["d"]                                   # autorizada intacta, atualizado_em igual
        assert depois["e"] == antes["e"]
        for k in "abc":
            assert depois[k][3] == antes[k][3]                             # atualizado_em não muda

        rodar_sql(env.conn, MIG)                                          # segunda execução: nenhum update
        assert {k: _linha(env, v) for k, v in dict(a=a, b=b, c=c, d=d, e=e).items()} == depois
        assert env.conn.execute("SELECT (SELECT count(*) FROM fiscal_emitido), (SELECT count(*) FROM fiscal_evento)"
                                ).fetchone() == contagens
        assert env.conn.execute("SELECT count(*) FROM fiscal_mig_0009_bkp").fetchone()[0] == 2

        rel = RC.relatorio(env, env.company_id)
        assert rel["canceladas"] == 4 and rel["com_data"] == 3 and rel["sem_data"] == 1
        assert rel["sem_data_detalhe"][0]["chave"] == "C" * 44 and rel["sem_data_detalhe"][0]["razao"] == "sem_evento"
        assert rel["por_origem"] == {"retorno": 1, "estimada": 1, "local": 1}

        rodar_sql(env.conn, REV)                                          # reverso desfaz só o que o backfill gravou
        rev = {k: _linha(env, v) for k, v in dict(a=a, b=b, c=c, d=d, e=e).items()}
        assert rev == antes


def test_backfill_mdfe_110112_nao_preenche(make_env):
    with make_env("A") as env:
        sem_check_cancelada(env)
        m = _emitido(env, "mdfe", "M" * 44, "cancelada")
        _evento(env, "mdfe", "M" * 44, "110112", _mdfe_encerramento("2026-12-01T00:10:00-03:00"), T_NOV)
        rodar_sql(env.conn, MIG)
        assert _linha(env, m)[1] is None
        assert RC.relatorio(env, env.company_id)["sem_data_detalhe"][0]["razao"] == "sem_evento"


def test_backfill_antes_da_emissao_e_xml_ilegivel(make_env):
    with make_env("A") as env:
        sem_check_cancelada(env)
        aut = f'<nfeProc xmlns="{NS}"><NFe><infNFe><ide><dhEmi>2026-12-05T10:00:00-04:00</dhEmi></ide></infNFe></NFe></nfeProc>'
        x = _emitido(env, "nfe", "X" * 44, "cancelada", xml_autorizado=aut)
        proc = (f'<procEventoNFe xmlns="{NS}" versao="1.00"><evento versao="1.00"/><retEvento versao="1.00"><infEvento>'
                f'<dhRegEvento>2026-12-01T00:10:00-03:00</dhRegEvento></infEvento></retEvento></procEventoNFe>')
        _evento(env, "nfe", "X" * 44, "110111", proc, T_NOV)
        y = _emitido(env, "nfe", "Y" * 44, "cancelada")
        _evento(env, "nfe", "Y" * 44, "110111", "<procEventoNFe><retEvento", T_NOV)
        rodar_sql(env.conn, MIG)
        assert _linha(env, x)[1] is None and _linha(env, y)[1] is None
        razoes = {r["chave"]: r["razao"] for r in RC.relatorio(env, env.company_id)["sem_data_detalhe"]}
        assert razoes == {"X" * 44: "antes_da_emissao", "Y" * 44: "xml_ilegivel"}
