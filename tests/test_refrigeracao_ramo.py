"""SM-55, etapa 1: ramo fino de refrigeração (``mooduo_refrigeracao``) sobre o Serviços.

Confere o manifesto e o mapa de ramos, os presets idempotentes (tipo de equipamento, tipo de atendimento, fluxo,
checklist, linha e sublinhas de peças), que outro ramo não vê nada, a OS de geladeira do recebimento à entrega com baixa
de peças, a solução aplicada na OS e na impressão, e a instalação/desinstalação do módulo.
"""

from __future__ import annotations

import base64
from decimal import Decimal

import pytest

from mooduo.addons.mooduo_core import segmentos as SEG
from mooduo.config import settings
from mooduo.modules.manifest import load_manifests
from mooduo.orm import Filter
from mooduo.views import all_views, resolve

# PNG 1x1 (assinatura de mentira do teste)
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")


def _instalados(conn) -> set[str]:
    return {r[0] for r in conn.execute("SELECT name FROM mooduo_module_state WHERE state = 'installed'")}


def _arch(conn, modelo, tipo, ramo, *, sem_refrigeracao=False, xml_id=None):
    inst = _instalados(conn) - ({"mooduo_refrigeracao"} if sem_refrigeracao else set())
    root, _p, _e = resolve(conn, modelo, tipo, views=all_views(conn, installed=inst), ramo=ramo, xml_id=xml_id)
    return root


def _ramo(env, codigo):
    from mooduo.addons.mooduo_settings.models import set_values

    set_values(env, {"servicos.tipo_padrao": codigo})


def _cliente(env, nome="Cliente da geladeira"):
    return env["core.parceiro"].create({"nome": nome, "tipo_pessoa": "fisica", "eh_cliente": True})


# --------------------------------------------------------------------------- manifesto e mapa
def test_manifesto_e_ramo_seguem_o_padrao_da_oficina():
    mans = load_manifests(settings.addons_path)
    ref, ofi = mans["mooduo_refrigeracao"], mans["mooduo_oficina"]
    assert ref.depends == ofi.depends and "mooduo_service" in ref.depends
    assert ref.on_demand and ref.application and not ref.auto_install
    assert "_name" not in (ref.path / "models.py").read_text(encoding="utf-8")  # ramo fino: sem tabelas próprias
    assert not (ref.path / "migrations").exists()                         # e sem colunas próprias
    assert SEG.validar_mapa() == []
    assert SEG.OPCIONAIS["mooduo_refrigeracao"]["depende"] == ["mooduo_service"]
    assert SEG.modulos_da_atividade("varejo.refrigeracao")[:3] == ["mooduo_pos_retail", "mooduo_service",
                                                                   "mooduo_refrigeracao"]
    assert SEG.ATIVIDADE["varejo.refrigeracao"]["ramo_servicos"] == "refrigeracao"
    assert "mooduo_refrigeracao" not in SEG.modulos_da_atividade("varejo.oficina")


def test_opcao_refrigeracao_no_tipo_de_atendimento():
    import yaml

    bruto = yaml.safe_load((load_manifests(settings.addons_path)["mooduo_service"].path / "settings.yaml")
                           .read_text(encoding="utf-8"))
    achou = []

    def walk(n):
        if isinstance(n, dict):
            if n.get("key") == "servicos.tipo_padrao":
                achou.extend(o[0] for o in n.get("options", []))
            for v in n.values():
                walk(v)
        elif isinstance(n, list):
            for v in n:
                walk(v)
    walk(bruto)
    assert "refrigeracao" in achou and "oficina" in achou


