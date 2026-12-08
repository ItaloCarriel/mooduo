"""SM-46: a oficina saiu do Serviços e virou o app de ramo ``mooduo_oficina`` (como salão, barbearia e pet shop).

Confere o manifesto e o mapa de ramos, as telas do Serviços com e sem a oficina instalada, o app e o menu, a OS de
oficina do começo ao recebimento e a instalação automática do módulo nos bancos que já usavam a oficina.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from mooduo.addons.mooduo_core import segmentos as SEG
from mooduo.config import settings
from mooduo.modules.manifest import load_manifests
from mooduo.orm import Filter
from mooduo.views import all_views, resolve

CAMPOS_OFICINA = {"veiculo_id", "quilometragem", "selo", "inmetro"}


def _instalados(conn) -> set[str]:
    return {r[0] for r in conn.execute("SELECT name FROM mooduo_module_state WHERE state = 'installed'")}


def _arch(conn, modelo, tipo, ramo, *, sem_oficina=False, xml_id=None):
    inst = _instalados(conn) - ({"mooduo_oficina"} if sem_oficina else set())
    root, _p, _e = resolve(conn, modelo, tipo, views=all_views(conn, installed=inst), ramo=ramo, xml_id=xml_id)
    return root


def _visiveis(root) -> set[str]:
    """Campos que podem aparecer: fora dos blocos com invisible="1"."""
    out = set()

    def walk(el, oculto=False):
        for c in el:
            h = oculto or c.get("invisible") in ("1", "True")
            if c.tag == "field" and not h:
                out.add(c.get("name"))
            walk(c, h)
    walk(root)
    return out


# --------------------------------------------------------------------------- manifesto e mapa
def test_manifesto_segue_o_padrao_dos_apps_de_ramo():
    import yaml

    mans = load_manifests(settings.addons_path)
    ofi, svc, salao = mans["mooduo_oficina"], mans["mooduo_service"], mans["mooduo_salao"]
    assert ofi.depends == salao.depends and "mooduo_service" in ofi.depends
    assert ofi.on_demand and ofi.application and not ofi.auto_install
    veiculos = {"svc.veiculo", "svc.veiculo_km", "svc.veiculo_fabricante", "svc.veiculo_marca", "svc.veiculo_modelo"}
    bruto_ofi = yaml.safe_load((ofi.path / "mooduo_module.yaml").read_text(encoding="utf-8"))
    bruto_svc = yaml.safe_load((svc.path / "mooduo_module.yaml").read_text(encoding="utf-8"))
    assert veiculos <= set(bruto_ofi["models"])
    assert not veiculos & set(bruto_svc["models"])
    assert veiculos == set(ofi.multi_company["transactional_models"])
    assert not veiculos & set(svc.multi_company.get("transactional_models", []))


def test_ramo_oficina_liga_o_app_da_oficina():
    assert SEG.validar_mapa() == []
    assert SEG.OPCIONAIS["mooduo_oficina"]["depende"] == ["mooduo_service"]
    assert SEG.modulos_da_atividade("varejo.oficina")[:3] == ["mooduo_pos_retail", "mooduo_service", "mooduo_oficina"]
    assert "mooduo_oficina" not in SEG.modulos_da_atividade("servicos.salao")
    assert "veículos" not in SEG.OPCIONAIS["mooduo_service"]["descricao"]


# --------------------------------------------------------------------------- telas
@pytest.mark.parametrize("ramo", ["", "salao", "barbearia", "assistencia"])
def test_os_do_servico_sem_a_oficina_nao_tem_nada_de_oficina(conn, ramo):
    root = _arch(conn, "svc.ordem", "form", ramo, sem_oficina=True, xml_id="mooduo_service.ordem_form")
    assert not CAMPOS_OFICINA & {f.get("name") for f in root.iter("field")}
    assert not CAMPOS_OFICINA & _visiveis(root)
    paginas = {p.get("name"): p for p in root.iter("page")}
    assert "veiculo" not in paginas or not list(paginas["veiculo"])             # só a âncora vazia (sem campos)
    grupos = {g.get("name"): g for g in root.iter("group")}
    assert "selo" not in grupos or not list(grupos["selo"])


def test_os_da_oficina_com_o_app_tem_veiculo_km_selo_e_inmetro(conn):
    root = _arch(conn, "svc.ordem", "form", "oficina", xml_id="mooduo_service.ordem_form")
    assert CAMPOS_OFICINA <= _visiveis(root)
    pag = next(p for p in root.iter("page") if p.get("name") == "veiculo")
    assert pag.get("showif") == "atende=veiculo" and "veiculo_id" in {f.get("name") for f in pag.iter("field")}


@pytest.mark.parametrize("ramo", ["salao", "barbearia", "petshop"])
def test_salao_barbearia_e_pet_continuam_sem_veiculo_com_a_oficina_instalada(conn, ramo):
    root = _arch(conn, "svc.ordem", "form", ramo, xml_id="mooduo_service.ordem_form")
    for el in root.iter():
        if el.tag in ("page", "group") and el.get("name") in ("veiculo", "selo"):
            assert ramo in (el.get("invisible") or "") or el.get("invisible") == "1"


def test_telas_de_veiculo_sao_do_app_da_oficina(conn):
    from mooduo.views import file_views

    ids = {v.xml_id: v.module for v in file_views(settings.addons_path) if v.model and v.model.startswith("svc.veiculo")}
    assert ids and set(ids.values()) == {"mooduo_oficina"}
    sem = _instalados(conn) - {"mooduo_oficina"}
    assert not [v for v in all_views(conn, installed=sem) if (v.model or "").startswith("svc.veiculo")]


def test_os_de_veiculo_so_existe_com_a_oficina():
    from mooduo.addons.mooduo_service import models as SM
    from mooduo.orm import registry

    atende = registry.get("svc.ordem")._fields["atende"]
    assert atende.selection[0] == ("veiculo", "Veículo")                 # a oficina acrescentou (instalada nos testes)
    import inspect

    fonte = inspect.getsource(SM)
    assert "class Veiculo" not in fonte and '"svc.veiculo"' not in fonte  # o Serviços não conhece mais o veículo


# --------------------------------------------------------------------------- app e menus
def test_app_oficina_antes_de_servicos_e_servicos_sem_veiculos():
    from mooduo.web import app as A

    chaves = [a["key"] for a in A.APPS]
    assert chaves.index("oficina") < chaves.index("servicos")
    ofi = next(a for a in A.APPS if a["key"] == "oficina")
    svc = next(a for a in A.APPS if a["key"] == "servicos")
    assert ofi["module"] == "mooduo_oficina" and "/servicos/veiculos" in ofi["prefixes"]
    rotulos = [m[0] for m in svc["menus"]] + [s[0] for m in svc["menus"] if isinstance(m[1], list) for s in m[1]]
    assert not [r for r in rotulos if "eículo" in r]
    assert A.current_app("/servicos/veiculos/marcas")["key"] == "oficina"
    assert A.current_app("/servicos/123")["key"] == "servicos"
    assert A.ROTAS_SOB_DEMANDA["mooduo_oficina"] == ["oficina_web"]
    assert A.RAMOS_DOS_MODULOS["mooduo_oficina"] == ("varejo.oficina", "oficina")


def test_menu_da_oficina_sem_relatorios():
    from mooduo.web import app as A

    app = next(a for a in A.APPS if a["key"] == "oficina")
    assert "Relatórios" not in [m[0] for m in app["menus"]]
    assert [m[0] for m in app["menus"]][-2:] == ["Clientes", "Cadastros"]


def test_veiculos_respondem_404_sem_o_app_da_oficina():
    from mooduo.web import guarda_modulos as G
    from mooduo.web import app as A

    assert G.modulo_do_caminho("/servicos/veiculos", A.APPS) == "mooduo_oficina"
    assert G.modulo_do_caminho("/servicos/veiculos/modelos/novo", A.APPS) == "mooduo_oficina"
    assert G.modulo_do_caminho("/servicos/agenda", A.APPS) == "mooduo_service"


# --------------------------------------------------------------------------- OS de oficina de ponta a ponta
def _cliente(env, nome="Cliente Oficina"):
    return env["core.parceiro"].create({"nome": nome, "tipo_pessoa": "fisica", "eh_cliente": True, "cpf_cnpj": "12345678909"})


def test_os_de_oficina_com_veiculo_km_e_faturamento(make_env):
    from mooduo.addons.mooduo_oficina import servicos as OS_
    from mooduo.addons.mooduo_service import servico as SV
    from mooduo.addons.mooduo_settings.models import set_values

    with make_env("A") as env:
        set_values(env, {"servicos.tipo_padrao": "oficina"})
        assert SV.ramo(env) == "oficina"
        OS_.garantir_servicos(env)
        tipo = env["svc.tipo"].search(Filter.eq("codigo", "oficina"), limit=1)
        assert tipo and env["svc.situacao"].search_count(Filter.eq("tipo_id", tipo.id)) == 7
        cli = _cliente(env)
        v = env["svc.veiculo"].create({"nome": "Carro", "placa": "QWE1R23", "cliente_id": cli.id, "selo": "S-9"})
        with pytest.raises(SV.OsErro, match="informe o veículo"):
            env["svc.ordem"].create({"parceiro_id": cli.id, "defeito": "Barulho", "atende": "veiculo"})
        os_ = env["svc.ordem"].create({"defeito": "Barulho no freio", "atende": "veiculo", "veiculo_id": v.id,
                                       "quilometragem": 45210})
        assert os_.parceiro_id == cli.id and os_.placa == "QWE1R23" and os_.selo == "S-9"   # copiou do veículo
        km = env["svc.veiculo_km"].search(Filter.eq("ordem_id", os_.id), limit=1)
        assert km and km.quilometragem == 45210 and km.veiculo_id == v.id
        mao = env["core.produto"].create({"sku": "OFI-MAO", "nome": "Mão de obra freio", "preco_base": Decimal("150"),
                                          "mao_de_obra": True})
        env["svc.item"].create({"ordem_id": os_.id, "tipo": "servico", "produto_id": mao.id,
                                "descricao": "Troca de pastilha", "quantidade": 1, "preco_unitario": Decimal("150")})
        os_ = env["svc.ordem"].browse([os_.id])
        assert os_.total == Decimal("150.00")
        with pytest.raises(SV.OsErro, match="aprovado pelo cliente"):            # o tipo Oficina pede aprovação
            SV.receber(env, os_)
        ap = SV.pedir_aprovacao(env, os_)
        SV.responder_aprovacao(env, ap.token, True, "Dono do carro", "ok")
        os_ = env["svc.ordem"].browse([os_.id])
        mov = SV.receber(env, os_)                                   # faturamento pela fatura de cliente
        assert mov.valor_total == Decimal("150.00") and mov.origem == os_.nome
        assert env["svc.ordem"].browse([os_.id]).estado == "fechada"


def test_atende_padrao_por_ramo(make_env):
    from mooduo.addons.mooduo_service import models as SM
    from mooduo.addons.mooduo_settings.models import set_values

    with make_env("A") as env:
        set_values(env, {"servicos.tipo_padrao": "oficina"})
        assert SM._atende_padrao(env) == "veiculo"
        set_values(env, {"servicos.tipo_padrao": "salao"})
        assert SM._atende_padrao(env) == "nenhum"
        set_values(env, {"servicos.tipo_padrao": ""})
        assert SM._atende_padrao(env) == "nenhum"


# --------------------------------------------------------------------------- banco que já usava a oficina
def test_banco_que_usava_oficina_instala_o_app_sozinho(conn, make_env, companies):
    from mooduo.modules import installer as I

    mans = load_manifests(settings.addons_path)
    ja = {"mooduo_service"}
    with conn.transaction(force_rollback=True):
        conn.execute("DELETE FROM mooduo_module_state WHERE name = 'mooduo_oficina'")
        conn.execute("SELECT set_config('mooduo.allowed_company_ids', %s, true)", ("{" + str(companies["A"]) + "}",))
        conn.execute("UPDATE core_company SET atividade = 'varejo.oficina' WHERE id = %s", (companies["A"],))
        assert I._desmembrados_em_uso(conn, mans, ja) == {"mooduo_oficina"}
        assert I._desmembrados_em_uso(conn, mans, ja | {"mooduo_oficina"}) == set()
        assert I._desmembrados_em_uso(conn, mans, set()) == set()                    # sem o Serviços: nada
    with conn.transaction(force_rollback=True):                                     # já registrado: não reinstala
        assert conn.execute("SELECT 1 FROM mooduo_module_state WHERE name = 'mooduo_oficina'").fetchone()
        assert I._desmembrados_em_uso(conn, mans, ja) == set()


def test_migracao_liga_a_oficina_para_quem_tem_veiculo(conn, companies):
    from pathlib import Path

    sql = (Path(settings.addons_path) / "mooduo_oficina" / "migrations" / "0001_oficina.sql").read_text(encoding="utf-8")
    a = companies["A"]
    with conn.transaction(force_rollback=True):
        conn.execute("SELECT set_config('mooduo.allowed_company_ids', %s, true)", ("{" + str(a) + "}",))
        conn.execute("DELETE FROM core_company_module WHERE company_id = %s", (a,))
        conn.execute("INSERT INTO core_company_module (company_id, module, ativo) VALUES (%s, 'mooduo_service', true)", (a,))
        import uuid

        conn.execute("INSERT INTO svc_veiculo (id, company_id, nome) VALUES (%s, %s, 'Teste')", (uuid.uuid4(), a))
        conn.execute(sql)
        row = conn.execute("SELECT ativo, origem FROM core_company_module WHERE company_id = %s AND module = 'mooduo_oficina'",
                           (a,)).fetchone()
        assert row == (True, "em_uso")
        conn.execute(sql)                                                            # idempotente


def test_painel_da_oficina_usa_o_painel_dos_ramos():
    from mooduo.web import painel_ramo as PR

    assert PR.RAMOS["oficina"] == {"nome": "Oficina", "profissional": "Mecânico", "profissionais": "mecânicos"}
