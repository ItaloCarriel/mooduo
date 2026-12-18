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

def test_petshop_mostra_quatro_funcoes_reais_no_lugar_do_texto_generico():
    r = {"ramo": "varejo.petshop", "rotulo": "Pet shop", "ja_vem": "Pet shop\nClientes\nVendas"}
    html = renderizar_pagina(DadosSite({}, {}, ramos=[r]), _home())
    for atividade in ("Consultas veterinárias", "Vacinas", "Banho e tosa", "Controle de pets"):
        assert f">{atividade}</li>" in html
    assert ">Vendas</li>" not in html


def test_petshop_preserva_etiquetas_personalizadas():
    r = {"ramo": "varejo.petshop", "rotulo": "Pet shop", "ja_vem": "Serviço personalizado"}
    html = renderizar_pagina(DadosSite({}, {}, ramos=[r]), _home())
    assert ">Serviço personalizado</li>" in html
    assert ">Vacinas</li>" not in html

def test_catalogo_cobre_os_manifestos_e_separa_integracoes():
    from pathlib import Path

    from mooduo.site_publico.catalogo import INTEGRACOES, MODULOS

    manifestos = {arq.parent.name for arq in Path("mooduo/addons").glob("*/mooduo_module.yaml")}
    codigos = [m[0] for _, grupo in MODULOS for m in grupo] + [i[0] for i in INTEGRACOES if i[0].startswith("mooduo_")]
    assert len(codigos) == len(set(codigos))
    assert set(codigos) == manifestos

    home = renderizar_pagina(DadosSite({}, {}), _home())
    assert "<h2>Integrações da Mooduo</h2>" in home
    assert "Recebimento de pedidos ainda não ativo" in home
    assert "Dependente de liberação" in home
    modelo = pagina_do_modelo("completo", "/solucoes")
    solucoes = {**modelo, "blocos": validar_blocos(modelo["blocos"])}
    catalogo = renderizar_pagina(DadosSite({}, {}), solucoes)
    assert "<h2>Módulos e funcionalidades</h2>" in catalogo
    assert catalogo.count('class="oferta-grupo"') == len(MODULOS)


def test_rotulos_dos_oito_ramos_descrevem_funcoes_do_modulo():
    from mooduo.site_publico.catalogo import RAMOS_PADRAO

    dados = DadosSite({}, {}, ramos=[
        {"ramo": ramo, "rotulo": ramo, "ja_vem": chr(10).join(antigo)}
        for ramo, (antigo, _) in RAMOS_PADRAO.items()
    ])
    html = renderizar_pagina(dados, _home())
    assert html.count('class="cartao cartao-ramo"') == 8
    for _, novos in RAMOS_PADRAO.values():
        for item in novos:
            assert f">{item}</li>" in html


def test_integracoes_identificadas_usam_logos_locais_sem_conexao_externa():
    from mooduo.site_publico.paginas import _ARQUIVOS_MARCA

    html = renderizar_pagina(DadosSite({}, {}), _home())
    assert html.count('<div class="oferta-logo') == len(_ARQUIVOS_MARCA) == 8
    assert html.count('src="data:image/') == 8
    assert 'alt="" width="128" height="44"' in html
    assert "Uber Direct" in html


def test_pilares_na_pagina_solucoes_sem_mudar_outros_cards():
    pagina = pagina_do_modelo("completo", "/solucoes")
    pagina["blocos"] = validar_blocos(pagina["blocos"])
    html = renderizar_pagina(DadosSite({}, {}), pagina)
    assert 'class="bloco bloco-fluxo-solucoes"' in html
    assert html.count('class="fluxo-solucao"') == 3
    assert "Apps por ramo" in html and "Fiscal brasileiro" in html and "Do caixa ao contábil" in html
    assert "NF-e e NFC-e" in html and "Faturas, extrato e conciliação" in html
    outro = renderizar_pagina(DadosSite({}, {}), {**pagina, "caminho": "/outros"})
    assert 'class="fluxo-solucao"' not in outro
    assert outro.count('class="cartao"') >= 3
