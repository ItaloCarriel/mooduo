"""Consulta de CNPJ (Minha Receita) e CEP (ViaCEP/BrasilAPI) — HTTP sempre simulado (sem internet nos testes)."""

from __future__ import annotations

from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)
import httpx
import pytest
from fastapi.testclient import TestClient

from mooduo.integrations import br_lookup as B

SERPRO = {
    "uf": "DF", "cep": "70836900", "cnpj": "33683111000280", "email": None, "bairro": "ASA NORTE", "numero": "601",
    "municipio": "BRASILIA", "logradouro": "L2 SGAN", "cnae_fiscal": 6204000, "complemento": "MODULO G",
    "razao_social": "SERVICO FEDERAL DE PROCESSAMENTO DE DADOS (SERPRO)", "nome_fantasia": "REGIONAL BRASILIA-DF",
    "ddd_telefone_1": "6121212121", "opcao_pelo_mei": None, "opcao_pelo_simples": None, "regime_tributario": [],
    "cnae_fiscal_descricao": "Consultoria em tecnologia da informação", "codigo_municipio_ibge": 5300108,
    "data_inicio_atividade": "1967-06-30", "descricao_situacao_cadastral": "ATIVA",
    "descricao_tipo_de_logradouro": "AVENIDA", "descricao_identificador_matriz_filial": "FILIAL",
}
VIACEP = {"cep": "69005-010", "logradouro": "Rua Barão de São Domingos", "complemento": "", "bairro": "Centro",
          "localidade": "Manaus", "uf": "AM", "ibge": "1302603"}
BRASILAPI = {"cep": "69005010", "state": "AM", "city": "Manaus", "neighborhood": "Centro",
             "street": "Rua Barão de São Domingos", "ibge": {"city": "1302603", "state": "13"}}


@pytest.fixture()
def http(monkeypatch):
    """Rotas simuladas: dict url → (status, json) ou exceção. Conta as chamadas."""
    routes: dict[str, object] = {}
    calls: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        calls.append(url)
        r = routes.get(url)
        if r is None:
            raise httpx.ConnectError("sem rede", request=req)
        if isinstance(r, Exception):
            raise r
        status, body = r
        return httpx.Response(status, json=body)

    monkeypatch.setattr(B, "client_factory", lambda: httpx.Client(transport=httpx.MockTransport(handler)))
    B.limpar_cache()
    yield routes, calls
    B.limpar_cache()


def test_consultar_cnpj_normaliza_e_guarda_em_cache(http):
    routes, calls = http
    routes["https://minhareceita.org/33683111000280"] = (200, SERPRO)
    d = B.consultar_cnpj("33.683.111/0002-80")
    assert d["razao_social"].startswith("SERVICO FEDERAL") and d["nome_fantasia"] == "REGIONAL BRASILIA-DF"
    assert d["logradouro"] == "AVENIDA L2 SGAN" and d["numero"] == "601" and d["complemento"] == "MODULO G"
    assert (d["cep"], d["uf"], d["municipio"], d["municipio_ibge"]) == ("70836900", "DF", "BRASILIA", "5300108")
    assert d["telefone"] == "(61) 2121-2121" and d["email"] == ""
    assert d["regime_tributario"] == "normal" and d["ativa"] and d["situacao"] == "ATIVA"
    assert d["matriz_filial"] == "Filial" and d["cnae_fiscal"] == "6204000"
    B.consultar_cnpj("33683111000280")
    assert len(calls) == 1                                           # segunda vez veio do cache


def test_regime_simples_mei_e_situacao(http):
    routes, _ = http
    simples = {**SERPRO, "opcao_pelo_simples": True, "descricao_situacao_cadastral": "BAIXADA"}
    routes["https://minhareceita.org/33683111000280"] = (200, simples)
    d = B.consultar_cnpj("33683111000280")
    assert d["regime_tributario"] == "simples" and not d["ativa"] and d["situacao"] == "BAIXADA"
    assert B.regime_de({"opcao_pelo_mei": True, "opcao_pelo_simples": True}) == "mei"


def test_cnpj_invalido_nao_chama_a_internet(http):
    _, calls = http
    with pytest.raises(B.ConsultaErro) as e:
        B.consultar_cnpj("33683111000281")
    assert e.value.tipo == "invalido" and e.value.status == 422 and "14 números" in e.value.mensagem
    assert calls == []


