"""Etapa 6a, parecer do Contador 6.5: origem ``estimada`` no diagnóstico e nota baixada localmente sem lançamento.
Valores de EXEMPLO."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

from mooduo.addons.mooduo_fatura import servico as F
from mooduo.addons.mooduo_financeiro import diagnostico as G
from mooduo.addons.mooduo_financeiro import lancamentos_auto as LA
from mooduo.addons.mooduo_financeiro import plano_padrao
from mooduo.addons.mooduo_financeiro import regras_contabeis as R

from .contabil_asserts import sem_check_cancelada
from .test_fiscal_data_cancelamento import AGORA, CHAVE, XML_AUT, _nfe


def test_diagnostico_lista_a_data_estimada_para_o_contador(make_env):
    with make_env("A") as env:
        _nfe(env, situacao="cancelada", data_cancelamento=AGORA, data_cancelamento_origem="estimada")
        _nfe(env, situacao="cancelada", chave=CHAVE[:-1] + "9", data_cancelamento=AGORA,
             data_cancelamento_origem="retorno")
        item = G.item_cancelamento_estimado(env, env.company_id)
        assert item["total"] == 1
        linha = item["itens"][0]
        assert (linha["chave"], linha["origem"], linha["situacao_da_data"]) == (CHAVE, "estimada",
                                                                                 "a conferir pelo Contador")
        assert linha["data_local"] == "2026-12-02"
        assert "11_cancelamento_data_estimada" in G.diagnosticar(env, env.company_id, hoje=dt.date(2026, 12, 7))


def test_nota_baixada_localmente_nao_gera_lancamento_de_imposto(make_env, monkeypatch):
    def nao_le(*_a, **_k):
        raise AssertionError("nota com baixa local não pode chegar ao lançamento de imposto")

    with make_env("A") as env:
        sem_check_cancelada(env)
        plano_padrao.aplicar(env)
        doc = _nfe(env, situacao="cancelada", ambiente=1, data_cancelamento=AGORA, data_cancelamento_origem="local")
        monkeypatch.setattr(LA, "valores_do_xml", nao_le)
        monkeypatch.setattr(LA, "estornar", nao_le)
        LA.lancar_impostos_venda(env, env["fiscal.emitido"].browse([doc.id]))              # não lê, não estorna
        env.conn.execute("UPDATE fiscal_emitido SET situacao='autorizada', xml_autorizado=%s WHERE id=%s",
                         (XML_AUT, doc.id))                                                # mesmo se a situação mudar
        LA.lancar_impostos_venda(env, env["fiscal.emitido"].browse([doc.id]))
        assert not env.conn.execute("SELECT 1 FROM fin_movimento WHERE ref LIKE %s", (f"%:{CHAVE}",)).fetchone()
        assert G.item_lancamento_de_cancelada_local(env, env.company_id)["total"] == 0


def test_diagnostico_lista_lancamento_de_nota_baixada_localmente(make_env):
    with make_env("A") as env:
        plano_padrao.aplicar(env)
        _nfe(env, situacao="cancelada", data_cancelamento=AGORA, data_cancelamento_origem="local")
        assert G.item_lancamento_de_cancelada_local(env, env.company_id)["total"] == 0
        banco, receita = F.conta(env, "banco"), R.conta_por_codigo(env, "3.1.01.001.001")
        mov = env["fin.movimento"].create({"tipo": "lancamento", "ref": f"auto:impostos_venda:{CHAVE}",
                                           "data": dt.date(2026, 11, 30), "linha_ids": [
            ("create", {"conta_id": banco.id, "nome": "EXEMPLO", "debito": D("10"), "credito": D("0")}),
            ("create", {"conta_id": receita.id, "nome": "EXEMPLO", "debito": D("0"), "credito": D("10")})]})
        F.lancar(env, mov)
        item = G.item_lancamento_de_cancelada_local(env, env.company_id)
        assert item["total"] == 1 and item["itens"][0]["chave"] == CHAVE
        assert item["origem_confirmada"]["total"] == 0


def test_diagnostico_lista_a_fatura_da_venda_do_pdv_com_nfce_baixada_localmente(make_env):
    import pytest

    from mooduo.addons.mooduo_pos_retail import servico as S
    from tests.test_pdv_fluxo import _forma, _loja, _venda_com_itens
    from tests.test_pdv_fluxo import _produto as _produto_pdv

    with make_env("A") as env:
        if "movimento_id" not in env["pos.venda"]._fields:
            pytest.skip("venda do PDV ainda não vira fatura nesta versão")
        pix = _forma(env, "pix", "PIX")
        caixa, _s, _p = _loja(env)
        venda = _venda_com_itens(env, caixa, (_produto_pdv(env), 2))
        S.finalizar(env, venda.id, [{"forma_id": pix.id, "valor": "20.00"}], ignorar_bloqueio=True)
        fatura_id = env["pos.venda"].browse([venda.id]).movimento_id
        assert fatura_id
        _nfe(env, documento="nfce", situacao="cancelada", data_cancelamento=AGORA, data_cancelamento_origem="local",
             origem_modelo="pos.venda", origem_id=str(venda.id))
        item = G.item_lancamento_de_cancelada_local(env, env.company_id)
        assert item["total"] == 0                                          # nenhum imposto lançado
        assert item["origem_confirmada"]["total"] == 1                     # mas a venda segue confirmada: Contador decide
        linha = item["origem_confirmada"]["itens"][0]
        assert (linha["movimento_id"], linha["documento"], linha["chave"]) == (str(fatura_id), "nfce", CHAVE)
        assert linha["venda_estado"] == "paga"                             # a venda continua paga
        receb = env.conn.execute("SELECT id FROM fin_movimento WHERE ref = %s AND estado = 'lancado'",
                                 (f"auto:pdv_recebimento:{venda.id}",)).fetchone()
        assert linha["recebimento_pdv"] == ({"movimento_id": str(receb[0]),
                                             "nome": env["fin.movimento"].browse([receb[0]]).nome} if receb else None)


def _imposto_lancado(env, chave):
    banco, despesa = F.conta(env, "banco"), R.conta_por_codigo(env, "3.1.01.001.001")
    mov = env["fin.movimento"].create({"tipo": "lancamento", "ref": f"auto:impostos_venda:{chave}", "origem": LA.ORIGEM,
                                       "data": dt.date(2026, 11, 30), "linha_ids": [
        ("create", {"conta_id": despesa.id, "nome": "EXEMPLO", "debito": D("10"), "credito": D("0")}),
        ("create", {"conta_id": banco.id, "nome": "EXEMPLO", "debito": D("0"), "credito": D("10")})]})
    F.lancar(env, mov)
    return mov


def _estornos(env, mov):
    return env.conn.execute("SELECT count(*) FROM fin_movimento WHERE estorno_de = %s", (mov.id,)).fetchone()[0]


def test_data_estimada_nunca_gera_estorno_de_imposto_sozinha(make_env):
    """Parecer do Contador 7.5: origem ``estimada`` não estorna o imposto sozinha; fica listada (item 11) para o
    Contador. Origem ``retorno`` continua estornando. Origem ``local`` não estorna (nota nunca teve efeito fiscal)."""
    with make_env("A") as env:
        plano_padrao.aplicar(env)
        # estimada: o imposto lançado continua em vigor
        doc = _nfe(env, situacao="autorizada", ambiente=1)
        imp = _imposto_lancado(env, CHAVE)
        doc.write({"situacao": "cancelada", "data_cancelamento": AGORA, "data_cancelamento_origem": "estimada"})
        LA.lancar_impostos_venda(env, env["fiscal.emitido"].browse([doc.id]))          # reprocessar também não estorna
        imp = env["fin.movimento"].browse([imp.id])
        assert not imp.estornado and _estornos(env, imp) == 0
        item11 = G.item_cancelamento_estimado(env, env.company_id)
        assert item11["total"] == 1 and item11["itens"][0]["situacao_da_data"] == "a conferir pelo Contador"

        # retorno: o cancelamento com data oficial estorna o imposto (uma vez)
        chave2 = CHAVE[:-1] + "9"
        doc2 = _nfe(env, situacao="autorizada", ambiente=1, chave=chave2)
        imp2 = _imposto_lancado(env, chave2)
        doc2.write({"situacao": "cancelada", "data_cancelamento": AGORA, "data_cancelamento_origem": "retorno"})
        imp2 = env["fin.movimento"].browse([imp2.id])
        assert imp2.estornado and _estornos(env, imp2) == 1

        # local: sem estorno de imposto
        chave3 = CHAVE[:-1] + "8"
        doc3 = _nfe(env, situacao="autorizada", ambiente=1, chave=chave3)
        imp3 = _imposto_lancado(env, chave3)
        doc3.write({"situacao": "cancelada", "data_cancelamento": AGORA, "data_cancelamento_origem": "local"})
        imp3 = env["fin.movimento"].browse([imp3.id])
        assert not imp3.estornado and _estornos(env, imp3) == 0


def test_item12_ignora_a_fatura_estornada(make_env):
    """Parecer do Contador 9.2: fatura estornada (estado 'lancado' + estornado) não é 'origem confirmada'."""
    import pytest

    from mooduo.addons.mooduo_pos_retail import servico as S
    from tests.test_pdv_fluxo import _forma, _loja, _venda_com_itens
    from tests.test_pdv_fluxo import _produto as _produto_pdv

    with make_env("A") as env:
        if "movimento_id" not in env["pos.venda"]._fields:
            pytest.skip("venda do PDV ainda não vira fatura nesta versão")
        pix = _forma(env, "pix", "PIX")
        caixa, _s, _p = _loja(env)
        venda = _venda_com_itens(env, caixa, (_produto_pdv(env), 2))
        S.finalizar(env, venda.id, [{"forma_id": pix.id, "valor": "20.00"}], ignorar_bloqueio=True)
        fatura = env["fin.movimento"].browse([env["pos.venda"].browse([venda.id]).movimento_id])
        _nfe(env, documento="nfce", situacao="cancelada", data_cancelamento=AGORA, data_cancelamento_origem="local",
             origem_modelo="pos.venda", origem_id=str(venda.id))
        _nfe(env, situacao="cancelada", chave=CHAVE[:-1] + "7", data_cancelamento=AGORA,
             data_cancelamento_origem="local", origem_modelo="fin.movimento", origem_id=str(fatura.id))
        assert G.item_lancamento_de_cancelada_local(env, env.company_id)["origem_confirmada"]["total"] == 2
        F.estornar_movimento(env, fatura, "Cancelamento real: mercadoria não saiu (EXEMPLO)")
        assert env["fin.movimento"].browse([fatura.id]).estornado
        assert G.item_lancamento_de_cancelada_local(env, env.company_id)["origem_confirmada"]["total"] == 0
        # nota local apontando para o próprio movimento de estorno: a cláusula estorno_de IS NULL também a exclui
        est_id = env.conn.execute("SELECT id FROM fin_movimento WHERE estorno_de = %s", (fatura.id,)).fetchone()[0]
        _nfe(env, situacao="cancelada", chave=CHAVE[:-1] + "6", data_cancelamento=AGORA,
             data_cancelamento_origem="local", origem_modelo="fin.movimento", origem_id=str(est_id))
        assert G.item_lancamento_de_cancelada_local(env, env.company_id)["origem_confirmada"]["total"] == 0


def test_item12_ignora_o_imposto_ja_estornado_de_nota_local(make_env):
    """Parecer do Contador 11.2: a lista de impostos do item 12 também ignora lançamento já estornado."""
    with make_env("A") as env:
        plano_padrao.aplicar(env)
        doc = _nfe(env, situacao="autorizada", ambiente=1)
        imp = _imposto_lancado(env, CHAVE)
        doc.write({"situacao": "cancelada", "data_cancelamento": AGORA, "data_cancelamento_origem": "local"})
        assert G.item_lancamento_de_cancelada_local(env, env.company_id)["total"] == 1
        F.estornar_movimento(env, imp, "Cancelamento real: mercadoria não saiu (EXEMPLO)")
        assert env["fin.movimento"].browse([imp.id]).estornado
        assert G.item_lancamento_de_cancelada_local(env, env.company_id)["total"] == 0