# --------------------------------------------------------------------------- presets
def test_empresa_do_ramo_recebe_tipo_fluxo_checklist_linha_e_sublinhas(make_env):
    from mooduo.addons.mooduo_refrigeracao import servicos as R
    from mooduo.addons.mooduo_service import servico as SV

    with make_env("A") as env:
        _ramo(env, "refrigeracao")
        assert SV.ramo(env) == "refrigeracao"
        SV.garantir_tipos(env)
        SV.garantir_tipos(env)                                             # idempotente
        assert env["svc.tipo"].search_count(Filter.eq("codigo", "refrigeracao")) == 1
        tipo = env["svc.tipo"].search(Filter.eq("codigo", "refrigeracao"), limit=1)
        assert tipo.exige_ativo and tipo.baixa_estoque
        assert env["svc.situacao"].search_count(Filter.eq("tipo_id", tipo.id)) == len(R.FLUXO[0])
        at = env["svc.ativo_tipo"].search(Filter.eq("codigo", "refrigeracao"), limit=1)
        assert at.nome == "Equipamento de refrigeração"
        chaves = {d["chave"] for d in SV.definicoes_do_tipo(env, at.id)}
        assert chaves == {"tipo_equipamento", "capacidade", "gas", "tensao", "local_instalacao", "garantia_ate"}
        check = {c.descricao for c in env["svc.checklist"].search(Filter.TRUE, limit=500)}
        assert {"Pressão de sucção e de descarga medidas", "Vácuo e carga de gás registrados"} <= check
        linha = env["catalogo.linha"].search(Filter.eq("nome", "Refrigeração"))
        assert len(linha.ids) == 1
        subs = {s.nome for s in env["catalogo.sublinha"].search(Filter.eq("linha_id", linha.ids[0]), limit=100)}
        assert subs == set(R.GRUPOS_PECAS)
        antes = (env["svc.checklist"].search_count(Filter.TRUE), env["catalogo.sublinha"].search_count(Filter.TRUE))
        R.garantir_servicos(env)
        assert (env["svc.checklist"].search_count(Filter.TRUE), env["catalogo.sublinha"].search_count(Filter.TRUE)) == antes


def test_checklist_da_refrigeracao_entra_uma_vez_em_quem_ja_tinha_outro(make_env):
    from mooduo.addons.mooduo_refrigeracao import servicos as R
    from mooduo.addons.mooduo_service import checklist_dados as CK

    with make_env("A") as env:
        _ramo(env, "oficina")
        CK.garantir_padroes(env)                                           # checklist de veículo já existia
        _ramo(env, "refrigeracao")
        criados = R.garantir_checklist(env)
        assert criados > 0
        apagado = env["svc.checklist"].search(Filter.eq("descricao", "Dreno desobstruído"), limit=1)
        apagado.write({"ativo": False})                                     # cadastro não se apaga: arquiva
        assert R.garantir_checklist(env) == 0                              # quem arquivou não vê voltar
        assert env["svc.checklist"].search_count(Filter.eq("descricao", "Dreno desobstruído")) == 1


def test_checklist_da_os_de_refrigeracao_nao_traz_itens_de_veiculo(make_env):
    from mooduo.addons.mooduo_service import checklist_dados as CK
    from mooduo.addons.mooduo_service import servico as SV

    with make_env("A") as env:
        _ramo(env, "oficina")
        CK.garantir_padroes(env)
        _ramo(env, "refrigeracao")
        SV.garantir_tipos(env)
        os_ = env["svc.ordem"].create({"parceiro_id": _cliente(env).id, "defeito": "Não gela", "atende": "nenhum"})
        SV.abrir_checklist(env, os_)
        itens = {c.descricao for c in env["svc.ordem_check"].search(Filter.eq("ordem_id", os_.id), limit=500)}
        assert "Pneus e rodas em bom estado" not in itens
        assert {"Corrente do compressor medida", "Equipamento liga normalmente"} <= itens


@pytest.mark.parametrize("ramo", ["oficina", "assistencia", "petshop"])
def test_empresa_de_outro_ramo_nao_ve_nada_da_refrigeracao(make_env, ramo):
    from mooduo.addons.mooduo_service import servico as SV

    with make_env("B") as env:
        _ramo(env, ramo)
        SV.garantir_tipos(env)
        assert not env["svc.tipo"].search_count(Filter.eq("codigo", "refrigeracao"))
        assert not env["catalogo.linha"].search_count(Filter.eq("nome", "Refrigeração"))
        check = {c.descricao for c in env["svc.checklist"].search(Filter.TRUE, limit=500)}
        assert "Corrente do compressor medida" not in check


# --------------------------------------------------------------------------- telas
def test_os_de_refrigeracao_chama_tecnico_e_equipamento(conn):
    root = _arch(conn, "svc.ordem", "form", "refrigeracao", xml_id="mooduo_service.ordem_form")
    campos = {f.get("name"): f for f in root.iter("field")}
    assert campos["funcionario_id"].get("string") == "Técnico"
    assert campos["ativo_id"].get("string") == "Equipamento"
    assert "solucao" in campos
    assert next(p for p in root.iter("page") if p.get("name") == "ativo").get("string") == "Equipamento"


