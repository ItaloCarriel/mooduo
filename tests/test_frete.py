"""Frete: frota, condutores e viagens; a viagem vira MDF-e pelo emissor fiscal (empresa habilitada + certificado +
ambiente), com SEFAZ simulada. Empresa A é ajustada para Porto Velho/RO dentro da transação do teste."""

from __future__ import annotations

from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)
import datetime as dt
from decimal import Decimal as D

import pytest
from lxml import etree

from mooduo.addons.mooduo_fiscal_br import servico as FS
from mooduo.addons.mooduo_fiscal_br.emissor.mdfe import builder as B
from mooduo.addons.mooduo_fiscal_br.emissor.mdfe import transmitter as T
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import xsd
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroRejeicao
from mooduo.addons.mooduo_frete import servico as FR
from mooduo.orm import Filter

from .test_fiscal_mdfe import CH_CTE, CH_NFE, CH_NFE2, NS, _ret, _ret_evento, _soap, sefaz  # noqa: F401
from .test_fiscal_nfe import assinador  # noqa: F401

HOJE = dt.date(2026, 11, 20)


@pytest.fixture(scope="module", autouse=True)
def _xsd_oficial():
    xsd._schema.cache_clear()
    if xsd.faltando("mdfe"):
        pytest.skip("XSD oficiais do MDF-e não instalados")


def preparar(env, *, tp_emit="2", com_docs=True, **extra):
    """Empresa em Porto Velho/RO; veículo de tração, reboque, condutor, cidades e uma viagem."""
    env.conn.execute("UPDATE core_company SET uf='RO', municipio_ibge='1100205', municipio='Porto Velho', "
                     "inscricao_estadual='00000000000000', cnpj='12345678000195', logradouro='RUA TESTE', numero='100', "
                     "bairro='CENTRO', cep='76800000', fiscal_emite_mdfe=true WHERE id=%s", (env.company_id,))
    pvh = env["clientes.cidade"].search(Filter.eq("codigo_ibge", "1100205"), limit=1)
    assert pvh, "as cidades padrão precisam estar carregadas"
    tracao = env["frete.veiculo"].create({"placa": "abc-1d23", "tipo": "tracao", "tara": 8000, "cap_kg": 14000, "uf": "RO",
                                          "tp_rod": "03", "tp_car": "02", "eixos": "04", "renavam": "12345678901"})
    reboque = env["frete.veiculo"].create({"placa": "XYZ9K88", "tipo": "reboque", "tara": 6000, "cap_kg": 25000, "uf": "RO",
                                           "tp_car": "03"})
    cond = env["frete.condutor"].create({"nome": "João da Silva", "cpf": "12345678909"})
    vals = {"tp_emit": tp_emit, "uf_ini": "RO", "uf_fim": "AC", "cidade_carga_id": pvh.id, "veiculo_id": tracao.id,
            "reboque_id": reboque.id, "condutor_id": cond.id, "produto": "Carga geral", "peso_carga": D("820.5"), **extra}
    if com_docs:
        vals["doc_ids"] = [
            ("create", {"chave": CH_NFE, "cod_municipio": "1200401", "municipio": "Rio Branco", "valor": D("900.25")}),
            ("create", {"chave": CH_NFE2, "cod_municipio": "1200401", "municipio": "Rio Branco", "valor": D("600.25")})]
    return env["frete.viagem"].create(vals), tracao


def test_placa_normalizada_numero_da_viagem_e_defaults(make_env):
    with make_env("A") as env:
        v, tracao = preparar(env)
        assert tracao.placa == "ABC1D23"
        assert v.nome.startswith("VG/") and v.estado == "rascunho" and v.tp_transp in (None, "")
        v2 = env["frete.viagem"].create({})
        assert v2.nome != v.nome and v2.uf_ini == "RO" and v2.tp_emit == "2"


