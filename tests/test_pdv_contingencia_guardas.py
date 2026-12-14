"""Guardas CA1, CA4, CA5 e CA6 do plano de contingência da NFC-e (Arquiteto, rev 1.1) junto da R3-d do #205."""

from __future__ import annotations

import uuid

import pytest

from mooduo.addons.mooduo_financeiro import lancamentos_auto as L
from mooduo.addons.mooduo_financeiro import plano_padrao
from mooduo.addons.mooduo_fiscal_br import faturamento as FT
from mooduo.addons.mooduo_fiscal_br import fila as FILA
from mooduo.addons.mooduo_fiscal_br import servico as FS
from mooduo.addons.mooduo_fiscal_br.emissor.nfe import events
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroFiscal
from mooduo.addons.mooduo_pos_retail import servico as S
from mooduo.orm import Filter

from .test_fiscal_faturamento import assinador, preparar  # noqa: F401
from .test_lancamentos_auto import NFE, _regime
from .test_pdv_contingencia_fila import (AGORA, EM, _em_contingencia, _habilitar, _item, _normal,  # noqa: F401
                                         _venda_online_interrompida, _voltar_a_rede, sefaz_sim)
from .test_pdv_fluxo import _liberar, _loja


def _rejeitada(env, sim, doc):
    sim.cstat_lote[doc.chave] = 778                     # rejeição de negócio depois que o cliente saiu
    FS.autorizar_contingencias(env, em=EM)
    sim.cstat_lote.pop(doc.chave)
    assert env["fiscal.emitido"].browse([doc.id]).situacao == "rejeitada"


def _estornos(env):
    return env["fin.movimento_caixa"].search_count(Filter.eq("tipo", "estorno"))


# ------------------------------------------------------------------ CA1
def test_ca1_contingencia_rejeitada_nao_deixa_cancelar_a_venda_nem_estorna(make_env, monkeypatch, sefaz_sim):
    with make_env("A") as env:
        _habilitar(env)
        _ped, prod = preparar(env)
        caixa, _s, _p = _loja(env)
        (doc,) = _em_contingencia(env, prod, caixa, sefaz_sim)
        venda = env["pos.venda"].search(Filter.eq("documento_fiscal_id", doc.id), limit=1)
        _rejeitada(env, sefaz_sim, doc)
        _liberar(monkeypatch)
        antes = _estornos(env)
        with pytest.raises(ValueError, match="contingência"):
            S.cancelar(env, venda.id, "Cliente desistiu logo depois de pagar.")
        assert env["pos.venda"].browse([venda.id]).estado == "paga"
        assert _estornos(env) == antes                                       # nem caixa nem estoque estornados
        assert env["fiscal.emitido"].browse([doc.id]).situacao == "rejeitada"  # nada baixado localmente


def test_ca1_contingencia_impressa_rejeitada_de_venda_ja_cancelada_e_transmitida_e_cancelada_depois(
        make_env, monkeypatch, sefaz_sim):
    """Legado do #205 em produção: a venda foi cancelada com a contingência rejeitada. A trava N4 não pode impedir
    a regeração dela: o DANFE impresso existe e precisa ir à SEFAZ (mesmo número e dhEmi) e depois ser cancelado."""
    enviados = []

    def falso_cancelar(*_a, **kw):
        enviados.append(kw)
        return 135, "Evento registrado e vinculado a NF-e", "135260000000001", b"<evt/>"

    monkeypatch.setattr(events, "cancelar", falso_cancelar)
    with make_env("A") as env:
        _habilitar(env)
        _ped, prod = preparar(env)
        caixa, _s, _p = _loja(env)
        (doc,) = _em_contingencia(env, prod, caixa, sefaz_sim)
        venda = env["pos.venda"].search(Filter.eq("documento_fiscal_id", doc.id), limit=1)
        _rejeitada(env, sefaz_sim, doc)
        venda.write({"estado": "cancelada", "justificativa": "Venda cancelada antes da guarda CA1 existir."})
        sefaz_sim.fora = True
        r = FT.emitir_venda_pdv(env, venda.id)
        assert r.chave == doc.chave and r.situacao == "contingencia"
        assert _item(env, doc.chave).cancelamento_estado == "pendente"
        _voltar_a_rede(env, sefaz_sim)
        FS._OFFLINE_ATE.clear()
        sefaz_sim.chamadas.clear()
        FS.autorizar_contingencias(env, em=EM)
        assert sefaz_sim.enviadas() == [doc.chave]                          # a contingência impressa vai à SEFAZ
        assert enviados and enviados[0]["chave"] == doc.chave
        assert env["fiscal.emitido"].browse([doc.id]).situacao == "cancelada"


