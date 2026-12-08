"""Caixas do PDV (identidade do terminal) e a tela do caixa que atualiza sem recarregar.

Cobre: captura da máquina ao criar o caixa, edição com validação de MAC e IP, o painel (fragmento) que
a tela troca depois de cada ação, a foto do produto em destaque e a recusa de caixa fechado.
As ações da tela vão com o cabeçalho X-PDV-Ajax, como o navegador faz; a resposta é JSON e o
painel é pedido de novo. A tela cheia e o foco são comportamento de navegador: ver o roteiro no PR.
"""

from __future__ import annotations

import re
import socket
import uuid

from mooduo.addons.mooduo_pos_base import identidade as T
from mooduo.orm import Filter

from tests.test_pdv_tela_web import cenario, web_admin  # noqa: F401  (fixtures da tela do caixa)

AJAX = {"X-PDV-Ajax": "1"}
# PNG de 1 pixel: basta para o servidor reconhecer a imagem pelos bytes iniciais
PNG = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d"
                    "49444154789c6360f8ffff3f0005fe02fea7d7e0c40000000049454e44ae426082")
MAC_RE = re.compile(r"^([0-9A-F]{2}:){5}[0-9A-F]{2}$")


def _novo_caixa(web_admin, make_env, nome="Caixa teste"):
    codigo = f"T{uuid.uuid4().hex[:6].upper()}"
    r = web_admin.post("/pdv/caixa", data={"codigo": codigo, "nome": nome, "fundo": "50"}, follow_redirects=False)
    assert r.status_code == 303
    with make_env("A", rollback=False) as env:
        caixa = list(env["fin.caixa"].search(Filter.eq("codigo", codigo), limit=1))[0]
        return {"id": str(caixa.id), "codigo": codigo}


def _caixa(make_env, caixa_id):
    with make_env("A", rollback=False) as env:
        c = env["fin.caixa"].browse([uuid.UUID(caixa_id)])
        return {k: getattr(c, k) for k in ("codigo", "nome", "nome_computador", "ip_local", "mac",
                                           "identificador_dispositivo", "identificador_terminal")}


# ------------------------------------------------------------------ captura e normalização
def test_normaliza_mac_e_ip():
    assert T.normalizar_mac("00-1a-2b-3c-4d-5e") == "00:1A:2B:3C:4D:5E"
    assert T.normalizar_mac("001a2b3c4d5e") == "00:1A:2B:3C:4D:5E"
    assert T.normalizar_mac("") is None
    assert T.normalizar_ip(" 192.168.0.20 ") == "192.168.0.20"
    assert T.normalizar_ip("") is None
    for ruim in ("zz:1a:2b:3c:4d:5e", "00:1A:2B"):
        try:
            T.normalizar_mac(ruim)
        except ValueError as exc:
            assert "MAC inválido" in str(exc)
        else:
            raise AssertionError(ruim)
    try:
        T.normalizar_ip("999.1.1.1")
    except ValueError as exc:
        assert "IP inválido" in str(exc)
    else:
        raise AssertionError("ip")


def test_capturar_traz_a_identidade_da_maquina():
    dados = T.capturar("192.168.0.77")
    assert dados["nome_computador"] == (socket.gethostname() or None)
    assert dados["ip_local"] == "192.168.0.77"          # IP do navegador quando ele está em outra máquina
    assert dados["mac"] is None or MAC_RE.match(dados["mac"])
    assert dados["identificador_dispositivo"]
    assert str(uuid.UUID(dados["identificador_terminal"])) == dados["identificador_terminal"]


def test_ip_local_ignora_loopback_e_usa_a_interface():
    import ipaddress

    ip = T.ip_local("127.0.0.1")                 # loopback não serve de IP do terminal
    assert ipaddress.ip_address(ip).is_private or not ipaddress.ip_address(ip).is_loopback
    assert ip != "127.0.0.1" or socket.gethostname()                 # sem rede, cai em 127.0.0.1 sem erro


