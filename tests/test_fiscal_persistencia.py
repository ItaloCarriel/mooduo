"""Emissor fiscal, fase 2b: persistência no banco (idempotência por chave, rastro de tentativas/eventos, RLS)
e emissão de ponta a ponta usando o repositório do banco com a SEFAZ simulada."""

from __future__ import annotations

import pytest
from lxml import etree

from mooduo.addons.mooduo_fiscal_br.emissor.nfe import transmitter as T
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import xsd
from mooduo.addons.mooduo_fiscal_emissor.repositorio import RepositorioBanco
from mooduo.orm import Filter

from .test_fiscal_nfe import HOJE, assinador, nota, resposta_soap, lote, sefaz  # noqa: F401

CHAVE = "11261112345678000195550010000000011123456783"


def test_gravar_buscar_e_nao_rebaixar(make_env):
    with make_env("A") as env:
        repo = RepositorioBanco(env)
        assert repo.buscar(CHAVE) is None
        repo.gravar(CHAVE, situacao="assinada", ambiente=2, modelo=55, xml_assinado=b"<NFe/>")
        repo.gravar(CHAVE, situacao="autorizada", cstat=100, motivo="Autorizado", protocolo="1", xml_autorizado=b"<nfeProc/>")
        repo.gravar(CHAVE, situacao="assinada", xml_assinado=b"")             # não rebaixa nem apaga XML
        r = repo.buscar(CHAVE)
        assert r["situacao"] == "autorizada" and r["xml_autorizado"] == b"<nfeProc/>" and r["xml_assinado"] == b"<NFe/>"
        assert env["fiscal.emitido"].search_count(Filter.eq("chave", CHAVE)) == 1     # uma linha por chave


def test_tentativas_e_eventos(make_env):
    with make_env("A") as env:
        repo = RepositorioBanco(env)
        repo.registrar_tentativa(CHAVE, "autorizacao", cstat=104, motivo="Lote processado", http=2)
        repo.registrar_evento(CHAVE, "110111", cstat=135, motivo="Evento registrado", protocolo="9", xml=b"<env/>")
        t = env["fiscal.tentativa"].search(Filter.eq("chave", CHAVE))
        assert len(t) == 1 and dict(t._records[0])["http"] == 2
        assert len(env["fiscal.evento"].search(Filter.eq("chave", CHAVE))) == 1


def test_documentos_isolados_por_empresa(make_env):
    with make_env("A", allowed="AB", rollback=False) as env:
        RepositorioBanco(env).gravar("1" * 44 + "", situacao="assinada", ambiente=2)
    with make_env("B") as env_b:
        assert RepositorioBanco(env_b).buscar("1" * 44) is None                    # RLS: B não enxerga a nota de A
    with make_env("A", rollback=False) as env:
        env.conn.execute("DELETE FROM fiscal_emitido WHERE chave = %s", ("1" * 44,))


def test_emissao_ponta_a_ponta_com_repositorio_do_banco(make_env, assinador):
    xsd._schema.cache_clear()
    if xsd.faltando("nfe"):
        pytest.skip("XSD oficiais não instalados")
    soap, chamadas = sefaz(lambda s, ch: resposta_soap(lote(ch)))
    with make_env("A") as env:
        repo = RepositorioBanco(env)
        r1 = T.emitir(nota(), assinador, soap, repo, em=HOJE)
        r2 = T.emitir(nota(), assinador, soap, repo, em=HOJE)                     # idempotente: nada novo na rede
        assert chamadas == ["autorizacao"] and r1.chave == r2.chave and r2.adotado_da_consulta
        guardado = repo.buscar(r1.chave)
        assert guardado["situacao"] == "autorizada" and etree.fromstring(guardado["xml_autorizado"]) is not None
        assert env["fiscal.tentativa"].search_count(Filter.eq("chave", r1.chave)) == 1
