"""Intenções e certificados sintéticos; não emite nem autoriza NF-e."""
import hashlib
from uuid import uuid4

import pytest
from lxml import etree
from psycopg.errors import CheckViolation, UniqueViolation

from mooduo import clock
from mooduo.addons.mooduo_entrada import promocoes_brinde_conciliacao as C
from mooduo.addons.mooduo_entrada import promocoes_brinde_intencao as I
from mooduo.addons.mooduo_fiscal_br.emissor.nfe import builder as B
from tests.test_fiscal_nfe import assinador as assinador
from tests.test_promocoes_brinde_admissao import _admin, _admitir, _estoque, _preparar_admissao
from tests.test_promocoes_brinde_conciliacao import _fixture


@pytest.mark.parametrize("ambiente", [1, 2])
def test_identidade_antes_da_comunicacao(assinador, ambiente):
    uso, reg, kw = _fixture(assinador, ambiente=ambiente)
    bruto = reg["xml_assinado"].encode()
    dados = I.identidade(uso, bruto, certificado_der=assinador.certificado_der, **kw)
    assert dados["chave"] == reg["chave"]
    assert dados["ambiente"] == ambiente and dados["ponto_id"] == "ponto-teste"
    assert dados["snapshot_sha256"] == C._vinculo(uso)
    assert dados["xml_sha256"] == hashlib.sha256(bruto).hexdigest()
    assert dados["certificado_sha256"] == hashlib.sha256(assinador.certificado_der).hexdigest()
    assert "protocolo" not in dados and "autorizada" not in dados
    # Bytes de uma mesma árvore ainda são uma intenção distinta.
    outra = I.identidade(uso, bruto + b"\n", certificado_der=assinador.certificado_der, **kw)
    assert outra["xml_sha256"] != dados["xml_sha256"]


@pytest.mark.parametrize("mutacao,erro", [
    ("ficticio", "de prévia"), ("pagamento", "pag diverge"), ("vinculo", "infAdic diverge"),
])
def test_nao_prepara_remessa_divergente(assinador, mutacao, erro):
    def alterar(nf):
        if mutacao == "ficticio":
            nf.serie, nf.numero, nf.codigo_numerico = 999, 1, 12345678
        elif mutacao == "pagamento":
            from decimal import Decimal
            nf.pagamentos = [B.Pagamento("01", Decimal("24.62"))]
        else:
            nf.informacao_complementar = "SEM VINCULO"
    uso, reg, kw = _fixture(assinador, alteracao=alterar)
    with pytest.raises(ValueError, match=erro):
        I.identidade(uso, reg["xml_assinado"].encode(), certificado_der=assinador.certificado_der, **kw)


def test_nao_aceita_certificado_arbitrario_ou_xml_alterado(assinador):
    uso, reg, kw = _fixture(assinador)
    with pytest.raises(ValueError, match="Certificado fiscal"):
        I.identidade(uso, reg["xml_assinado"].encode(), certificado_der=b"outro", **kw)
    raiz = etree.fromstring(reg["xml_assinado"].encode())
    raiz.find(f".//{C.NFE}cProd").text = "ALTERADO"
    with pytest.raises(ValueError, match="Assinatura"):
        I.identidade(uso, etree.tostring(raiz), certificado_der=assinador.certificado_der, **kw)


def test_intencao_uma_por_uso_eventos_sem_autorizacao(make_env):
    # Só metadados de teste para exercitar constraints; sem alocar numeração
    # ou criar fiscal_emitido, e sem representar uma autorização verdadeira.
    with make_env("A") as env:
        ponto, produto, _, itens, ctx, plano, prova = _preparar_admissao(env)
        _estoque(env, ponto, produto)
        uso = _admitir(env, uuid4().hex, itens, ctx, plano, ponto, prova=prova)
        admin = _admin(env)
        admin.apply_db_context()
        emissao = clock.now()
        cnpj = env.conn.execute("SELECT cnpj FROM core_company WHERE id=%s", (env.company_id,)).fetchone()[0]
        chave = B.chave_acesso("RO", emissao, cnpj, 55, 1, 155, 1, 87654321)
        vals = (env.company_id, uso["id"], ponto, 2, cnpj, 1, 155, chave, emissao,
                "fixture", C._vinculo(uso), "a" * 64, "b" * 64, admin.user_id)
        sql = ("INSERT INTO estoque_brinde_intencao_emissao(company_id,uso_id,ponto_id,ambiente,emitente_cnpj,"
               "serie,numero,chave,emissao,pacote_xsd,snapshot_sha256,xml_sha256,certificado_sha256,autor_id) "
               "VALUES(" + ",".join(["%s"] * len(vals)) + ")")
        env.conn.execute(sql, vals)
        with pytest.raises(UniqueViolation), env.conn.transaction():
            env.conn.execute(sql, vals)
        evento = "INSERT INTO estoque_brinde_intencao_evento(company_id,uso_id,acao,autor_id) VALUES(%s,%s,%s,%s)"
        def evento_sql(acao):
            env.conn.execute(evento, (env.company_id, uso["id"], acao, admin.user_id))
        with pytest.raises(CheckViolation), env.conn.transaction():
            evento_sql("retorno_desconhecido")
        evento_sql("envio_iniciado")
        evento_sql("retorno_desconhecido")
        with pytest.raises(UniqueViolation), env.conn.transaction():
            evento_sql("envio_iniciado")
        with pytest.raises(CheckViolation), env.conn.transaction():
            evento_sql("autorizada")
        # RLS sem política UPDATE/DELETE: linhas são imutáveis mesmo para admin.
        env.conn.execute("UPDATE estoque_brinde_intencao_emissao SET xml_sha256=%s WHERE uso_id=%s",
                         ("c" * 64, uso["id"]))
        assert env.conn.execute("SELECT xml_sha256 FROM estoque_brinde_intencao_emissao WHERE uso_id=%s",
                                (uso["id"],)).fetchone()[0] == "a" * 64
        env.conn.execute("DELETE FROM estoque_brinde_intencao_evento WHERE uso_id=%s", (uso["id"],))
        assert env.conn.execute("SELECT count(*) FROM estoque_brinde_intencao_evento WHERE uso_id=%s",
                                (uso["id"],)).fetchone()[0] == 2
        assert env.conn.execute("SELECT estado FROM catalogo_promocao_uso WHERE id=%s",
                                (uso["id"],)).fetchone()[0] == "reservado"
        assert env.conn.execute("SELECT count(*) FROM estoque_promocao_brinde WHERE uso_id=%s",
                                (uso["id"],)).fetchone()[0] == 1
