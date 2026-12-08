"""NFS-e Nacional, etapa 2 do plano da barbearia: telas do cancelamento e da rejeição.

"Cancelar NFS-e" (só gerente ou administrador) com motivo 1/2/9, justificativa de 15 a 255 e confirmação com o ambiente
escrito; "Ver NFS-e" no lugar de "Emitir NFS-e" quando a nota existe (comanda e fatura); aviso com o código e a
descrição da rejeição e "Tentar de novo a NFS-e"; E0822 no cancelamento explica que substituição fica fora.
Ponta a ponta com o ADN simulado: emitir → cancelar → estornar. Nenhuma nota real é emitida nem cancelada."""

from __future__ import annotations

import json
import uuid
from types import SimpleNamespace as NS

import httpx
import pytest

from mooduo.addons.mooduo_fiscal_br import faturamento as FT
from mooduo.addons.mooduo_fiscal_br import servico as FS
from mooduo.addons.mooduo_fiscal_br.emissor.nfse_nacional import transmitter as T
from mooduo.orm import Filter
from tests.qa_helpers import _admin, empresa_isolada, env_commit, web_qa  # noqa: F401  (fixtures)

from .test_fiscal_faturamento import CFG_NFSE, _fatura_com_servico
from .test_fiscal_nfse import ADN_ASSINADOR, CHAVE, HOJE, assinador, sucesso  # noqa: F401


FNW = None     # mooduo.web.fiscal_nfse_web, carregado depois do app (ele importa do app)


@pytest.fixture(autouse=True)
def _chave_do_fisco(assinador):  # noqa: F811
    global FNW
    import mooduo.web.app  # noqa: F401
    from mooduo.web import fiscal_nfse_web

    FNW = fiscal_nfse_web
    ADN_ASSINADOR[:] = [assinador]


def _adn_cancelamento(chamadas, *, rejeita=False):
    def h(req):
        chamadas.append((req.method, req.url.path))
        if rejeita:
            return httpx.Response(400, json={"erros": [{"codigo": "E0822", "descricao": "Prazo de cancelamento expirado"}]})
        ped = T.descompactar(json.loads(req.content)["pedidoRegistroEventoXmlGZipB64"])
        assert b"101101" in ped
        return httpx.Response(201, json={"eventoXmlGZipB64": T.compactar(ped)})

    return httpx.Client(transport=httpx.MockTransport(h))


def _fatura_qa(cid):
    from mooduo.addons.mooduo_fatura import servico as F
    from decimal import Decimal as D

    with env_commit(cid) as env:
        cli = env["core.parceiro"].create({"nome": "Cliente NFS-e", "tipo_pessoa": "fisica", "eh_cliente": True})
        prod = env["core.produto"].create({"sku": f"S-{uuid.uuid4().hex[:6]}", "nome": "Corte", "preco_base": D("10")})
        ped = env["venda.pedido"].create({"parceiro_id": cli.id, "item_ids": [("create", {
            "produto_id": prod.id, "descricao": "Corte", "quantidade": D("1"), "preco_unitario": D("50")})]})
        return F.lancar(env, F.faturar_venda(env, F.confirmar_venda(env, ped))).id


def _nfse(cid, mid, *, situacao="autorizada", motivo=None, chave_acesso=CHAVE):
    with env_commit(cid) as env:
        return env["fiscal.emitido"].create({
            "documento": "nfse_nacional", "chave": "DPS" + uuid.uuid4().hex[:20].rjust(42, "1"),
            "chave_acesso": chave_acesso if situacao == "autorizada" else None, "ambiente": 2, "serie": 1, "numero": 7,
            "situacao": situacao, "motivo": motivo, "origem_modelo": "fin.movimento", "origem_id": str(mid)}).id


def _gerente(web):
    _admin().execute("UPDATE core_user SET is_admin = true WHERE id = %s", (web.empresa.user_id,))


# --------------------------------------------------------------------------- funções (sem rede)
@pytest.mark.parametrize("motivo,esperado", [
    ("E0312: Tomador invalido", ("E0312", "Tomador invalido")),
    ("E0822:Prazo expirado", ("E0822", "Prazo expirado")),
    ("Certificado vencido", ("", "Certificado vencido")),
    (None, ("", "")),
])
def test_codigo_e_descricao_da_rejeicao(motivo, esperado):
    assert FNW.codigo_e_descricao(motivo) == esperado


