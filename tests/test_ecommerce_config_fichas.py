"""As fichas usam o cabeçalho nativo sem alterar suas rotas ou segredos."""
import re

from fastapi.testclient import TestClient


def _conferir_ficha(html, destino, descarte):
    painel = html.split("data-control-panel", 1)[1].split('class="o-content', 1)[0]
    assert 'form="record-form"' in painel and ">Salvar</button>" in painel
    assert f'href="{descarte}" data-descartar' in painel
    assert f'action="{destino}"' in html
    assert 'id="record-form"' in html and "data-dirty-track" in html
    assert 'class="o-form-sheet"' in html
    assert len(re.findall(r">Salvar</button>", html)) == 1


def test_fichas_configuracao_e_gateways_preservam_contrato(monkeypatch):
    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web import ecommerce_web
    from mooduo.web.app import app

    # O GET da InfinitePay apenas verifica que há site e consulta o estado
    # local. Simule só a existência do site; o login, a rota e o render são reais.
    monkeypatch.setattr(ecommerce_web, "_site", lambda env: None)

    base = "/site/ecommerce/config"
    with TestClient(app) as cliente:
        assert cliente.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        for secao in ("entregas", "cep", "pagamentos", "atributos", "valores",
                      "faixas-produtos", "faixas-vinculos", "opcoes", "listas", "precos"):
            endpoint = f"{base}/{secao}"
            resposta = cliente.get(endpoint + "/novo")
            assert resposta.status_code == 200
            _conferir_ficha(resposta.text, endpoint, endpoint)
        for secao in ("infinitepay", "mercado-pago"):
            endpoint = f"{base}/{secao}"
            resposta = cliente.get(endpoint)
            assert resposta.status_code == 200
            _conferir_ficha(resposta.text, endpoint, f"{base}/pagamentos")
            assert 'name="ativo" type="checkbox" value="true"' in resposta.text
            assert 'name="pix" type="checkbox" value="true"' in resposta.text
            if secao == "mercado-pago":
                for campo in ("access_token", "webhook_secret"):
                    tag = re.search(fr'<input[^>]*\bname="{campo}"[^>]*>', resposta.text).group()
                    assert 'type="password"' in tag and 'value=' not in tag
