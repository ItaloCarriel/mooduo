"""Prévia impressa de NF-e, CT-e e MDF-e: sai com os dados da tela, em PDF, e não grava nem transmite nada.

Sem SEFAZ: a prévia só monta o documento (``montar_*``) e o apresenta. Os fixtures de cenário vêm dos testes de
fatura, frete e fiscal."""

from __future__ import annotations

import pytest

from mooduo.addons.mooduo_frete import servico as FR
from mooduo.orm import Filter
from mooduo.web import previa_fiscal as P

from .test_fiscal_faturamento import _fatura
from .test_frete import CH_NFE, _ficha_pronta, preparar as preparar_viagem


def _emitidos(env) -> int:
    return env["fiscal.emitido"].search_count(Filter.TRUE)


def test_previa_nfe_da_fatura_mostra_os_dados_e_nao_grava(make_env):
    with make_env("A") as env:
        _ped, fat = _fatura(env)
        antes = _emitidos(env)
        nota = P.nota_da_fatura(env, fat.id)
        assert nota.numero == 1                                   # o número que a emissão usaria, sem reservar
        html = P.html_previa(env, "nfe", nota)
        assert "Prévia NF-e" in html and "PRÉVIA, sem valor fiscal" in html
        assert "Notebook" in html and "Cliente SA" in html and "R$ 100,00" in html
        assert 'class="r-sheet' in html and "--r-primary:#0b6b57" in html   # layout de documento da empresa
        pdf = P.pdf_previa(env, "nfe", nota)
        assert pdf.startswith(b"%PDF")
        assert _emitidos(env) == antes
        assert not env["fiscal.emitido"].search(Filter.eq("origem_id", str(fat.id)), limit=1)


def test_previa_cte_da_ficha_mostra_as_partes_e_a_nfe(make_env):
    with make_env("A") as env:
        _fat, ficha = _ficha_pronta(env)
        antes = _emitidos(env)
        html = P.html_previa(env, "cte", P.nota_da_ficha(env, ficha.id))
        assert "Prévia CT-e" in html and "Destinatario AC" in html and CH_NFE in html
        assert P.pdf_previa(env, "cte", P.nota_da_ficha(env, ficha.id)).startswith(b"%PDF")
        assert env["frete.conhecimento"].browse([ficha.id]).estado == "rascunho"
        assert _emitidos(env) == antes


def test_previa_mdfe_da_viagem_mostra_veiculo_condutor_e_documentos(make_env):
    with make_env("A") as env:
        viagem, _tracao = preparar_viagem(env)
        antes = _emitidos(env)
        nota = P.nota_da_viagem(env, viagem.id)
        html = P.html_previa(env, "mdfe", nota)
        assert "Prévia MDF-e" in html and "ABC1D23" in html and "JOÃO DA SILVA" in html.upper() and CH_NFE in html
        assert P.pdf_previa(env, "mdfe", nota).startswith(b"%PDF")
        assert env["frete.viagem"].browse([viagem.id]).estado == "rascunho"
        assert _emitidos(env) == antes


def test_previa_com_dado_faltando_explica_e_nao_monta(make_env):
    with make_env("A") as env:
        viagem, _tracao = preparar_viagem(env, com_docs=False)
        with pytest.raises(FR.FreteErro, match="documento transportado"):
            P.nota_da_viagem(env, viagem.id)
        assert env["frete.viagem"].browse([viagem.id]).estado == "rascunho"


def test_nome_do_pdf_leva_o_documento_e_o_numero():
    assert P.nome_pdf("nfe", 12) == "previa-nfe-12.pdf"
    assert P.TITULOS == {"nfe": "NF-e", "cte": "CT-e", "mdfe": "MDF-e"}


def test_previa_aparece_na_fatura_de_venda_mesmo_sem_habilitacao_nfe(make_env):
    """Fatura de venda: a prévia está no menu mesmo com a empresa ainda não habilitada para emitir NF-e."""
    import mooduo.web.app  # noqa: F401  (carrega o app antes: fatura_web importa o router)
    from mooduo.web.fatura_web import botoes_movimento

    with make_env("A") as env:
        _ped, fat = _fatura(env)
        rotulos = {b["label"]: b for b in botoes_movimento(env["fin.movimento"].browse([fat.id]))}
        assert "Emitir NF-e" not in rotulos
        assert rotulos["Imprimir prévia"]["url"] == f"/financeiro/movimentos/{fat.id}/previa-nfe.pdf"
        env.conn.execute("UPDATE core_company SET fiscal_emite_nfe = true WHERE id=%s", (env.company_id,))
        rotulos = {b["label"]: b for b in botoes_movimento(env["fin.movimento"].browse([fat.id]))}
        assert "Emitir NF-e" in rotulos and "Imprimir prévia" in rotulos
