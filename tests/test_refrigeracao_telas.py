"""Telas da refrigeração sem campos de pet shop e de oficina (proposta do Design Mooduo, 04/12/2026).

Formulário da OS (sem "Pet", sem "OS de", aba Equipamento sempre), ficha do equipamento (folha do Serviços, só Imprimir
e Arquivar), lista de equipamentos, lista e busca de OS (sem placa, com Técnico), cartão do celular e impressão
("Equipamento … · Série …"). Tudo só no ramo refrigeração: as telas dos outros ramos ficam idênticas às de antes.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

import pytest

from mooduo.orm import Filter
from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)
from mooduo.views import all_views, resolve

OUTROS_RAMOS = ["oficina", "assistencia", "petshop", "salao", "barbearia", ""]
TELAS = [("svc.ordem", "form", "mooduo_service.ordem_form"), ("svc.ordem", "list", None), ("svc.ordem", "search", None),
         ("svc.ordem", "kanban", None), ("svc.ordem", "report", None), ("svc.ativo", "form", "mooduo_service.ativo_form"),
         ("svc.ativo", "list", None), ("svc.ativo", "search", None)]


def _instalados(conn) -> set[str]:
    return {r[0] for r in conn.execute("SELECT name FROM mooduo_module_state WHERE state = 'installed'")}


def _arch(conn, modelo, tipo, ramo, *, sem=(), xml_id=None):
    inst = _instalados(conn) - set(sem)
    root, _p, _e = resolve(conn, modelo, tipo, views=all_views(conn, installed=inst), ramo=ramo, xml_id=xml_id)
    return root


def _campos(root):
    return {f.get("name"): f for f in root.iter("field")}


def _por_nome(root, tag, nome):
    return [e for e in root.iter(tag) if e.get("name") == nome]


def _ramo(env, codigo):
    from mooduo.addons.mooduo_settings.models import set_values

    set_values(env, {"servicos.tipo_padrao": codigo})


# --------------------------------------------------------------------------- outros ramos: nada muda
@pytest.mark.parametrize("ramo", OUTROS_RAMOS)
@pytest.mark.parametrize(("modelo", "tipo", "xml_id"), TELAS)
def test_telas_dos_outros_ramos_iguais_sem_e_com_a_refrigeracao(conn, ramo, modelo, tipo, xml_id):
    com = ET.tostring(_arch(conn, modelo, tipo, ramo, xml_id=xml_id), encoding="unicode")
    sem = ET.tostring(_arch(conn, modelo, tipo, ramo, sem=("mooduo_refrigeracao",), xml_id=xml_id), encoding="unicode")
    assert com == sem


def test_todas_as_extensoes_da_refrigeracao_se_aplicam(conn):
    """Extensão com xpath errado cai em silêncio (views.resolve): cada visão da refrigeração precisa mudar a tela."""
    views = all_views(conn)
    nossas = [v for v in views if (v.xml_id or "").startswith("mooduo_refrigeracao.")]
    assert len(nossas) >= 10
    for v in nossas:
        if not any(p.xml_id == v.inherit for p in views):
            continue                                          # alvo de módulo não instalado (cartão do pet shop)
        com, _p, _e = resolve(conn, v.model, v.vtype, views=views, ramo="refrigeracao", xml_id=v.inherit)
        sem, _p, _e = resolve(conn, v.model, v.vtype, views=[x for x in views if x.xml_id != v.xml_id],
                              ramo="refrigeracao", xml_id=v.inherit)
        assert ET.tostring(com) != ET.tostring(sem), f"{v.xml_id} não mudou nada (xpath sem alvo?)"


# --------------------------------------------------------------------------- 1. formulário da OS
def test_os_da_refrigeracao_sem_pet_e_sem_os_de(conn):
    root = _arch(conn, "svc.ordem", "form", "refrigeracao", xml_id="mooduo_service.ordem_form")
    campos = _campos(root)
    assert not _por_nome(root, "group", "pet_obs") and "observacoes_pet" not in campos
    assert not _por_nome(root, "group", "pet_consulta")                       # prontuário do pet (aparecia na OS nova)
    assert not {"exame_clinico", "peso_consulta", "temperatura", "diagnostico", "prescricao", "retorno_em"} & set(campos)
    quando = _por_nome(root, "group", "quando")
    assert quando and quando[0].get("string") == "Entrada"
    assert campos["atende"].get("invisible") == "1"
    ativo = _por_nome(root, "page", "ativo")[0]
    assert ativo.get("string") == "Equipamento" and ativo.get("showif") is None and not ativo.get("invisible")
    assert not _por_nome(root, "page", "equipamento")
    assert _por_nome(root, "group", "at_attr")[0].get("string") == "Dados do equipamento (tipo, capacidade, gás, tensão)"
    assert campos["funcionario_id"].get("string") == "Técnico"


def test_os_dos_outros_ramos_mantem_pet_os_de_e_aba_com_showif(conn):
    pet = _arch(conn, "svc.ordem", "form", "petshop", xml_id="mooduo_service.ordem_form")
    if "mooduo_petshop" in _instalados(conn):
        assert _por_nome(pet, "group", "pet_obs") and _por_nome(pet, "group", "pet_consulta")
    for ramo in ("oficina", "assistencia"):
        root = _arch(conn, "svc.ordem", "form", ramo, xml_id="mooduo_service.ordem_form")
        assert _campos(root)["atende"].get("invisible") != "1"
        assert _por_nome(root, "page", "ativo")[0].get("showif") == "atende=ativo"
        assert _por_nome(root, "page", "equipamento")


def test_sem_o_pet_shop_a_os_da_refrigeracao_continua_com_os_rotulos(conn):
    root = _arch(conn, "svc.ordem", "form", "refrigeracao", sem=("mooduo_petshop",), xml_id="mooduo_service.ordem_form")
    campos = _campos(root)
    assert campos["funcionario_id"].get("string") == "Técnico" and campos["atende"].get("invisible") == "1"
    assert not _por_nome(root, "page", "equipamento")


def test_preparador_so_na_criacao_e_so_na_refrigeracao(make_env):
    from mooduo.addons.mooduo_refrigeracao.models import preparar_ordem_refrigeracao as P
    from mooduo.addons.mooduo_service import servico as SV

    assert P in SV.PREPARADORES_ORDEM
    with make_env("A") as env:
        _ramo(env, "refrigeracao")
        vals = {}
        P(env, vals, None)
        assert vals == {"atende": "ativo"}
        vals = {"atende": "nenhum"}
        P(env, vals, None)
        assert vals == {"atende": "nenhum"}                     # quem informou manda
        vals = {}
        P(env, vals, object())                                  # edição: não mexe
        assert vals == {}
        _ramo(env, "assistencia")
        vals = {}
        P(env, vals, None)
        assert vals == {}


def _refrigeracao(env, novo_cliente=True):
    from mooduo.addons.mooduo_service import servico as SV

    _ramo(env, "refrigeracao")
    SV.garantir_tipos(env)
    tipo = env["svc.tipo"].search(Filter.eq("codigo", "refrigeracao"), limit=1)
    at = env["svc.ativo_tipo"].search(Filter.eq("codigo", "refrigeracao"), limit=1)
    cli = env["core.parceiro"].create({"nome": "Cliente da geladeira", "tipo_pessoa": "fisica", "eh_cliente": True}) \
        if novo_cliente else env["core.parceiro"].search(Filter.eq("eh_cliente", True), limit=1)
    geladeira = env["svc.ativo"].create({
        "nome": "Geladeira Brastemp da cozinha", "tipo_id": at.id, "cliente_id": cli.id, "identificador": "BRM44-123",
        "marca": "Brastemp", "modelo": "BRM44", "atributos": {"tipo_equipamento": "Geladeira", "gas": "R-600a"}})
    return tipo, cli, geladeira


def test_os_nova_sem_os_de_exige_e_grava_o_equipamento(make_env):
    from mooduo.addons.mooduo_service import servico as SV

    with make_env("A") as env:
        tipo, cli, geladeira = _refrigeracao(env)
        for extra in ({"tipo_id": tipo.id}, {}):                # com o tipo e sem nenhum tipo informado
            with pytest.raises(SV.OsErro, match="informe o"):
                env["svc.ordem"].create({"parceiro_id": cli.id, "defeito": "Não gela", **extra})
        os_ = env["svc.ordem"].create({"parceiro_id": cli.id, "defeito": "Não gela", "ativo_id": geladeira.id})
        os_ = env["svc.ordem"].browse([os_.id])
        assert os_.atende == "ativo" and os_.ativo_id == geladeira.id and os_.numero_serie == "BRM44-123"
        antiga = env["svc.ordem"].create({"parceiro_id": cli.id, "defeito": "Barulho", "atende": "nenhum"})
        env["svc.ordem"].browse([antiga.id]).write({"defeito": "Barulho no compressor"})
        assert env["svc.ordem"].browse([antiga.id]).atende == "nenhum"   # OS que já existe não muda


def test_outro_ramo_sem_atende_continua_como_antes(make_env):
    with make_env("A") as env:
        _ramo(env, "assistencia")
        cli = env["core.parceiro"].create({"nome": "Cliente", "tipo_pessoa": "fisica", "eh_cliente": True})
        os_ = env["svc.ordem"].create({"parceiro_id": cli.id, "defeito": "Não liga", "atende": "nenhum"})
        assert env["svc.ordem"].browse([os_.id]).atende == "nenhum"


# --------------------------------------------------------------------------- 2. ficha do equipamento
def test_ficha_do_equipamento_e_a_folha_do_servicos(conn):
    root = _arch(conn, "svc.ativo", "form", "refrigeracao", xml_id="mooduo_service.ativo_form")
    campos = _campos(root)
    assert root.get("string") == "Equipamento do cliente"
    assert not list(root.iter("notebook")) and "foto" not in campos and "historico" not in campos
    assert "vacina_ids" not in campos and "peso_kg" not in campos
    assert campos["cliente_id"].get("string") == "Cliente"
    assert campos["identificador"].get("string") == "Número de série"
    assert campos["tipo_id"].get("string") == "Tipo de cadastro"
    attr = _por_nome(root, "group", "av_attr")[0]
    assert attr.get("string") == "Dados do equipamento (tipo, capacidade, gás, tensão)"
    assert [f.get("name") for f in attr.iter("field")] == ["atributos"]
    assert {"marca", "modelo", "ano", "observacao", "ativo", "nome"} <= set(campos)
    if "mooduo_petshop" in _instalados(conn):
        pet = _arch(conn, "svc.ativo", "form", "petshop", xml_id="mooduo_service.ativo_form")
        assert list(pet.iter("notebook")) and _campos(pet)["cliente_id"].get("string") == "Tutor"


def test_botoes_da_ficha_e_titulo_por_ramo(make_env, monkeypatch):
    import mooduo.web.app  # noqa: F401 — o app carrega antes (records importa do app)
    import mooduo.web.refrigeracao_web  # noqa: F401 — registra o RAMO_CFG da refrigeração
    from mooduo import views as V
    from mooduo.web.records import CONFIG, cfg_do_ramo

    with make_env("A") as env:
        _tipo, _cli, geladeira = _refrigeracao(env)
        monkeypatch.setattr(V, "ramo_do_env", lambda _env: "refrigeracao")
        cfg = cfg_do_ramo(env, CONFIG["svc.ativo"], "svc.ativo")
        assert cfg["title"] == "Equipamentos dos clientes" and not cfg.get("flow_buttons")
        monkeypatch.setattr(V, "ramo_do_env", lambda _env: "oficina")
        assert cfg_do_ramo(env, CONFIG["svc.ativo"], "svc.ativo")["title"] == CONFIG["svc.ativo"]["title"]
        monkeypatch.setattr(V, "ramo_do_env", lambda _env: "petshop")
        pet = cfg_do_ramo(env, CONFIG["svc.ativo"], "svc.ativo")
        if pet.get("flow_buttons"):                              # com o pet shop instalado: os 3 botões continuam
            labels = [b["label"] for b in pet["flow_buttons"](env["svc.ativo"].browse([geladeira.id]))]
            assert "Registrar consulta" in labels


# --------------------------------------------------------------------------- 3 e 4. listas e buscas
def test_lista_e_busca_de_equipamentos(conn):
    lista = _arch(conn, "svc.ativo", "list", "refrigeracao")
    assert lista.get("string") == "Equipamentos dos clientes"
    assert _campos(lista)["tipo_id"].get("string") == "Tipo de equipamento"
    assert {"nome", "cliente_id", "identificador", "marca", "modelo"} <= set(_campos(lista))
    busca = _arch(conn, "svc.ativo", "search", "refrigeracao")
    assert busca.get("string") == "Buscar equipamento…"
    assert _por_nome(busca, "filter", "por_tipo")[0].get("string") == "Tipo de equipamento"


def test_lista_busca_e_cartao_da_os_sem_placa(conn):
    lista = _arch(conn, "svc.ordem", "list", "refrigeracao")
    assert "placa" not in _campos(lista) and _campos(lista)["funcionario_id"].get("string") == "Técnico"
    busca = _arch(conn, "svc.ordem", "search", "refrigeracao")
    assert busca.get("string") == "Cliente, equipamento, série ou número da OS"
    assert "placa" not in _campos(busca) and "numero_serie" in _campos(busca) and "equipamento" in _campos(busca)
    assert _por_nome(busca, "filter", "group_funcionario")[0].get("string") == "Técnico"
    for sem in ((), ("mooduo_petshop",)):                       # com e sem o cartão do pet shop
        cartao = _campos(_arch(conn, "svc.ordem", "kanban", "refrigeracao", sem=sem))
        assert "placa" not in cartao and "observacoes_pet" not in cartao and "equipamento" in cartao
    ofi = _arch(conn, "svc.ordem", "list", "oficina")
    assert "placa" in _campos(ofi) and _campos(ofi)["funcionario_id"].get("string") != "Técnico"


# --------------------------------------------------------------------------- 5. impressão
def test_impressao_equipamento_e_serie_sem_placa(make_env):
    from mooduo.addons.mooduo_settings.relatorio import conteudo_do_relatorio

    with make_env("A") as env:
        _tipo, cli, geladeira = _refrigeracao(env)
        os_ = env["svc.ordem"].create({"parceiro_id": cli.id, "defeito": "Não gela", "ativo_id": geladeira.id})
        html = conteudo_do_relatorio(env, "svc.ordem", env["svc.ordem"].browse([os_.id]))["html"]
        par = re.search(r"<p><strong>Equipamento</strong>(.*?)</p>", html, re.S).group(1)
        texto = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", par)).strip()
        assert texto == "Geladeira Brastemp da cozinha · Série BRM44-123"
        assert "Placa" not in html
    with make_env("A") as env:
        _ramo(env, "assistencia")
        cli = env["core.parceiro"].create({"nome": "Cliente", "tipo_pessoa": "fisica", "eh_cliente": True})
        os2 = env["svc.ordem"].create({"parceiro_id": cli.id, "defeito": "Não liga", "atende": "nenhum",
                                       "equipamento": "TV da sala"})
        assert "Placa" in conteudo_do_relatorio(env, "svc.ordem", env["svc.ordem"].browse([os2.id]))["html"]


def test_placa_fora_das_escolhas_da_busca_so_na_refrigeracao():
    import mooduo.web.app  # noqa: F401
    import mooduo.web.refrigeracao_web  # noqa: F401
    from mooduo.web import busca_avancada as BA

    assert "placa" in BA.campos_fora_do_ramo("svc.ordem", "refrigeracao")
    assert "placa" not in BA.campos_fora_do_ramo("svc.ativo", "refrigeracao")
    for ramo in ("oficina", "assistencia", "petshop", ""):
        assert "placa" not in BA.campos_fora_do_ramo("svc.ordem", ramo)
    assert "placa" in BA.campos_fora_do_ramo("svc.ordem", "salao")


# --------------------------------------------------------------------------- telas na web
def _com_ramo(monkeypatch, env, ramo):
    """Telas no ambiente do teste (transação desfeita no fim), como em test_petshop_ramo_telas."""
    from contextlib import contextmanager

    import mooduo.web.app as W
    import mooduo.web.records as REC
    import mooduo.web.refrigeracao_web  # noqa: F401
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


def test_telas_da_refrigeracao_na_web(make_env, monkeypatch):
    from fastapi.testclient import TestClient

    with make_env("A") as env:
        W = _com_ramo(monkeypatch, env, "refrigeracao")
        with TestClient(W.app) as c:
            c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
            # cliente que já existe: criar parceiro aqui grava contas que o app (outra conexão) também tentaria gravar
            tipo, cli, geladeira = _refrigeracao(env, novo_cliente=False)
            assert cli
            lista = _texto(c.get("/servicos/ativos").text)
            assert "Equipamentos dos clientes" in lista and "Buscar equipamento" in lista
            assert "Tipo de equipamento" in lista and "Ativos dos clientes" not in lista
            ficha = c.get(f"/servicos/ativos/{geladeira.id}").text
            ft = _texto(ficha)
            assert "Equipamentos dos clientes" in ft and "Dados do equipamento" in ft and "Tutor" not in ft
            assert "Registrar consulta" not in ft and "Registrar banho" not in ft and "Emitir termo" not in ft
            assert "Arquivar" in ft
            novo = c.get("/servicos/novo").text
            nt = _texto(novo)
            assert "Observações do pet" not in nt and 'name="atende"' not in novo and "Entrada" in nt
            assert "Exame clínico" not in nt and 'name="exame_clinico"' not in novo
            assert 'name="ativo_id"' in novo
            os_lista = _texto(c.get("/servicos").text)
            assert "Placa" not in os_lista and "Técnico" in os_lista
            assert "Cliente, equipamento, série ou número da OS" in os_lista
            # salvar sem equipamento: a conferência continua valendo; com o equipamento, grava "ativo"
            r = c.post("/servicos", data={"parceiro_id": str(cli.id), "defeito": "Não gela", "tipo_id": str(tipo.id)},
                       follow_redirects=False)
            assert r.status_code == 200 and "informe o" in r.text.lower()
            r = c.post("/servicos", data={"parceiro_id": str(cli.id), "defeito": "Não gela", "tipo_id": str(tipo.id),
                                          "ativo_id": str(geladeira.id)}, follow_redirects=False)
            assert r.status_code == 303, r.text[:500]
            oid = r.headers["location"].split("/servicos/")[1].split("?")[0]
            os_ = env["svc.ordem"].browse([oid])
            assert os_.atende == "ativo" and os_.ativo_id == geladeira.id
            reaberta = c.get(f"/servicos/{oid}").text
            assert "BRM44-123" in reaberta and 'name="atende"' not in reaberta
            imp = _texto(c.get(f"/servicos/{oid}/imprimir").text)
            assert "Placa" not in imp and "BRM44-123" in imp


def test_telas_da_oficina_na_web_seguem_iguais(make_env, monkeypatch):
    from fastapi.testclient import TestClient

    with make_env("A") as env:
        W = _com_ramo(monkeypatch, env, "oficina")
        with TestClient(W.app) as c:
            c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
            assert "Placa" in _texto(c.get("/servicos").text)
            assert 'name="atende"' in c.get("/servicos/novo").text
            assert "Equipamentos dos clientes" not in _texto(c.get("/servicos/ativos").text)
