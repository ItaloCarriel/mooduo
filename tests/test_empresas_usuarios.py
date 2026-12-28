"""Configurações Gerais › Empresas e Usuários (como Usuários e Empresas do Odoo)."""

from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)
import re
import uuid

import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_core.models import cnpj_valido, company_tree
from mooduo.addons.mooduo_settings import models as S
from mooduo.orm import AccessError, Environment, Filter
from mooduo.security import verify_password
from mooduo.seed import cnpj_com_dv


def _empresa(**kw):
    base = {"razao_social": "Filial Teste Comércio Ltda", "cnpj": cnpj_com_dv("112223330009"),
            "uf": "AM", "municipio_ibge": "1302603", "segmento": "varejo", "regime_tributario": "simples"}
    return {**base, **kw}


def _env(conn, active, allowed, user_id=None):
    from mooduo import db

    node_id, tag = db.node_identity(conn)
    env = Environment(conn, user_id=user_id, company_id=active, company_ids=allowed, node_id=node_id, node_tag=tag)
    env.apply_db_context()
    return env


# ----------------------------------------------------------------------------- CNPJ
def test_validacao_de_cnpj(make_env):
    assert cnpj_valido(cnpj_com_dv("112223330001"))
    assert cnpj_valido("11.222.333/0001-81") == cnpj_valido("11222333000181")
    assert not cnpj_valido("11222333000100") and not cnpj_valido("11111111111111") and not cnpj_valido("123")
    with make_env("A") as env:
        with pytest.raises(ValueError, match="CNPJ inválido"):
            env["core.company"].create(_empresa(cnpj="11222333000100"))
        with pytest.raises(ValueError, match="Preencha o CNPJ"):
            env["core.company"].create(_empresa(cnpj=""))
        c = env["core.company"].create(_empresa(cnpj="11.222.333/0009-" + cnpj_com_dv("112223330009")[-2:]))
        assert c.cnpj == cnpj_com_dv("112223330009") and c.cnpj_raiz == "11222333"


# ----------------------------------------------------------------------------- CRUD de empresa
def test_empresa_crud_hierarquia_e_arquivamento(make_env, companies, conn):
    with make_env("A", allowed="ABC") as env:
        C = env["core.company"]
        f = C.create(_empresa(parent_id=companies["A"], regime_tributario="normal", inscricao_estadual="isento",
                              cep="69005-010", nome_fantasia="Empresa F · Filial Teste"))
        a = C.browse([companies["A"]])
        assert f.group_id == a.group_id and f.crt == 3 and f.inscricao_estadual == "ISENTO" and f.cep == "69005010"
        # nova empresa já é atendida por este balcão
        assert conn.execute("SELECT count(*) FROM sync_node_company WHERE company_id=%s", (f.id,)).fetchone()[0] == 1
        f.write({"regime_tributario": "mei", "numero": " 100 "})
        assert f.crt == 4 and f.numero == "100"
        with pytest.raises(ValueError, match="é filial desta empresa"):
            a.write({"parent_id": f.id})
        with pytest.raises(ValueError, match="matriz dela mesma"):
            f.write({"parent_id": f.id})
        with pytest.raises(ValueError, match="UF"):
            f.write({"uf": "XX"})
        with pytest.raises(ValueError, match="IBGE"):
            f.write({"municipio_ibge": "123"})
        # árvore: matriz e logo abaixo as filiais, com nível
        tree = company_tree(conn)
        pos = {cid: (i, nivel) for i, (cid, _n, nivel, _p) in enumerate(tree)}
        assert pos[f.id][1] == 1 and pos[companies["B"]][1] == 1 and pos[companies["A"]][1] == 0
        assert pos[companies["A"]][0] < pos[f.id][0]
        # sem a matriz na lista, a filial sobe de nível (seletor de quem só acessa a filial)
        assert company_tree(conn, [companies["B"]])[0][2] == 0
        # arquivar
        with pytest.raises(ValueError, match="Você está nesta empresa"):
            a.archive()
        with pytest.raises(ValueError, match="empresa padrão de"):
            C.browse([companies["B"]]).archive()   # é a padrão do Bruno
        f.archive()
        assert f.ativo is False
        assert company_tree(conn, only_active=True) and f.id not in [t[0] for t in company_tree(conn, only_active=True)]


