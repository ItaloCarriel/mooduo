from types import SimpleNamespace
from xml.etree import ElementTree as ET

import pytest

from mooduo.orm import AccessError, fields as F
from mooduo.orm.politica_custo import ALTERAR_CUSTO, VER_CUSTO, VER_MARGEM
from mooduo.web import custo_form_lab as C


def _classe():
    return SimpleNamespace(_name="core.produto", _fields={
        "id": F.UUID(), "nome": F.Char(), "ativo": F.Boolean(),
        "valor_compra": F.Monetary(), "margem_varejo": F.Numeric(),
        "x_privado": F.Char(custom=True), "imagem": F.Binary(),
    })


def test_ficha_arquitetura_por_direitos_e_origem(monkeypatch):
    cls = _classe()
    env = SimpleNamespace(company_id="A", company_ids=["A", "B"],
                          acesso=SimpleNamespace(pode=lambda m, p: True))
    direitos = set()
    monkeypatch.setattr(C, "_possui", lambda e, c: c in direitos)
    xml = ('<form><sheet><group><field name="nome"/><field name="ativo"/>'
           '<field name="valor_compra"/><field name="margem_varejo"/>'
           '<field name="x_privado"/><field name="imagem" widget="image"/>'
           '<field name="nome" readonly="x_privado"/></group></sheet></form>')
    defaults = {"nome": "A", "ativo": True, "valor_compra": 20, "margem_varejo": 50, "x_privado": "segredo"}
    def preparar(rec=None):
        raiz = ET.fromstring(xml)
        row, gravar = C.preparar(env, cls, raiz, rec, defaults)
        return {f.get("name"): f.get("readonly") for f in raiz.iter("field")}, row, gravar
    fields, row, gravar = preparar()
    assert fields == {"nome": None, "ativo": None} and row == {"nome": "A", "ativo": True} and gravar
    direitos.add(ALTERAR_CUSTO)
    assert "valor_compra" not in preparar()[0]
    direitos.clear()
    direitos.add(VER_CUSTO)
    assert preparar()[0]["valor_compra"] == "1"
    direitos.update((ALTERAR_CUSTO, VER_MARGEM))
    assert preparar()[0]["valor_compra"] is None and preparar()[0]["margem_varejo"] is None
    fake = SimpleNamespace(company_id="B", read=lambda: [dict(id=1, **defaults)])
    fields, row, gravar = preparar(fake)
    assert fields == {"nome": "1", "ativo": "1"} and "valor_compra" not in row and not gravar


class _Form(dict):
    def getlist(self, key):
        v = self.get(key)
        return v if isinstance(v, list) else [v]


def test_ficha_post_explicito_e_checkbox_sem_apagar_omissao():
    raiz = ET.fromstring('<form><field name="nome"/><field name="ativo"/><field name="valor_compra" readonly="1"/></form>')
    r = C.FormHelperLab(None, _classe(), raiz, row={"nome": "Origem", "ativo": True}, submitted=None, names={},
                        active_company="A")
    assert r.parse(_Form(nome="Novo")) == {"nome": "Novo"}
    assert r.parse(_Form(_presente_ativo="1")) == {"ativo": False}
    assert r.parse(_Form(_presente_ativo="1", ativo="1")) == {"ativo": True}
    for vals in ({"valor_compra": "1"}, {"x_privado": "1"}, {"nome": ["A", "B"]}, {"_presente_nome": "1"}):
        with pytest.raises(AccessError):
            r.parse(_Form(vals))
    r.submitted = r.limitar_submitted({"nome": "Novo", "valor_compra": "1"})
    assert r.checked("ativo") and "valor_compra" not in r.submitted
    r.submitted = r.limitar_submitted({"_presente_ativo": "1"})
    assert not r.checked("ativo")
