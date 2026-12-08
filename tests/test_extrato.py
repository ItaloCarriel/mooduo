"""Extrato importado de OFX/CSV e conciliação com a parcela em aberto, no critério do Odoo."""

from __future__ import annotations

from datetime import date
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_fatura import conciliacao as C
from mooduo.addons.mooduo_fatura import servico as F
from mooduo.addons.mooduo_fatura.extrato_arquivo import ler
from mooduo.orm import Filter
from tests.test_entrada import _produto


def _ofx(*linhas: str, conta: str = "12345") -> bytes:
    corpo = "\n".join(linhas)
    return f"""OFXHEADER:100
<OFX><STMTRS>
<BANKACCTFROM><ACCTID>{conta}</ACCTID></BANKACCTFROM>
<LEDGERBAL><BALAMT>1000.00</BALAMT></LEDGERBAL>
<BANKTRANLIST>
{corpo}
</BANKTRANLIST>
</STMTRS></OFX>
""".encode()


def _trn(fitid, valor, memo, quando="20261125") -> str:
    return f"<STMTTRN><TRNTYPE>OTHER\n<DTPOSTED>{quando}\n<TRNAMT>{valor}\n<FITID>{fitid}\n<MEMO>{memo}\n</STMTTRN>"


def _conta(env):
    from mooduo.addons.mooduo_studio import regras_conta_bancaria as R

    banco = env["fin.banco"].create({"codigo": "756", "nome": "Sicoob"})
    cb = env["fin.conta_bancaria"].create({"banco_id": banco.id, "agencia": "3001", "numero_conta": "12345",
                                            "digito": "6", "tipo_conta": "corrente"})
    R._sincronizar(env)
    R.preencher_existentes(env)
    cb = env["fin.conta_bancaria"].browse([cb.id])
    env["fin.diario"].create({"tipo": "banco", "codigo": "SIC", "nome": "Banco Sicoob", "conta_bancaria_id": cb.id})
    return cb


def _venda(env, nome, valor, codigo):
    cli = env["core.parceiro"].create({"nome": nome, "tipo_pessoa": "fisica", "eh_cliente": True})
    prod = _produto(env, codigo, valor_compra=D("1"))
    ped = env["venda.pedido"].create({"parceiro_id": cli.id, "item_ids": [("create", {
        "produto_id": prod.id, "descricao": "Item", "quantidade": D("1"), "preco_unitario": valor})]})
    return F.lancar(env, F.faturar_venda(env, F.confirmar_venda(env, ped)))


def test_ofx_guarda_o_sinal_e_o_fitid():
    fmt, cab, linhas = ler("banco.ofx", _ofx(_trn("FIT1", "150.00", "PIX PADARIA"), _trn("FIT2", "-3.50", "TARIFA")))
    assert fmt == "ofx" and cab["saldo_final"] == D("1000.00") and cab["conta_arquivo"] == "12345"
    assert linhas[0]["identificador"] == "FIT1" and linhas[0]["tipo"] == "credito" and linhas[0]["valor"] == D("150.00")
    assert linhas[0]["data"] == date(2026, 11, 25)
    assert linhas[1]["tipo"] == "debito" and linhas[1]["valor"] == D("3.50")


def test_csv_separa_debito_e_credito_e_aceita_valor_brasileiro():
    texto = "data;historico;debito;credito\n25/11/2026;Pix recebido;;1.234,56\n25/11/2026;Tarifa;3,50;\n"
    fmt, _cab, linhas = ler("extrato.csv", texto.encode())
    assert fmt == "csv"
    assert linhas[0]["tipo"] == "credito" and linhas[0]["valor"] == D("1234.56")
    assert linhas[1]["tipo"] == "debito" and linhas[1]["valor"] == D("3.50")
    de_novo = ler("extrato.csv", texto.encode())[2]
    assert de_novo[0]["identificador"] == linhas[0]["identificador"]


def test_reimportar_o_mesmo_ofx_nao_cria_outro_extrato(make_env):
    with make_env("A") as env:
        cb = _conta(env)
        arq = _ofx(_trn("FIT9", "10.00", "TED"))
        extrato, repetidas = C.importar(env, cb.id, "novembro.ofx", arq)
        assert repetidas == 0
        assert env["fin.extrato_bancario"].search_count(Filter.eq("extrato_id", extrato.id)) == 1
        with pytest.raises(C.ExtratoErro, match="já foi importado"):
            C.importar(env, cb.id, "novembro.ofx", arq)


def test_conciliar_sozinho_quando_o_valor_e_o_parceiro_batem(make_env):
    with make_env("A") as env:
        cb = _conta(env)
        fat = _venda(env, "Padaria Central", D("150"), "EXT-1")
        arq = _ofx(_trn("PIX1", "150.00", "PIX PADARIA CENTRAL"), _trn("TAR1", "-3.50", "TARIFA PACOTE"))
        extrato, _r = C.importar(env, cb.id, "nov.ofx", arq)
        feitas = C.conciliar_sugestoes(env, extrato)
        assert feitas == 1
        linhas = list(env["fin.extrato_bancario"].search(Filter.eq("extrato_id", extrato.id), order="valor desc"))
        assert linhas[0].conciliado and linhas[0].parceiro_id
        assert not linhas[1].conciliado
        parcela = env["fin.parcela"].search(Filter.eq("movimento_id", fat.id), limit=1)
        assert list(parcela)[0].situacao == "paga"
        assert env["fin.extrato"].browse([extrato.id]).estado == "aberto"


def test_dois_valores_iguais_nao_baixam_sozinhos(make_env):
    with make_env("A") as env:
        cb = _conta(env)
        uma = _venda(env, "Cliente Um", D("80"), "EXT-2")
        outra = _venda(env, "Cliente Dois", D("80"), "EXT-3")
        extrato, _r = C.importar(env, cb.id, "dois.ofx", _ofx(_trn("TED1", "80.00", "TED RECEBIDA")))
        assert C.conciliar_sugestoes(env, extrato) == 0
        item = C.ficha(env, extrato)[0]
        assert len(item["sugestoes"]) == 2 and not item["automatica"]
        alvo = next(s for s in item["sugestoes"] if s["movimento"].id == uma.id)
        C.conciliar_linha(env, extrato, item["linha"].id, alvo["parcela"].id)
        assert list(env["fin.parcela"].search(Filter.eq("movimento_id", uma.id), limit=1))[0].situacao == "paga"
        assert list(env["fin.parcela"].search(Filter.eq("movimento_id", outra.id), limit=1))[0].situacao == "aberta"
        assert env["fin.extrato"].browse([extrato.id]).estado == "conciliado"


@pytest.fixture(scope="module")
def web():
    from mooduo.web.app import app

    with TestClient(app) as c:
        yield c


def test_a_tela_de_extrato_abre_e_recusa_arquivo_vazio(web):
    web.post("/login", data={"login": "ana", "senha": "mooduo"})
    lista = web.get("/financeiro/extratos-bancarios")
    assert lista.status_code == 200 and "Importar extrato" in lista.text
    form = web.get("/financeiro/extratos-bancarios/novo")
    assert form.status_code == 200 and "Conta bancária" in form.text and 'name="arquivo"' in form.text
    vazio = web.post("/financeiro/extratos-bancarios/novo", data={"conta_bancaria_id": ""})
    assert vazio.status_code == 200 and "Escolha a conta bancária" in vazio.text
    conciliadas = web.get("/financeiro/conciliacoes")
    assert conciliadas.status_code == 200 and "Nenhuma conciliação confirmada" in conciliadas.text