def test_so_administrador_altera_empresas_e_usuarios(make_env, conn, companies):
    ana = conn.execute("SELECT id FROM core_user WHERE login='ana'").fetchone()[0]
    with conn.transaction(force_rollback=True):
        env = _env(conn, companies["A"], [companies["A"]], user_id=ana)
        with pytest.raises(AccessError, match="Só administradores"):
            env["core.company"].create(_empresa())
        with pytest.raises(AccessError, match="Só administradores"):
            env["core.company"].browse([companies["A"]]).write({"nome_fantasia": "Outro nome"})
        with pytest.raises(AccessError, match="Só administradores"):
            env["core.user"].browse([ana]).write({"is_admin": True})


# ----------------------------------------------------------------------------- herança de configuração
def test_filial_herda_configuracao_da_matriz(make_env, conn, companies):
    with make_env("A", allowed="A") as env:
        S.set_values(env, {"geral.fuso": "America/Sao_Paulo", "catalogo.unidade_padrao": "kg"})
        # B é filial de A e o usuário só acessa B: mesmo assim herda (sem ver outros dados de A)
        eb = _env(conn, companies["B"], [companies["B"]])
        antes = eb["core.produto"].search_count(Filter.eq("company_id", companies["A"]))  # só os compartilhados com B
        info = S.get_values_info(eb, ["geral.fuso", "catalogo.unidade_padrao", "sync.lote"])
        assert info["geral.fuso"]["value"] == "America/Sao_Paulo" and info["geral.fuso"]["source"] == "herdado"
        assert "Empório" in info["geral.fuso"]["from"]
        assert info["sync.lote"]["source"] in ("padrao", "global")
        assert eb["core.produto"].search_count(Filter.eq("company_id", companies["A"])) == antes  # RLS continua
        assert eb.conn.execute("SELECT current_setting('mooduo.allowed_company_ids')").fetchone()[0] == \
            "{" + str(companies["B"]) + "}"                                                   # contexto restaurado
        # valor próprio da filial vence a herança; C (sem matriz) fica no padrão
        assert S.set_values(eb, {"geral.fuso": "America/Sao_Paulo"}) == []        # igual ao herdado: continua herdando
        S.set_values(eb, {"catalogo.unidade_padrao": "cx"})
        assert S.get_values_info(eb, ["catalogo.unidade_padrao"])["catalogo.unidade_padrao"] == {
            "value": "cx", "source": "empresa", "from": None}
        ec = _env(conn, companies["C"], [companies["C"]])
        assert S.get_values_info(ec, ["geral.fuso"])["geral.fuso"]["source"] == "padrao"


def test_fuso_e_moeda_no_cadastro_da_empresa(make_env, conn, companies):
    with make_env("A", allowed="A") as env:
        f = env["core.company"].create(_empresa(parent_id=companies["A"], fuso="America/Manaus", moeda="BRL"))
        vals = S.company_form_values(env, f.id)
        assert vals["fuso"] == "America/Manaus" and vals["moeda"] == "BRL"
        assert env["settings.value"].search_count(Filter.eq("company_id", f.id)) == 0   # igual ao padrão: herda
        f.write({"fuso": "America/Rio_Branco"})
        assert S.company_form_values(env, f.id)["fuso"] == "America/Rio_Branco"
        assert S.get_value(env, "geral.fuso") == "America/Manaus"                       # a matriz não muda


# ----------------------------------------------------------------------------- nova empresa funciona em tudo
def test_nova_empresa_isolada_e_funcionando(make_env, conn, companies):
    with make_env("A", allowed="A") as env:
        n = env["core.company"].create(_empresa(cnpj=cnpj_com_dv("998887770001"), razao_social="Nova Loja Ltda"))
        en = _env(conn, n.id, [n.id])
        p = en["core.produto"].create({"sku": "NOVA-1", "nome": "Produto da nova loja"})
        assert p.company_id == n.id and p.codigo_interno          # sequência interna também vale aqui
        assert en["core.produto"].search_count(Filter.eq("company_id", companies["A"])) == 0
        S.set_values(en, {"catalogo.exigir_ncm": True})
        assert S.get_value(en, "catalogo.exigir_ncm") is True
        ea = _env(conn, companies["A"], [companies["A"]])
        assert ea["core.produto"].search_count(Filter.eq("id", p.id)) == 0
        assert S.get_value(ea, "catalogo.exigir_ncm") is False
        en.apply_db_context()  # mesma conexão: volta o contexto da nova empresa
        ev = en["sync.outbox"].search(Filter.eq("aggregate_id", p.id))
        assert len(ev) == 1 and ev.company_id == n.id


