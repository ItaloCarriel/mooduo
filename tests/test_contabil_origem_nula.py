"""Acompanhamento do #225 (parecer do Contador 12.4 e 12.6): origem nula, estado da origem no relatório, data do
estorno por retorno e CHECK cancelada <=> data (0012). Valores de EXEMPLO."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import psycopg
import pytest

from mooduo.addons.mooduo_fatura import servico as F
from mooduo.addons.mooduo_financeiro import diagnostico as G
from mooduo.addons.mooduo_financeiro import plano_padrao
from mooduo.addons.mooduo_fiscal_br import relatorio_cancelamento as RC
from mooduo.addons.mooduo_fiscal_br import servico as FS
from mooduo.orm import Filter

from .contabil_asserts import rodar_sql
from .test_fiscal_data_cancelamento import CHAVE, _nfe
from .test_fiscal_data_cancelamento_contabil import _imposto_lancado

PASTA = Path(FS.__file__).parent
MIG = PASTA / "migrations" / "0012_cancelada_data_check.sql"
REV = PASTA / "migrations_reverso" / "0012_reverso.sql"
CHECK = "fiscal_emitido_cancelada_data_check"
# 01/12 12:00 UTC é 01/12 em qualquer fuso do Brasil; "hoje" dos testes nunca é essa data
RETORNO = dt.datetime(2026, 12, 1, 12, 0, tzinfo=dt.timezone.utc)


def _sem_check(env):
    """Simula o legado: cancelada sem data (o CHECK da 0012 só recusa gravação nova). Desfeito com a transação."""
    env.conn.execute(f"ALTER TABLE fiscal_emitido DROP CONSTRAINT IF EXISTS {CHECK}")


def _estornos(env, mov):
    return list(env["fin.movimento"].search(Filter.eq("estorno_de", mov.id)))


# ------------------------------------------------------------------ (a) origem nula = estimada
def test_origem_nula_nao_estorna_imposto_e_vai_para_a_conferencia(make_env):
    with make_env("A") as env:
        plano_padrao.aplicar(env)
        _sem_check(env)
        doc = _nfe(env, situacao="autorizada", ambiente=1)
        imp = _imposto_lancado(env, CHAVE)
        doc.write({"situacao": "cancelada"})                          # legado: sem data e sem origem
        assert env["fiscal.emitido"].browse([doc.id]).data_cancelamento_origem is None
        assert not env["fin.movimento"].browse([imp.id]).estornado and _estornos(env, imp) == []
        item = G.item_cancelamento_estimado(env, env.company_id)
        assert item["total"] == 1 and item["itens"][0]["origem"] == "nula"
        assert item["itens"][0]["data_cancelamento"] is None
        assert "a conferir pelo Contador" in item["itens"][0]["situacao_da_data"]


# ------------------------------------------------------------------ (b) relatório: estado da origem
def test_relatorio_sem_evento_mostra_o_estado_da_fatura_de_origem(make_env):
    with make_env("A") as env:
        plano_padrao.aplicar(env)
        _sem_check(env)
        lancada = _imposto_lancado(env, CHAVE)
        _nfe(env, situacao="cancelada", origem_modelo="fin.movimento", origem_id=str(lancada.id))
        estornada = _imposto_lancado(env, CHAVE[:-1] + "9")
        F.estornar_movimento(env, estornada, "Cancelamento real: mercadoria não saiu (EXEMPLO)")
        _nfe(env, situacao="cancelada", chave=CHAVE[:-1] + "9", origem_modelo="fin.movimento", origem_id=str(estornada.id))
        rascunho = env["fin.movimento"].create({"tipo": "lancamento", "diario_id": F.diario(env, "lancamento").id,
                                                "data": dt.date(2026, 11, 30)})
        F.estornar_movimento(env, rascunho, "Cancelamento real: mercadoria não saiu (EXEMPLO)")     # rascunho -> cancelado
        _nfe(env, situacao="cancelada", chave=CHAVE[:-1] + "8", origem_modelo="fin.movimento", origem_id=str(rascunho.id))
        _nfe(env, situacao="cancelada", chave=CHAVE[:-1] + "7")                                      # sem origem registrada
        rel = RC.relatorio(env, env.company_id)
        por_chave = {d["chave"]: d for d in rel["sem_data_detalhe"]}
        assert {d["razao"] for d in por_chave.values()} == {"sem_evento"}
        assert por_chave[CHAVE]["estado_da_origem"]["fatura"]["estado"] == "lancada"
        assert por_chave[CHAVE[:-1] + "9"]["estado_da_origem"]["fatura"]["estado"] == "estornada"
        assert por_chave[CHAVE[:-1] + "8"]["estado_da_origem"]["fatura"]["estado"] == "cancelada"
        assert por_chave[CHAVE[:-1] + "7"]["estado_da_origem"]["nota"] == "nota sem origem registrada"


def test_relatorio_sem_evento_mostra_venda_do_pdv_e_a_fatura(make_env):
    from mooduo.addons.mooduo_pos_retail import servico as S
    from tests.test_pdv_fluxo import _forma, _loja, _venda_com_itens
    from tests.test_pdv_fluxo import _produto as _produto_pdv

    with make_env("A") as env:
        if "movimento_id" not in env["pos.venda"]._fields:
            pytest.skip("venda do PDV ainda não vira fatura nesta versão")
        plano_padrao.aplicar(env)
        _sem_check(env)
        pix = _forma(env, "pix", "PIX")
        caixa, _s, _p = _loja(env)
        venda = _venda_com_itens(env, caixa, (_produto_pdv(env), 2))
        S.finalizar(env, venda.id, [{"forma_id": pix.id, "valor": "20.00"}], ignorar_bloqueio=True)
        fatura = env["fin.movimento"].browse([env["pos.venda"].browse([venda.id]).movimento_id])
        _nfe(env, documento="nfce", situacao="cancelada", origem_modelo="pos.venda", origem_id=str(venda.id))
        det = RC.relatorio(env, env.company_id)["sem_data_detalhe"][0]["estado_da_origem"]
        assert det["venda_pdv"]["estado"] == env["pos.venda"].browse([venda.id]).estado
        assert det["fatura"]["estado"] == "lancada" and det["fatura"]["nome"] == fatura.nome
        F.estornar_movimento(env, fatura, "Cancelamento real: mercadoria não saiu (EXEMPLO)")
        det = RC.relatorio(env, env.company_id)["sem_data_detalhe"][0]["estado_da_origem"]
        assert det["fatura"]["estado"] == "estornada"


# ------------------------------------------------------------------ (c) data do estorno
def test_estornar_movimento_recebe_a_data(make_env):
    with make_env("A") as env:
        plano_padrao.aplicar(env)
        mov = _imposto_lancado(env, CHAVE)
        rev = F.estornar_movimento(env, mov, "Cancelamento real: mercadoria não saiu (EXEMPLO)", data=dt.date(2026, 12, 3))
        assert rev.data == dt.date(2026, 12, 3)
        outro = _imposto_lancado(env, CHAVE[:-1] + "9")
        assert F.estornar_movimento(env, outro).data == F._hoje(env)         # sem data: hoje, como antes


def test_estorno_por_retorno_sai_na_data_local_do_cancelamento(make_env):
    with make_env("A") as env:
        plano_padrao.aplicar(env)
        doc = _nfe(env, situacao="autorizada", ambiente=1)
        imp = _imposto_lancado(env, CHAVE)
        doc.write({"situacao": "cancelada", "data_cancelamento": RETORNO, "data_cancelamento_origem": "retorno"})
        [rev] = _estornos(env, imp)
        assert env["fin.movimento"].browse([imp.id]).estornado
        assert rev.data == dt.date(2026, 12, 1) != F._hoje(env)


# ------------------------------------------------------------------ (d) migração 0012
def test_check_cancelada_se_e_somente_se_data(make_env):
    with make_env("A") as env:
        doc = _nfe(env, situacao="autorizada")
        with pytest.raises(psycopg.errors.CheckViolation):                    # cancelada sem data
            with env.conn.transaction():
                env.conn.execute("UPDATE fiscal_emitido SET situacao = 'cancelada' WHERE id = %s", (doc.id,))
        with pytest.raises(psycopg.errors.CheckViolation):                    # data em nota que não está cancelada
            with env.conn.transaction():
                env.conn.execute("UPDATE fiscal_emitido SET data_cancelamento = %s, data_cancelamento_origem = 'retorno' "
                                 "WHERE id = %s", (RETORNO, doc.id))
        env.conn.execute("UPDATE fiscal_emitido SET situacao = 'cancelada', data_cancelamento = %s, "
                         "data_cancelamento_origem = 'retorno' WHERE id = %s", (RETORNO, doc.id))


def _tem_check(env) -> bool:
    return bool(env.conn.execute("SELECT 1 FROM pg_constraint WHERE conname = %s", (CHECK,)).fetchone())


def test_migracao_0012_idempotente_e_reversivel(make_env):
    with make_env("A") as env:
        assert _tem_check(env)
        rodar_sql(env.conn, MIG)                                             # segunda execução: nada muda
        assert _tem_check(env)
        rodar_sql(env.conn, REV)
        assert not _tem_check(env)
        rodar_sql(env.conn, MIG)
        assert _tem_check(env)


def test_migracao_0012_com_legado_violando_entra_not_valid(make_env):
    with make_env("A") as env:
        _sem_check(env)
        legado = _nfe(env, situacao="cancelada")                              # cancelada sem data (legado)
        rodar_sql(env.conn, MIG)
        convalidado = env.conn.execute("SELECT convalidated FROM pg_constraint WHERE conname = %s", (CHECK,)).fetchone()[0]
        assert convalidado is False                                           # entrou, sem recusar o legado
        assert env["fiscal.emitido"].browse([legado.id]).situacao == "cancelada"
