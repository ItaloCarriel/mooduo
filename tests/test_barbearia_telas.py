"""Telas da barbearia só com o que é da barbearia (proposta do Design Mooduo, 04/12/2026; etapa 5 do plano NFS-e).

Atendimento sem Tipo e sem a aba de aprovação de orçamento, sem seções do pet shop; lista, busca e cartão sem placa,
equipamento e orçamento; impressão "Atendimento" sem campos de oficina; agenda com "Cadeira"; textos "do cliente" e
"barba, navalha"; fatura de venda sem finalidade e chave referenciada. O rótulo "Profissional" continua.
Tudo só no ramo barbearia: as telas dos outros ramos (salão incluído) ficam idênticas às de antes.
"""

from __future__ import annotations

import re
import uuid
import xml.etree.ElementTree as ET

import pytest

from mooduo.orm import Filter, registry
from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)
from mooduo.views import all_views, resolve

OUTROS_RAMOS = ["oficina", "assistencia", "petshop", "salao", "refrigeracao", ""]
TELAS = [("svc.ordem", "form", "mooduo_service.ordem_form"), ("svc.ordem", "list", None), ("svc.ordem", "search", None),
         ("svc.ordem", "kanban", None), ("svc.ordem", "report", None), ("svc.agendamento", "form", None),
         ("svc.agendamento", "list", None), ("svc.agendamento", "search", None), ("svc.tipo", "form", None),
         ("svc.tipo", "list", None), ("core.parceiro", "form", "mooduo_clientes.pessoa_fisica_form"),
         ("fin.movimento", "form", "mooduo_fatura.movimento_form")]
OFICINA = ("placa", "equipamento", "numero_serie", "marca", "modelo", "ano", "laudo", "solucao")


def _instalados(conn) -> set[str]:
    return {r[0] for r in conn.execute("SELECT name FROM mooduo_module_state WHERE state = 'installed'")}


def _arch(conn, modelo, tipo, ramo, *, sem=(), xml_id=None):
    inst = _instalados(conn) - set(sem)
    root, _p, _e = resolve(conn, modelo, tipo, views=all_views(conn, installed=inst), ramo=ramo, xml_id=xml_id)
    return root


def _campos(root):
    """Campo pelo nome; vale o primeiro (o do formulário), não o da linha de itens com o mesmo nome."""
    out: dict = {}
    for f in root.iter("field"):
        out.setdefault(f.get("name"), f)
    return out


def _por_nome(root, tag, nome):
    return [e for e in root.iter(tag) if e.get("name") == nome]


def _texto_arch(root) -> str:
    return " ".join(t.strip() for t in root.itertext() if t.strip())


def _ramo(env, codigo):
    from mooduo.addons.mooduo_settings.models import set_values

    set_values(env, {"servicos.tipo_padrao": codigo})


# --------------------------------------------------------------------------- outros ramos: nada muda
@pytest.mark.parametrize("ramo", OUTROS_RAMOS)
@pytest.mark.parametrize(("modelo", "tipo", "xml_id"), TELAS)
def test_telas_dos_outros_ramos_iguais_sem_e_com_a_barbearia(conn, ramo, modelo, tipo, xml_id):
    com = ET.tostring(_arch(conn, modelo, tipo, ramo, xml_id=xml_id), encoding="unicode")
    sem = ET.tostring(_arch(conn, modelo, tipo, ramo, sem=("mooduo_barbearia",), xml_id=xml_id), encoding="unicode")
    assert com == sem


def test_todas_as_extensoes_da_barbearia_se_aplicam(conn):
    """Extensão com xpath errado cai em silêncio (views.resolve): cada visão da barbearia precisa mudar a tela."""
    views = all_views(conn)
    nossas = [v for v in views if (v.xml_id or "").startswith("mooduo_barbearia.")]
    assert len(nossas) >= 14
    for v in nossas:
        assert v.priority >= 65
        if not any(p.xml_id == v.inherit for p in views):
            continue                                          # alvo de módulo não instalado (cartão do pet shop)
        com, _p, _e = resolve(conn, v.model, v.vtype, views=views, ramo="barbearia", xml_id=v.inherit)
        sem, _p, _e = resolve(conn, v.model, v.vtype, views=[x for x in views if x.xml_id != v.xml_id],
                              ramo="barbearia", xml_id=v.inherit)
        assert ET.tostring(com) != ET.tostring(sem), f"{v.xml_id} não mudou nada (xpath sem alvo?)"