# ----------------------------------------------------------------------------- usuários
def test_usuario_regras(make_env, conn, companies):
    admin = conn.execute("SELECT id FROM core_user WHERE login='admin'").fetchone()[0]
    with make_env("A", allowed="ABC") as env:
        U = env["core.user"]
        base = {"nome": "Dora Teste", "login": " Dora.Teste ", "company_ids": [companies["A"], companies["B"]]}
        with pytest.raises(ValueError, match="senha inicial"):
            U.create(base)
        with pytest.raises(ValueError, match="pelo menos 6"):
            U.create({**base, "nova_senha": "123"})
        with pytest.raises(ValueError, match="Empresa padrão: precisa ser uma das empresas permitidas"):
            U.create({**base, "nova_senha": "segredo1", "company_id": companies["C"]})
        with pytest.raises(ValueError, match="pelo menos uma empresa"):
            U.create({**base, "nova_senha": "segredo1", "company_ids": []})
        u = U.create({**base, "nova_senha": "segredo1"})
        assert u.login == "dora.teste" and u.company_id == companies["A"] and set(u.company_ids) == {
            companies["A"], companies["B"]}
        h = conn.execute("SELECT password_hash FROM core_user WHERE id=%s", (u.id,)).fetchone()[0]
        assert h.startswith("pbkdf2_sha256$") and verify_password("segredo1", h) and "segredo1" not in h
        with pytest.raises(ValueError):
            u.write({"password_hash": "x"})                      # nunca pela tela/ORM
        u.write({"nova_senha": "outra-senha"})
        h2 = conn.execute("SELECT password_hash FROM core_user WHERE id=%s", (u.id,)).fetchone()[0]
        assert verify_password("outra-senha", h2) and not verify_password("segredo1", h2)
        with pytest.raises(ValueError, match="Empresa padrão"):
            u.write({"company_ids": [companies["B"]]})           # a padrão (A) sairia das permitidas
        u.write({"company_ids": [companies["B"]], "company_id": companies["B"]})
        u.archive()
        assert u.ativo is False
        # o próprio administrador
        ea = _env(conn, companies["A"], [companies["A"]], user_id=admin)
        me = ea["core.user"].browse([admin])
        with pytest.raises(ValueError, match="seu próprio acesso de administrador"):
            me.write({"is_admin": False})
        with pytest.raises(ValueError, match="seu próprio usuário"):
            me.archive()


# ----------------------------------------------------------------------------- telas
@pytest.fixture(scope="module")
def web():
    from mooduo.web.app import app

    with TestClient(app) as c:
        yield c


def test_ficha_usuario_empresa_nome_fantasia_sem_cnpj(web, conn, companies):
    from html import escape

    assert web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
    uid = conn.execute("SELECT id FROM core_user WHERE login='admin'").fetchone()[0]
    r = web.get(f"/configuracoes/usuarios/{uid}")
    assert r.status_code == 200
    html = r.text
    assert "o-field-user-companies" in html and "o-field-user-company-default" in html
    for cid in (companies["A"], companies["B"], companies["C"]):
        fantasia = conn.execute("SELECT nome_fantasia FROM core_company WHERE id=%s", (cid,)).fetchone()[0]
        assert f'>{escape(fantasia)}</a>' in html
        assert f'name="company_ids" value="{cid}"' in html
    assert re.search(r'id="f-company_id"\s+value="' + re.escape(escape(
        conn.execute("SELECT nome_fantasia FROM core_company WHERE id=%s", (companies["A"],)).fetchone()[0])) + '"', html)
    # A busca rápida e Pesquisar mais usam o mesmo rótulo, com o UUID original.
    fantasia = conn.execute("SELECT nome_fantasia FROM core_company WHERE id=%s", (companies["A"],)).fetchone()[0]
    for field in ("company_ids", "company_id"):
        params = {"model": "core.company", "source": "core.user", "field": field, "q": fantasia}
        resposta = web.get("/api/relacao", params=params).json()
        assert any(i["id"] == str(companies["A"]) and i["label"] == fantasia for i in resposta["itens"])
        assert any(c["n"] == "nome_fantasia" for c in resposta["campos"])
    normal = web.get("/api/relacao", params={"model": "core.company", "q": "Empório"}).json()
    assert any(i["id"] == str(companies["A"]) and i["label"].startswith(fantasia + " (")
               for i in normal["itens"])


