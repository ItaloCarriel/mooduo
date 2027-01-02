"""O PDV recebe somente estado da senha, nunca a credencial cadastrada."""
from types import SimpleNamespace
from uuid import uuid4

from mooduo.addons.mooduo_core import models  # noqa: F401
from mooduo.addons.mooduo_clientes.models import pdv_pessoa
from tests.qa_helpers import env_commit, empresa_isolada, web_qa  # noqa: F401


def test_projecao_pdv_preserva_bloqueio_sem_enviar_segredo():
    segredo = 'QA-SEGREDO-SINTETICO'
    row = {"id": uuid4(), "nome": "QA Cliente", "senha_venda_prazo": segredo,
           "credito_autorizado": True, "limite_credito": "123.00", "solicitar_autorizacao_venda": True}
    d = pdv_pessoa(None, SimpleNamespace(_records=[row]))
    assert d["tem_senha_venda_prazo"] is True and d["solicitar_autorizacao_venda"] is True
    assert d["limite_credito"] == "123.00" and d["credito_autorizado"] is True
    assert "senha_venda_prazo" not in d and segredo not in str(d)
    assert row["senha_venda_prazo"] == segredo
    row["senha_venda_prazo"] = None
    assert pdv_pessoa(None, SimpleNamespace(_records=[row]))["tem_senha_venda_prazo"] is False


def test_rotas_pdv_lista_e_codigo_nao_entregam_senha(web_qa):
    segredo = "QA-SEGREDO-ROTA-DESCARTAVEL"
    nome = "QA Cliente " + uuid4().hex[:10]
    with env_commit(web_qa.empresa.id) as env:
        p = env["core.parceiro"].create({"nome": nome, "senha_venda_prazo": segredo,
                                        "credito_autorizado": True, "limite_credito": "123.00",
                                        "solicitar_autorizacao_venda": True})
        codigo = p.codigo
        assert p.senha_venda_prazo == segredo
    lista = web_qa.get("/api/pdv/clientes", params={"q": nome})
    ficha = web_qa.get(f"/api/pdv/clientes/{codigo}")
    assert lista.status_code == ficha.status_code == 200
    assert len(lista.json()["clientes"]) == 1
    assert segredo not in lista.text and segredo not in ficha.text
    for d in (lista.json()["clientes"][0], ficha.json()):
        assert "senha_venda_prazo" not in d and d["tem_senha_venda_prazo"] is True
        assert d["nome"] == nome and d["solicitar_autorizacao_venda"] is True
        assert d["credito_autorizado"] is True and d["limite_credito"] == "123.00"
