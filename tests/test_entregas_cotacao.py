"""Simulação de frete por transportadora instalável: interface comum (mooduo_entregas.cotacao) e o cliente do
Uber Direct com transporte simulado (nenhuma chamada real à Uber)."""

from __future__ import annotations

import io
import json
import urllib.error
from decimal import Decimal

import pytest

from mooduo.addons.mooduo_entrega_uber import cliente as uber_cliente
from mooduo.addons.mooduo_entregas import cotacao as COT


def _pedido() -> COT.PedidoCotacao:
    return COT.PedidoCotacao(
        origem=COT.Endereco(cep="76801-000", logradouro="Av. Calama", numero="1000",
                            cidade="Porto Velho", uf="RO"),
        destino=COT.Endereco(cep="76825-481", logradouro="Rua das Flores", numero="50",
                             bairro="Planalto", cidade="Porto Velho", uf="RO"),
        pacote=COT.Pacote(peso_kg=Decimal("2"), valor_declarado=Decimal("150.00")))


class _Resposta(io.BytesIO):
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _abrir_fake(respostas: list):
    """Transporte simulado: devolve as respostas na ordem e guarda as requisições."""
    pedidos = []

    def abrir(req, timeout=None):
        pedidos.append(req)
        r = respostas.pop(0)
        if isinstance(r, Exception):
            raise r
        return _Resposta(json.dumps(r).encode())

    abrir.pedidos = pedidos
    return abrir


# --------------------------------------------------------------------------- interface comum
class _CotadorFake:
    def __init__(self, codigo, *, configurado=True, opcoes=None, erro=None):
        self.codigo = codigo
        self.nome = codigo.title()
        self._configurado = configurado
        self._opcoes = opcoes or []
        self._erro = erro

    def configurado(self, env):
        return self._configurado

    def cotar(self, env, pedido):
        if self._erro:
            raise self._erro
        return self._opcoes


def test_simular_so_chama_instaladas_e_degrada_com_aviso(monkeypatch):
    fakes = [
        _CotadorFake("correios", opcoes=[COT.OpcaoFrete("correios", "SEDEX", Decimal("32.90"), "2 dias úteis")]),
        _CotadorFake("uber", configurado=False),
        _CotadorFake("99", erro=COT.CotacaoErro("Sem cobertura para este CEP.")),
    ]
    monkeypatch.setattr(COT, "cotadores", lambda env, instalados=None: fakes)
    resultados = COT.simular(env=None, pedido=_pedido())
    assert [(r.codigo, r.situacao) for r in resultados] == [
        ("correios", "ok"), ("uber", "sem_configuracao"), ("99", "erro")]
    assert resultados[0].opcoes[0].preco == Decimal("32.90")
    assert "ainda não dá para cotar" in resultados[1].mensagem
    assert resultados[2].mensagem == "Sem cobertura para este CEP."


def test_simular_erro_inesperado_vira_aviso_e_nao_derruba_as_outras(monkeypatch):
    fakes = [_CotadorFake("uber", erro=RuntimeError("boom")),
             _CotadorFake("correios", opcoes=[COT.OpcaoFrete("correios", "PAC", Decimal("18.50"))])]
    monkeypatch.setattr(COT, "cotadores", lambda env, instalados=None: fakes)
    resultados = COT.simular(env=None, pedido=_pedido())
    assert [r.situacao for r in resultados] == ["erro", "ok"]
    assert "boom" not in resultados[0].mensagem


def test_endereco_texto_e_cep_limpo():
    end = COT.Endereco(cep="76825-481", logradouro="Rua das Flores", numero="50", bairro="Planalto",
                       cidade="Porto Velho", uf="RO")
    assert end.cep_limpo == "76825481"
    assert end.texto() == "Rua das Flores, 50, Planalto, Porto Velho/RO, 76825481"