def test_extensoes_so_valem_na_barbearia(conn):
    views = all_views(conn)
    for v in views:
        if (v.xml_id or "").startswith("mooduo_barbearia.") and v.inherit:
            assert '<data ramo="barbearia">' in v.arch, v.xml_id


# --------------------------------------------------------------------------- formulário do atendimento
@pytest.mark.parametrize("sem", [(), ("mooduo_petshop",), ("mooduo_oficina",), ("mooduo_petshop", "mooduo_oficina")])
def test_atendimento_sem_tipo_sem_aprovacao_e_com_profissional(conn, sem):
    root = _arch(conn, "svc.ordem", "form", "barbearia", sem=sem, xml_id="mooduo_service.ordem_form")
    campos = _campos(root)
    assert campos["tipo"].get("invisible") == "1"
    assert "barba, navalha" in campos["tipo_id"].get("dica") and "escova" not in campos["tipo_id"].get("dica")
    assert campos["funcionario_id"].get("string") == "Profissional"              # decisão do Italo: não vira Barbeiro
    assert campos["previsao_entrega"].get("string") == "Previsão de término"
    aprov = _por_nome(root, "page", "aprovacao")
    assert not aprov or aprov[0].get("invisible") == "1"
    assert not _por_nome(root, "group", "pet_obs") and not _por_nome(root, "group", "pet_consulta")
    assert not _por_nome(root, "page", "termos")
    assert "observacoes_pet" not in campos and "exame_clinico" not in campos
    assert "Barbeiro" not in ET.tostring(root, encoding="unicode")


def test_salao_continua_com_tipo_e_aprovacao(conn):
    root = _arch(conn, "svc.ordem", "form", "salao", xml_id="mooduo_service.ordem_form")
    assert _campos(root)["tipo"].get("invisible") != "1"
    aprov = _por_nome(root, "page", "aprovacao")
    assert aprov and aprov[0].get("invisible") != "1"
    assert "escova" in _campos(root)["tipo_id"].get("dica")


def test_campo_escondido_nao_entra_no_salvamento(make_env):
    """Escondido não é apagado: o Tipo (e a aprovação) ficam fora dos campos que a tela grava."""
    from mooduo.web.renderer import FormHelper

    with make_env("A") as env:
        root = _arch(env.conn, "svc.ordem", "form", "barbearia", xml_id="mooduo_service.ordem_form")
        R = FormHelper(env, registry.get("svc.ordem"), root, row={"id": uuid.uuid4(), "tipo": "garantia",
                       "estado": "aberta"}, submitted=None, names={}, active_company="")
        editaveis = {e.get("name") for e in R.editable_fields()}
        assert "tipo" not in editaveis and "tipo_id" in editaveis and "funcionario_id" in editaveis
        mov = _arch(env.conn, "fin.movimento", "form", "barbearia", xml_id="mooduo_fatura.movimento_form")
        F = FormHelper(env, registry.get("fin.movimento"), mov, row={"id": uuid.uuid4(), "tipo": "venda",
                       "estado": "rascunho", "chave_referenciada": "1" * 44}, submitted=None, names={}, active_company="")
        assert "chave_referenciada" not in {e.get("name") for e in F.editable_fields()}
        F2 = FormHelper(env, registry.get("fin.movimento"), mov, row={"id": uuid.uuid4(), "tipo": "devolucao_venda",
                        "estado": "rascunho"}, submitted=None, names={}, active_company="")
        assert "chave_referenciada" in {e.get("name") for e in F2.editable_fields()}


# --------------------------------------------------------------------------- lista, busca e cartão
def test_lista_e_busca_sem_oficina_e_sem_orcamento(conn):
    lista = _arch(conn, "svc.ordem", "list", "barbearia")
    campos = _campos(lista)
    assert not set(OFICINA) & set(campos)
    assert campos["tipo_id"].get("string") == "Serviço"
    assert campos["previsao_entrega"].get("string") == "Previsão de término"
    assert campos["funcionario_id"].get("string") == "Profissional"
    busca = _arch(conn, "svc.ordem", "search", "barbearia")
    filtros = {f.get("name"): f for f in busca.iter("filter")}
    assert "orcamento" not in filtros and "group_tipo" not in filtros
    assert not {"garantia", "pecas", "servicos"} & set(filtros)
    assert filtros["group_tipo_atendimento"].get("string") == "Serviço"
    assert filtros["group_funcionario"].get("string") == "Profissional"
    # o salão continua com o filtro de orçamento e o agrupamento por Tipo
    salao = {f.get("name") for f in _arch(conn, "svc.ordem", "search", "salao").iter("filter")}
    assert {"orcamento", "group_tipo"} <= salao


