"""Admissão real interna, nunca usada por canal comercial nesta etapa."""
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal as D
from uuid import uuid4

import pytest
from psycopg.errors import CheckViolation

from mooduo.addons.mooduo_catalogo import promocoes_uso as U
from mooduo.addons.mooduo_catalogo.promocoes import simular
from mooduo import clock
from mooduo.addons.mooduo_entrada import promocoes_brinde_fiscal as F
from mooduo.addons.mooduo_entrada.promocoes_brindes import (
    _reservar_plano, cotar_fiscal, revalidar_reserva_fiscal,
)
from mooduo.orm import AccessError, Environment, Filter
from tests.test_promocoes_brinde_estoque import _mov
from tests.test_promocoes_uso import _cenario, _cenario_brinde, _pedido


def _cenario_admissao(env):
    _, compra = _cenario(env)
    campanha, regra, produto = _cenario_brinde(env, compra)
    # Somente fixture: campanhas com brinde não podem ser liberadas pelo ORM.
    env.conn.execute("UPDATE catalogo_promocao SET estado='liberada' WHERE id=%s", (campanha.id,))
    ponto = env["estoque.ponto"].create({"nome": "Admissão brinde " + uuid4().hex})
    itens, ctx = _pedido(env, compra)
    regras, saldos, _ = U._regras_e_saldos(env, ctx, env.company_id, planejar_brindes=True)
    resultado = simular(itens, regras, ctx, saldo_limites=saldos)
    assert resultado.liquido == D("100")
    assert len(resultado.brindes) == 1
    return ponto.id, produto.id, regra.id, itens, ctx, resultado.brindes


def _estoque(env, ponto, produto, quantidade=1, custo="3.50"):
    movimento = _mov(env, ponto, produto, quantidade)
    env.conn.execute("UPDATE estoque_movimento SET custo_unitario=%s WHERE id=%s", (D(custo), movimento))
    return movimento



def _admin(env):
    admin = env.conn.execute("SELECT id FROM core_user WHERE login='admin'").fetchone()[0]
    return Environment(env.conn, user_id=admin, company_id=env.company_id,
                       company_ids=env.company_ids, node_id=env.node_id, node_tag=env.node_tag)


def _preparar_admissao(env):
    ponto, produto, regra, itens, ctx, plano = _cenario_admissao(env)
    env.conn.execute("UPDATE core_company SET regime_tributario='simples', uf='RO', "
                     "municipio_ibge='1100205',municipio='Porto Velho' WHERE id=%s", (env.company_id,))
    ncm = env["fiscal.ncm"].search(Filter.eq("codigo", "39269090"), limit=1)
    if not ncm:
        ncm = env["fiscal.ncm"].create({"codigo": "39269090", "descricao": "NCM sintético",
                                       "company_id": env.company_id})
    env.conn.execute("UPDATE core_produto SET ncm_id=%s,origem_mercadoria='0' WHERE id=%s", (ncm.id, produto))
    # Gerado exclusivamente para o banco de testes; sem dados de um cliente real.
    cpf = str(uuid4().int % 1000000000).zfill(9)
    for tam in (9, 10):
        cpf += str((sum(int(cpf[i]) * (tam + 1 - i) for i in range(tam)) * 10) % 11 % 10)
    parceiro = env["core.parceiro"].create({"nome": "Destinatário sintético " + uuid4().hex,
        "company_id": env.company_id, "cpf_cnpj": cpf, "estado": "RO", "municipio_ibge": "1100205",
        "cidade": "Porto Velho", "logradouro": "Rua Teste", "numero": "1",
        "bairro": "Teste", "cep": "76800000", "eh_cliente": True})
    doc = {"pedido": "sintetico", "parceiro": str(parceiro.id), "consumidor_final": True}
    admin = _admin(env)
    admin.apply_db_context()
    dia = clock.hoje(admin)
    cfg = F.cadastrar(admin, produto=produto, ponto=ponto, uf_destino="RO", municipio_destino="1100205",
                      ind_ie=9, ind_final=True, inicio=dia, fim=dia + timedelta(days=2),
                      dados={"natureza": "REMESSA TESTE", "cfop": "5910", "valor_unitario": "8.2",
                             "fundamento": "Cenário sintético", "icms": {"cst": "102", "orig": "0"},
                             "pis": {"cst": "08"}, "cofins": {"cst": "08"}, "ipi": None, "ibscbs": None})
    F.aprovar(admin, cfg, motivo="Apenas fixture", cest_nao_aplicavel=True)
    env.apply_db_context()
    fiscal = cotar_fiscal(env, plano, ponto_id=ponto, documento=doc)
    return ponto, produto, regra, itens, ctx, plano, (doc, fiscal)