# --------------------------------------------------------------------------- Uber Direct
@pytest.fixture(autouse=True)
def _limpa_tokens():
    uber_cliente._TOKENS.clear()
    yield
    uber_cliente._TOKENS.clear()


def test_uber_cota_com_token_e_enderecos_estruturados():
    abrir = _abrir_fake([
        {"access_token": "tok-1", "expires_in": 2592000, "token_type": "Bearer"},
        {"kind": "delivery_quote", "id": "dqt_123", "fee": 1250, "currency": "brl",
         "duration": 44, "expires": "2026-12-11T23:00:00Z"},
    ])
    cliente = uber_cliente.Cliente("cust-1", "cli-1", "segredo", abrir=abrir)
    opcoes = cliente.cotar(_pedido())
    assert len(opcoes) == 1
    assert opcoes[0].preco == Decimal("12.50")
    assert opcoes[0].prazo == "cerca de 44 min"
    assert opcoes[0].referencia == "dqt_123"

    req_token, req_cotacao = abrir.pedidos
    assert req_token.full_url == "https://auth.uber.com/oauth/v2/token"
    assert b"scope=eats.deliveries" in req_token.data
    assert req_cotacao.full_url == "https://api.uber.com/v1/customers/cust-1/delivery_quotes"
    assert req_cotacao.headers["Authorization"] == "Bearer tok-1"
    corpo = json.loads(req_cotacao.data)
    destino = json.loads(corpo["dropoff_address"])
    assert destino == {"street_address": ["Rua das Flores, 50", ""], "city": "Porto Velho",
                       "state": "RO", "zip_code": "76825481", "country": "BR"}


def test_uber_reaproveita_o_token_entre_cotacoes():
    abrir = _abrir_fake([
        {"access_token": "tok-1", "expires_in": 2592000},
        {"fee": 900, "duration": 30},
        {"fee": 950, "duration": 32},
    ])
    cliente = uber_cliente.Cliente("cust-1", "cli-1", "segredo", abrir=abrir)
    cliente.cotar(_pedido())
    cliente.cotar(_pedido())
    assert len(abrir.pedidos) == 3          # 1 token + 2 cotações


def test_uber_renova_o_token_uma_vez_no_401():
    erro401 = urllib.error.HTTPError("https://api.uber.com", 401, "Unauthorized", {}, None)
    abrir = _abrir_fake([
        {"access_token": "tok-velho", "expires_in": 2592000},
        erro401,
        {"access_token": "tok-novo", "expires_in": 2592000},
        {"fee": 700, "duration": 25},
    ])
    cliente = uber_cliente.Cliente("cust-1", "cli-1", "segredo", abrir=abrir)
    opcoes = cliente.cotar(_pedido())
    assert opcoes[0].preco == Decimal("7.00")
    assert abrir.pedidos[-1].headers["Authorization"] == "Bearer tok-novo"


def test_uber_sem_conexao_vira_erro_do_operador():
    abrir = _abrir_fake([urllib.error.URLError("sem rede")])
    cliente = uber_cliente.Cliente("cust-1", "cli-1", "segredo", abrir=abrir)
    with pytest.raises(COT.CotacaoErro, match="Sem conexão com o Uber Direct"):
        cliente.cotar(_pedido())


# --------------------------------------------------------------------------- Correios
from mooduo.addons.mooduo_entrega_correios import cliente as correios_cliente  # noqa: E402


@pytest.fixture(autouse=True)
def _limpa_tokens_correios():
    correios_cliente._TOKENS.clear()
    yield
    correios_cliente._TOKENS.clear()