def test_mdfe_da_viagem_carga_propria_passa_no_xsd_oficial(make_env, assinador):
    with make_env("A") as env:
        v, _ = preparar(env)
        m = FR.montar_mdfe(env, v.id, emissao=dt.datetime(2026, 11, 20, 9, tzinfo=dt.timezone(dt.timedelta(hours=-4))))
        assert m.tp_emit == 2 and m.numero == 1 and len(m.descargas) == 1 and len(m.descargas[0].docs) == 2
        assert m.valor_carga == D("1500.50") and m.peso_carga == D("820.5") and m.categoria_veiculo == "04"
        assert m.tracao.placa == "ABC1D23" and [r.placa for r in m.reboques] == ["XYZ9K88"]
        raiz, chave = B.montar(m)
        B.inf_mdfe_supl(raiz, "https://dfe-portal.svrs.rs.gov.br/mdfe/qrCode", chave, 2)
        T.assinar_mdfe(raiz, assinador, em=HOJE)
        xsd.validar(raiz, "mdfe", "mdfe", em=HOJE)


def test_prestador_leva_ciot_pedagio_pagamento_e_seguro_e_passa_no_xsd(make_env, assinador):
    with make_env("A") as env:
        contratado = env["core.parceiro"].create({"nome": "Autônomo Teste", "cpf_cnpj": "98765432000110",
                                                  "tipo_pessoa": "juridica", "estado": "RO"})
        contratante = env["core.parceiro"].create({"nome": "Contratante SA", "cpf_cnpj": "55666777000199",
                                                   "tipo_pessoa": "juridica", "estado": "RO"})
        v, _ = preparar(env, tp_emit="1", tp_transp="1", rntrc="12345678", ciot="123456789012",
                        vale_fornecedor="11222333000181", vale_valor=D("80"), vale_numero="987654", vale_tipo="01",
                        contratado_id=contratado.id, contratante_id=contratante.id, valor_frete=D("1000"), pix="69999999999",
                        a_prazo=True, vencimento=dt.date(2026, 12, 20), seguradora="Seguradora Teste",
                        seguradora_cnpj="33444555000166", apolice="AP-123", averbacao="AV-1")
        m = FR.montar_mdfe(env, v.id, emissao=dt.datetime(2026, 11, 20, 9, tzinfo=dt.timezone(dt.timedelta(hours=-4))))
        assert m.tp_transp == 1 and m.ciots[0].codigo == "123456789012" and m.ciots[0].responsavel == "12345678000195"
        assert m.pagamentos[0].valor_contrato == D("1080") and m.pagamentos[0].parcelas[0].valor == D("1080")
        raiz, chave = B.montar(m)
        B.inf_mdfe_supl(raiz, "https://dfe-portal.svrs.rs.gov.br/mdfe/qrCode", chave, 2)
        T.assinar_mdfe(raiz, assinador, em=HOJE)
        xsd.validar(raiz, "mdfe", "mdfe", em=HOJE)


@pytest.mark.parametrize("ajuste, trecho", [
    (dict(tp_emit="1"), "tipo de transportador"),
    (dict(tp_emit="1", tp_transp="1"), "RNTRC"),
    (dict(tp_emit="1", tp_transp="1", rntrc="12345678"), "CIOT"),
    (dict(com_docs=False), "documento transportado"),
    (dict(peso_carga=None), "peso"),
    (dict(vale_valor=D("50")), "fornecedora"),
    (dict(valor_frete=D("100")), "transportador contratado"),
])
def test_o_que_falta_vira_mensagem_clara(make_env, ajuste, trecho):
    with make_env("A") as env:
        v, _ = preparar(env, **ajuste)
        with pytest.raises(FR.FreteErro, match=trecho):
            FR.montar_mdfe(env, v.id)


def test_veiculo_de_terceiro_exige_proprietario_e_rntrc(make_env):
    with make_env("A") as env:
        v, tracao = preparar(env)
        tracao.write({"proprio": False})
        with pytest.raises(FR.FreteErro, match="proprietário"):
            FR.montar_mdfe(env, v.id)
        dono = env["core.parceiro"].create({"nome": "Dono Terceiro", "cpf_cnpj": "98765432000110", "tipo_pessoa": "juridica",
                                            "estado": "RO"})
        tracao.write({"prop_parceiro_id": dono.id, "prop_rntrc": "87654321", "prop_tipo": "1"})
        m = FR.montar_mdfe(env, v.id)
        assert m.tracao.proprietario.rntrc == "87654321" and m.tracao.proprietario.tp_prop == "1"