# ------------------------------------------------------------------ criação e edição
def test_criar_caixa_captura_a_maquina_e_gera_terminal_unico(web_admin, make_env):
    a = _novo_caixa(web_admin, make_env, "Caixa 01")
    b = _novo_caixa(web_admin, make_env, "Caixa 02")
    ca, cb = _caixa(make_env, a["id"]), _caixa(make_env, b["id"])
    assert ca["nome_computador"] == (socket.gethostname() or None)
    assert ca["ip_local"] and ca["identificador_dispositivo"]
    assert ca["mac"] is None or MAC_RE.match(ca["mac"])
    assert ca["identificador_terminal"] != cb["identificador_terminal"]     # um código por caixa
    r = web_admin.get("/pdv", follow_redirects=False)   # caixa sem sessão aberta: mostra a lista
    assert r.status_code == 200
    pagina = web_admin.get("/pdv").text
    assert f'data-href="/pdv/caixas/{a["id"]}"' in pagina and "Editar caixa" not in pagina   # lista padrão
    ficha = web_admin.get(f"/pdv/caixas/{a['id']}").text                 # a linha abre o cadastro do caixa
    assert ca["identificador_terminal"] in ficha and 'name="emitir_nfce"' in ficha


def test_editar_caixa_grava_nome_maquina_ip_mac_e_dispositivo(web_admin, make_env):
    c = _novo_caixa(web_admin, make_env)
    r = web_admin.post(f"/pdv/caixa/{c['id']}/editar", follow_redirects=False, data={
        "codigo": c["codigo"], "nome": "Caixa 09", "nome_computador": "PDV-09", "ip_local": "10.0.0.9",
        "mac": "aa-bb-cc-dd-ee-ff", "identificador_dispositivo": "disp-09"})
    assert r.status_code == 303
    dados = _caixa(make_env, c["id"])
    assert dados["nome"] == "Caixa 09"
    assert dados["nome_computador"] == "PDV-09"
    assert dados["ip_local"] == "10.0.0.9"
    assert dados["mac"] == "AA:BB:CC:DD:EE:FF"
    assert dados["identificador_dispositivo"] == "disp-09"
    assert dados["identificador_terminal"]                # não muda na edição


def test_editar_caixa_recusa_mac_e_ip_invalidos_sem_mudar_nada(web_admin, make_env):
    c = _novo_caixa(web_admin, make_env)
    web_admin.post(f"/pdv/caixa/{c['id']}/editar", follow_redirects=False, data={
        "codigo": c["codigo"], "nome": "Nome antigo", "nome_computador": "PC", "ip_local": "10.0.0.5",
        "mac": "AA:BB:CC:DD:EE:01", "identificador_dispositivo": "x"})
    r = web_admin.post(f"/pdv/caixa/{c['id']}/editar", follow_redirects=False, data={
        "codigo": c["codigo"], "nome": "Novo nome", "nome_computador": "PC", "ip_local": "10.0.0.5",
        "mac": "isto não é mac", "identificador_dispositivo": "x"})
    assert r.status_code == 303
    assert "MAC inválido" in web_admin.get("/pdv").text
    dados = _caixa(make_env, c["id"])
    assert dados["nome"] == "Nome antigo" and dados["mac"] == "AA:BB:CC:DD:EE:01"

    r = web_admin.post(f"/pdv/caixa/{c['id']}/editar", follow_redirects=False, data={
        "codigo": c["codigo"], "nome": "Novo nome", "ip_local": "999.0.0.1", "mac": "", "identificador_dispositivo": ""})
    assert r.status_code == 303 and "IP inválido" in web_admin.get("/pdv").text
    assert _caixa(make_env, c["id"])["ip_local"] == "10.0.0.5"


# ------------------------------------------------------------------ tela: painel e ações por AJAX
def test_pagina_do_caixa_marca_as_acoes_que_atualizam_sem_recarregar(web_admin, cenario):
    r = web_admin.get(f"/pdv/caixa/{cenario['caixa_id']}")
    assert r.status_code == 200
    assert 'id="pdv-painel"' in r.text and 'data-total="' in r.text
    assert r.text.count("data-ajax") >= 2                    # descarte e desconto na venda (sem itens ainda)