def _admitir(env, ref, itens, ctx, plano, ponto, *, prova, total=100, documento=None):
    doc, fiscal = prova
    return _reservar_plano(env, ref, itens, ctx, total_esperado=total,
                          brindes_esperados=plano, ponto_id=ponto,
                          documento={**doc, **(documento or {})}, fiscal_esperado=fiscal)



def test_admissao_atomicidade_idempotencia_custo_e_cota(make_env):
    with make_env("A") as env:
        ponto, presente, regra, itens, ctx, plano, prova = _preparar_admissao(env)
        entrada = _estoque(env, ponto, presente)
        ref = uuid4().hex
        uso = _admitir(env, ref, itens, ctx, plano, ponto, prova=prova)
        assert uso["estado"] == "reservado"
        assert uso["liquido"] == D("100")
        assert uso["snapshot"]["brindes"][0]["custo_unitario"] == "3.5"
        assert uso["snapshot"]["brindes"][0]["ponto"] == str(ponto)
        assert env.conn.execute("SELECT quantidade_elegivel,quantidade_brinde,custo_unitario "
                                "FROM catalogo_promocao_brinde WHERE uso_id=%s", (uso["id"],)).fetchone() == (
                                    D("2"), D("1"), D("3.5"))
        assert env.conn.execute("SELECT count(*) FROM estoque_promocao_brinde WHERE uso_id=%s",
                                (uso["id"],)).fetchone()[0] == 1
        assert env.conn.execute("SELECT count(*) FROM estoque_movimento WHERE produto_id=%s",
                                (presente,)).fetchone()[0] == 1
        # Alteração de custo de estoque não reprecifica nem altera custo congelado.
        env.conn.execute("UPDATE estoque_movimento SET custo_unitario=5 WHERE id=%s", (entrada,))
        assert _admitir(env, ref, itens, ctx, plano, ponto, prova=prova) == uso
        with pytest.raises(ValueError, match="outros dados"):
            _admitir(env, ref, itens, ctx, plano, ponto, prova=prova, documento={"pedido": "outro"})
        with pytest.raises(ValueError, match="outros dados"):
            U.reservar(env, ref, itens, ctx, total_esperado=100, documento={"pedido": "sintetico"})
        with pytest.raises(ValueError, match="conciliação"):
            U.transicionar(env, ctx.canal, ref, "liberado")
        _, saldos, _ = U._regras_e_saldos(env, ctx, env.company_id, planejar_brindes=True)
        assert saldos[str(regra)] == D("3")
        ref2 = uuid4().hex
        with pytest.raises(ValueError, match="Estoque insuficiente"):
            _admitir(env, ref2, itens, ctx, plano, ponto, prova=prova)
        assert not U._buscar(env, env.company_id, ctx.canal, ref2)
        _, saldos, _ = U._regras_e_saldos(env, ctx, env.company_id, planejar_brindes=True)
        assert saldos[str(regra)] == D("3")


def test_admissao_rejeita_plano_obsoleto_e_sem_custo(make_env):
    with make_env("A") as env:
        ponto, presente, _, itens, ctx, plano, prova = _preparar_admissao(env)
        entrada = _estoque(env, ponto, presente, custo="0")
        ref = uuid4().hex
        with pytest.raises(ValueError, match="custo unitário"):
            _admitir(env, ref, itens, ctx, plano, ponto, prova=prova)
        env.conn.execute("UPDATE estoque_movimento SET custo_unitario=3 WHERE id=%s", (entrada,))
        with pytest.raises(ValueError, match="plano de brindes mudou"):
            _admitir(env, ref, itens, ctx, (replace(plano[0], quantidade=D("2")),), ponto, prova=prova)
        with pytest.raises(ValueError, match="plano de brindes mudou"):
            _admitir(env, ref, itens, ctx, plano, ponto, prova=prova, total=99)
        with pytest.raises(ValueError, match="precisão"):
            _admitir(env, ref, itens, ctx, (replace(plano[0], quantidade=D(".0001")),), ponto, prova=prova)
        env.conn.execute("UPDATE core_produto SET controla_lote=true WHERE id=%s", (presente,))
        with pytest.raises(ValueError, match="Produto físico"):
            _admitir(env, ref, itens, ctx, plano, ponto, prova=prova)
        assert not U._buscar(env, env.company_id, ctx.canal, ref)