def test_correios_cota_preco_e_prazo_em_lote():
    abrir = _abrir_fake([
        {"token": "tok-correios"},
        [   # preço: SEDEX ok, PAC indisponível no trecho (206 parcial)
            {"coProduto": "03220", "nuRequisicao": "0001", "pcFinal": "32,90"},
            {"coProduto": "03298", "nuRequisicao": "0002",
             "txErro": "ERP-006: CEP de origem nao pode postar para CEP de destino."},
        ],
        [   # prazo
            {"coProduto": "03220", "nuRequisicao": "0001", "prazoEntrega": 2,
             "dataMaxima": "2026-12-15T23:59:59"},
            {"coProduto": "03298", "nuRequisicao": "0002", "txErro": "PRZ-008: Serviço indisponível"},
        ],
    ])
    cliente = correios_cliente.Cliente("empresa@exemplo.com", "codigo-cws", "0061234567", abrir=abrir)
    opcoes = cliente.cotar(_pedido())
    assert [(o.servico, o.preco) for o in opcoes] == [("SEDEX", Decimal("32.90"))]
    assert opcoes[0].prazo == "2 dias (entrega até 15/12/2026)"

    req_token, req_preco, req_prazo = abrir.pedidos
    assert req_token.full_url == "https://api.correios.com.br/token/v1/autentica/cartaopostagem"
    assert req_token.headers["Authorization"].startswith("Basic ")
    assert json.loads(req_token.data) == {"numero": "0061234567"}
    assert req_preco.full_url == "https://api.correios.com.br/preco/v1/nacional"
    assert req_preco.headers["Authorization"] == "Bearer tok-correios"
    item = json.loads(req_preco.data)["parametrosProduto"][0]
    assert item["cepOrigem"] == "76801000" and item["cepDestino"] == "76825481"
    assert item["psObjeto"] == "2000" and item["tpObjeto"] == "2"
    assert item["vlDeclarado"] == "150,00"
    assert req_prazo.full_url == "https://api.correios.com.br/prazo/v1/nacional"


def test_correios_todos_os_servicos_com_erro_mostra_o_motivo():
    abrir = _abrir_fake([
        {"token": "tok"},
        [{"coProduto": "03220", "txErro": "ERP-006: CEP de origem nao pode postar para CEP de destino."},
         {"coProduto": "03298", "txErro": "ERP-006: CEP de origem nao pode postar para CEP de destino."}],
        [{"coProduto": "03220", "txErro": "PRZ-008"}, {"coProduto": "03298", "txErro": "PRZ-008"}],
    ])
    cliente = correios_cliente.Cliente("u", "c", "cartao", abrir=abrir)
    with pytest.raises(COT.CotacaoErro, match="ERP-006"):
        cliente.cotar(_pedido())


# --------------------------------------------------------------------------- 99 Entrega
def test_99_instalavel_mas_cotacao_aguarda_documentacao_completa():
    from mooduo.addons.mooduo_entrega_99.cotador import criar

    cotador = criar()
    assert (cotador.codigo, cotador.nome) == ("99", "99 Entrega")
    with pytest.raises(COT.CotacaoErro, match="ainda não está ligada"):
        cotador.cotar(env=None, pedido=_pedido())


# --------------------------------------------------------------------------- módulos instaláveis
def test_modulos_das_transportadoras_instalam_sob_demanda_sobre_entregas():
    from pathlib import Path

    from mooduo.modules.manifest import load_manifests

    manifestos = load_manifests(Path(__file__).resolve().parents[1] / "mooduo" / "addons")
    for modulo in ("mooduo_entrega_correios", "mooduo_entrega_uber", "mooduo_entrega_99"):
        m = manifestos[modulo]
        assert m.depends == ["mooduo_core", "mooduo_entregas"], modulo
        assert m.on_demand is True and m.auto_install is False, modulo


def test_tela_de_simulacao_abre_e_avisa_transportadora_sem_credencial():
    from fastapi.testclient import TestClient

    import mooduo.web.app as A
    from mooduo.seed import ADMIN_PASSWORD

    c = TestClient(A.app)
    assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
    r = c.get("/entregas/simular")
    assert r.status_code == 200 and "Simular frete" in r.text
    # estado claro antes de simular: o que falta preencher e onde
    assert "Transportadoras" in r.text and "Falta preencher" in r.text
    assert "Configurações › Correios" in r.text
    r = c.post("/entregas/simular", data={"cep_destino": "76825-481", "peso_kg": "1"})
    assert r.status_code == 200
    # módulos instalados nos testes, mas sem credenciais: aviso exato, não erro
    assert "ainda não dá para cotar" in r.text and "sem reiniciar" in r.text


