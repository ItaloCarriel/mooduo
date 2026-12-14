"""Contrato das parciais da vitrine: HTML público com dados sintéticos, sem rede ou banco."""
from decimal import Decimal
from pathlib import Path
from unittest import TestCase

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from mooduo.web.renderer import brl


class TestCatalogoPublico(TestCase):
    def setUp(self):
        env = Environment(
            loader=FileSystemLoader(Path(__file__).parents[1] / "mooduo/web/templates"),
            autoescape=True,
            undefined=StrictUndefined,
        )
        env.filters["brl"] = brl
        self.tpl = env.get_template("_ecommerce_catalogo.html").module
        self.produto = {
            "id": "item-1", "nome": 'Café <especial>', "sku": "CAF-1", "descricao": "Puro & fresco",
            "categoria": "Mercearia", "preco_base": Decimal("1379.90"),
            "favorito": False, "garantia": "", "marca": "", "categoria_id": "cat-1", "video_url": "",
        }
        self.loja = {
            "url": "/s/loja-exemplo/loja", "q": "café & mel", "cat": "cat-1",
            "categorias": [{"id": "cat-1", "nome": "Mercearia"}], "anterior": None, "proxima": "/s/loja-exemplo/loja?q=caf%C3%A9+%26+mel&categoria=cat-1&p=2",  # produção: href pronto
            "produtos": [self.produto], "faixas": {"item-1": {"rotulo": "Destaque", "cor": "ok"}},
            "produto": self.produto, "token": "teste", "faixa": {"minimo": 2, "maximo": 9},
            "faixa_visual": {"rotulo": "Destaque", "cor": "ok"}, "atributos": [{"nome": "Peso", "valor": "500 g"}],
            "apenas_favoritos": False, "avaliacoes": None,
            # contrato da vitrine de produção: filtros por marca, página, foto atual e frete por CEP na ficha
            "tem_filtro": False, "limpar_url": "/s/loja-exemplo/loja", "facetas_marcas": [], "marcas": [], "pagina": 1,
            "foto_atual": 0, "cep_produto": "", "cep_produto_valido": False, "entregas_produto": [],
        }

    def test_grade_preserva_busca_e_tem_foto_opcional(self):
        html = self.tpl.grade(self.loja)
        self.assertIn('role="search"', html)
        self.assertIn('value="cat-1" selected', html)
        self.assertIn('categoria=cat-1', html)
        self.assertIn('p=2', html)
        self.assertIn('/s/loja-exemplo/loja/produto/item-1', html)
        self.assertIn('Café &lt;especial&gt;', html)
        self.assertIn('R$ 1.379,90', html)
        self.assertIn('Sem foto', html)
        self.produto["imagem_url"] = "/s/loja-exemplo/midia/exemplo"
        html = self.tpl.grade(self.loja)
        self.assertIn('src="/s/loja-exemplo/midia/exemplo"', html)
        self.assertIn('loading="lazy"', html)
        self.assertNotIn('Sem foto', html)

    def test_ficha_envia_apenas_contrato_exigido_pela_acao(self):
        html = self.tpl.ficha(self.loja, self.produto["nome"])
        self.assertIn('<h1 id="shop-titulo">Café &lt;especial&gt;</h1>', html)
        self.assertIn('method="post" action="/s/loja-exemplo/loja/acao"', html)
        self.assertIn('name="loja_token" value="teste"', html)
        self.assertIn('name="acao" value="comprar"', html)
        self.assertIn('name="acao" value="guardar"', html)
        self.assertNotIn('Ver meios de pagamento', html)
        self.assertNotIn('Garantia:', html)
        self.assertNotIn('Assistir vídeo', html)
        self.assertIn('name="produto" value="item-1"', html)
        self.assertIn('name="quantidade" type="number" inputmode="numeric" min="2"', html)
        self.assertIn('max="9" step="1" value="2"', html)
        self.assertIn('aria-describedby="catalogo-limite"', html)
        self.assertIn('Peso', html)
        self.assertIn('Puro &amp; fresco', html)
        self.assertNotIn('name="preco"', html)