# ------------------------------------------------------------------ CA6 / C2
def test_ca6_regeracao_que_mudaria_a_nota_e_recusada_antes_de_assinar(make_env, monkeypatch, sefaz_sim):
    with make_env("A") as env:
        _habilitar(env)
        _ped, prod = preparar(env)
        caixa, _s, _p = _loja(env)
        (doc,) = _em_contingencia(env, prod, caixa, sefaz_sim)
        venda = env["pos.venda"].search(Filter.eq("documento_fiscal_id", doc.id), limit=1)
        _rejeitada(env, sefaz_sim, doc)
        xml_antes = env["fiscal.emitido"].browse([doc.id]).xml_assinado
        original = FT.montar_nota_do_pdv

        def outra_nota(*a, **k):
            nf = original(*a, **k)
            nf.numero = nf.numero + 1                    # qualquer mudança de identificação ou valor
            return nf

        monkeypatch.setattr(FT, "montar_nota_do_pdv", outra_nota)
        sefaz_sim.chamadas.clear()
        with pytest.raises(ErroFiscal, match="mudaria"):
            FT.emitir_venda_pdv(env, venda.id)
        assert sefaz_sim.enviadas() == []
        novo = env["fiscal.emitido"].browse([doc.id])
        assert novo.situacao == "rejeitada" and novo.xml_assinado == xml_antes


# ------------------------------------------------------------------ CA5
def test_ca5_inutilizar_a_normal_nao_consta_passa_e_a_contingencia_impressa_e_recusada(make_env, sefaz_sim):
    with make_env("A") as env:
        _habilitar(env)
        _ped, prod = preparar(env)
        caixa, _s, _p = _loja(env)
        venda, r = _venda_online_interrompida(env, prod, caixa, sefaz_sim, queda="antes", consulta_responde=False)
        normal = _normal(env, venda)[0]
        cont = env["fiscal.emitido"].search(Filter.eq("chave", r.chave), limit=1)
        FS.exigir_numero_inutilizavel(env, "nfce", int(normal.serie), int(normal.numero), nao_consta_id=normal.id)
        with pytest.raises(ErroFiscal, match="contingência"):
            FS.exigir_numero_inutilizavel(env, "nfce", int(cont.serie), int(cont.numero))
        with pytest.raises(ErroFiscal, match="já foi usado"):          # sem a consulta "não consta"
            FS.exigir_numero_inutilizavel(env, "nfce", int(normal.serie), int(normal.numero))


def test_ca5_contingencia_legada_com_o_numero_da_normal_nao_tem_o_numero_inutilizado(make_env, sefaz_sim):
    """Antes da R3-d a contingência reaproveitava o número da normal sem retorno: esse número nunca é inutilizado."""
    with make_env("A") as env:
        _habilitar(env)
        _ped, prod = preparar(env)
        caixa, _s, _p = _loja(env)
        venda, r = _venda_online_interrompida(env, prod, caixa, sefaz_sim, queda="antes", consulta_responde=False)
        normal = _normal(env, venda)[0]
        env.conn.execute("UPDATE fiscal_emitido SET numero=%s WHERE chave=%s", (normal.numero, r.chave))
        _voltar_a_rede(env, sefaz_sim)
        FILA.processar(env, em=EM, agora=AGORA)
        item = _item(env, r.chave)
        assert item.normal_conferencia == "conciliacao" and "Inutilização recusada" in (item.ultimo_erro or "")
        assert sefaz_sim.inutilizacoes == []


# ------------------------------------------------------------------ CA4 (provisório até a E23)
def _nfce(env, chave, venda_id, situacao="autorizada"):
    return env["fiscal.emitido"].create({
        "company_id": env.company_id, "documento": "nfce", "chave": chave, "modelo": 65, "ambiente": 1, "serie": 1,
        "numero": int(chave[25:34]), "situacao": situacao, "tp_emis": int(chave[34]),
        "xml_autorizado": NFE.format(pis="0.00", cofins="0.00", difal="0.00"),
        "origem_modelo": "pos.venda", "origem_id": str(venda_id)})


def _impostos(env):
    return list(env["fin.movimento"].search(Filter.ilike("ref", "auto:impostos_venda:%"), limit=50))


def test_ca4_normal_cancelada_por_substituicao_nao_estorna_nem_duplica_o_imposto_da_venda(make_env):
    with make_env("C") as env:
        plano_padrao.aplicar(env)
        _regime(env, "presumido")
        venda = str(uuid.uuid4())
        normal = _nfce(env, "13261100000000000100650010000000071000000071", venda)
        [mov] = _impostos(env)
        cont = _nfce(env, "13261100000000000100650010000000089000000082", venda)   # contingência da mesma venda
        assert [m.id for m in _impostos(env)] == [mov.id]                       # um lançamento de imposto só
        normal.write({"situacao": "cancelada"})                                 # 110112 em favor da contingência
        assert not env["fin.movimento"].browse([mov.id]).estornado              # DRE e DAS inalterados
        assert env["fin.movimento"].search_count(Filter.eq("estorno_de", mov.id)) == 0
        assert cont.situacao == "autorizada"
        avulsa = _nfce(env, "13261100000000000100650010000000101000000103", str(uuid.uuid4()))  # sem outra nota: estorna como antes
        [mov2] = [m for m in _impostos(env) if m.ref == L.referencia("impostos_venda", avulsa.chave)]
        avulsa.write({"situacao": "cancelada"})
        assert env["fin.movimento"].browse([mov2.id]).estornado
