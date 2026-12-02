"""Páginas de erro da Duca: textos por status, código do erro e escape do motivo. Não precisa de banco."""

from mooduo.web.paginas_erro import error_page


def test_404_tem_titulo_da_duca_e_sem_codigo_quando_nao_ha_requisicao():
    h = error_page("-", 404)
    assert "Ops! Essa página deu um “duo” e sumiu." in h and "Página não encontrada" in h
    assert "Código:" not in h and 'href="/"' in h and 'id="fuga"' in h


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
    assert "cochilou de vez" in error_page("X1", 504)
    assert "Calma, rápido demais" in error_page("X1", 429)


def test_4xx_sem_copy_proprio_nao_fala_em_servidor():
    h = error_page("X1", 405)
    assert "Erro 405" in h and "tropeçou" not in h


def test_segue_o_tema_escolhido_pela_pessoa():
    assert '<html lang="pt-BR" data-theme="dark">' in error_page("X1", 404, tema="dark")
    assert '<html lang="pt-BR" data-theme="light">' in error_page("X1", 404, tema="light")
    # "system" (ou sem escolha) não força tema: vale o do sistema operacional
    assert 'lang="pt-BR" data-theme' not in error_page("X1", 404, tema="system")
    assert 'lang="pt-BR" data-theme' not in error_page("X1", 404)