def test_documento_do_fiscal_preenche_chave_valor_peso_e_municipio(make_env):
    xml = (f'<nfeProc xmlns="http://www.portalfiscal.inf.br/nfe"><NFe><infNFe><dest><enderDest><cMun>1200401</cMun>'
           '<xMun>Rio Branco</xMun></enderDest></dest><total><ICMSTot><vNF>321.50</vNF></ICMSTot></total>'
           '<transp><vol><pesoB>10.5</pesoB></vol><vol><pesoB>4.5</pesoB></vol></transp></infNFe></NFe></nfeProc>')
    with make_env("A") as env:
        v, _ = preparar(env, com_docs=False)
        emitido = env["fiscal.emitido"].create({"documento": "nfe", "chave": CH_NFE, "ambiente": 2, "situacao": "autorizada",
                                                "xml_autorizado": xml})
        doc = env["frete.viagem_doc"].create({"viagem_id": v.id, "emitido_id": emitido.id})
        assert doc.chave == CH_NFE and doc.tipo == "nfe" and doc.cod_municipio == "1200401" and doc.municipio == "Rio Branco"
        assert doc.valor == D("321.50") and doc.peso == D("15.0000")
        nfce = env["fiscal.emitido"].create({"documento": "nfce", "chave": "9" * 44, "ambiente": 2, "situacao": "autorizada"})
        with pytest.raises(FR.FreteErro, match="NF-e"):
            env["frete.viagem_doc"].create({"viagem_id": v.id, "emitido_id": nfce.id})
        ch65 = CH_NFE[:20] + "65" + CH_NFE[22:]
        with pytest.raises(FR.FreteErro, match="NFC-e"):
            env["frete.viagem_doc"].create({"viagem_id": v.id, "chave": ch65})
        assert env["frete.viagem_doc"].create({"viagem_id": v.id, "chave": CH_CTE}).tipo == "cte"


def _ctx(monkeypatch, assinador, sessao):
    monkeypatch.setattr(FS, "contexto_emissao", lambda env, doc: FS.Contexto(assinador, sessao, 2, None))


def test_emissao_encerramento_e_travas_da_viagem(make_env, monkeypatch, assinador):
    def comp(servico, chave, raiz):
        if servico == "evento":
            return _soap(_ret_evento(chave))
        return _soap(_ret(chave))

    soap, chamadas = sefaz(comp)
    _ctx(monkeypatch, assinador, soap.sessao)
    with make_env("A") as env:
        v, _ = preparar(env)
        r = FR.emitir_viagem(env, v.id, em=HOJE)
        v = env["frete.viagem"].browse([v.id])
        assert r.situacao == "autorizada" and v.estado == "emitida" and v.mdfe_chave == r.chave
        assert v.mdfe_protocolo == "911260000000001" and chamadas == ["autorizacao"]
        doc = env["fiscal.emitido"].search(Filter.eq("chave", r.chave), limit=1)
        assert doc.documento == "mdfe" and doc.origem_modelo == "frete.viagem" and str(doc.origem_id) == str(v.id)
        with pytest.raises(FR.FreteErro, match="não pode mais ser alterada"):          # viagem emitida não muda
            v.write({"uf_fim": "AM"})
        with pytest.raises(FR.FreteErro, match="já foi emitida"):
            FR.montar_mdfe(env, v.id)
        FR.encerrar_viagem(env, v.id, em=HOJE)
        v = env["frete.viagem"].browse([v.id])
        assert v.estado == "encerrada" and chamadas == ["autorizacao", "evento"]
        ev = env["fiscal.evento"].search(Filter.eq("chave", r.chave))
        assert [dict(e._records[0])["tp_evento"] for e in ev] == ["110112"]