def test_admissao_isolamento_ab_e_ponto_explicito(make_env):
    with make_env("A", allowed="AB") as env:
        ponto, presente, _, itens, ctx, plano, prova = _preparar_admissao(env)
        _estoque(env, ponto, presente)
        b = next(cid for cid in env.company_ids if cid != env.company_id)
        eb = Environment(env.conn, user_id=None, company_id=b, company_ids=[b])
        eb.apply_db_context()
        ponto_b = eb["estoque.ponto"].create({"nome": "Brinde B " + uuid4().hex}).id
        env.apply_db_context()
        ref = uuid4().hex
        with pytest.raises(ValueError, match="Ponto de estoque"):
            _admitir(env, ref, itens, ctx, plano, ponto_b, prova=prova)
        with pytest.raises(AccessError):
            _admitir(env, ref, itens, replace(ctx, empresa=str(b)), plano, ponto, prova=prova)
        assert not U._buscar(env, env.company_id, ctx.canal, ref)
        assert _admitir(env, ref, itens, ctx, plano, ponto, prova=prova)["estado"] == "reservado"


def test_falha_da_segunda_reserva_desfaz_primeira_e_historico(make_env):
    with make_env("A") as env:
        ponto, presente, regra, itens, ctx, plano, prova = _preparar_admissao(env)
        _estoque(env, ponto, presente)
        ref = uuid4().hex
        dois_itens = itens + [replace(itens[0], id="2")]
        dois_brindes = plano + (replace(plano[0], item="2"),)
        with pytest.raises(ValueError, match="Estoque insuficiente"):
            _admitir(env, ref, dois_itens, ctx, dois_brindes, ponto, prova=prova, total=200)
        assert not U._buscar(env, env.company_id, ctx.canal, ref)
        assert env.conn.execute("SELECT count(*) FROM catalogo_promocao_brinde WHERE regra_id=%s",
                                (regra,)).fetchone()[0] == 0
        assert env.conn.execute("SELECT count(*) FROM estoque_promocao_brinde WHERE regra_id=%s",
                                (regra,)).fetchone()[0] == 0
        assert _admitir(env, ref, itens, ctx, plano, ponto, prova=prova)["estado"] == "reservado"


def test_reserva_revalida_prova_fiscal_destino_e_revogacao_sem_liberar(make_env):
    with make_env("A") as env:
        ponto, presente, _, itens, ctx, plano, prova = _preparar_admissao(env)
        _estoque(env, ponto, presente, quantidade=2)
        doc, fiscal = prova
        ref = uuid4().hex
        uso = _admitir(env, ref, itens, ctx, plano, ponto, prova=prova)
        assert uso["snapshot"]["brindes"][0]["fiscal"]["destino"] == fiscal["destino"]
        assert uso["snapshot"]["brindes"][0]["fiscal"]["aprovacao"] == fiscal["aprovacoes"][str(presente)]
        assert "cpf_cnpj" not in fiscal["destino"]
        assert revalidar_reserva_fiscal(env, ctx.canal, ref, documento=doc)["id"] == uso["id"]
        with pytest.raises(CheckViolation, match="Snapshot de promoção imutável"), env.conn.transaction():
            env.conn.execute("UPDATE catalogo_promocao_uso SET snapshot='{}' WHERE id=%s", (uso["id"],))
        with pytest.raises(ValueError, match="Documento comercial"):
            revalidar_reserva_fiscal(env, ctx.canal, ref, documento={**doc, "consumidor_final": False})
        env.conn.execute("UPDATE core_parceiro SET numero='22' WHERE id=%s", (doc["parceiro"],))
        with pytest.raises(ValueError, match="Prova fiscal"):
            revalidar_reserva_fiscal(env, ctx.canal, ref, documento=doc)
        with pytest.raises(ValueError, match="Prova fiscal"):
            _admitir(env, uuid4().hex, itens, ctx, plano, ponto, prova=prova)
        env.conn.execute("UPDATE core_parceiro SET numero='1' WHERE id=%s", (doc["parceiro"],))
        admin = _admin(env)
        admin.apply_db_context()
        cfg = fiscal["aprovacoes"][str(presente)]["minuta"]["id"]
        F.revogar(admin, cfg, motivo="Revogação sintética")
        env.apply_db_context()
        with pytest.raises(ValueError, match="revogada"):
            revalidar_reserva_fiscal(env, ctx.canal, ref, documento=doc)
        with pytest.raises(ValueError, match="revogada"):
            _admitir(env, ref, itens, ctx, plano, ponto, prova=prova)
        assert U._buscar(env, env.company_id, ctx.canal, ref)["estado"] == "reservado"
        assert env.conn.execute("SELECT count(*) FROM estoque_promocao_brinde WHERE uso_id=%s",
                                (uso["id"],)).fetchone()[0] == 1


