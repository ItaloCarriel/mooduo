"""Lançamentos automáticos das regras que antes eram só configuradas: caixa do PDV, estoque manual e impostos da venda.

Cada grupo confere as contas, o valor e que o mesmo documento não lança duas vezes."""

from __future__ import annotations

from decimal import Decimal as D

from mooduo.addons.mooduo_estoque import servico as E
from mooduo.addons.mooduo_financeiro import lancamentos_auto as L
from mooduo.addons.mooduo_financeiro import plano_padrao
from mooduo.addons.mooduo_financeiro import regras_contabeis as R
from mooduo.addons.mooduo_pos_retail import servico as S
from mooduo.orm import Filter
from tests.test_entrada import _produto
from tests.test_fatura import _partidas
from tests.test_pdv_fluxo import _forma, _loja, _venda_com_itens
from tests.test_pdv_fluxo import _produto as _produto_pdv


def _regime(env, regime):
    env["core.company"].browse([env.company_id]).write({"regime_tributario": regime})
    R.limpar_cache(env)


def _auto(env, codigo, chave):
    return list(env["fin.movimento"].search(Filter.eq("ref", L.referencia(codigo, chave)), limit=10))


def _contas(env, codigo):
    d, c = R.contas_da_regra(env, codigo)
    return d.codigo, c.codigo


def _tipo(env, codigo):
    return env["catalogo.tipo_produto"].search(Filter.and_(Filter.eq("codigo", codigo), Filter.is_null("company_id")), limit=1)


# --------------------------------------------------------------------------- caixa do PDV
def test_sangria_e_suprimento_lancam_entre_caixa_geral_e_gaveta(make_env):
    with make_env("C") as env:
        plano_padrao.aplicar(env)
        _caixa, sessao, _p = _loja(env)
        sang = S.sangria(env, sessao.id, "50.00", "Retirada para o cofre")
        sup = S.suprimento(env, sessao.id, "20.00", "Troco reforçado")
        [m1] = _auto(env, "pdv_sangria", sang.id)
        [m2] = _auto(env, "pdv_suprimento", sup.id)
        geral, gaveta = _contas(env, "pdv_sangria")
        assert m1.estado == "lancado" and m1.tipo == "lancamento" and m1.origem == L.ORIGEM
        assert [(c, d, k) for c, d, k, _t in _partidas(env, m1)] == [(geral, D("50.00"), D("0")), (gaveta, D("0"), D("50.00"))]
        assert [(c, d, k) for c, d, k, _t in _partidas(env, m2)] == [(gaveta, D("20.00"), D("0")), (geral, D("0"), D("20.00"))]
        L.lancar_caixa(env, sang)                                    # mesmo movimento de novo: não duplica
        assert len(_auto(env, "pdv_sangria", sang.id)) == 1


def test_quebra_de_caixa_lanca_falta_e_sobra_so_do_dinheiro(make_env):
    with make_env("C") as env:
        plano_padrao.aplicar(env)
        dinheiro = _forma(env, "dinheiro", "Dinheiro")
        caixa, sessao, _p = _loja(env)
        venda = _venda_com_itens(env, caixa, (_produto_pdv(env), 2))
        S.finalizar(env, venda.id, [{"forma_id": dinheiro.id, "valor": "20.00"}])
        S.fechar_sessao(env, sessao.id, {dinheiro.id: D("119.00")})   # sistema 120,00: falta 1,00
        [conf] = list(env["fin.sessao_forma"].search(Filter.eq("sessao_id", sessao.id), limit=5))
        [mov] = _auto(env, "pdv_quebra_falta", conf.id)
        despesa, gaveta = _contas(env, "pdv_quebra_falta")
        assert despesa == "5.1.01.001.056"
        assert [(c, d, k) for c, d, k, _t in _partidas(env, mov)] == [(despesa, D("1.00"), D("0")), (gaveta, D("0"), D("1.00"))]
        assert not _auto(env, "pdv_quebra_sobra", conf.id)
        _c2, sessao2, _p2 = _loja(env)
        S.fechar_sessao(env, sessao2.id, {dinheiro.id: D("102.50")})  # fundo 100,00: sobra 2,50
        [conf2] = list(env["fin.sessao_forma"].search(Filter.eq("sessao_id", sessao2.id), limit=5))
        [mov2] = _auto(env, "pdv_quebra_sobra", conf2.id)
        gaveta2, receita = _contas(env, "pdv_quebra_sobra")
        assert receita == "3.3.03.001.008"
        assert [(c, d, k) for c, d, k, _t in _partidas(env, mov2)] == [(gaveta2, D("2.50"), D("0")), (receita, D("0"), D("2.50"))]