def test_nome_empresa_sem_fantasia_usa_razao_sem_documento():
    from types import SimpleNamespace

    from mooduo.web.renderer import nome_empresa_curto

    assert nome_empresa_curto(SimpleNamespace(nome_fantasia="  ", razao_social="Comércio Ltda")) == "Comércio Ltda"
    assert nome_empresa_curto(SimpleNamespace(nome_fantasia="Loja Norte", razao_social="Comércio Ltda")) == "Loja Norte"


def test_telas_de_empresas_e_usuarios(web, companies):
    web.post("/login", data={"login": "ana", "senha": "mooduo"})
    r = web.get("/configuracoes/empresas")
    assert "Só administradores podem gerenciar empresas" in r.text
    assert "Só administradores" in web.post("/configuracoes/usuarios", data={"nome": "X"}).text

    web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
    cfg = web.get("/configuracoes").text
    assert "próxima versão" not in cfg and 'href="/configuracoes/usuarios"' in cfg and "Gerenciar empresas" in cfg
    assert "Configurações Gerais" in cfg                                  # menu do app
    # lista em árvore: Empório (matriz) › Cantina (filial)
    lst = web.get("/configuracoes/empresas").text
    assert "Empório Central" in lst and "↳" in lst and "Filial" in lst and "Matriz" in lst
    assert lst.index("Empório Central") < lst.index("Cantina da Praça") < lst.index("Oficina Técnica")
    # CNPJ inválido: mensagem clara e nada salvo
    form = {"razao_social": "Empresa W Filial Web Ltda", "nome_fantasia": "Empresa W · Filial Web",
            "cnpj": "11222333000100", "parent_id": str(companies["A"]), "segmento": "varejo",
            "regime_tributario": "simples", "uf": "AM", "municipio_ibge": "1302603", "municipio": "Manaus",
            "fuso": "America/Manaus", "moeda": "BRL"}
    r = web.post("/configuracoes/empresas", data=form)
    assert "CNPJ inválido" in r.text
    r = web.post("/configuracoes/empresas", data={**form, "cnpj": cnpj_com_dv("112223330077")})
    assert "salv" in r.text
    wid = re.search(r"/configuracoes/empresas/([0-9a-f-]{36})", str(r.url)).group(1)
    r = web.post(f"/configuracoes/empresas/{wid}", data={**form, "cnpj": cnpj_com_dv("112223330077")})
    assert "Nada mudou" in r.text
    # seletor: a nova filial aparece indentada e "Incluir filiais" vê matriz + filiais
    home = web.get("/").text
    assert "Empresa W · Filial Web" in home and "Incluir filiais" in home and "--nivel: 1" in home
    r = web.post("/empresa", data={"company_id": str(companies["A"]), "modo": "filiais", "next": "/"})
    assert "vendo também as filiais" in r.text and "+2" in r.text      # Cantina e a filial nova
    # escolher empresa a empresa (caixinha), sem trocar a ativa
    web.post("/empresa", data={"company_id": str(companies["A"]), "modo": ""})
    page = web.post("/empresa", data={"alternar": str(companies["C"])}).text
    # aviso (toast) e o seletor com "+1"; a linha "Você está em ..." saiu da home a pedido do Italo (PR #151)
    assert "Vendo dados de 2 empresas" in page and '<span class="o-company-more">+1</span>' in page
    assert "Você está em" not in page
    web.post("/empresa", data={"company_id": str(companies["A"]), "modo": ""})

    # O parceiro é obrigatório e precisa pertencer à empresa padrão (ou ser compartilhado).
    from tests.qa_helpers import env_commit

    with env_commit(uuid.UUID(wid)) as e:
        parceiro = e["core.parceiro"].create({"nome": "Eva Web", "tipo_pessoa": "fisica", "eh_funcionario": True})
        parceiro_id = str(parceiro.id)
    web.post("/empresa", data={"company_id": str(companies["A"]), "modo": "filiais", "next": "/"})
    u = {"nome": "Eva Web", "login": "eva.web@exemplo.com", "nova_senha": "segredo1", "company_ids": [wid], "ativo": "1"}
    # em produção o cadastro novo sem parceiro recebe o parceiro pelo hook de criação (records._clean_usuario_integrado);
    # a exigência do parceiro vale na edição e quando um parceiro é escolhido à mão
    r = web.post("/configuracoes/usuarios", data={**u, "company_id": str(companies["C"]), "parceiro_id": parceiro_id})
    assert "Empresa padrão: precisa ser uma das empresas permitidas" in r.text
    r = web.post("/configuracoes/usuarios", data={**u, "company_id": wid, "parceiro_id": parceiro_id})
    assert "salv" in r.text
    uid = re.search(r"/configuracoes/usuarios/([0-9a-f-]{36})", str(r.url)).group(1)
    assert "Eva Web" in web.get("/configuracoes/usuarios").text
    r = web.post("/configuracoes/usuarios", data={**u, "nome": "Outro", "login": "outro.web@exemplo.com", "company_id": wid,
                                                  "parceiro_id": parceiro_id})
    assert "parceiro já está vinculado a outro usuário" in r.text
    # a nova usuária entra, só vê a filial nova e não administra
    web.post("/login", data={"login": "eva.web@exemplo.com", "senha": "segredo1"})
    home = web.get("/").text
    assert "Empresa W · Filial Web" in home and "Cantina" not in home and "Gerenciar empresas" not in home
    web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
    # o admin não tira o próprio acesso
    admin_id = re.search(r"/configuracoes/usuarios/([0-9a-f-]{36})\">Administrador",
                         web.get("/configuracoes/usuarios").text).group(1)
    html_admin = web.get(f"/configuracoes/usuarios/{admin_id}").text
    parceiro_admin = re.search(r'name="parceiro_id" value="([0-9a-f-]{36})"', html_admin).group(1)
    r = web.post(f"/configuracoes/usuarios/{admin_id}", data={"nome": "Administrador", "login": "admin",
                                                              "parceiro_id": parceiro_admin,
                                                              "company_ids": [str(c) for c in companies.values()],
                                                              "company_id": str(companies["A"]), "ativo": "1"})
    assert "seu próprio acesso de administrador" in r.text
    # arquivar a usuária e a empresa (confirmação só nestas ações destrutivas)
    r = web.post(f"/configuracoes/usuarios/{uid}/arquivar")
    assert "arquivado" in r.text
    assert "Eva Web" not in web.get("/configuracoes/usuarios").text
    assert "Eva Web" in web.get("/configuracoes/usuarios?f=arquivados").text
    r = web.post("/configuracoes/empresas/arquivar", data={"ids": [wid]})
    assert "1 empresa arquivada" in r.text and "Filial Web" not in web.get("/configuracoes/empresas").text
    assert "Filial Web" not in web.get("/").text                     # sai do seletor
    assert web.post("/login", data={"login": "eva.web@exemplo.com", "senha": "segredo1"}).url.path == "/login"
    uuid.UUID(uid)


def test_configuracoes_da_filial_mostram_heranca(web, companies):
    web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
    web.post("/empresa", data={"company_id": str(companies["A"])})
    web.post("/configuracoes", data={"__keys": ["catalogo.unidade_padrao"], "catalogo.unidade_padrao": "pct"})
    try:
        web.post("/empresa", data={"company_id": str(companies["B"])})
        page = web.get("/configuracoes").text
        assert "Herdado da matriz (Empresa A · Empório Central)" in page
        assert re.search(r'name="catalogo.unidade_padrao" value="pct"', page)
        assert re.search(r'<option value="pct"\s+selected', web.get("/produtos/novo").text)   # vale nos cadastros
    finally:
        web.post("/empresa", data={"company_id": str(companies["A"])})
        web.post("/configuracoes", data={"__keys": ["catalogo.unidade_padrao"], "catalogo.unidade_padrao": "un"})
