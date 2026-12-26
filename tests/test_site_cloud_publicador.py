"""Testes do publicador Cloud: layout aprovado e dados exclusivamente sintéticos."""
import copy
import json
from datetime import date

import pytest

from mooduo.addons.mooduo_institucional.blocos_site import validar_blocos
from mooduo.addons.mooduo_institucional.modelos_site import pagina_do_modelo
from mooduo.site_publico import cloud_conteudo as cloud, cloud_publicador as P, paginas


def _baseline():
    pags = []
    for rota in ("/", "/privacidade", "/termos"):
        p = pagina_do_modelo("completo", rota)
        pags.append({**p, "blocos": validar_blocos(p["blocos"])})
    docs = {t: {"texto": "Documento sintético", "numero": 1, "vigente_de": date(2026, 1, 1)}
            for t in ("privacidade", "termos")}
    return paginas.DadosSite(
        empresa={"razao_social": "Exemplo", "nome_fantasia": "Antigo", "cnpj": "11222333000181"},
        dados={"email_publico": "antigo@example.invalid", "whatsapp": "69911111111"},
        ramos=[], planos=[{"nome": "Antigo", "preco_mensal_txt": "R$ 777,77"}], documentos=docs,
        paginas=pags, aceite="Versão fictícia",
    )


def _pub():
    return {"schema_version": 1, "revision": 1, "published_at": "2026-12-26T12:00:00+00:00",
            "document": {
                "empresa": {"razao_social": "Empresa fictícia", "nome_fantasia": "Nome de teste",
                            "cnpj": "11222333000181", "descricao": "Texto sintético", "endereco": "Rua Exemplo"},
                "contatos": [{"tipo": "email", "label": "Comercial", "valor": "novo@example.invalid"}],
                "planos": [{"slug": "exemplo", "nome": "Plano Cloud", "descricao": "Descrição fictícia",
                            "preco_centavos": 125090, "periodicidade": "anual", "modulos": ["Estoque"]}],
                "condicoes": [], "representantes": [], "secoes": [], "blog": [], "treinamentos": [],
                "suporte": {"titulo": "Atendimento", "texto": "", "email": "", "telefone": ""}}}


def test_overlay_nao_muda_layout_legal_nem_reusa_preco_contato():
    base = _baseline()
    original = copy.deepcopy(base)
    resultado = P.aplicar_publicacao(base, _pub())
    assert base == original
    assert all(p in resultado.paginas for p in original.paginas) and resultado.tema == original.tema
    assert resultado.documentos == original.documentos and resultado.imagens == original.imagens
    assert resultado.dados["email_publico"] == "novo@example.invalid"
    assert not resultado.dados["whatsapp"]
    assert resultado.planos[0]["preco_publicado_txt"] == "R$ 1.250,90"
    card = paginas._cards_planos(resultado.planos)
    assert "por ano" in card and "por mês" not in card and "777,77" not in card
    assert "Rua Exemplo" in "".join(paginas._itens_contato(resultado))


def test_cnpj_nao_pode_mudar_titular_legal():
    doc = _pub()
    doc["document"]["empresa"]["cnpj"] = ""
    with pytest.raises(cloud.CloudSiteErro):
        P.aplicar_publicacao(_baseline(), doc)


def test_publicacao_atomica_preserva_anterior(tmp_path):
    base = _baseline()
    tag = '"' + "a" * 64 + '"'
    assert P.publicar_cloud(base, tmp_path, buscar=lambda **_: (_pub(), tag)) == 1
    pointer = (tmp_path / "atual").read_text()
    pasta = tmp_path / pointer
    assert pointer == "1"
    assert (pasta / "index.html").is_file()
    assert json.loads((pasta / "aceite.json").read_bytes())["trial_consent"]["privacy"]
    assert P.publicar_cloud(base, tmp_path, buscar=lambda **kw: (None, kw["etag"])) == 1
    novo = _pub()
    novo["revision"] = 2
    novo["document"]["contatos"] = []
    with pytest.raises(cloud.CloudSiteErro):
        P.publicar_cloud(base, tmp_path, buscar=lambda **_: (novo, '"' + "b" * 64 + '"'))
    assert (tmp_path / "atual").read_text() == "1"
    assert not (tmp_path / "2").exists()
    novo = _pub()
    novo["revision"] = 2
    assert P.publicar_cloud(base, tmp_path, buscar=lambda **_: (novo, '"' + "b" * 64 + '"')) == 2
    assert (tmp_path / "atual").read_text() == "2" and pasta.exists()


def test_nao_aplica_publicacao_mais_antiga_ou_manifeste_corrompido(tmp_path):
    base = _baseline()
    tag = '"' + "a" * 64 + '"'
    P.publicar_cloud(base, tmp_path, buscar=lambda **_: (_pub(), tag))
    with pytest.raises(cloud.CloudSiteErro):
        P.publicar_cloud(base, tmp_path, buscar=lambda **_: (_pub(), '"' + "b" * 64 + '"'))
    (tmp_path / "1" / "index.html").write_text("arquivo adulterado")
    with pytest.raises(cloud.CloudSiteErro):
        P.publicar_cloud(base, tmp_path, buscar=lambda **kw: (None, kw["etag"]))
    assert (tmp_path / "atual").read_text() == "1"
