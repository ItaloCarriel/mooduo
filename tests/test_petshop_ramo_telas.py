"""Pet shop como ramo da empresa: nenhuma tela mostra termo de oficina; a oficina continua exatamente como era.

O mecanismo: extensões de visão com ``<data ramo="petshop">`` (mooduo_petshop/views/petshop_ramo_views.xml), aplicadas por
``views.resolve(..., ramo=)``; ``opcoes``/``dica`` em campo; ``RAMO_CFG`` para títulos; ``DOMINIO_OPCOES_RAMO`` para escolhas.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

import pytest

from mooduo import views as V
from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)

# Termos de oficina/serviço genérico que não podem aparecer em texto de tela do pet shop.
PROIBIDOS = re.compile(
    r"placa|ve[ií]culo|equipamento|\bkm\b|quilometr|renavam|chassi|inmetro|\bselo\b|defeito|laudo|garantia|mec[aâ]nic|t[eé]cnic"
    r"|oficina|ordens? de servi[çc]o|\bOS\b|funcion[aá]rio|assist[eê]ncia|bancada|reparo", re.I)

# (modelo, tipo de visão, xml_id da visão primária ou None)
TELAS = [
    ("svc.ordem", "form", "mooduo_service.ordem_form"),
    ("svc.ordem", "list", None),
    ("svc.ordem", "search", None),
    ("svc.ordem", "report", None),
    ("svc.ativo", "list", None),
    ("svc.ativo", "search", None),
    ("svc.agendamento", "form", None),
    ("svc.agendamento", "list", None),
    ("svc.agendamento", "search", None),
    ("svc.apontamento", "list", None),
]


def _textos(root: ET.Element) -> list[str]:
    """Todo texto que a pessoa lê: rótulos, títulos, dicas, opções e o miolo dos elementos (menos o que está invisível)."""
    out: list[str] = []
    for el in root.iter():
        if el.get("invisible") in ("1", "true", "True") or "petshop" in (el.get("invisible") or "") and "!=" not in (el.get("invisible") or ""):
            continue
        for a in ("string", "placeholder", "dica", "help", "title", "confirm"):
            if el.get(a):
                out.append(el.get(a))
        if el.get("opcoes"):                                # "valor:Rótulo, valor:" — só o rótulo novo é lido
            out += [p.split(":", 1)[1].strip() for p in el.get("opcoes").split(",") if ":" in p and p.split(":", 1)[1].strip()]
        if el.tag in ("label", "span", "h1", "h2", "h3", "p", "th", "td", "button", "a") and (el.text or "").strip():
            out.append(el.text.strip())
    return out


def _resolve(conn, model, vtype, xml_id, ramo):
    root, _prim, _ext = V.resolve(conn, model, vtype, ramo=ramo, xml_id=xml_id)
    return root


# --------------------------------------------------------------------------- mecanismo
def test_ramo_confere():
    assert V.ramo_confere(None, "") and V.ramo_confere("", "oficina") and V.ramo_confere("petshop", "petshop")
    assert not V.ramo_confere("petshop", "oficina") and not V.ramo_confere("petshop", "") and not V.ramo_confere("petshop", None)
    assert V.ramo_confere("!petshop", "oficina") and not V.ramo_confere("!petshop", "petshop")
    assert V.ramo_confere("petshop, assistencia", "assistencia")


def test_opcoes_trocam_rotulo_e_escondem_item():
    from mooduo.web.renderer import aplicar_opcoes

    sel = [("garantia", "Garantia"), ("servico", "Serviço"), ("peca", "Peça")]
    assert aplicar_opcoes(sel, "garantia:") == [("servico", "Serviço"), ("peca", "Peça")]
    assert aplicar_opcoes(sel, "peca:Produto") == [("garantia", "Garantia"), ("servico", "Serviço"), ("peca", "Produto")]
    assert aplicar_opcoes(sel, None) == sel


def test_extensao_do_ramo_nao_se_aplica_sem_o_ramo(conn):
    pet = _resolve(conn, "svc.ordem", "form", "mooduo_service.ordem_form", "petshop")
    ofi = _resolve(conn, "svc.ordem", "form", "mooduo_service.ordem_form", "oficina")
    sem = _resolve(conn, "svc.ordem", "form", "mooduo_service.ordem_form", "")
    assert ET.tostring(ofi) == ET.tostring(sem)          # oficina e "sem ramo" ficam idênticas: a tela de antes
    assert ET.tostring(pet) != ET.tostring(ofi)


# --------------------------------------------------------------------------- telas no ramo pet shop
@pytest.mark.parametrize("model, vtype, xml_id", TELAS)
def test_pet_shop_sem_termo_de_oficina(conn, model, vtype, xml_id):
    root = _resolve(conn, model, vtype, xml_id, "petshop")
    ruins = [t for t in _textos(root) if PROIBIDOS.search(t)]
    assert not ruins, f"{model}/{vtype} no pet shop ainda mostra: {ruins}"


def test_pet_shop_ordem_form_rotulos_do_pet(conn):
    root = _resolve(conn, "svc.ordem", "form", "mooduo_service.ordem_form", "petshop")
    campos = {}
    for e in root.iter("field"):
        if e.get("name") not in campos or e.get("opcoes"):
            campos[e.get("name")] = e
    assert campos["parceiro_id"].get("string") == "Tutor"
    assert campos["funcionario_id"].get("string") == "Profissional"
    assert campos["defeito"].get("string") == "Observações do atendimento"
    opcoes = [e.get("opcoes") for e in root.iter("field") if e.get("name") == "tipo" and e.get("opcoes")]
    assert "garantia:" in opcoes and "peca:Produto" in opcoes
    paginas = [p.get("string") for p in root.iter("page")]
    assert "Pet" in paginas and not any(re.search(r"Ve[ií]culo|Equipamento|Selo|Execu", p or "") for p in paginas)
    for n in ("placa", "veiculo_id", "km", "laudo"):
        assert n not in campos, n


def test_oficina_continua_com_os_termos_de_oficina(conn):
    root = _resolve(conn, "svc.ordem", "form", "mooduo_service.ordem_form", "oficina")
    campos = {e.get("name") for e in root.iter("field")}
    textos = " | ".join(_textos(root))
    assert {"placa", "defeito"} & campos or "Placa" in textos or "Veículo" in textos
    assert "Defeito" in textos or "defeito" in campos
    assert "Tutor" not in textos and "Observações do atendimento" not in textos
    lista = " | ".join(_textos(_resolve(conn, "svc.ordem", "search", None, "oficina")))
    assert "placa" in lista.lower() and "Garantia" in lista
    pf = {e.get("name") for e in _resolve(conn, "core.parceiro", "form", "mooduo_clientes.pessoa_fisica_form", "oficina").iter("field")}
    assert "possui_veiculo" in pf and "exigir_placa_venda" in pf
    pf_pet = {e.get("name") for e in _resolve(conn, "core.parceiro", "form", "mooduo_clientes.pessoa_fisica_form", "petshop").iter("field")}
    assert not ({"possui_veiculo", "exigir_placa_venda"} & pf_pet)


# --------------------------------------------------------------------------- textos gerados e checklist
def test_termos_do_ramo():
    from mooduo.addons.mooduo_service.servico import termos_do_ramo as t

    assert t("OS OS/2026/00010 aberta", "petshop") == "Atendimento OS/2026/00010 aberto"
    assert t("Olá, a sua OS OS/2026/00010 agora está: Pronta.", "petshop").startswith("Olá, o seu atendimento OS/2026/00010")
    assert t("Esta OS está fechada ou cancelada.", "petshop") == "Este atendimento está fechado ou cancelado."
    for ramo in ("oficina", "assistencia", ""):
        assert t("Esta OS está fechada ou cancelada.", ramo) == "Esta OS está fechada ou cancelada."


def test_checklist_padrao_do_pet_nao_traz_oficina():
    from mooduo.addons.mooduo_service import checklist_dados as CD

    itens = {d for v in CD.PADRAO_PET.values() for d in v}
    assert itens and not (itens & CD.PADRAO_OFICINA)
    assert not [d for g, v in CD.PADRAO_PET.items() for d in [g, *v] if PROIBIDOS.search(d)]


def test_mensagem_ao_tutor_fala_em_atendimento(monkeypatch):
    from mooduo.addons.mooduo_service import mensagens as MS

    assert "OS" in MS.PADRAO_SITUACAO and "OS" in MS.PADRAO_APROVACAO     # padrão da oficina continua igual
    from mooduo.addons.mooduo_service.servico import termos_do_ramo

    pet = termos_do_ramo(MS.preencher(MS.PADRAO_APROVACAO, {"cliente": "Maria", "os": "OS/2026/00001", "link": "x"}), "petshop")
    assert " OS " not in pet and "atendimento" in pet


# --------------------------------------------------------------------------- telas de verdade (HTTP) no pet shop
def _com_ramo(monkeypatch, env, ramo):
    """As telas usam o ambiente do teste (a transação dele é desfeita no fim).

    Sem isso, o TestClient grava no banco de testes o checklist e os tipos do ramo (garantir_padroes / garantir_tipos)
    e os testes da oficina, que rodam depois na mesma sessão, deixam de ver assistência técnica e o checklist padrão.
    """
    from contextlib import contextmanager

    import mooduo.web.app as W
    from mooduo import views as V
    from mooduo.addons.mooduo_service import mensagens as MS
    from mooduo.addons.mooduo_service import servico as SV

    original = W.company_setting

    def setting(ctx, key):
        return ramo if key == "servicos.tipo_padrao" else original(ctx, key)

    monkeypatch.setattr(W, "company_setting", setting)
    monkeypatch.setattr(SV, "ramo", lambda _env: ramo)
    monkeypatch.setattr(MS, "ramo", lambda _env: ramo)
    monkeypatch.setattr(V, "ramo_do_env", lambda _env: ramo)

    @contextmanager
    def mesmo(_ctx, *a, **k):
        yield env

    # records (e outros) fazem "from .app import env_of": patch só em app.env_of não pega a cópia do módulo
    # e o TestClient gravaria tipos/checklist no banco da sessão, quebrando os testes da oficina que rodam depois.
    import mooduo.web.records as REC
    import mooduo.web.relatorios_listas as RL
    import mooduo.web.mensagens_web as MW
    monkeypatch.setattr(W, "env_of", mesmo)
    monkeypatch.setattr(REC, "env_of", mesmo)
    monkeypatch.setattr(REC, "company_setting", setting)
    monkeypatch.setattr(RL, "env_of", mesmo)
    if hasattr(MW, "env_of"):
        monkeypatch.setattr(MW, "env_of", mesmo)
    return W


def _texto_visivel(html: str) -> str:
    html = re.sub(r"(?is)<(script|style).*?</\1>", " ", html)
    attrs = " ".join(re.findall(r'(?:placeholder|title|aria-label)="([^"]*)"', html))
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html) + " " + attrs)


ROTAS = ["/servicos", "/servicos/novo", "/servicos?view=kanban", "/servicos/ativos", "/servicos/ativos/novo", "/servicos/agendamentos",
         "/servicos/relatorios", "/servicos/listas/simples", "/servicos/checklist"]


def test_telas_do_pet_shop_sem_termo_de_oficina(make_env, monkeypatch):
    from fastapi.testclient import TestClient

    problemas = []
    with make_env("A") as env:
        W = _com_ramo(monkeypatch, env, "petshop")
        with TestClient(W.app) as c:
            c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
            for rota in ROTAS:
                r = c.get(rota)
                if r.status_code != 200:
                    problemas.append(f"{rota}: HTTP {r.status_code}")
                    continue
                # a empresa do teste tem "Oficina" no nome e há textos de navegação fora do escopo da tela: só o miolo
                miolo = re.sub(r"(?is)<(nav|header|aside).*?</\1>", " ", r.text)
                miolo = _texto_visivel(miolo)
                miolo = re.sub(r"Empresa \w · Oficina[^|<\"]*", " ", miolo)
                for m in PROIBIDOS.finditer(miolo):
                    if m.group(0).lower() != "os":
                        problemas.append(f"{rota}: «{miolo[max(0, m.start() - 40):m.end() + 40]}»")
    assert not problemas, "\n".join(problemas[:20])


def test_telas_da_oficina_seguem_com_os_termos(make_env, monkeypatch):
    from fastapi.testclient import TestClient

    with make_env("A") as env:
        W = _com_ramo(monkeypatch, env, "oficina")
        with TestClient(W.app) as c:
            c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
            novo = _texto_visivel(c.get("/servicos/novo").text)
            assert "Defeito" in novo and "Veículo" in novo and "Tutor" not in novo
            lista = _texto_visivel(c.get("/servicos").text)
            assert "Placa" in lista and "Ordens de serviço" in lista
            rel = _texto_visivel(c.get("/servicos/relatorios").text)
            assert "Relatórios de serviços" in rel and "atendimentos" not in rel.lower().replace("tipo de atendimento", "")
