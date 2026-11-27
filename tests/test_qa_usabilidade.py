"""QA de usabilidade (27/11/2026): cada perfil vê só o que usa.

* ``groups=`` nas visões (como no Odoo): ``base.group_system`` só para administradores e ``base.group_no_one``
  só no modo desenvolvedor. O campo que sai da tela também não é gravado pelo formulário.
* Quem tem acesso a uma empresa só não vê a coluna/etiqueta "Empresa" nem os filtros "Desta empresa"/"Compartilhados".
* Tabelas de referência (Países, NCM, Plano de contas…) só aparecem no menu do administrador do sistema ou do app.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mooduo import views as V
from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)
from mooduo.web.renderer import ListHelper, SearchSpec, podar_grupos, tem_grupos

COMUM = {"admin": False, "dev": False}
ADMIN = {"admin": True, "dev": False}
DEV = {"admin": False, "dev": True}
ADDONS = Path(__file__).resolve().parents[1] / "mooduo" / "addons"


@pytest.mark.parametrize("spec, perfil, esperado", [
    (None, COMUM, True), ("", COMUM, True),
    ("base.group_system", COMUM, False), ("base.group_system", ADMIN, True), ("admin", ADMIN, True),
    ("base.group_no_one", ADMIN, False), ("base.group_no_one", DEV, True), ("dev", DEV, True),
    ("base.group_system,base.group_no_one", DEV, True), ("grupo.que.nao.existe", ADMIN, False),
])
def test_tem_grupos_segue_o_odoo(spec, perfil, esperado):
    assert tem_grupos(spec, perfil) is esperado


def test_podar_grupos_tira_campos_grupos_e_abas_que_a_pessoa_nao_tem():
    raiz = ET.fromstring(
        '<form><sheet><group name="a"><field name="nome"/><field name="version" groups="base.group_no_one"/></group>'
        '<group name="senha" groups="base.group_system"><field name="senhas_ids"/></group>'
        '<notebook><page name="p" groups="base.group_no_one"><field name="hlc"/></page></notebook></sheet></form>')
    comum = podar_grupos(ET.fromstring(ET.tostring(raiz)), COMUM)
    assert [f.get("name") for f in comum.iter("field")] == ["nome"]
    admin = podar_grupos(ET.fromstring(ET.tostring(raiz)), ADMIN)
    assert [f.get("name") for f in admin.iter("field")] == ["nome", "senhas_ids"]
    dev = podar_grupos(ET.fromstring(ET.tostring(raiz)), DEV)
    assert [f.get("name") for f in dev.iter("field")] == ["nome", "version", "hlc"]


class _Cls:
    _fields: dict = {}


def test_coluna_e_etiqueta_de_empresa_somem_com_uma_empresa_so():
    lista = ET.fromstring('<list><field name="nome"/><field name="company_id" widget="company_label"/></list>')
    kanban = ET.fromstring('<kanban><templates><t><field name="nome"/><footer><field name="company_id" widget="company_tag"/>'
                           '<field name="sync_status" widget="cloud_dot"/></footer></t></templates></kanban>')
    uma = ListHelper(None, _Cls, names={"a": "Empresa A"}, active_company="a")
    assert [c.get("name") for c in uma.columns(lista)] == ["nome"]
    foot = [c for c in uma.card(kanban) if c.tag == "footer"][0]
    assert [c.get("widget") for c in foot] == ["cloud_dot"]                 # o status da nuvem continua à vista
    duas = ListHelper(None, _Cls, names={"a": "A", "b": "B"}, active_company="a")
    assert [c.get("name") for c in duas.columns(lista)] == ["nome", "company_id"]

    class _Compartilhado(_Cls):
        _company_shareable = True

    compartilhado = ListHelper(None, _Compartilhado, names={"a": "Empresa A"}, active_company="a")
    assert [c.get("name") for c in compartilhado.columns(lista)] == ["nome", "company_id"]


def test_busca_sem_agrupar_por_empresa_quando_ha_uma_empresa_so():
    from mooduo.orm import registry

    raiz = ET.fromstring(
        '<search><field name="nome"/>'
        '<filter name="minha" string="Desta empresa" domain=\'[["company_id", "=", "$empresa"]]\' default="1"/>'
        '<filter name="compartilhados" string="Compartilhados" domain=\'[["company_id", "vazio", null]]\'/>'
        '<separator/><filter name="pendentes" string="Aguardando envio" domain=\'[["sync_status", "!=", "synced"]]\'/>'
        '<group><filter name="empresa" string="Empresa" group_by="empresa"/>'
        '<filter name="nuvem" string="Situação na nuvem" group_by="nuvem"/></group></search>')
    spec = SearchSpec(raiz, registry.get("core.produto"))
    spec.sem_empresa()
    assert list(spec.groups) == ["nuvem"]
    assert list(spec.filters) == ["minha", "compartilhados", "pendentes"] and spec.padroes == ["minha"]


def _arquitetura(model: str, vtype: str):
    views = V.file_views(ADDONS)
    raiz, _p, _e = V.resolve(None, model, vtype, views=views)
    return raiz


def test_campos_tecnicos_das_telas_ficam_no_modo_desenvolvedor():
    form = _arquitetura("core.produto", "form")
    comum = [f.get("name") for f in podar_grupos(form, COMUM).iter("field")]
    assert "estoque_importado_em" not in comum and "ippt" not in comum and "sku" in comum
    cliente = podar_grupos(_arquitetura("core.parceiro", "form"), ADMIN)
    assert "senhas_ids" in [f.get("name") for f in cliente.iter("field")]
    cliente_comum = podar_grupos(_arquitetura("core.parceiro", "form"), COMUM)
    assert "senhas_ids" not in [f.get("name") for f in cliente_comum.iter("field")]


def test_lista_de_os_enxuta_e_sem_coluna_ativo_redundante():
    os_ = [c.get("name") for c in _arquitetura("svc.ordem", "list") if c.tag == "field"]
    assert len(os_) <= 9 and {"nome", "cliente_nome", "situacao_id", "total"} <= set(os_)
    for model in ("svc.tipo", "svc.situacao", "svc.veiculo", "svc.equipamento", "svc.checklist", "frete.veiculo"):
        cols = [c.get("name") for c in _arquitetura(model, "list") if c.tag == "field"]
        assert "ativo" not in cols, model     # a lista já esconde os inativos; o filtro "Inativos" mostra os outros


def test_fatura_sem_comissao_repetida_e_filtros_de_situacao_separados():
    form = _arquitetura("fin.movimento", "form")
    assert [f.get("name") for f in form.iter("field")].count("comissao_percentual") == 1
    from mooduo.orm import registry

    spec = SearchSpec(_arquitetura("fin.movimento", "search"), registry.get("fin.movimento"))
    assert spec.filters["vendas"][0] != spec.filters["rascunho"][0]       # tipo E situação, não tipo OU situação


def test_menu_esconde_tabelas_de_referencia_de_quem_nao_administra():
    from mooduo.web.app import MENUS_CONTABEIS, MENUS_SO_ADMIN_APP, _filtrar_menus_admin

    menus = [("Clientes", "/clientes"), ("Tabelas", [("Países", "/clientes/paises"), ("Grupos", "/clientes/grupos")]),
             ("Só admin", [("Cidades", "/clientes/cidades?app=contatos")])]
    assert _filtrar_menus_admin(menus) == [("Clientes", "/clientes"), ("Tabelas", [("Grupos", "/clientes/grupos")])]
    assert "/catalogo/ncm" in MENUS_SO_ADMIN_APP
    assert "/financeiro/regras-contabeis" in MENUS_CONTABEIS          # contábil: vale o grupo Contabilidade (fase 2)


@pytest.fixture()
def web():
    from mooduo.web.app import app

    with TestClient(app) as c:
        yield c


def _um_produto(web) -> str:
    achado = re.search(r'/produtos/[0-9a-f]{8}-[0-9a-f-]{27}', web.get("/produtos?view=list").text)
    assert achado, "a lista de produtos da demonstração veio vazia"
    return achado.group(0)


def test_telas_por_perfil(web):
    web.post("/login", data={"login": "ana", "senha": "mooduo"})            # gerente, uma empresa só, não é admin
    lista = web.get("/clientes?view=list").text
    assert "/clientes/paises" not in lista and "/clientes/grupos" in lista
    assert "Desta empresa" in lista and "Clientes</" in lista          # parceiro é compartilhável: o filtro fica
    produto = web.get(_um_produto(web)).text                               # campo só leitura: aparece no registro salvo
    assert "sku" in produto and ">Estoque importado em<" not in produto
    web.post("/logout")
    web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})   # administrador e desenvolvedor, 3 empresas
    lista = web.get("/clientes?view=list").text
    assert "/clientes/paises" in lista and "Desta empresa" in lista
    assert ">Estoque importado em<" in web.get(_um_produto(web)).text