def test_botoes_sem_nota_rejeitada_e_autorizada(make_env, monkeypatch):
    emitir = {"url": "/x/emitir-nfse", "label": "Emitir NFS-e"}
    monkeypatch.setattr(FS, "ambiente_configurado", lambda env: 2)
    with make_env("A") as env:
        _ped, fat = _fatura_com_servico(env)
        assert FNW.botoes_nfse(env, fat.id, emitir) == [emitir]
        assert FNW.aviso_nfse(env, fat.id) == []
        rej = env["fiscal.emitido"].create({
            "documento": "nfse_nacional", "chave": "DPS" + "2" * 42, "ambiente": 2, "serie": 1, "numero": 1,
            "situacao": "rejeitada", "motivo": "E0312: Tomador invalido", "origem_modelo": "fin.movimento",
            "origem_id": str(fat.id)})
        b = FNW.botoes_nfse(env, fat.id, emitir)
        assert [x["label"] for x in b] == ["Tentar de novo a NFS-e"] and b[0]["url"] == "/x/emitir-nfse"
        assert "E0312" in b[0]["confirm"] and "HOMOLOGAÇÃO" in b[0]["confirm"]
        aviso = FNW.aviso_nfse(env, fat.id)
        assert aviso and "E0312 — Tomador invalido" in aviso[0]["texto"] and aviso[0]["url"] == f"/fiscal/{rej.id}"
        aut = env["fiscal.emitido"].create({
            "documento": "nfse_nacional", "chave": "DPS" + "3" * 42, "chave_acesso": CHAVE, "ambiente": 2, "serie": 1,
            "numero": 2, "situacao": "autorizada", "origem_modelo": "fin.movimento", "origem_id": str(fat.id)})
        monkeypatch.setattr(FNW, "pode_cancelar_nfse", lambda env: False)
        assert FNW.botoes_nfse(env, fat.id, emitir) == [{"url": f"/fiscal/{aut.id}", "label": "Ver NFS-e", "method": "get"}]
        monkeypatch.setattr(FNW, "pode_cancelar_nfse", lambda env: True)
        assert [x["label"] for x in FNW.botoes_nfse(env, fat.id, emitir)] == ["Ver NFS-e", "Cancelar NFS-e"]
        assert [x["label"] for x in FNW.botoes_nfse(env, fat.id, None)] == ["Ver NFS-e", "Cancelar NFS-e"]
        assert FNW.aviso_nfse(env, fat.id) == []                                   # autorizada: sem aviso


def test_aviso_da_comanda_quando_a_automatica_nao_saiu(make_env):
    from mooduo.web.records import CONFIG

    assert CONFIG["svc.ordem"]["flow_avisos"] is FNW._avisos_da_ordem
    assert CONFIG["fin.movimento"]["flow_avisos"] is FNW._avisos_da_fatura
    with make_env("A") as env:
        _ped, fat = _fatura_com_servico(env)
        cli = env["core.parceiro"].create({"nome": "Cliente", "tipo_pessoa": "fisica", "eh_cliente": True})
        os_ = env["svc.ordem"].create({"parceiro_id": cli.id, "defeito": "Corte", "atende": "nenhum"})
        env["svc.evento"].create({"ordem_id": os_.id, "tipo": "nfse",
                                  "descricao": "NFS-e automática não emitida: Inscrição Municipal ausente"})
        rec = NS(env=env, estado="fechada", movimento_id=fat.id, id=os_.id)
        aviso = FNW._avisos_da_ordem(rec)
        assert aviso and "Inscrição Municipal ausente" in aviso[0]["texto"]
        assert FNW._avisos_da_ordem(NS(env=env, estado="aberta", movimento_id=fat.id, id=os_.id)) == []


def test_pode_cancelar_so_gerente_ou_administrador(make_env):
    with make_env("A") as env:
        assert FNW.pode_cancelar_nfse(env) is False                               # sem usuário: não libera