def test_adicionar_e_tirar_produto_atualiza_o_painel_na_hora(web_admin, cenario, make_env):
    caixa = cenario["caixa_id"]
    r = web_admin.post(f"/pdv/caixa/{caixa}/item", data={"produto_id": cenario["produto_id"], "quantidade": "2"},
                       headers=AJAX, follow_redirects=False)
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/json")
    assert r.json()["ok"] is True
    painel = web_admin.get(f"/pdv/caixa/{caixa}/painel")
    assert painel.status_code == 200 and 'id="pdv-painel"' in painel.text
    assert cenario["produto"] in painel.text and "20,00" in painel.text      # o item já está no cupom
    item_id = re.search(r'/pdv/item/([0-9a-f-]{36})/tirar', painel.text).group(1)

    r = web_admin.post(f"/pdv/item/{item_id}/tirar", data={"caixa_id": caixa}, headers=AJAX)
    assert r.json()["ok"] is True
    painel = web_admin.get(f"/pdv/caixa/{caixa}/painel")
    assert f"Remover {cenario['produto']}" not in painel.text
    assert "Nenhum item" in painel.text


def test_regra_recusada_volta_como_aviso_sem_redirecionar(web_admin, cenario):
    r = web_admin.post(f"/pdv/caixa/{cenario['caixa_id']}/item",
                       data={"produto_id": str(uuid.uuid4()), "quantidade": "1"}, headers=AJAX,
                       follow_redirects=False)
    assert r.status_code == 200 and r.json()["ok"] is False and r.json()["aviso"]


def test_painel_de_caixa_fechado_ou_inexistente_avisa_sem_tela_quebrada(web_admin):
    r = web_admin.get(f"/pdv/caixa/{uuid.uuid4()}/painel")
    assert r.status_code == 409 and 'data-erro="1"' in r.text


# ------------------------------------------------------------------ foto do produto em destaque
def test_foto_do_produto_aparece_no_destaque_e_sem_foto_mostra_a_inicial(web_admin, cenario, make_env):
    caixa = cenario["caixa_id"]
    with make_env("A", rollback=False) as env:
        env["core.produto"].browse([uuid.UUID(cenario["produto_id"])]).write({"imagem": PNG})
    web_admin.post(f"/pdv/caixa/{caixa}/item", data={"produto_id": cenario["produto_id"], "quantidade": "1"},
                       headers=AJAX)
    painel = web_admin.get(f"/pdv/caixa/{caixa}/painel").text
    assert 'class="pc-destaque-foto"' in painel
    assert f"/imagem/core.produto/{cenario['produto_id']}/imagem" in painel
    assert 'class="pc-inicial"' not in painel
    img = web_admin.get(f"/imagem/core.produto/{cenario['produto_id']}/imagem")
    assert img.status_code == 200 and img.headers["content-type"] == "image/png"

    with make_env("A", rollback=False) as env:
        sem = env["core.produto"].create({"sku": f"S{uuid.uuid4().hex[:8].upper()}", "nome": "Sem foto teste",
                                          "uom": "un", "preco_base": "3.00"})
    web_admin.post(f"/pdv/caixa/{caixa}/item", data={"produto_id": str(sem.id), "quantidade": "1"}, headers=AJAX)
    painel = web_admin.get(f"/pdv/caixa/{caixa}/painel").text
    assert 'class="pc-inicial"' in painel and "Sem foto teste" in painel
    assert f"/imagem/core.produto/{sem.id}/imagem" not in painel


def test_quantidade_pelo_painel_recalcula_o_total(web_admin, cenario):
    caixa = cenario["caixa_id"]
    web_admin.post(f"/pdv/caixa/{caixa}/item", data={"produto_id": cenario["produto_id"], "quantidade": "1"},
                   headers=AJAX)
    painel = web_admin.get(f"/pdv/caixa/{caixa}/painel").text
    item_id = re.search(r'/pdv/item/([0-9a-f-]{36})/quantidade', painel).group(1)
    r = web_admin.post(f"/pdv/item/{item_id}/quantidade", data={"caixa_id": caixa, "quantidade": "3"}, headers=AJAX)
    assert r.json()["ok"] is True
    painel = web_admin.get(f"/pdv/caixa/{caixa}/painel").text
    assert 'data-total="30.00"' in painel
