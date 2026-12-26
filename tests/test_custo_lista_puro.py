from types import SimpleNamespace
from xml.etree import ElementTree as ET

import pytest

from mooduo.orm import AccessError
from mooduo.orm.politica_custo import VER_CUSTO, VER_MARGEM
from mooduo.web import custo_lista_lab as C


def _cls():
    return SimpleNamespace(_fields={n: SimpleNamespace(custom=n == "x_indice", column=True)
                                    for n in ("id", "nome", "preco_base", "valor_compra",
                                              "margem_varejo", "company_id", "x_indice")})


def test_lista_poda_widget_e_campos_sem_direito(monkeypatch):
    cls = _cls()
    direitos = set()
    monkeypatch.setattr(C, "leitura_economica_parcial_no_lab", lambda e, c: c in direitos)
    xml = ('<list><field name="nome"/><field name="preco_base" widget="price_uom"/>'
           '<field name="valor_compra" sum="1"/><field name="margem_varejo"/>'
           '<field name="x_indice"/><field name="nome" widget="image"/></list>')
    raiz = ET.fromstring(xml)
    C.podar_arq(None, cls, raiz)
    assert [f.get("name") for f in raiz] == ["nome", "preco_base"]
    direitos.update((VER_CUSTO, VER_MARGEM))
    raiz = ET.fromstring(xml)
    C.podar_arq(None, cls, raiz)
    assert [f.get("name") for f in raiz] == ["nome", "preco_base", "valor_compra", "margem_varejo"]
    assert raiz[2].get("sum") is None
    spec = SimpleNamespace(cls=cls, campos=[("nome", "Nome", False)], filters={}, groups={"empresa": "Empresa"})
    C.validar_busca(None, spec, [], ["nome:abc"], ["valor_compra|maior|0"], "empresa")
    with pytest.raises(AccessError):
        C.validar_busca(None, spec, [], [], [], "margem_varejo")
    direitos.clear()
    with pytest.raises(AccessError):
        C.validar_busca(None, spec, [], [], ["valor_compra|maior|0"], "")


def test_lista_projeta_copia_sem_expor_snapshot():
    origem = {"id": 1, "nome": "A", "preco_base": 30, "valor_compra": 20}
    recs = SimpleNamespace(_records=[origem], read=lambda: [{k: v for k, v in origem.items() if k != "valor_compra"}])
    item = C.projetar_registros(recs, {"1": 3})[0]
    assert item._records == [{"id": 1, "nome": "A", "preco_base": 30, "estoque_atual": 3}]
    assert origem["valor_compra"] == 20 and "estoque_atual" not in origem