@pytest.mark.parametrize("sem", [(), ("mooduo_petshop",)])
def test_cartao_sem_equipamento_placa_e_pet(conn, sem):
    root = _arch(conn, "svc.ordem", "kanban", "barbearia", sem=sem)
    campos = _campos(root)
    assert not {"equipamento", "placa", "observacoes_pet"} & set(campos)
    assert {"nome", "tipo_id", "funcionario_id"} <= set(campos)


# --------------------------------------------------------------------------- impressão
def test_impressao_sem_campos_de_oficina(conn):
    root = _arch(conn, "svc.ordem", "report", "barbearia")
    assert root.get("string") == "Atendimento"
    texto = _texto_arch(root)
    for palavra in ("Ordem de serviço", "Equipamento", "Placa", "Série", "Laudo", "Solução", "Peças", "Barbeiro"):
        assert palavra not in texto, palavra
    assert "Profissional" in texto and "Produtos" in texto and "Previsão de término" in texto
    assert not set(OFICINA) & set(_campos(root))


def test_impressao_renderizada_na_barbearia(make_env):
    from mooduo.addons.mooduo_settings.relatorio import conteudo_do_relatorio

    with make_env("A") as env:
        _ramo(env, "barbearia")
        cli = env["core.parceiro"].create({"nome": "Cliente Barba", "tipo_pessoa": "fisica", "eh_cliente": True})
        os_ = env["svc.ordem"].create({"parceiro_id": cli.id, "defeito": "Corte degradê", "atende": "nenhum"})
        html = conteudo_do_relatorio(env, "svc.ordem", env["svc.ordem"].browse([os_.id]))["html"]
        assert "Atendimento" in html and "Corte degradê" in html   # parágrafo vazio some (sem profissional)
        for palavra in ("Ordem de serviço", "Placa", "Laudo", "Peças"):
            assert palavra not in html, palavra


# --------------------------------------------------------------------------- agenda, serviços, ficha, fatura
def test_agenda_com_cadeira_e_do_cliente(conn):
    form = _campos(_arch(conn, "svc.agendamento", "form", "barbearia"))
    assert form["recurso_id"].get("string") == "Cadeira"
    assert form["titulo"].get("dica") == "Vazio: nasce do nome do cliente."
    assert form["tecnico_id"].get("dica") == "Um profissional não atende dois clientes ao mesmo tempo."
    assert _campos(_arch(conn, "svc.agendamento", "list", "barbearia"))["recurso_id"].get("string") == "Cadeira"
    busca = {f.get("name"): f for f in _arch(conn, "svc.agendamento", "search", "barbearia").iter("filter")}
    assert busca["por_recurso"].get("string") == "Cadeira"
    salao = _campos(_arch(conn, "svc.agendamento", "form", "salao"))
    assert salao["recurso_id"].get("string") == "Cadeira ou sala"


def test_servico_mostra_a_nfse_automatica(conn):
    form = _campos(_arch(conn, "svc.tipo", "form", "barbearia"))
    assert "NFS-e" in form["emite_nfse_automatica"].get("dica")
    assert "emite_nfse_automatica" in _campos(_arch(conn, "svc.tipo", "list", "barbearia"))
    assert "emite_nfse_automatica" not in _campos(_arch(conn, "svc.tipo", "list", "salao"))


def test_ficha_do_cliente_no_masculino(conn):
    ficha = _campos(_arch(conn, "core.parceiro", "form", "barbearia", xml_id="mooduo_clientes.pessoa_fisica_form"))
    assert ficha["salao_preferencias"].get("placeholder") == "Como gosta de ser atendido, profissional, produtos"
    salao = _campos(_arch(conn, "core.parceiro", "form", "salao", xml_id="mooduo_clientes.pessoa_fisica_form"))
    assert "atendida" in salao["salao_preferencias"].get("placeholder")


def test_fatura_de_venda_sem_finalidade_e_chave(conn):
    campos = _campos(_arch(conn, "fin.movimento", "form", "barbearia", xml_id="mooduo_fatura.movimento_form"))
    assert campos["finalidade_nfe"].get("invisible") == "tipo == 'venda'"
    assert campos["chave_referenciada"].get("invisible") == "tipo == 'venda'"
    for ramo in ("salao", "oficina", ""):
        outros = _campos(_arch(conn, "fin.movimento", "form", ramo, xml_id="mooduo_fatura.movimento_form"))
        assert outros["finalidade_nfe"].get("invisible") is None
        assert outros["chave_referenciada"].get("invisible") is None