# --------------------------------------------------------------------------- informar credenciais e usar
def test_simular_diz_exatamente_o_que_falta_e_onde_preencher(monkeypatch):
    class _SemCredencial(_CotadorFake):
        secao = "Correios"

        def faltando(self, env):
            return ["Código de acesso às APIs", "Cartão de postagem"]

    monkeypatch.setattr(COT, "cotadores", lambda env, instalados=None: [_SemCredencial("correios", configurado=False)])
    (r,) = COT.simular(env=None, pedido=_pedido())
    assert r.situacao == "sem_configuracao"
    assert "Falta preencher: Código de acesso às APIs, Cartão de postagem" in r.mensagem
    assert "Configurações › Correios" in r.mensagem
    assert "sem reiniciar" in r.mensagem


def test_situacao_transportadoras_mostra_pronta_faltando_e_99_aguardando(monkeypatch):
    class _Pronta(_CotadorFake):
        secao = "Uber Direct"

        def faltando(self, env):
            return []

    class _Faltando(_CotadorFake):
        secao = "Correios"

        def faltando(self, env):
            return ["Cartão de postagem"]

    class _NoventaENove(_CotadorFake):
        secao = "99 Entrega"
        aguardando_documentacao = True

        def faltando(self, env):
            return []

    fakes = [_Pronta("uber"), _Faltando("correios", configurado=False), _NoventaENove("99")]
    monkeypatch.setattr(COT, "cotadores", lambda env, instalados=None: fakes)
    situacao = COT.situacao_transportadoras(env=None)
    assert [(t["codigo"], t["situacao"], t["pode_testar"]) for t in situacao] == [
        ("uber", "pronta", True), ("correios", "sem_configuracao", False),
        ("99", "aguardando_documentacao", False)]
    assert situacao[1]["faltando"] == ["Cartão de postagem"]
    assert "documentação completa" in situacao[2]["mensagem"]


def test_testar_conexao_uber_e_correios_so_pede_token_novo():
    abrir_uber = _abrir_fake([{"access_token": "tok", "expires_in": 2592000}])
    uber_cliente.Cliente("cust", "cli", "segredo", abrir=abrir_uber).testar_conexao()
    assert [r.full_url for r in abrir_uber.pedidos] == ["https://auth.uber.com/oauth/v2/token"]

    abrir_correios = _abrir_fake([{"token": "tok"}])
    correios_cliente.Cliente("u", "c", "cartao", abrir=abrir_correios).testar_conexao()
    assert [r.full_url for r in abrir_correios.pedidos] == [
        "https://api.correios.com.br/token/v1/autentica/cartaopostagem"]


def test_99_testar_nao_inventa_chamada_e_avisa_documentacao():
    from mooduo.addons.mooduo_entrega_99.cotador import criar

    with pytest.raises(COT.CotacaoErro, match="documentação completa"):
        criar().testar(env=None)