def test_cnpj_nao_encontrado_e_offline(http):
    routes, _ = http
    routes["https://minhareceita.org/11222333000181"] = (404, {"message": "não encontrado"})
    with pytest.raises(B.ConsultaErro) as e:
        B.consultar_cnpj("11222333000181")
    assert e.value.tipo == "nao_encontrado" and "não encontrado" in e.value.mensagem
    with pytest.raises(B.ConsultaErro) as e:                         # sem rota = sem internet
        B.consultar_cnpj("33683111000280")
    assert e.value.tipo == "offline" and e.value.status == 503 and "manualmente" in e.value.mensagem
    routes["https://minhareceita.org/33683111000280"] = httpx.ReadTimeout("lento")
    with pytest.raises(B.ConsultaErro, match="Sem internet"):
        B.consultar_cnpj("33683111000280")
    routes["https://minhareceita.org/33683111000280"] = (502, {})
    with pytest.raises(B.ConsultaErro) as e:
        B.consultar_cnpj("33683111000280")
    assert e.value.tipo == "offline"


def test_consultar_cep_viacep_e_reserva(http):
    routes, calls = http
    routes["https://viacep.com.br/ws/69005010/json/"] = (200, VIACEP)
    d = B.consultar_cep("69005-010")
    assert d == {"cep": "69005010", "logradouro": "Rua Barão de São Domingos", "complemento": "", "bairro": "Centro",
                 "municipio": "Manaus", "uf": "AM", "municipio_ibge": "1302603", "fonte": "ViaCEP"}
    B.limpar_cache()
    routes["https://viacep.com.br/ws/69005010/json/"] = (200, {"erro": "true"})  # ViaCEP não achou → BrasilAPI
    routes["https://brasilapi.com.br/api/cep/v2/69005010"] = (200, BRASILAPI)
    d = B.consultar_cep("69005010")
    assert d["fonte"] == "BrasilAPI" and d["municipio_ibge"] == "1302603" and d["uf"] == "AM"
    B.limpar_cache()
    del routes["https://viacep.com.br/ws/69005010/json/"]          # ViaCEP fora do ar → BrasilAPI
    assert B.consultar_cep("69005010")["fonte"] == "BrasilAPI"
    n = len(calls)
    B.consultar_cep("69005010")
    assert len(calls) == n


def test_cep_erros(http):
    routes, _ = http
    with pytest.raises(B.ConsultaErro) as e:
        B.consultar_cep("6900")
    assert e.value.tipo == "invalido"
    with pytest.raises(B.ConsultaErro) as e:
        B.consultar_cep("69005010")
    assert e.value.tipo == "offline" and "manualmente" in e.value.mensagem
    routes["https://viacep.com.br/ws/99999999/json/"] = (200, {"erro": "true"})
    routes["https://brasilapi.com.br/api/cep/v2/99999999"] = (404, {"message": "não encontrado"})
    with pytest.raises(B.ConsultaErro) as e:
        B.consultar_cep("99999999")
    assert e.value.tipo == "nao_encontrado"


# --------------------------------------------------------------------------- endpoints e telas
@pytest.fixture()
def web():
    from mooduo.web.app import app

    with TestClient(app) as c:
        yield c


def test_endpoints_exigem_login_e_devolvem_json(web, http):
    routes, _ = http
    assert web.get("/api/br/cnpj/33683111000280").status_code == 401
    web.post("/login", data={"login": "bruno", "senha": "mooduo"})
    routes["https://minhareceita.org/33683111000280"] = (200, SERPRO)
    r = web.get("/api/br/cnpj/33.683.111%2F0002-80")
    assert r.status_code == 200 and r.json()["ok"] and r.json()["dados"]["uf"] == "DF"
    r = web.get("/api/br/cnpj/33683111000281")
    assert r.status_code == 422 and r.json() == {"ok": False, "tipo": "invalido",
                                                 "mensagem": "CNPJ inválido: confira os 14 números."}
    r = web.get("/api/br/cep/69005010")
    assert r.status_code == 503 and r.json()["tipo"] == "offline"
    routes["https://viacep.com.br/ws/69005010/json/"] = (200, VIACEP)
    B.limpar_cache()
    r = web.get("/api/br/cep/69005-010")
    assert r.json()["dados"]["municipio"] == "Manaus"


def test_formularios_tem_os_widgets(web):
    web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
    emp = web.get("/configuracoes/empresas/novo").text
    assert 'data-lookup="cnpj"' in emp and 'data-lookup="cep"' in emp and 'data-lookup-focus="numero"' in emp
    assert "data-lookup-status" in emp and "Buscar dados na Receita" in emp
    pj = web.get("/clientes/novo?tipo=juridica").text                 # cliente pessoa jurídica: CNPJ e CEP
    assert 'data-lookup="cnpj"' in pj and 'data-lookup-map="municipio:cidade_id,uf:estado' in pj
    assert 'data-lookup="cep"' in pj
    pf = web.get("/clientes/novo?tipo=fisica").text                   # pessoa física: CPF sem Receita, CEP sim
    assert 'data-lookup="cnpj"' not in pf and 'data-lookup="cep"' in pf and 'name="cpf"' in pf