def test_rejeicao_fica_na_viagem_e_a_nova_tentativa_reusa_o_numero(make_env, monkeypatch, assinador):
    estado = {"cstat": 684}

    def comp(servico, chave, raiz):
        return _soap(_ret(chave, cstat=estado["cstat"], motivo="Rejeicao: CIOT nao informado"))

    soap, chamadas = sefaz(comp)
    _ctx(monkeypatch, assinador, soap.sessao)
    with make_env("A") as env:
        v, _ = preparar(env)
        with pytest.raises(ErroRejeicao):
            FR.emitir_viagem(env, v.id, em=HOJE)
        vv = env["frete.viagem"].browse([v.id])
        assert vv.estado == "rascunho" and vv.mdfe_situacao == "rejeitada" and "684" in vv.mdfe_motivo
        n1 = dict(env["fiscal.emitido"].search(Filter.eq("origem_id", str(v.id)), limit=1)._records[0])["numero"]
        estado["cstat"] = 100
        r = FR.emitir_viagem(env, v.id, em=HOJE)
        assert r.situacao == "autorizada"
        docs = env["fiscal.emitido"].search(Filter.eq("origem_id", str(v.id)))
        assert {dict(d._records[0])["numero"] for d in docs} == {n1}                   # a rejeição não consumiu outro número


def test_cancelamento_exige_justificativa_e_marca_a_viagem(make_env, monkeypatch, assinador):
    soap, _ = sefaz(lambda s, ch, raiz: _soap(_ret_evento(ch) if s == "evento" else _ret(ch)))
    _ctx(monkeypatch, assinador, soap.sessao)
    with make_env("A") as env:
        v, _ = preparar(env)
        r = FR.emitir_viagem(env, v.id, em=HOJE)
        with pytest.raises(ValueError, match="justificativa"):
            FR.cancelar_viagem(env, v.id, "curta", em=HOJE)
        FR.cancelar_viagem(env, v.id, "Documento incluido por engano na viagem", em=HOJE)
        assert env["frete.viagem"].browse([v.id]).estado == "cancelada"
        assert dict(env["fiscal.emitido"].search(Filter.eq("chave", r.chave), limit=1)._records[0])["situacao"] == "cancelada"


def test_sem_habilitacao_nao_emite(make_env):
    with make_env("A") as env:
        v, _ = preparar(env)
        env.conn.execute("UPDATE core_company SET fiscal_emite_mdfe=false WHERE id=%s", (env.company_id,))
        with pytest.raises(FS.EmissaoNaoHabilitada):
            FR.emitir_viagem(env, v.id, em=HOJE)


def test_botoes_da_viagem_por_situacao(make_env):
    import mooduo.web.app  # noqa: F401  (carrega o app antes das telas, como na execução real)
    from mooduo.web.frete_web import botoes

    with make_env("A") as env:
        v, _ = preparar(env)
        assert [b["label"] for b in botoes(v)] == ["Emitir MDF-e"]
        env.conn.execute("UPDATE frete_viagem SET estado='emitida', mdfe_chave=%s WHERE id=%s", (CH_NFE, v.id))
        r = botoes(env["frete.viagem"].browse([v.id]))
        assert [b["label"] for b in r] == ["Encerrar viagem", "Cancelar MDF-e", "Ver no Fiscal"]


def test_viagem_autorizada_tem_botao_de_imprimir_o_damdfe(make_env):
    import mooduo.web.app  # noqa: F401  (carrega o app antes das telas, como na execução real)
    from mooduo.web.frete_web import botoes

    with make_env("A") as env:
        v, _ = preparar(env)
        env.conn.execute("UPDATE frete_viagem SET estado='emitida', mdfe_chave=%s WHERE id=%s", (CH_NFE, v.id))
        assert "Imprimir DAMDFE" not in [b["label"] for b in botoes(env["frete.viagem"].browse([v.id]))]   # sem documento autorizado
        em = env["fiscal.emitido"].create({"documento": "mdfe", "chave": CH_NFE, "ambiente": 2, "serie": 1, "numero": 1,
                                           "situacao": "autorizada", "xml_autorizado": "<mdfeProc/>"})
        r = botoes(env["frete.viagem"].browse([v.id]))
        imprimir = [b for b in r if b["label"] == "Imprimir DAMDFE"]
        assert imprimir and imprimir[0]["url"] == f"/fiscal/{em.id}/danfe"


