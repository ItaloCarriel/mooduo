"""Checa a composição institucional sem banco nem dados de clientes."""

from mooduo.addons.mooduo_institucional.blocos_site import validar_blocos
from mooduo.addons.mooduo_institucional.modelos_site import pagina_do_modelo
from mooduo.site_publico.paginas import DadosSite, renderizar_pagina


def _home():
    pagina = pagina_do_modelo("completo", "/")
    return {**pagina, "blocos": validar_blocos(pagina["blocos"])}


def test_home_junta_imagem_publicada_ao_destaque_sem_duplicar():
    pagina = _home()
    iid = "cc65fd9a-9f64-4609-91ee-4f6102a1b030"
    pagina["blocos"][1]["props"]["imagem"] = iid
    dados = DadosSite({"nome_fantasia": "Mooduo"}, {}, imagens={iid: ("png", b"fixture")})
    html = renderizar_pagina(dados, pagina)
    assert html.count(f"/img/{iid}.png") == 1
    assert 'class="hero hero-com-imagem"' in html
    assert 'fetchpriority="high"' in html
    assert 'class="figura hero-figura"' in html
    assert html.index("Financeiro · DRE") < html.index("Apps por ramo")


def test_sem_imagem_disponivel_mantem_blocos_e_sem_aceite_oculta_formulario():
    pagina = _home()
    dados = DadosSite({"nome_fantasia": "Mooduo"}, {})
    html = renderizar_pagina(dados, pagina)
    assert "hero-com-imagem" not in html
    assert "Apps por ramo" in html
    assert "<form" not in html


def test_formulario_e_navegacao_usam_rotas_nativas():
    pagina = _home()
    dados = DadosSite(
        {}, {}, paginas=[pagina, {"caminho": "/solucoes", "nome": "Soluções"}],
        aceite="Versão vigente",
    )
    html = renderizar_pagina(dados, pagina)
    assert 'href="#conteudo"' in html and 'id="conteudo"' in html
    assert '<details class="navegacao-mobile">' in html
    assert 'method="post" action="/contato/envio"' in html
    assert 'name="aceite" value="1" required' in html
    assert 'href="/privacidade"' in html
    assert "Versão vigente" in html


def test_card_de_ramo_mantem_nome_e_modulos_sem_inventar_link():
    html = renderizar_pagina(DadosSite(
        {}, {}, ramos=[{"ramo": "restaurante", "rotulo": "Restaurante", "ja_vem": "Vendas\nFinanceiro & caixa"}],
    ), _home())
    assert '<article class="cartao cartao-ramo">' in html
    assert '<h3>Restaurante</h3>' in html
    assert '<ul class="ramo-modulos" role="list">' in html
    assert 'ramo-etiqueta--rosa">Vendas</li>' in html
    assert 'ramo-etiqueta--azul">Financeiro &amp; caixa</li>' in html
    assert "<a " not in html.split('<article class="cartao cartao-ramo">', 1)[1].split("</article>", 1)[0]

def test_mesmo_modulo_tem_cor_consistente_em_todos_os_ramos():
    html = renderizar_pagina(DadosSite({}, {}, ramos=[
        {"ramo": "restaurante", "rotulo": "Restaurante", "ja_vem": "Vendas\nFinanceiro"},
        {"ramo": "servicos.salao", "rotulo": "Salão", "ja_vem": "financeiro\nClientes"},
    ]), _home()).casefold()
    assert html.count('ramo-etiqueta--verde">financeiro</li>') == 2