# --------------------------------------------------------------------------- textos fora das visões (RAMO_CFG)
def test_textos_da_barbearia_depois_dos_comuns():
    import mooduo.web.app  # noqa: F401 — o app carrega antes (records importa do app)
    import mooduo.web.barbearia_web as B
    from mooduo.web import servico_web
    from mooduo.web.records import RAMO_CFG

    barb, salao = RAMO_CFG["barbearia"], RAMO_CFG["salao"]
    assert "do cliente" in barb["svc.ordem"]["empty_text"] and "da cliente" in salao["svc.ordem"]["empty_text"]
    assert "barba, navalha" in barb["svc.tipo"]["empty_text"] and "escova" in salao["svc.tipo"]["empty_text"]
    assert barb["svc.recurso"]["title"] == "Cadeiras" and barb["svc.recurso"]["one"] == "cadeira"
    assert barb["svc.recurso"]["new_label"] == "Cadastrar cadeira"
    assert salao["svc.recurso"]["title"] == "Cadeiras e salas"
    assert barb["svc.ordem"]["title"] == "Atendimentos"                         # o resto vem dos textos comuns
    assert "Lista por profissional" in [t for t, _u in barb["svc.ordem"]["list_links"]]
    # se os textos comuns forem religados (ex.: recarga), religar a barbearia volta ao certo
    servico_web._ligar_ramo_atendimento()
    B._ligar_ramo()
    assert RAMO_CFG["barbearia"]["svc.recurso"]["title"] == "Cadeiras"
    assert RAMO_CFG["salao"]["svc.recurso"]["title"] == "Cadeiras e salas"


# --------------------------------------------------------------------------- telas na web
def _com_ramo(monkeypatch, env, ramo):
    """Telas no ambiente do teste (transação desfeita no fim), como em test_refrigeracao_telas."""
    from contextlib import contextmanager

    import mooduo.web.app as W
    import mooduo.web.barbearia_web  # noqa: F401
    import mooduo.web.records as REC
    from mooduo import views as V
    from mooduo.addons.mooduo_service import mensagens as MS
    from mooduo.addons.mooduo_service import servico as SV

    original = W.company_setting

    def setting(ctx, key):
        return ramo if key == "servicos.tipo_padrao" else original(ctx, key)

    @contextmanager
    def mesmo(_ctx, *a, **k):
        yield env

    monkeypatch.setattr(W, "company_setting", setting)
    monkeypatch.setattr(REC, "company_setting", setting)
    monkeypatch.setattr(SV, "ramo", lambda _env: ramo)
    monkeypatch.setattr(MS, "ramo", lambda _env: ramo)
    monkeypatch.setattr(V, "ramo_do_env", lambda _env: ramo)
    monkeypatch.setattr(W, "env_of", mesmo)
    monkeypatch.setattr(REC, "env_of", mesmo)
    return W


def _texto(html: str) -> str:
    html = re.sub(r"(?is)<(script|style).*?</\1>", " ", html)
    attrs = " ".join(re.findall(r'(?:placeholder|title|aria-label)="([^"]*)"', html))
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html) + " " + attrs)


def test_telas_da_barbearia_na_web(make_env, monkeypatch):
    from fastapi.testclient import TestClient

    with make_env("A") as env:
        W = _com_ramo(monkeypatch, env, "barbearia")
        with TestClient(W.app) as c:
            c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
            lista = _texto(c.get("/servicos").text)
            assert "Placa" not in lista and "Equipamento" not in lista and "Profissional" in lista
            assert "Barbeiro" not in lista
            novo = c.get("/servicos/novo").text
            nt = _texto(novo)
            assert not re.search(r'<select[^>]*name="tipo"', novo) and "Aprovação do cliente" not in nt
            assert "Profissional" in nt and "Observações do pet" not in nt
            cli = env["core.parceiro"].search(Filter.eq("eh_cliente", True), limit=1)
            if cli:
                ficha = c.get(f"/clientes/{cli.id}/ficha-salao")
                if ficha.status_code == 200 and "Nenhum atendimento ainda." in ficha.text:
                    assert "deste cliente" in ficha.text and "desta cliente" not in ficha.text


def test_telas_do_salao_na_web_seguem_iguais(make_env, monkeypatch):
    from fastapi.testclient import TestClient

    with make_env("A") as env:
        W = _com_ramo(monkeypatch, env, "salao")
        with TestClient(W.app) as c:
            c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
            assert re.search(r'<select[^>]*name="tipo"', c.get("/servicos/novo").text)