def test_municipio_de_descarga_e_escolhido_na_lista_de_cidades(make_env):
    with make_env("A") as env:
        v, _ = preparar(env)
        rb = env["clientes.cidade"].search(Filter.eq("codigo_ibge", "1200401"), limit=1)
        assert rb                                                              # a lista de cidades traz Rio Branco
        d1 = env["frete.viagem_doc"].create({"viagem_id": v.id, "chave": "8" * 44, "cidade_id": rb.id})
        assert (d1.cod_municipio, d1.uf, d1.municipio) == ("1200401", "AC", rb.nome)   # código, UF e nome saem da cidade
        xml = ('<nfeProc xmlns="http://www.portalfiscal.inf.br/nfe"><NFe><infNFe><dest><enderDest><cMun>1200401</cMun>'
               '<xMun>Rio Branco</xMun></enderDest></dest></infNFe></NFe></nfeProc>')
        em = env["fiscal.emitido"].create({"documento": "nfe", "chave": CH_NFE, "ambiente": 2, "situacao": "autorizada",
                                           "xml_autorizado": xml})
        d2 = env["frete.viagem_doc"].create({"viagem_id": v.id, "emitido_id": em.id})
        assert d2.cidade_id == rb.id and d2.uf == "AC"                         # documento autorizado: a cidade já vem escolhida
        d3 = env["frete.viagem_doc"].create({"viagem_id": v.id, "chave": "7" * 44, "cod_municipio": "1100205"})
        assert env["clientes.cidade"].browse([d3.cidade_id]).codigo_ibge == "1100205"


def test_placa_incompleta_e_recusada_no_cadastro_e_antes_do_mdfe(make_env):
    with make_env("A") as env:
        with pytest.raises(ValueError, match="Placa inválida: M"):
            env["frete.veiculo"].create({"placa": "m", "tipo": "tracao", "tara": 7000})
        v, _ = preparar(env)
        env.conn.execute("UPDATE frete_veiculo SET placa='M' WHERE id=%s", (env["frete.viagem"].browse([v.id]).veiculo_id,))   # cadastro antigo
        with pytest.raises(FR.FreteErro, match="placa do veículo cadastrado está incompleta"):
            FR.montar_mdfe(env, v.id)
        assert env["frete.veiculo"].create({"placa": "abc-1d23", "tipo": "tracao", "tara": 7000}).placa == "ABC1D23"


def test_telas_do_frete_respondem():
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    with TestClient(app) as c:
        c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        for url in ("/frete/conhecimentos", "/frete/conhecimentos/novo", "/frete/viagens", "/frete/veiculos", "/frete/condutores", "/frete/viagens/novo", "/frete/veiculos/novo"):
            assert c.get(url).status_code == 200, url


# --------------------------------------------------------------------------- CT-e pela fatura
def _cfop_id(env, codigo):
    return env["entrada.cfop"].search(Filter.eq("codigo", codigo), limit=1).id


def _ficha_pronta(env):
    """Fatura de cliente (remetente = cliente) + destinatário em Rio Branco/AC e uma NF-e transportada."""
    from .test_fiscal_faturamento import _fatura

    ped, fat = _fatura(env)
    env.conn.execute("UPDATE core_company SET fiscal_emite_cte=true WHERE id=%s", (env.company_id,))
    ac = env["clientes.cidade"].search(Filter.eq("codigo_ibge", "1200401"), limit=1)
    dest = env["core.parceiro"].create({
        "nome": "Destinatario AC", "cpf_cnpj": "11222333000181", "tipo_pessoa": "juridica", "inscricao_estadual": "123456",
        "estado": "AC", "municipio_ibge": "1200401", "logradouro": "RUA C", "numero": "9", "bairro": "CENTRO",
        "cidade": "Rio Branco", "cep": "69900000"})
    ficha = FR.ficha_da_fatura(env, fat.id)
    ficha.write({"destinatario_id": dest.id, "cfop_id": _cfop_id(env, "6353"), "rntrc": "12345678", "icms_aliquota": D("12"),
                 "produto": "Carga geral", "carga_peso": D("100")})
    env["frete.conhecimento_doc"].create({"conhecimento_id": ficha.id, "chave": CH_NFE, "valor": D("500")})
    return fat, ficha


