from __future__ import annotations

import datetime as dt

import pytest

from mooduo.addons.mooduo_locacao import contrato_relatorio as CR, servico as LS
from mooduo.views import ViewError
from tests.qa_helpers import empresa_isolada, env_commit, web_qa  # noqa: F401
from tests.test_locacao_modelos import _leitor_de_modelos, _locacao_ligada

INI, FIM = dt.date(2027, 2, 1), dt.date(2027, 2, 2)


def test_modelo_xml_recusa_campos_indisponiveis_e_script():
    with pytest.raises(ViewError, match="não disponível"):
        CR.validar('<report><p><field name="relatorio_congelado"/></p></report>')
    with pytest.raises(ViewError, match="não é permitido"):
        CR.validar('<report><script>texto inválido</script></report>')
    with pytest.raises(ViewError, match="XML inválido"):
        CR.validar("<report><p></report>")
    assert CR.validar(CR.PADRAO).tag == "report"


def test_editor_xml_salva_e_pdf_congela_ao_registrar_assinatura(web_qa):
    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    custom = CR.PADRAO.replace("Condições combinadas", "Condições de teste no relatório")
    with _locacao_ligada(True), _leitor_de_modelos(cid, uid):
        resp = web_qa.get("/locacao/modelos/novo")
        assert resp.status_code == 200 and 'data-xml-editor' in resp.text
        resp = web_qa.post("/locacao/modelos/novo", data={
            "acao": "validar", "arch": custom, "nome": "Modelo QA", "ativo": "1",
        })
        assert resp.status_code == 200 and "Cliente de exemplo" in resp.text
        resp = web_qa.post("/locacao/modelos/novo", data={
            "acao": "salvar", "arch": custom, "nome": "Modelo QA", "ativo": "1",
        }, follow_redirects=False)
        assert resp.status_code == 303
        modelo_id = resp.headers["location"].rsplit("/", 1)[-1]
        with env_commit(cid) as env:
            assert env["loc.modelo"].browse([modelo_id]).xml_relatorio == custom
            cli = env["core.parceiro"].create({"nome": "Cliente QA XML", "tipo_pessoa": "fisica"})
            p = env["core.produto"].create({"sku": "LOC-XML-1", "nome": "Impressora QA"})
            bem = env["loc.bem"].create({"produto_id": p.id, "tipo": "impressora", "identificacao": "QA-SERIE"})
            c = env["loc.contrato"].create({"cliente_id": cli.id, "modelo_id": modelo_id,
                                            "inicio": INI, "fim": FIM})
            env["loc.contrato_item"].create({"contrato_id": c.id, "bem_id": bem.id, "inicio": INI,
                                             "fim": FIM, "valor_unitario": 150})
            contrato_id = c.id
        rota = f"/locacao/contratos/{contrato_id}"
        html = web_qa.get(rota + "/imprimir")
        assert html.status_code == 200
        assert "Cliente QA XML" in html.text and "Condições de teste no relatório" in html.text
        assert "Impressora QA (QA-SERIE)" in html.text
        pdf = web_qa.get(rota + "/pdf")
        assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")

        with env_commit(cid) as env:
            contrato = env["loc.contrato"].browse([contrato_id])
            LS.assinar(env, contrato)
            contrato = env["loc.contrato"].browse([contrato_id])
            antes = CR.documento(env, contrato)
            with pytest.raises(ValueError, match="congelado"):
                contrato.write({"relatorio_congelado": {}})
            env["loc.modelo"].browse([modelo_id]).write({"xml_relatorio": custom.replace("Condições de teste", "Alterado")})
            assert CR.documento(env, contrato) == antes
            assert "Condições de teste" in CR.texto_do_documento(antes)
        assert "Condições de teste no relatório" in web_qa.get(rota + "/imprimir").text