def test_fechamento_sem_diferenca_nao_lanca_quebra(make_env):
    with make_env("C") as env:
        plano_padrao.aplicar(env)
        dinheiro = _forma(env, "dinheiro", "Dinheiro")
        _caixa, sessao, _p = _loja(env)
        S.fechar_sessao(env, sessao.id, {dinheiro.id: D("100.00")})
        [conf] = list(env["fin.sessao_forma"].search(Filter.eq("sessao_id", sessao.id), limit=5))
        assert not _auto(env, "pdv_quebra_falta", conf.id) and not _auto(env, "pdv_quebra_sobra", conf.id)


# --------------------------------------------------------------------------- estoque manual
def test_ajuste_de_inventario_e_perda_lancam_pelo_custo_no_estoque_do_tipo(make_env):
    with make_env("C") as env:
        plano_padrao.aplicar(env)
        R.semear_tipos(env)
        prod = _produto(env, "INV-1", valor_compra=D("4.00"), tipo_produto=_tipo(env, "00").id)
        estoque = R.TIPOS["00"].estoque
        E.lancar(env, produto_id=prod.id, tipo="entrada", quantidade_=D("10"), motivo="ajuste")
        E.lancar(env, produto_id=prod.id, tipo="saida", quantidade_=D("2"), motivo="ajuste")
        E.lancar(env, produto_id=prod.id, tipo="saida", quantidade_=D("1"), motivo="perda")
        E.lancar(env, produto_id=prod.id, tipo="saida", quantidade_=D("1"), motivo="entrega")
        movs = {m.motivo + ":" + m.tipo: m for m in env["estoque.movimento"].search(
            Filter.eq("produto_id", prod.id), limit=10)}
        [sobra] = _auto(env, "inventario_sobra", movs["ajuste:entrada"].id)
        [falta] = _auto(env, "inventario_falta", movs["ajuste:saida"].id)
        [perda] = _auto(env, "perda_avaria_validade", movs["perda:saida"].id)
        assert [(c, d, k) for c, d, k, _t in _partidas(env, sobra)] == [(estoque, D("40.00"), D("0")),
                                                                       ("3.3.03.001.007", D("0"), D("40.00"))]
        assert [(c, d, k) for c, d, k, _t in _partidas(env, falta)] == [("5.1.01.001.054", D("8.00"), D("0")),
                                                                       (estoque, D("0"), D("8.00"))]
        assert [(c, d, k) for c, d, k, _t in _partidas(env, perda)] == [("5.1.01.001.054", D("4.00"), D("0")),
                                                                       (estoque, D("0"), D("4.00"))]
        assert env["fin.movimento"].search_count(Filter.and_(
            Filter.eq("origem", L.ORIGEM), Filter.ilike("ref", f"%{movs['entrega:saida'].id}"))) == 0
        L.lancar_estoque(env, movs["perda:saida"])                    # de novo: não duplica
        assert len(_auto(env, "perda_avaria_validade", movs["perda:saida"].id)) == 1


def test_estoque_de_item_sem_estoque_nao_lanca(make_env):
    with make_env("C") as env:
        plano_padrao.aplicar(env)
        R.semear_tipos(env)
        prod = _produto(env, "UC-9", valor_compra=D("4.00"), tipo_produto=_tipo(env, "07").id)
        E.lancar(env, produto_id=prod.id, tipo="entrada", quantidade_=D("3"), motivo="ajuste")
        [mov] = list(env["estoque.movimento"].search(Filter.eq("produto_id", prod.id), limit=1))
        assert not _auto(env, "inventario_sobra", mov.id)


# --------------------------------------------------------------------------- impostos da venda
NFE = """<NFe><infNFe><ide><tpNF>1</tpNF><finNFe>1</finNFe></ide><total><ICMSTot><vBC>1000.00</vBC>
<vICMS>180.00</vICMS><vICMSUFDest>{difal}</vICMSUFDest><vProd>1000.00</vProd><vDesc>0.00</vDesc><vPIS>{pis}</vPIS>
<vCOFINS>{cofins}</vCOFINS><vNF>1000.00</vNF></ICMSTot></total></infNFe></NFe>"""