@pytest.mark.parametrize("ramo", ["oficina", "assistencia", "petshop", "salao", ""])
def test_outros_ramos_nao_recebem_os_rotulos_da_refrigeracao(conn, ramo):
    root = _arch(conn, "svc.ordem", "form", ramo, xml_id="mooduo_service.ordem_form")
    campos = {f.get("name"): f for f in root.iter("field")}
    assert campos["funcionario_id"].get("string") != "Técnico" or ramo == ""   # sem ramo: rótulo do Serviços
    pag = [p for p in root.iter("page") if p.get("name") == "ativo"]
    assert not pag or pag[0].get("string") != "Equipamento"


def test_sem_o_modulo_as_telas_sao_as_do_servico(conn):
    root = _arch(conn, "svc.ordem", "form", "refrigeracao", sem_refrigeracao=True, xml_id="mooduo_service.ordem_form")
    assert {f.get("name"): f for f in root.iter("field")}["funcionario_id"].get("string") != "Técnico"
    sem = _instalados(conn) - {"mooduo_refrigeracao"}
    assert not [v for v in all_views(conn, installed=sem) if (v.xml_id or "").startswith("mooduo_refrigeracao.")]


def test_tela_do_equipamento_no_ramo(conn):
    root = _arch(conn, "svc.ativo", "form", "refrigeracao", xml_id="mooduo_service.ativo_form")
    assert root.get("string") == "Equipamento do cliente"
    assert {f.get("name"): f for f in root.iter("field")}["identificador"].get("string") == "Número de série"
    ofi = _arch(conn, "svc.ativo", "form", "oficina", xml_id="mooduo_service.ativo_form")
    assert ofi.get("string") != "Equipamento do cliente"


# --------------------------------------------------------------------------- OS de geladeira de ponta a ponta
def test_os_de_geladeira_do_recebimento_a_entrega_com_baixa_de_pecas(make_env):
    from mooduo.addons.mooduo_service import execucao as EX
    from mooduo.addons.mooduo_service import servico as SV
    from mooduo.addons.mooduo_settings.relatorio import conteudo_do_relatorio

    with make_env("A") as env:
        _ramo(env, "refrigeracao")
        SV.garantir_tipos(env)
        tipo = env["svc.tipo"].search(Filter.eq("codigo", "refrigeracao"), limit=1)
        at = env["svc.ativo_tipo"].search(Filter.eq("codigo", "refrigeracao"), limit=1)
        cli = _cliente(env)
        with pytest.raises(SV.OsErro, match="equipamento de refrigeração"):          # exige o equipamento
            env["svc.ordem"].create({"parceiro_id": cli.id, "defeito": "Não gela", "tipo_id": tipo.id})
        geladeira = env["svc.ativo"].create({
            "nome": "Geladeira Brastemp", "tipo_id": at.id, "cliente_id": cli.id, "identificador": "BRM44-123",
            "marca": "Brastemp", "modelo": "BRM44",
            "atributos": {"tipo_equipamento": "Geladeira", "gas": "R-600a", "tensao": "127 V", "capacidade": "375 L"}})
        os_ = env["svc.ordem"].create({"parceiro_id": cli.id, "defeito": "Não gela", "tipo_id": tipo.id,
                                       "ativo_id": geladeira.id})
        os_ = env["svc.ordem"].browse([os_.id])
        assert os_.atende == "ativo" and os_.numero_serie == "BRM44-123" and os_.atributos["gas"] == "R-600a"
        linha = env["catalogo.linha"].search(Filter.eq("nome", "Refrigeração"), limit=1)
        compressores = env["catalogo.sublinha"].search(
            Filter.and_(Filter.eq("linha_id", linha.id), Filter.eq("nome", "Compressores")), limit=1)
        comp = env["core.produto"].create({"sku": "REF-COMP", "nome": "Compressor 1/4 HP R-600a",
                                           "preco_base": Decimal("480"), "linha_id": linha.id,
                                           "sublinha_id": compressores.id})
        gas = env["core.produto"].create({"sku": "REF-R600", "nome": "Gás R-600a (kg)", "preco_base": Decimal("90"),
                                          "uom": "kg"})
        mao = env["core.produto"].create({"sku": "REF-MAO", "nome": "Troca de compressor", "preco_base": Decimal("250"),
                                          "mao_de_obra": True})
        ponto = env["estoque.ponto"].search(Filter.TRUE, limit=1) or env["estoque.ponto"].create(
            {"nome": "Loja", "padrao": True})
        for prod, q in ((comp, 3), (gas, 10)):
            env["estoque.movimento"].create({"ponto_id": ponto.id, "produto_id": prod.id, "tipo": "entrada",
                                             "quantidade": Decimal(q), "origem": "teste"})
        for vals in ({"tipo": "peca", "produto_id": comp.id, "quantidade": Decimal("1"), "preco_unitario": Decimal("480")},
                     {"tipo": "peca", "produto_id": gas.id, "quantidade": Decimal("0.055"), "preco_unitario": Decimal("90")},
                     {"tipo": "servico", "produto_id": mao.id, "quantidade": Decimal("1"), "preco_unitario": Decimal("250")}):
            env["svc.item"].create({"ordem_id": os_.id, "descricao": "item", **vals})
        os_.write({"laudo": "Compressor em curto.", "solucao": "Troca do compressor, vácuo e carga de 55 g de R-600a."})
        ap = SV.pedir_aprovacao(env, env["svc.ordem"].browse([os_.id]))
        SV.responder_aprovacao(env, ap.token, True, "Cliente", "ok")
        EX.registrar_assinatura(env, env["svc.ordem"].browse([os_.id]), PNG, "Cliente")
        os_ = env["svc.ordem"].browse([os_.id])
        html = conteudo_do_relatorio(env, "svc.ordem", os_)["html"]
        assert "Compressor em curto." in html and "carga de 55 g" in html and "BRM44-123" in html
        SV.receber(env, os_)
        os_ = env["svc.ordem"].browse([os_.id])
        assert os_.estado == "fechada" and os_.estoque_baixado
        movs = env["estoque.movimento"].search(Filter.and_(Filter.eq("origem_id", os_.id), Filter.eq("tipo", "saida")))
        baixas = {m.produto_id: Decimal(str(m.quantidade)) for m in movs}
        assert baixas == {comp.id: Decimal("-1"), gas.id: Decimal("-0.055")}    # a carga de gás é o item da OS


