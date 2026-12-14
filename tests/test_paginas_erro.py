"""Páginas de erro no estado vazio padrão: textos por status, código do erro e escape do motivo. Sem banco."""

from pathlib import Path

from mooduo.web.paginas_erro import error_page

RAIZ = Path(__file__).resolve().parent.parent


def test_404_tem_titulo_e_sem_codigo_quando_nao_ha_requisicao():
    h = error_page("-", 404)
    assert "Ops! Essa página deu um “duo” e sumiu." in h and "Página não encontrada" in h
    assert "Código:" not in h and 'href="/"' in h


def test_estado_vazio_padrao_sem_mascote_nem_estetica_claude():
    for status in (400, 403, 404, 429, 500, 502, 503, 504, 405):
        h = error_page("X1", status)
        assert 'class="ic"' in h and 'class="botao principal"' in h and "<h1>" in h
        assert "Duca" not in h and "duca" not in h and "serif" not in h.replace("sans-serif", "")
        for quente in ("#C9B79C", "#EFE3D0", "#3A2E24", "#8B6B4A", "#7A5C3E", "999px"):
            assert quente not in h
        assert "border-radius:4px" in h and "#0B6B57" in h


def test_500_mostra_codigo_para_o_suporte_e_botao_tentar_de_novo():
    h = error_page("AB12CD34", 500)
    assert "Eita! Nosso servidor tropeçou no próprio cabo." in h and "Código: AB12CD34" in h
    assert "Informe este código ao suporte." in h and "Tentar novamente" in h and "location.reload()" in h


def test_403_usa_o_motivo_escapado():
    h = error_page("X1", 403, "Sem acesso <script>x</script>")
    assert "Sem acesso &lt;script&gt;x&lt;/script&gt;" in h and "<script>x</script>" not in h
    assert "convidados VIP" in h


def test_502_503_504_429_tem_copy_proprio():
    assert "ponte caiu" in error_page("X1", 502)
    assert "lâmpada" in error_page("X1", 503)
    assert "demorou demais" in error_page("X1", 504)
    assert "Calma, rápido demais" in error_page("X1", 429)


def test_4xx_sem_copy_proprio_nao_fala_em_servidor():
    h = error_page("X1", 405)
    assert "Erro 405" in h and "tropeçou" not in h


def test_502_503_504_recarregam_sozinhas_ate_o_sistema_voltar():
    for status in (502, 503, 504):
        h = error_page("-", status)
        assert "Recarregando automaticamente" in h and "location.reload()" in h
        assert "Tentar novamente" in h
    # Erro que não se resolve esperando não fica recarregando a tela da pessoa.
    for status in (400, 403, 404, 429, 500):
        assert "Recarregando automaticamente" not in error_page("-", status)


def test_pagina_estatica_do_proxy_e_a_mesma_do_app_sem_codigo():
    # deploy/erro/*.html é o que o proxy serve com o app fora do ar: gerada daqui, sem deriva.
    for status in (502, 503, 504):
        estatica = (RAIZ / "deploy" / "erro" / f"{status}.html").read_text(encoding="utf-8")
        assert estatica == error_page("-", status)
        assert "http://" not in estatica and "https://" not in estatica  # autossuficiente, sem CDN


def test_nginx_do_proxy_liga_a_pagina_de_falha_sem_interceptar_erro_do_app():
    conf = (RAIZ / "deploy" / "erro" / "nginx.conf").read_text(encoding="utf-8")
    for status in (502, 503, 504):
        assert f"error_page {status} /erro/{status}.html;" in conf
    assert "proxy_intercept_errors off;" in conf
    assert "proxy_pass $mooduo_app;" in conf and "resolver 127.0.0.11" in conf


def test_segue_o_tema_escolhido_pela_pessoa():
    assert '<html lang="pt-BR" data-theme="dark">' in error_page("X1", 404, tema="dark")
    assert '<html lang="pt-BR" data-theme="light">' in error_page("X1", 404, tema="light")
    # "system" (ou sem escolha) não força tema: vale o do sistema operacional
    assert 'lang="pt-BR" data-theme' not in error_page("X1", 404, tema="system")
    assert 'lang="pt-BR" data-theme' not in error_page("X1", 404)