# --------------------------------------------------------------------------- web: cancelamento
def test_recepcao_nao_ve_nem_cancela(web_qa, monkeypatch):
    cid = web_qa.empresa.id
    mid = _fatura_qa(cid)
    rid = _nfse(cid, mid)
    monkeypatch.setattr(FS, "contexto_emissao", lambda env, doc: (_ for _ in ()).throw(AssertionError("sem rede")))
    assert "Cancelar NFS-e" not in web_qa.get(f"/fiscal/{rid}").text
    r = web_qa.get(f"/fiscal/nfse/{rid}/cancelar", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/fiscal/{rid}"
    r = web_qa.post(f"/fiscal/nfse/{rid}/cancelar", data={"cod_motivo": "1", "confirmar": "1",
                                                          "justificativa": "Servico lancado em duplicidade"},
                    follow_redirects=False)
    assert r.status_code == 303 and "Só o gerente ou o administrador" in web_qa.get(r.headers["location"]).text
    with env_commit(cid) as env:
        assert env["fiscal.emitido"].browse([rid]).situacao == "autorizada"


def test_cancelar_nfse_pela_tela_em_homologacao(web_qa, monkeypatch, assinador):  # noqa: F811
    cid = web_qa.empresa.id
    _gerente(web_qa)
    mid = _fatura_qa(cid)
    rid = _nfse(cid, mid)
    chamadas = []
    sessao = _adn_cancelamento(chamadas)
    monkeypatch.setattr(FS, "ambiente_configurado", lambda env: 2)
    monkeypatch.setattr(FS, "contexto_emissao", lambda env, doc: FS.Contexto(assinador, sessao, 2, None))
    ficha = web_qa.get(f"/fiscal/{rid}").text
    assert f"/fiscal/nfse/{rid}/cancelar" in ficha
    pagina = web_qa.get(f"/fiscal/nfse/{rid}/cancelar").text
    assert "HOMOLOGAÇÃO, sem valor fiscal" in pagina and "Erro na emissão" in pagina and "Serviço não prestado" in pagina
    assert 'minlength="15"' in pagina and 'maxlength="255"' in pagina
    # motivo curto, sem motivo e sem confirmação: volta ao formulário, sem rede
    for dados, msg in (({"cod_motivo": "1", "confirmar": "1", "justificativa": "curto"}, "entre 15 e 255"),
                       ({"cod_motivo": "5", "confirmar": "1", "justificativa": "Servico lancado em duplicidade"}, "Escolha o motivo"),
                       ({"cod_motivo": "1", "justificativa": "Servico lancado em duplicidade"}, "Marque a confirmação")):
        r = web_qa.post(f"/fiscal/nfse/{rid}/cancelar", data=dados, follow_redirects=False)
        assert r.headers["location"] == f"/fiscal/nfse/{rid}/cancelar"
        assert msg in web_qa.get(r.headers["location"]).text
    assert chamadas == []
    r = web_qa.post(f"/fiscal/nfse/{rid}/cancelar", data={"cod_motivo": "2", "confirmar": "1",
                                                          "justificativa": "Servico nao foi prestado ao cliente"},
                    follow_redirects=False)
    assert r.headers["location"] == f"/fiscal/{rid}" and len(chamadas) == 1
    assert "NFS-e cancelada" in web_qa.get(r.headers["location"]).text
    with env_commit(cid) as env:
        doc = env["fiscal.emitido"].browse([rid])
        assert doc.situacao == "cancelada" and "Serviço não prestado" in doc.motivo


def test_cancelamento_recusado_e0822_explica_substituicao(web_qa, monkeypatch, assinador):  # noqa: F811
    cid = web_qa.empresa.id
    _gerente(web_qa)
    mid = _fatura_qa(cid)
    rid = _nfse(cid, mid)
    chamadas = []
    sessao = _adn_cancelamento(chamadas, rejeita=True)
    monkeypatch.setattr(FS, "ambiente_configurado", lambda env: 2)
    monkeypatch.setattr(FS, "contexto_emissao", lambda env, doc: FS.Contexto(assinador, sessao, 2, None))
    r = web_qa.post(f"/fiscal/nfse/{rid}/cancelar", data={"cod_motivo": "1", "confirmar": "1",
                                                          "justificativa": "Servico lancado em duplicidade"},
                    follow_redirects=False)
    texto = web_qa.get(r.headers["location"]).text
    assert "E0822" in texto and "Prazo de cancelamento expirado" in texto and "substituição" in texto
    with env_commit(cid) as env:
        assert env["fiscal.emitido"].browse([rid]).situacao == "autorizada"
        t = env["fiscal.tentativa"].search(Filter.eq("etapa", "cancelamento"), limit=1)
        assert t and "E0822" in t.motivo                                             # a tentativa ficou gravada


def test_fatura_mostra_rejeicao_e_tentar_de_novo(web_qa, monkeypatch):
    cid = web_qa.empresa.id
    mid = _fatura_qa(cid)
    _nfse(cid, mid, situacao="rejeitada", motivo="E0312: Tomador invalido")
    monkeypatch.setattr(FS, "habilitado", lambda env, doc: True)
    monkeypatch.setattr(FT, "_linhas_da_fatura", lambda env, mid, servicos=False: [object()])
    html = web_qa.get(f"/financeiro/movimentos/{mid}").text
    assert "NFS-e rejeitada no Portal Nacional." in html and "E0312 — Tomador invalido" in html
    assert "Tentar de novo a NFS-e" in html and f"/fiscal/fatura/{mid}/emitir-nfse" in html


def test_fatura_com_nota_mostra_ver_nfse_e_nao_emitir(web_qa, monkeypatch):
    cid = web_qa.empresa.id
    _gerente(web_qa)
    mid = _fatura_qa(cid)
    rid = _nfse(cid, mid)
    monkeypatch.setattr(FS, "habilitado", lambda env, doc: True)
    html = web_qa.get(f"/financeiro/movimentos/{mid}").text
    assert "Ver NFS-e" in html and f"/fiscal/nfse/{rid}/cancelar" in html and ">Emitir NFS-e<" not in html


# --------------------------------------------------------------------------- ponta a ponta com o ADN simulado
def test_emitir_cancelar_estornar_com_adn_simulado(make_env, monkeypatch, assinador):  # noqa: F811
    from mooduo.addons.mooduo_fatura import servico as F

    chamadas = []

    def adn(req):
        chamadas.append((req.method, req.url.path))
        if req.url.path.endswith("/eventos"):
            ped = T.descompactar(json.loads(req.content)["pedidoRegistroEventoXmlGZipB64"])
            return httpx.Response(201, json={"eventoXmlGZipB64": T.compactar(ped)})
        return sucesso(req)

    sessao = httpx.Client(transport=httpx.MockTransport(adn))
    monkeypatch.setattr(FT, "get_values", lambda env, chaves: dict(CFG_NFSE))
    monkeypatch.setattr(FS, "contexto_emissao", lambda env, doc: FS.Contexto(assinador, sessao, 2, None))
    with make_env("A") as env:
        _ped, fat = _fatura_com_servico(env)
        fat = F.lancar(env, fat)
        env.conn.execute("UPDATE core_company SET fiscal_emite_nfse = true WHERE id=%s", (env.company_id,))
        r = FT.emitir_fatura(env, fat.id, documento="nfse_nacional", em=HOJE)
        assert r.situacao == "autorizada"
        aut, _ult = FNW.nfse_da_fatura(env, fat.id)
        monkeypatch.setattr(FNW, "pode_cancelar_nfse", lambda env: True)
        assert [b["label"] for b in FNW.botoes_nfse(env, fat.id, {"label": "Emitir NFS-e"})] == ["Ver NFS-e", "Cancelar NFS-e"]
        with pytest.raises(F.FaturaErro, match="Cancele a NFS-e antes de estornar"):
            F.estornar_movimento(env, fat)
        assert FS.cancelar_documento(env, aut, "Servico lancado em duplicidade", cod_motivo="1") == "101101"
        assert env["fiscal.emitido"].browse([aut.id]).situacao == "cancelada"
        F.estornar_movimento(env, fat)
        assert env["fin.movimento"].browse([fat.id]).estornado
        assert any(p.endswith("/eventos") for _m, p in chamadas)