def test_previa_nfe_so_reserva_atual_sem_efeitos_comerciais(make_env):
    from mooduo.addons.mooduo_entrada.promocoes_brinde_nfe import previa_homologacao

    with make_env("A") as env:
        ponto, presente, _, itens, ctx, plano, prova = _preparar_admissao(env)
        _estoque(env, ponto, presente)
        # Apenas dados da fixture: CNPJ criado pelo seed, endereço e IE
        # sintéticos. A prévia não recebe parâmetros de numeração real.
        env.conn.execute("UPDATE core_company SET inscricao_estadual='00000000000000',"
                         "logradouro='Rua Teste',numero='1',bairro='Teste',cep='76800000' "
                         "WHERE id=%s", (env.company_id,))
        doc, _ = prova
        ref = uuid4().hex
        uso = _admitir(env, ref, itens, ctx, plano, ponto, prova=prova)

        def contagens():
            return [env.conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in (
                "catalogo_promocao_uso", "catalogo_promocao_brinde", "estoque_promocao_brinde",
                "estoque_movimento", "fiscal_emitido", "fin_movimento", "fin_parcela", "fin_parcela_baixa")]

        antes = contagens()
        nf, chave = previa_homologacao(env, ctx.canal, ref, documento=doc)
        ns = {"n": "http://www.portalfiscal.inf.br/nfe"}
        assert len(chave) == 44 and nf.findtext(".//n:tpAmb", namespaces=ns) == "2"
        assert nf.findtext(".//n:tPag", namespaces=ns) == "90"
        assert nf.findtext(".//n:vNF", namespaces=ns) == "8.20"
        assert nf.findtext(".//n:vPag", namespaces=ns) == "0.00"
        assert contagens() == antes
        assert U._buscar(env, env.company_id, ctx.canal, ref)["estado"] == "reservado"
        env.conn.execute("UPDATE core_parceiro SET numero='2' WHERE id=%s", (doc["parceiro"],))
        with pytest.raises(ValueError, match="Prova fiscal"):
            previa_homologacao(env, ctx.canal, ref, documento=doc)
        assert contagens() == antes
        assert U._buscar(env, env.company_id, ctx.canal, ref)["id"] == uso["id"]


def test_conciliacao_sem_origem_exclusiva_ou_sem_historico_nao_consumir(make_env):
    from mooduo.addons.mooduo_entrada.promocoes_brinde_conciliacao import conferir_candidato

    with make_env("A") as env:
        ponto, presente, _, itens, ctx, plano, prova = _preparar_admissao(env)
        _estoque(env, ponto, presente)
        doc, _ = prova
        ref = uuid4().hex
        uso = _admitir(env, ref, itens, ctx, plano, ponto, prova=prova)
        with pytest.raises(ValueError, match="Nenhum documento fiscal exclusivo"):
            conferir_candidato(env, ctx.canal, ref, documento=doc)
        # Registro INCOMPLETO intencional, sem XML e sem tentativa, apenas
        # no banco descartável. Não inventar protocolo/autorização.
        chave = str(uuid4().int % (10**44)).zfill(44)
        env.conn.execute("INSERT INTO fiscal_emitido(id,company_id,documento,chave,modelo,ambiente,"
                         "origem_modelo,origem_id) VALUES (%s,%s,'nfe',%s,55,2,%s,%s)",
                         (uuid4(), env.company_id, chave, "venda.pedido", uso["id"]))
        with pytest.raises(ValueError, match="Nenhum documento fiscal exclusivo"):
            conferir_candidato(env, ctx.canal, ref, documento=doc)
        with pytest.raises(CheckViolation, match="Emissão de brinde ainda indisponível"):
            with env.conn.transaction():
                env.conn.execute("UPDATE fiscal_emitido SET origem_modelo='catalogo.promocao.brinde' "
                                 "WHERE company_id=%s AND chave=%s", (env.company_id, chave))
        with pytest.raises(ValueError, match="Nenhum documento fiscal exclusivo"):
            conferir_candidato(env, ctx.canal, ref, documento=doc)
        assert U._buscar(env, env.company_id, ctx.canal, ref)["estado"] == "reservado"
        assert env.conn.execute("SELECT count(*) FROM estoque_promocao_brinde WHERE uso_id=%s",
                                (uso["id"],)).fetchone()[0] == 1
