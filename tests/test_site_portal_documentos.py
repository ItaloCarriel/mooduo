"""Documentos explicitamente publicados: titularidade, empresa, site e estado."""
from __future__ import annotations

import uuid
from decimal import Decimal
from types import SimpleNamespace

import pytest

from mooduo.addons.mooduo_website import portal_documentos as P
from mooduo.addons.mooduo_website.servico import criar_site, site_da_empresa


def _parceiro(env, *, fornecedor=False, shared=False):
    return env["core.parceiro"].create({
        "company_id": None if shared else env.company_id, "nome": uuid.uuid4().hex,
        "email": "mesmo@example.invalid", "eh_fornecedor": fornecedor,
    }).id


def _pedido(env, tabela, pid, estado):
    assert tabela in ("venda_pedido", "compra_pedido")
    ident = uuid.uuid4()
    env.conn.execute(
        f"INSERT INTO {tabela}(id,company_id,parceiro_id,estado,nome) VALUES (%s,%s,%s,%s,%s)",
        (ident, env.company_id, pid, estado, ("PED-" + ident.hex[:8])),
    )
    return ident


def test_documentos_exigem_dono_site_empresa_e_publicacao(make_env):
    with make_env("A", allowed="AB") as env:
        site = site_da_empresa(env) or criar_site(env)
        cliente, outro = _parceiro(env), _parceiro(env)
        pedido = _pedido(env, "venda_pedido", cliente, "confirmado")
        assert P.listar(env, site, cliente) == []
        with pytest.raises(P.DocumentoPortalErro):
            P.publicar(env, site, outro, "venda", pedido)
        with pytest.raises(P.DocumentoPortalErro):
            P.publicar(env, site, cliente, "cotacao", pedido)
        ref = P.publicar(env, site, cliente, "venda", pedido)
        assert uuid.UUID(ref).version == 4 and ref != str(pedido)
        assert ref == P.publicar(env, site, cliente, "venda", pedido)
        ficha = P.detalhar(env, site, cliente, ref)
        assert ficha == P.listar(env, site, cliente)[0]
        assert set(ficha) == {"referencia", "tipo", "categoria", "titulo", "numero", "data", "estado", "total"}
        assert str(pedido) not in str(ficha)
        assert P.detalhar(env, site, outro, ref) is None
        assert P.detalhar(env, site, cliente, pedido) is None
        site_falso = SimpleNamespace(id=uuid.uuid4(), company_id=env.company_id)
        assert P.detalhar(env, site_falso, cliente, ref) is None
        assert not P.revogar(env, site_falso, ref)
        with make_env("B", allowed="AB") as outra:
            assert P.detalhar(outra, site, cliente, ref) is None
            assert not P.revogar(outra, site, ref)
        env.conn.execute("UPDATE venda_pedido SET parceiro_id=%s WHERE id=%s", (outro, pedido))
        assert P.detalhar(env, site, cliente, ref) is None
        assert P.detalhar(env, site, outro, ref) is None
        assert P.revogar(env, site, ref)
        assert not P.revogar(env, site, ref)


def test_estados_e_fornecedor_explicito_e_campos_publicos(make_env, monkeypatch):
    with make_env("A") as env:
        site = site_da_empresa(env) or criar_site(env)
        cliente, fornecedor = _parceiro(env), _parceiro(env, fornecedor=True)
        rascunho = _pedido(env, "venda_pedido", cliente, "rascunho")
        compra = _pedido(env, "compra_pedido", fornecedor, "confirmado")
        with pytest.raises(P.DocumentoPortalErro):
            P.publicar(env, site, cliente, "venda", rascunho)
        cotacao = P.publicar(env, site, cliente, "cotacao", rascunho)
        assert P.detalhar(env, site, cliente, cotacao)["tipo"] == "cotacao"
        with pytest.raises(P.DocumentoPortalErro):
            P.publicar(env, site, fornecedor, "compra", compra)
        ref_compra = P.publicar(env, site, fornecedor, "compra", compra, fornecedor_autorizado=True)
        assert P.detalhar(env, site, fornecedor, ref_compra) is not None
        env.conn.execute("UPDATE core_parceiro SET eh_fornecedor=false WHERE id=%s", (fornecedor,))
        assert P.detalhar(env, site, fornecedor, ref_compra) is None

        fatura = uuid.uuid4()
        env.conn.execute("""
            INSERT INTO fin_movimento(id,company_id,parceiro_id,nome,tipo,estado,valor_total,narracao)
            VALUES (%s,%s,%s,%s,'venda','rascunho',19.99,'nota interna sigilosa')
        """, (fatura, env.company_id, cliente, "FAT-" + fatura.hex[:8]))
        with pytest.raises(P.DocumentoPortalErro):
            P.publicar(env, site, cliente, "fatura", fatura)
        env.conn.execute("UPDATE fin_movimento SET estado='lancado' WHERE id=%s", (fatura,))
        ref = P.publicar(env, site, cliente, "fatura", fatura)
        ficha = P.detalhar(env, site, cliente, ref)
        assert ficha["total"] == Decimal("19.99") and "sigilosa" not in str(ficha)
        env.conn.execute("UPDATE fin_movimento SET estornado=true WHERE id=%s", (fatura,))
        assert P.detalhar(env, site, cliente, ref) is None
        monkeypatch.setattr(P, "instalados", lambda conn: set())
        assert P.listar(env, site, cliente) == []
        assert P.detalhar(env, site, cliente, cotacao) is None

def test_ordem_aparece_apenas_quando_publicada_e_servicos_ligados(make_env, monkeypatch):
    with make_env("A") as env:
        site = site_da_empresa(env) or criar_site(env)
        cliente = _parceiro(env)
        ordem = uuid.uuid4()
        env.conn.execute("""
            INSERT INTO svc_ordem(id,company_id,parceiro_id,nome,laudo)
            VALUES (%s,%s,%s,%s,'laudo reservado')
        """, (ordem, env.company_id, cliente, "OS-" + ordem.hex[:8]))
        monkeypatch.setattr(P.segmentos, "estado", lambda conn, empresa: {"mooduo_service": True})
        assert P.listar(env, site, cliente) == []
        ref = P.publicar(env, site, cliente, "ordem", ordem)
        assert "laudo reservado" not in str(P.detalhar(env, site, cliente, ref))
        monkeypatch.setattr(P.segmentos, "estado", lambda conn, empresa: {"mooduo_service": False})
        assert P.listar(env, site, cliente) == []
        assert P.detalhar(env, site, cliente, ref) is None