def test_ficha_nasce_da_fatura_e_reabre_a_mesma(make_env):
    with make_env("A") as env:
        fat, ficha = _ficha_pronta(env)
        assert ficha.nome.startswith("FR/") and ficha.movimento_id == fat.id and ficha.remetente_id == fat.parceiro_id
        assert FR.ficha_da_fatura(env, fat.id).id == ficha.id


def test_cte_da_ficha_passa_no_xsd_oficial(make_env, assinador):
    from mooduo.addons.mooduo_fiscal_br.emissor.cte import builder as CB
    from mooduo.addons.mooduo_fiscal_br.emissor.cte import transmitter as CT

    with make_env("A") as env:
        _, ficha = _ficha_pronta(env)
        c = FR.montar_cte(env, ficha.id, emissao=dt.datetime(2026, 11, 20, 9, tzinfo=dt.timezone(dt.timedelta(hours=-4))))
        assert c.tomador == 0 and c.mun_fim[0] == "1200401" and c.mun_ini[0] == "1100205" and c.icms["valor"] == D("12.00")
        assert c.valor_prestacao == D("100.00") and c.carga_valor == D("500") and c.numero == 1
        raiz, chave = CB.montar(c)
        CB.inf_cte_supl(raiz, "https://dfe-portal.svrs.rs.gov.br/cte/qrCode", chave, 2)
        CT.assinar_cte(raiz, assinador, em=HOJE)
        xsd.validar(raiz, "cte", "cte", em=HOJE)


@pytest.mark.parametrize("campo, valor, trecho", [("rntrc", "1", "RNTRC"), ("cfop_id", None, "CFOP"),
                                                  ("icms_aliquota", None, "alíquota")])
def test_ficha_incompleta_vira_mensagem(make_env, campo, valor, trecho):
    with make_env("A") as env:
        _, ficha = _ficha_pronta(env)
        ficha.write({campo: valor})
        with pytest.raises(FR.FreteErro, match=trecho):
            FR.montar_cte(env, ficha.id)


def test_destinatario_sem_endereco_e_barrado(make_env):
    with make_env("A") as env:
        _, ficha = _ficha_pronta(env)
        pobre = env["core.parceiro"].create({"nome": "Sem endereco", "cpf_cnpj": "55666777000199", "tipo_pessoa": "juridica"})
        ficha.write({"destinatario_id": pobre.id})
        with pytest.raises(FR.FreteErro, match="incompleto"):
            FR.montar_cte(env, ficha.id)


def test_emite_cancela_o_cte_e_o_botao_aparece_na_fatura(make_env, monkeypatch, assinador):
    from .test_fiscal_cte import _ret as cte_ret, _ret_evento as cte_ev, _soap as cte_soap, sefaz as cte_sefaz

    soap, chamadas = cte_sefaz(lambda s, ch: cte_soap(cte_ev(ch) if s == "evento" else cte_ret(ch)))
    _ctx(monkeypatch, assinador, soap.sessao)
    with make_env("A") as env:
        fat, ficha = _ficha_pronta(env)
        r = FR.emitir_conhecimento(env, ficha.id, em=HOJE)
        ficha = env["frete.conhecimento"].browse([ficha.id])
        assert r.situacao == "autorizada" and ficha.estado == "emitido" and ficha.cte_chave == r.chave
        doc = env["fiscal.emitido"].search(Filter.eq("chave", r.chave), limit=1)
        assert doc.documento == "cte" and str(doc.origem_id) == str(ficha.id)
        with pytest.raises(FR.FreteErro, match="não pode mais ser alterada"):
            ficha.write({"cfop_id": _cfop_id(env, "5353")})
        FR.cancelar_conhecimento(env, ficha.id, "Frete lancado em duplicidade", em=HOJE)
        assert env["frete.conhecimento"].browse([ficha.id]).estado == "cancelado" and chamadas == ["autorizacao", "evento"]
        assert dict(env["fiscal.emitido"].search(Filter.eq("chave", r.chave), limit=1)._records[0])["situacao"] == "cancelada"
        # ficha cancelada: a fatura ganha uma nova
        assert FR.ficha_da_fatura(env, fat.id).id != ficha.id


