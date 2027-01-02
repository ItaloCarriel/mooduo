"""A ficha usa apenas estruturas e campos operacionais, sem widgets ativos."""
from xml.etree import ElementTree as ET

from mooduo.addons.mooduo_fatura.models import ItemCompra, PedidoCompra
from mooduo.web.custo_compras_form_lab import _podar, registro_apresentacao


def test_podar_ficha_compra_remove_acoes_e_campos_economicos():
    root = ET.fromstring("""
      <form><header><button name="acao"/></header><sheet>
        <div class="oe_button_box" invisible="not id"><field name="faturas_qtd"/></div>
        <div class="oe_title" avatar="total"><h1><field name="nome"/></h1></div>
        <group><field name="ref" widget="timeline" href="https://invalid.example"/>
          <field name="total" string="QA ECONOMICO"/>
          <field name="observacao"/><field name="comissao_percentual"/>
          <group invisible="total &gt; 100"><field name="data"/></group>
        </group>
        <notebook><page name="linhas" string="Produtos e serviços">
          <field name="item_ids" picker="produto_id" row_modal="1" row_href="/fin">
            <list><field name="produto_id" widget="image"/>
              <field name="descricao"/><field name="quantidade" sum="Total"/>
              <field name="preco_unitario"/><field name="subtotal"/>
            </list>
          </field>
        </page></notebook>
      </sheet></form>""")
    _podar(root, PedidoCompra, ItemCompra)
    assert root.find("header") is None
    assert root.find(".//div[@class='oe_button_box']") is None
    assert root.find(".//div[@class='oe_title']").get("avatar") is None
    campos = [f.get("name") for f in root.iter("field")]
    assert campos == ["nome", "ref", "item_ids", "produto_id", "descricao", "quantidade"]
    assert all(f.get("readonly") == "1" for f in root.iter("field"))
    assert root.find(".//field[@name='ref']").attrib == {"name": "ref", "readonly": "1"}
    assert root.find(".//field[@name='item_ids']").attrib == {"name": "item_ids", "readonly": "1"}
    assert root.find(".//field[@name='quantidade']").get("sum") is None


def test_registro_apresentacao_nao_conserva_valores_brutos():
    rec = registro_apresentacao({"id": "simulado", "estado": "rascunho", "ref": "QA", "total": 900})
    assert rec.display_name == "Rascunho QA"
    assert rec.estado == "rascunho"
    assert not hasattr(rec, "total")