def _emitido(env, chave, *, ambiente=1, situacao="autorizada", pis="0.00", cofins="0.00", difal="0.00", tpnf=1):
    xml = NFE.format(pis=pis, cofins=cofins, difal=difal).replace("<tpNF>1</tpNF>", f"<tpNF>{tpnf}</tpNF>")
    return env["fiscal.emitido"].create({"company_id": env.company_id, "documento": "nfe", "chave": chave, "modelo": 55,
                                         "ambiente": ambiente, "serie": 1, "numero": 7, "situacao": situacao,
                                         "xml_autorizado": xml})


def _por_conta(env, mov):
    out = {}
    for c, d, k, _t in _partidas(env, mov):
        out[c] = out.get(c, D("0")) + d - k
    return out


def test_impostos_da_venda_no_presumido_usam_a_aliquota_cumulativa(make_env):
    with make_env("C") as env:
        plano_padrao.aplicar(env)
        _regime(env, "presumido")
        em = _emitido(env, "35261100000000000100550010000000071000000071")
        [mov] = _auto(env, "impostos_venda", em.chave)
        saldo = _por_conta(env, mov)
        assert saldo["3.2.03.001.004"] == D("180.00") and saldo["2.1.01.005.001"] == D("-180.00")   # ICMS
        assert saldo["3.2.03.001.002"] == D("6.50") and saldo["2.1.01.005.006"] == D("-6.50")       # PIS 0,65%
        assert saldo["3.2.03.001.003"] == D("30.00") and saldo["2.1.01.005.008"] == D("-30.00")     # COFINS 3%
        em.write({"motivo": "reprocessado"})                                                      # nova gravação: não duplica
        assert len(_auto(env, "impostos_venda", em.chave)) == 1
        em.write({"situacao": "cancelada"})                                                       # cancelou: estorna uma vez
        mov = env["fin.movimento"].browse([mov.id])
        assert mov.estornado
        assert env["fin.movimento"].search_count(Filter.eq("estorno_de", mov.id)) == 1
        em.write({"motivo": "cancelada de novo"})
        assert env["fin.movimento"].search_count(Filter.eq("estorno_de", mov.id)) == 1


def test_impostos_da_venda_no_real_usam_os_valores_da_nota(make_env):
    with make_env("C") as env:
        plano_padrao.aplicar(env)
        _regime(env, "real")
        em = _emitido(env, "35261100000000000100550010000000081000000081", pis="16.50", cofins="76.00", difal="20.00")
        [mov] = _auto(env, "impostos_venda", em.chave)
        saldo = _por_conta(env, mov)
        assert saldo["3.2.03.001.002"] == D("16.50") and saldo["3.2.03.001.003"] == D("76.00")
        assert saldo["5.1.03.002.002"] == D("20.00") and saldo["2.1.01.005.004"] == D("-20.00")     # DIFAL


def test_impostos_da_venda_no_simples_so_difal_e_homologacao_ou_entrada_nao_lancam(make_env):
    with make_env("C") as env:
        plano_padrao.aplicar(env)
        _regime(env, "simples")
        em = _emitido(env, "35261100000000000100550010000000091000000091", difal="20.00")
        [mov] = _auto(env, "impostos_venda", em.chave)
        assert set(_por_conta(env, mov)) == {"5.1.03.002.002", "2.1.01.005.004"}
        _regime(env, "real")
        hom = _emitido(env, "35261100000000000100550010000000101000000101", ambiente=2)
        ent = _emitido(env, "35261100000000000100550010000000111000000111", tpnf=0)
        assert not _auto(env, "impostos_venda", hom.chave) and not _auto(env, "impostos_venda", ent.chave)


def test_regras_ligadas_aparecem_como_ja_lanca(make_env):
    ligadas = {"pdv_suprimento", "pdv_sangria", "pdv_quebra_falta", "pdv_quebra_sobra", "inventario_sobra",
               "inventario_falta", "perda_avaria_validade", "icms_venda", "pis_venda", "cofins_venda", "issqn_venda",
               "difal_venda"}
    assert all(r.lancamento == "automatico" for r in R.REGRAS if r.codigo in ligadas)
    with make_env("C") as env:
        plano_padrao.aplicar(env)
        R.semear_empresa(env)
        rec = env["fin.regra_contabil"].search(Filter.and_(Filter.eq("company_id", env.company_id),
                                                           Filter.eq("codigo", "pdv_sangria")), limit=1)
        rec.write({"lancamento": "configurada"})                    # banco de antes deste código
        R.semear_empresa(env)
        assert env["fin.regra_contabil"].browse([rec.id]).lancamento == "automatico"