def test_botao_ficha_de_frete_na_fatura_so_se_habilitada(make_env):
    import mooduo.web.app  # noqa: F401
    import mooduo.web.frete_web  # noqa: F401
    from mooduo.web.records import CONFIG

    with make_env("A") as env:
        fat, _ = _ficha_pronta(env)
        env.conn.execute("UPDATE core_company SET fiscal_emite_cte=false WHERE id=%s", (env.company_id,))
        fn = CONFIG["fin.movimento"]["flow_buttons"]
        rec = env["fin.movimento"].browse([fat.id])
        assert "Ficha de frete (CT-e)" not in [b["label"] for b in fn(rec)]
        env.conn.execute("UPDATE core_company SET fiscal_emite_cte=true WHERE id=%s", (env.company_id,))
        assert "Ficha de frete (CT-e)" in [b["label"] for b in fn(env["fin.movimento"].browse([fat.id]))]


# --------------------------------------------------------------------------- carrinho = pedido de frete
def test_carrinho_e_o_pedido_de_frete_e_gera_a_ficha_do_cte(make_env):
    from mooduo.addons.mooduo_fatura import servico as F

    from .test_fatura import _cliente, _produto

    with make_env("A") as env:
        cli, prod = _cliente(env), _produto(env, "FRT-1")
        transp = env["core.parceiro"].create({"nome": "Transportadora Rapida", "tipo_pessoa": "juridica"})
        ped = F.confirmar_venda(env, env["venda.pedido"].create({"parceiro_id": cli.id, "item_ids": [
            ("create", {"produto_id": prod.id, "descricao": "A", "quantidade": D("4"), "preco_unitario": D("10")})]}))
        car = env["ped.carrinho"].search(Filter.eq("venda_id", ped.id), limit=1)
        assert car.frete_modalidade == "9" and car.frete_valor is None       # nasce sem frete
        car.write({"frete_modalidade": "0", "transportadora_id": transp.id, "frete_valor": D("85.50"),
                   "frete_previsao": HOJE, "frete_rastreio": "BR123"})
        car = env["ped.carrinho"].browse([car.id])
        assert car.transportadora_id == transp.id and car.frete_valor == D("85.50") and car.frete_rastreio == "BR123"

        ficha = FR.ficha_do_carrinho(env, car.id)
        assert ficha.carrinho_id == car.id and ficha.destinatario_id == cli.id and ficha.valor_frete == D("85.50")
        assert ficha.nome.startswith("FR/") and ficha.estado == "rascunho"
        assert FR.ficha_do_carrinho(env, car.id).id == ficha.id                # reabre a mesma
        ficha.write({"estado": "cancelado"})
        assert FR.ficha_do_carrinho(env, car.id).id != ficha.id                # cancelada: nasce outra


def test_ficha_so_sai_do_carrinho_de_entrega_nao_cancelado(make_env):
    from mooduo.addons.mooduo_fatura import servico as F

    from .test_fatura import _cliente, _produto

    with make_env("A") as env:
        cli, prod = _cliente(env), _produto(env, "FRT-2")
        ped = F.confirmar_venda(env, env["venda.pedido"].create({"parceiro_id": cli.id, "item_ids": [
            ("create", {"produto_id": prod.id, "descricao": "A", "quantidade": D("1"), "preco_unitario": D("10")})]}))
        car = env["ped.carrinho"].search(Filter.eq("venda_id", ped.id), limit=1)
        F.cancelar_carrinho(env, car)
        with pytest.raises(FR.FreteErro, match="cancelado"):
            FR.ficha_do_carrinho(env, car.id)
        car.write({"tipo": "recebimento"})
        with pytest.raises(FR.FreteErro, match="venda"):
            FR.ficha_do_carrinho(env, car.id)
