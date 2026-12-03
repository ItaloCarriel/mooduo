"""Contas padrão por movimentação (regras contábeis) e por tipo de produto."""

from __future__ import annotations

from decimal import Decimal as D
from types import SimpleNamespace

from mooduo.addons.mooduo_fatura import servico as F
from mooduo.addons.mooduo_financeiro import plano_padrao
from mooduo.addons.mooduo_financeiro import regras_contabeis as R
from mooduo.orm import Filter
from mooduo.seed import cnpj_com_dv
from tests.test_entrada import _produto
from tests.test_fatura import _cliente, _partidas


def _tipo(env, codigo):
    return env["catalogo.tipo_produto"].search(Filter.and_(Filter.eq("codigo", codigo), Filter.is_null("company_id")), limit=1)


def _conta(env, codigo):
    return R.conta_por_codigo(env, codigo)


# --------------------------------------------------------------------------- o catálogo é coerente (sem banco)
def test_toda_conta_do_catalogo_existe_no_plano_padrao_ou_nas_contas_novas():
    plano = {c for c, _n, _t, _k in plano_padrao.CONTAS} | {c.codigo for c in R.CONTAS_NOVAS} | R.CONTAS_SOB_DEMANDA
    usadas = set()
    for r in R.REGRAS:
        usadas |= {r.debito, r.credito}
    for t in R.TIPOS.values():
        usadas |= {t.estoque, t.receita, t.cmv, t.despesa, t.devolucao_venda, t.devolucao_compra}
    usadas |= {codigo for codigo, _n, _t in F.CONTAS.values()}
    faltando = {c for c in usadas if c and c not in plano}
    assert not faltando, f"contas fora do plano: {sorted(faltando)}"


def test_catalogo_sem_regra_repetida_e_com_justificativa():
    chaves = [(r.codigo, r.regime) for r in R.REGRAS]
    assert len(chaves) == len(set(chaves))
    assert all(r.justificativa and r.regime in ("todos", "simples", "normal", "presumido", "real") and r.lancamento in ("automatico", "configurada")
               for r in R.REGRAS)
    assert set(R.TIPOS) == {"00", "01", "02", "03", "04", "05", "06", "07", "08", "09", "10", "99"}
    for papel, (cod, lado) in R.PAPEL_REGRA.items():
        assert papel in F.CONTAS and lado in ("debito", "credito") and any(r.codigo == cod for r in R.REGRAS)


def test_cada_movimentacao_do_pedido_tem_regra():
    codigos = {r.codigo for r in R.REGRAS}
    for esperado in ("venda_mercadoria", "devolucao_venda", "devolucao_compra", "compra_mercadoria", "frete_compra",
                     "frete_cobrado_venda", "icms_venda", "icms_st_venda", "pis_venda", "cofins_venda", "ipi_venda",
                     "difal_venda", "das_venda", "icms_credito_compra", "cmv_venda", "inventario_sobra",
                     "perda_avaria_validade", "transferencia_filial_saida", "juros_pagos", "juros_recebidos",
                     "desconto_concedido_baixa", "desconto_obtido_baixa", "tarifa_bancaria", "pdv_suprimento",
                     "pdv_sangria", "pdv_quebra_falta", "recebimento_pix", "recebimento_cartao_credito",
                     "taxa_cartao_credito", "recebimento_boleto", "adiantamento_cliente", "adiantamento_fornecedor",
                     "salario", "inss_patronal"):
        assert esperado in codigos, esperado


# --------------------------------------------------------------------------- semeadura por empresa
def test_semear_empresa_grava_tudo_uma_vez_e_nao_sobrescreve(make_env):
    with make_env("A") as env:
        plano_padrao.aplicar(env)
        R.garantir_contas(env)
        feitas = R.semear_empresa(env)
        total = env["fin.regra_contabil"].search_count(Filter.eq("company_id", env.company_id))
        assert total == len(R.REGRAS) and feitas <= len(R.REGRAS)
        assert R.semear_empresa(env) == 0                                   # repetir não duplica
        nova = _conta(env, "5.1.04.001.004")
        r = R.regra(env, "venda_mercadoria", "todos")
        r.write({"conta_credito_id": nova.id})                              # o contador ajusta uma regra
        assert R.semear_empresa(env) == 0
        assert R.regra(env, "venda_mercadoria", "todos").conta_credito_id == nova.id