# --------------------------------------------------------------------------- frete compondo a compra
def test_frete_escolhido_soma_no_total_do_pedido_e_vai_para_a_fatura(make_env):
    from mooduo.addons.mooduo_fatura import servico as FAT

    with make_env("A") as env:
        cli = env["core.parceiro"].create({"nome": "Cliente Frete", "eh_cliente": True,
                                           "cep": "76825-481", "cidade": "Porto Velho", "estado": "RO"})
        ped = env["venda.pedido"].create({"parceiro_id": cli.id, "item_ids": [
            ("create", {"descricao": "Produto", "quantidade": Decimal("2"),
                        "preco_unitario": Decimal("50.00")})]})
        ped = env["venda.pedido"].browse([ped.id])
        assert ped.total == Decimal("100.00")          # sem frete: frete a combinar, compra não quebra

        opcao = COT.OpcaoFrete("correios", "SEDEX", Decimal("32.90"), "2 dias", referencia="cot-1")
        COT.aplicar_frete_no_pedido(env, ped.id, opcao, cep_destino="76825-481")
        ped = env["venda.pedido"].browse([ped.id])
        assert (ped.frete_valor, ped.frete_servico, ped.frete_cep_destino) == (
            Decimal("32.90"), "SEDEX", "76825481")
        assert ped.total == Decimal("132.90")          # frete compõe o total da compra

        FAT.confirmar_venda(env, ped)
        fatura = FAT.faturar_venda(env, env["venda.pedido"].browse([ped.id]))
        assert Decimal(str(fatura.valor_total)) == Decimal("132.90")
        from mooduo.orm import Filter

        linhas = env["fin.movimento_linha"].search(Filter.eq("movimento_id", fatura.id))
        assert any("Frete — SEDEX" in (ln.nome or "") for ln in linhas)


def test_fechamento_completo_gera_todos_os_lancamentos(make_env):
    """CEP/frete escolhido → forma de pagamento → finalizar: pedido faturado, fatura lançada com frete,
    parcela a receber e carrinho de entrega, sem etapa manual."""
    from mooduo.addons.mooduo_entregas import fechamento as FEC
    from mooduo.orm import Filter

    with make_env("A") as env:
        cli = env["core.parceiro"].create({"nome": "Cliente Portal", "eh_cliente": True,
                                           "cep": "76825-481", "cidade": "Porto Velho", "estado": "RO"})
        forma = env["pgto.forma"].create({"nome": "PIX portal", "tipo": "pix", "ativo": True})
        ped = env["venda.pedido"].create({"parceiro_id": cli.id, "item_ids": [
            ("create", {"descricao": "Produto", "quantidade": Decimal("1"),
                        "preco_unitario": Decimal("100.00")})]})
        COT.aplicar_frete_no_pedido(env, ped.id,
                                    COT.OpcaoFrete("correios", "PAC", Decimal("20.00"), "5 dias"),
                                    cep_destino="76825-481")
        resultado = FEC.finalizar(env, ped.id, forma_pagamento_id=str(forma.id))
        pedido, fatura = resultado["pedido"], resultado["fatura"]
        assert pedido.estado == "faturado"
        assert fatura.estado == "lancado"
        assert Decimal(str(fatura.valor_total)) == Decimal("120.00")   # mercadoria + frete
        assert len(resultado["parcelas"]) == 1                          # contas a receber
        assert Decimal(str(resultado["parcelas"][0].valor)) == Decimal("120.00")
        assert resultado["carrinho"] is not None                        # entrega para registrar
        # finalizar de novo não duplica lançamento
        de_novo = FEC.finalizar(env, ped.id, forma_pagamento_id=str(forma.id))
        assert de_novo["fatura"].id == fatura.id
        assert env["fin.movimento"].search_count(Filter.eq("venda_id", ped.id)) == 1


def test_fechamento_sem_forma_de_pagamento_nao_finaliza(make_env):
    from mooduo.addons.mooduo_entregas import fechamento as FEC

    with make_env("A") as env:
        cli = env["core.parceiro"].create({"nome": "Cliente Sem Forma", "eh_cliente": True})
        ped = env["venda.pedido"].create({"parceiro_id": cli.id, "item_ids": [
            ("create", {"descricao": "Produto", "quantidade": Decimal("1"),
                        "preco_unitario": Decimal("10.00")})]})
        with pytest.raises(FEC.FechamentoErro, match="forma de pagamento"):
            FEC.finalizar(env, ped.id)
        assert env["venda.pedido"].browse([ped.id]).estado == "rascunho"