def test_impressao_sem_laudo_nem_solucao_nao_mostra_os_titulos(make_env):
    from mooduo.addons.mooduo_settings.relatorio import conteudo_do_relatorio

    with make_env("A") as env:
        _ramo(env, "assistencia")
        os_ = env["svc.ordem"].create({"parceiro_id": _cliente(env).id, "defeito": "Não liga", "atende": "nenhum"})
        html = conteudo_do_relatorio(env, "svc.ordem", env["svc.ordem"].browse([os_.id]))["html"]
        assert "Não liga" in html and "Laudo técnico" not in html and "Solução aplicada" not in html


def test_solucao_e_coluna_do_servico_e_fica_fora_do_salao():
    from mooduo.addons.mooduo_service import servico as SV
    from mooduo.orm import registry

    assert "solucao" in registry.get("svc.ordem")._fields
    assert "solucao" in SV.CAMPOS_FORA_ATENDIMENTO
    sql = (load_manifests(settings.addons_path)["mooduo_service"].path / "migrations" / "0018_ordem_solucao.sql")
    assert "ADD COLUMN IF NOT EXISTS solucao text" in sql.read_text(encoding="utf-8")


# --------------------------------------------------------------------------- instalar e desinstalar
def test_instalar_e_desinstalar_o_modulo_e_idempotente(conn, monkeypatch):
    from mooduo.modules import installer as IN

    monkeypatch.setattr(IN, "import_models", lambda nomes: None)
    with conn.transaction(force_rollback=True):
        conn.execute("UPDATE mooduo_module_state SET state = 'uninstalled' WHERE name = 'mooduo_refrigeracao'")
        assert IN.a_instalar(conn, settings.addons_path, "mooduo_refrigeracao") == ["mooduo_refrigeracao"]
        assert IN.instalar_modulo(conn, settings.addons_path, "mooduo_refrigeracao") == ["mooduo_refrigeracao"]
        assert IN.a_instalar(conn, settings.addons_path, "mooduo_refrigeracao") == []
        assert IN.desinstalar_modulo(conn, settings.addons_path, "mooduo_refrigeracao") == ["mooduo_refrigeracao"]
        assert "mooduo_refrigeracao" not in _instalados(conn) and "mooduo_service" in _instalados(conn)
        assert IN.instalar_modulo(conn, settings.addons_path, "mooduo_refrigeracao") == ["mooduo_refrigeracao"]


def test_registrar_o_ramo_duas_vezes_nao_duplica():
    from mooduo.addons.mooduo_refrigeracao import models as M
    from mooduo.addons.mooduo_service import servico as SV

    M._ligar()
    M._ligar()
    assert sum(1 for x in SV.PRESETS_TIPO if x[0] == "refrigeracao") == 1
    assert sum(1 for x in SV.PRESETS_ATIVO if x[0] == "refrigeracao") == 1
    assert len(SV.GARANTIDORES_RAMO["refrigeracao"]) == 1