def test_regime_decide_credito_de_imposto(make_env):
    with make_env("A") as env_simples:                                      # Simples Nacional
        plano_padrao.aplicar(env_simples)
        assert R.classe_regime(env_simples) == "simples"
        assert R.contas_da_regra(env_simples, "icms_credito_compra") == (None, None)      # sem crédito de ICMS
        assert R.contas_da_regra(env_simples, "pis_credito_compra") == (None, None)
        d, c = R.contas_da_regra(env_simples, "das_venda")
        assert (d.codigo, c.codigo) == ("3.2.03.001.007", "2.1.01.005.017")               # DAS
        assert R.contas_da_regra(env_simples, "icms_venda") == (None, None)               # ICMS próprio está no DAS
        d, c = R.contas_da_regra(env_simples, "icms_antecipacao_compra")
        assert d.codigo == "1.1.02.008.001"                                               # antecipação vira custo
    with make_env("C") as env_normal:                                       # Lucro Presumido/Real
        plano_padrao.aplicar(env_normal)
        assert R.classe_regime(env_normal) == "normal"
        d, c = R.contas_da_regra(env_normal, "icms_credito_compra")
        assert (d.codigo, c.codigo) == ("1.1.02.007.001", "1.1.02.008.001")
        d, c = R.contas_da_regra(env_normal, "icms_venda")
        assert (d.codigo, c.codigo) == ("3.2.03.001.004", "2.1.01.005.001")
        assert R.contas_da_regra(env_normal, "das_venda") == (None, None)
        d, c = R.contas_da_regra(env_normal, "icms_antecipacao_compra")
        assert d.codigo == "1.1.02.007.001"                                               # antecipação vira crédito (ICMS a recuperar)


def test_cada_regra_semeada_aponta_para_conta_existente(make_env):
    with make_env("C") as env:
        plano_padrao.aplicar(env)
        R.semear_empresa(env)
        for r in env["fin.regra_contabil"].search(Filter.eq("company_id", env.company_id), limit=1000):
            esperado = next(x for x in R.REGRAS if (x.codigo, x.regime) == (r.codigo, r.regime))
            if esperado.debito not in R.CONTAS_SOB_DEMANDA:
                assert bool(r.conta_debito_id) == bool(esperado.debito), r.codigo
            if esperado.credito not in R.CONTAS_SOB_DEMANDA:
                assert bool(r.conta_credito_id) == bool(esperado.credito), r.codigo


# --------------------------------------------------------------------------- tipos de produto
def test_tipos_do_sped_recebem_as_contas_sem_sobrescrever(make_env):
    with make_env("A") as env:
        plano_padrao.aplicar(env)
        t00 = _tipo(env, "00")
        propria = _conta(env, "3.1.01.001.003")
        t00.write({"conta_receita_id": propria.id})                        # configuração do contador
        R.semear_tipos(env)
        t00 = _tipo(env, "00")
        assert t00.conta_receita_id == propria.id                          # preservada
        assert _conta(env, "1.1.02.008.001").id == t00.conta_estoque_id
        assert _conta(env, "3.2.01.001.001").id == t00.conta_devolucao_venda_id
        for codigo, padrao in R.TIPOS.items():
            tipo = _tipo(env, codigo)
            assert tipo, codigo
            assert bool(tipo.conta_estoque_id) == bool(padrao.estoque), codigo           # uso e consumo, serviço, outras: sem estoque
            assert tipo.conta_receita_id and tipo.conta_devolucao_venda_id, codigo
            assert tipo.conta_devolucao_compra_id, codigo
        assert R.semear_tipos(env) == 0                                    # idempotente
        t07 = _tipo(env, "07")
        assert _conta(env, "5.1.01.001.024").id == t07.conta_despesa_id and not t07.conta_estoque_id
        t08 = _tipo(env, "08")
        assert _conta(env, "1.2.01.003.003").id == t08.conta_estoque_id


def test_compra_usa_estoque_do_tipo_e_uso_consumo_vai_para_despesa(make_env):
    with make_env("A") as env:
        plano_padrao.aplicar(env)
        R.semear_tipos(env)
        revenda = _produto(env, "RV-1", tipo_produto=_tipo(env, "00").id)
        consumo = _produto(env, "UC-1", tipo_produto=_tipo(env, "07").id)
        imob = _produto(env, "IM-1", tipo_produto=_tipo(env, "08").id)
        mp = _produto(env, "MP-1", tipo_produto=_tipo(env, "01").id)
        assert F.conta_do_item(env, "compra", revenda.id).codigo == "1.1.02.008.001"
        assert F.conta_do_item(env, "compra", consumo.id).codigo == "5.1.01.001.024"
        assert F.conta_do_item(env, "compra", imob.id).codigo == "1.2.01.003.003"
        assert F.conta_do_item(env, "compra", mp.id).codigo == "1.1.02.008.003"
        assert F.conta_do_item(env, "devolucao_compra", consumo.id).codigo == "5.1.01.001.024"
        assert F.conta_do_item(env, "devolucao_venda", revenda.id).codigo == "3.2.01.001.001"


def test_devolucao_de_venda_debita_a_deducao_da_receita_e_volta_o_custo(make_env):
    with make_env("A") as env:
        plano_padrao.aplicar(env)
        R.semear_tipos(env)
        prod = _produto(env, "DV-1", valor_compra=D("4.00"), tipo_produto=_tipo(env, "00").id)
        dev = env["fin.movimento"].create({"tipo": "devolucao_venda", "parceiro_id": _cliente(env).id, "linha_ids": [
            ("create", {"produto_id": prod.id, "nome": "Devolvido", "quantidade": D("2"), "preco_unitario": D("10")})]})
        dev = F.lancar(env, dev)
        por = {}
        for codigo, deb, cre, _t in _partidas(env, dev):
            por.setdefault(codigo, [D("0"), D("0")])
            por[codigo][0] += deb
            por[codigo][1] += cre
        assert por["3.2.01.001.001"] == [D("20.00"), D("0")]               # (-) devolução, não a receita
        assert "3.1.01.001.001" not in por
        assert por["1.1.02.008.001"] == [D("8.00"), D("0")]                # estoque volta pelo custo
        assert por["4.1.01.001.001"] == [D("0"), D("8.00")]                # CMV é revertido


def test_venda_de_tipo_sem_estoque_nao_baixa_estoque_nem_lanca_cmv(make_env):
    with make_env("A") as env:
        plano_padrao.aplicar(env)
        R.semear_tipos(env)
        prod = _produto(env, "UC-2", valor_compra=D("4.00"), tipo_produto=_tipo(env, "07").id)
        ped = env["venda.pedido"].create({"parceiro_id": _cliente(env).id, "item_ids": [("create", {
            "produto_id": prod.id, "descricao": "Consumo", "quantidade": D("3"), "preco_unitario": D("10")})]})
        fat = F.lancar(env, F.faturar_venda(env, F.confirmar_venda(env, ped)))
        tipos = {t for _c, _d, _k, t in _partidas(env, fat)}
        assert "custo" not in tipos
        codigos = {c for c, _d, _k, _t in _partidas(env, fat)}
        assert "3.3.03.001.005" in codigos and "4.1.01.001.001" not in codigos


# --------------------------------------------------------------------------- o lançamento usa a regra da empresa
def test_conta_do_papel_segue_a_regra_da_empresa(make_env):
    with make_env("A") as env:
        plano_padrao.aplicar(env)
        assert F.conta(env, "receita").codigo == "3.1.01.001.001"
        r = R.regra(env, "venda_mercadoria", "todos")
        r.write({"conta_credito_id": _conta(env, "3.1.01.001.003").id})
        assert F.conta(env, "receita").codigo == "3.1.01.001.003"
        r.write({"conta_credito_id": None})                                 # sem conta na regra: cai no padrão do plano
        assert F.conta(env, "receita").codigo == "3.1.01.001.001"
        assert F.conta(env, "cmv").codigo == "4.1.01.001.001" and F.conta(env, "estoque").codigo == "1.1.02.008.001"


def test_antecipacao_de_icms_no_simples_e_custo_e_no_normal_e_credito(make_env):
    item = SimpleNamespace(n=1, descricao="X", icms_credito=0, pis_credito=0, cofins_credito=0, icms_apurado=D("10.00"),
                           apuracao="antecipacao")
    with make_env("A") as env:
        plano_padrao.aplicar(env)
        estoque = F.conta(env, "estoque")
        deb = [p for p in F._partidas_fiscais(env, item, estoque) if p["debito"]][0]
        assert deb["conta_id"] == estoque.id
    with make_env("C") as env:
        plano_padrao.aplicar(env)
        estoque = F.conta(env, "estoque")
        deb = [p for p in F._partidas_fiscais(env, item, estoque) if p["debito"]][0]
        assert env["fin.conta"].browse([deb["conta_id"]]).codigo == "1.1.02.007.001"


def test_contas_antigas_de_imposto_agora_usam_o_plano_padrao(make_env):
    with make_env("C") as env:
        plano_padrao.aplicar(env)
        assert F.conta(env, "icms_recuperar").codigo == "1.1.02.007.001"
        assert F.conta(env, "pis_recuperar").codigo == "1.1.02.007.014"
        assert F.conta(env, "cofins_recuperar").codigo == "1.1.02.007.015"
        assert F.conta(env, "prov_icms_st").codigo == "2.4.01.003.001"
        assert F.conta(env, "prov_icms_at").codigo == "2.4.01.003.002"
        assert F.conta(env, "prov_icms_difal").codigo == "2.4.01.003.003"


# --------------------------------------------------------------------------- empresa nova e plano
def test_empresa_nova_ja_nasce_com_as_regras(make_env, companies):
    with make_env("A", allowed="ABC") as env:
        plano_padrao.aplicar(env)
        c = env["core.company"].create({
            "razao_social": "Filial Regras Ltda", "cnpj": cnpj_com_dv("774411220099"),  # só deste teste: o outro é gravado pela tela
            "uf": "AM",
            "municipio_ibge": "1302603", "segmento": "varejo", "regime_tributario": "normal"})
        from mooduo.orm import Environment
        e2 = Environment(env.conn, user_id=None, company_id=c.id, company_ids=[*env.company_ids, c.id],
                         node_id=env.node_id, node_tag=env.node_tag)
        e2.apply_db_context()                                                # a empresa nova só é visível com ela no contexto
        assert e2["fin.regra_contabil"].search_count(Filter.eq("company_id", c.id)) == len(R.REGRAS)


def test_garantir_roda_pela_subida_do_sistema(conn):
    with conn.transaction(force_rollback=True):                             # não deixa a semeadura no banco dos outros testes
        feito = R.garantir(conn)
        assert feito["empresas"] >= 3                                       # (o banco de teste pode já ter sido semeado pela subida)
        again = R.garantir(conn)
        assert again["regras"] == 0 and again["tipos"] == 0
