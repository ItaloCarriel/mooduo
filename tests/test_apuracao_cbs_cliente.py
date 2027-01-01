"""Contratos públicos RFB, com dados fictícios e transporte sem rede."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from urllib.parse import parse_qs
from uuid import UUID, uuid4

import httpx
import pytest

from mooduo.integrations.apuracao_cbs import (
    AmbienteCBS,
    ClienteApuracaoCBS,
    ConsultaCBS,
    CredencialCBS,
    EscopoCBS,
    FalhaCBS,
    SituacaoCBS,
    TipoConsultaCBS,
)


BASE = "https://api.receitafederal.gov.br"
HOST_TESTE = "arquivo.ficticio.example"
URL_TESTE = f"https://{HOST_TESTE}/resultado?X-Amz-Algorithm=AWS4-HMAC-SHA256&X-Amz-Signature=TESTE"
TICKET = "TQ-20261227-00000001"
AGORA = datetime(2026, 12, 27, 12, tzinfo=timezone.utc)
CNPJ_BASE = "12345678"
CONSUMIDOR = "12345678000100"


class ControleTeste:
    """Prova do contrato de chamada, não implementação de persistência."""

    def __init__(self):
        self.reservas = []
        self.consultas = {}
        self.falhar_reserva = False

    def reservar(self, escopo, credencial_id, tipo, agora):
        if self.falhar_reserva:
            raise FalhaCBS("COTA_LOCAL")
        uid = uuid4()
        self.reservas.append((escopo, credencial_id, tipo, agora, uid))
        return uid

    def confirmar(self, consulta):
        assert consulta.id == self.reservas[-1][-1]
        self.consultas[consulta.id] = consulta

    def carregar(self, escopo, consulta_id):
        return self.consultas[consulta_id]


class Cenario:
    def __init__(self, ambiente=AmbienteCBS.RESTRITO):
        self.escopo = EscopoCBS(uuid4(), CNPJ_BASE, ambiente)
        self.credencial = CredencialCBS(self.escopo, uuid4(), CONSUMIDOR, "id-teste", "secret-teste")
        self.controle = ControleTeste()
        self.agora = AGORA
        self.chamadas = []
        self.respostas = []
        self.cliente = ClienteApuracaoCBS(
            self.escopo, lambda _: self.credencial, self.controle, transport=httpx.MockTransport(self.handler),
            download_hosts=frozenset({HOST_TESTE}), agora=lambda: self.agora,
        )

    def handler(self, req):
        self.chamadas.append(req)
        assert self.respostas, "HTTP inesperado"
        resp = self.respostas.pop(0)
        if isinstance(resp, Exception):
            raise resp
        return resp

    def token(self):
        self.respostas.append(httpx.Response(200, json={"access_token": "token-teste", "expires_in": 3600,
                                                        "token_type": "Bearer"}))

    def abrir(self, tipo=TipoConsultaCBS.DEBITOS):
        self.token()
        self.respostas.append(httpx.Response(201, json={"tiqueteSolicitacao": TICKET, "tEASegundos": 120}))
        return self.cliente.abrir(tipo)

    def terminar(self, *, dados=None, url=URL_TESTE, prazo=None, resposta_arquivo=None):
        self.respostas.append(httpx.Response(200, json={"situacao": "CONCLUIDA"}))
        link = {"urlAssinada": url}
        if prazo is not None:
            link["urlAssinadaExpiraEm"] = prazo
        self.respostas.append(httpx.Response(200, json=link))
        if resposta_arquivo is not None:
            self.respostas.append(resposta_arquivo)
        elif dados is not None:
            self.respostas.append(httpx.Response(200, json=dados))

    def arquivo(self):
        return {"tiqueteSolicitacao": TICKET, "ni": CNPJ_BASE, "niConsumidor": CONSUMIDOR,
                "geradoEm": "2026-12-27T12:00:00Z", "apuracao": []}


@pytest.mark.parametrize("ambiente", list(AmbienteCBS))
@pytest.mark.parametrize("tipo", list(TipoConsultaCBS))
def test_fluxo_oficial_consulta_e_download(ambiente, tipo):
    c = Cenario(ambiente)
    consulta = c.abrir(tipo)
    assert consulta.eta_segundos == 120
    assert len(c.controle.reservas) == 1
    assert c.controle.consultas[consulta.id] == consulta
    auth, post = c.chamadas
    assert str(auth.url) == f"{BASE}/token" and auth.method == "POST"
    assert parse_qs(auth.content.decode()) == {
        "grant_type": ["client_credentials"], "client_id": ["id-teste"], "client_secret": ["secret-teste"],
    }
    assert "authorization" not in auth.headers
    assert str(post.url) == f"{BASE}/{ambiente}/v2/{tipo}/{CNPJ_BASE}"
    assert post.method == "POST" and post.headers["authorization"] == "Bearer token-teste"
    assert post.content == b'{"urlRetorno":""}'
    c.respostas.append(httpx.Response(200, json={"situacao": "EM_PROCESSAMENTO"}))
    assert c.cliente.situacao(consulta.id) is SituacaoCBS.EM_PROCESSAMENTO
    c.terminar(dados=c.arquivo(), prazo="2026-12-28T12:00:00Z")
    assert c.cliente.baixar(consulta.id) == c.arquivo()
    assert [r.method for r in c.chamadas] == ["POST", "POST", "GET", "GET", "GET", "GET"]
    assert str(c.chamadas[-2].url) == f"{BASE}/{ambiente}/v2/download/{TICKET}"
    assert str(c.chamadas[-1].url) == URL_TESTE
    assert set(c.chamadas[-1].headers.keys()) == {"host"}
    assert not c.respostas


@pytest.mark.parametrize("status", ["PENDENTE", "EM_PROCESSAMENTO", "ERRO", "EXPIRADA"])
def test_nao_baixa_status_nao_concluido(status):
    c = Cenario()
    consulta = c.abrir()
    c.respostas.append(httpx.Response(200, json={"situacao": status, "mensagemErro": "sigilo"}))
    with pytest.raises(FalhaCBS, match="CONSULTA_NAO_CONCLUIDA"):
        c.cliente.baixar(consulta.id)
    assert len(c.chamadas) == 3


def test_sem_reuso_de_credenciais_entre_empresas():
    c = Cenario()
    outra = EscopoCBS(uuid4(), CNPJ_BASE)
    c.credencial = CredencialCBS(outra, uuid4(), CONSUMIDOR, "id-teste", "secret-teste")
    with pytest.raises(FalhaCBS, match="CREDENCIAL_FORA_DO_ESCOPO"):
        c.cliente.abrir(TipoConsultaCBS.DEBITOS)
    assert not c.chamadas and not c.controle.reservas


def test_ticket_carregado_de_outra_empresa_e_negado_antes_da_rede():
    c = Cenario()
    uid = uuid4()
    c.controle.consultas[uid] = ConsultaCBS(uid, EscopoCBS(uuid4(), CNPJ_BASE), c.credencial.identificador,
                                           TipoConsultaCBS.DEBITOS, TICKET, AGORA, 120)
    with pytest.raises(FalhaCBS, match="CONSULTA_FORA_DO_ESCOPO"):
        c.cliente.situacao(uid)
    assert not c.chamadas


def test_rotacao_da_credencial_impede_acesso_ao_ticket_anterior():
    c = Cenario()
    consulta = c.abrir()
    c.credencial = CredencialCBS(c.escopo, uuid4(), CONSUMIDOR, "id-novo", "secret-novo")
    with pytest.raises(FalhaCBS, match="CONSULTA_FORA_DO_ESCOPO"):
        c.cliente.baixar(consulta.id)
    assert len(c.chamadas) == 2


def test_expiracao_do_token_refaz_autenticacao_sem_reabrir():
    c = Cenario()
    consulta = c.abrir()
    c.agora = AGORA + timedelta(hours=2)
    c.token()
    c.respostas.append(httpx.Response(200, json={"situacao": "CONCLUIDA"}))
    assert c.cliente.situacao(consulta.id) is SituacaoCBS.CONCLUIDA
    assert len(c.controle.reservas) == 1
    assert [str(r.url) for r in c.chamadas].count(f"{BASE}/token") == 2


def test_sem_repeticao_automatica_de_post_apos_timeout():
    c = Cenario()
    c.token()
    c.respostas.append(httpx.ReadTimeout("https://url-secreta.exemplo/?token=segredo"))
    with pytest.raises(FalhaCBS, match="^ABERTURA_INCERTA$") as exc:
        c.cliente.abrir(TipoConsultaCBS.CREDITOS)
    assert "segredo" not in str(exc.value)
    assert len(c.chamadas) == 2
    assert len(c.controle.reservas) == 1 and not c.controle.consultas


@pytest.mark.parametrize("status,erro", [(401, "NAO_AUTORIZADO"), (429, "COTA_ESGOTADA"),
                                        (302, "ABERTURA_INCERTA"), (500, "ABERTURA_INCERTA")])
def test_recusa_erro_sem_redirecionamento_ou_retry(status, erro):
    c = Cenario()
    c.token()
    c.respostas.append(httpx.Response(status, json={"mensagemErro": "segredo"},
                                      headers={"location": "https://outra.example"}))
    with pytest.raises(FalhaCBS, match=f"^{erro}$"):
        c.cliente.abrir(TipoConsultaCBS.DEBITOS)
    assert len(c.chamadas) == 2 and len(c.controle.reservas) == 1


def test_cota_reservada_antes_do_post():
    c = Cenario()
    c.token()
    c.controle.falhar_reserva = True
    with pytest.raises(FalhaCBS, match="COTA_LOCAL"):
        c.cliente.abrir(TipoConsultaCBS.PAGAMENTOS)
    assert len(c.chamadas) == 1


@pytest.mark.parametrize("ticket", ["../x", "a/b", "x?param=1", "..", ".", "x#frag"])
def test_retorno_de_tiquete_nao_injeta_caminho(ticket):
    c = Cenario()
    c.token()
    c.respostas.append(httpx.Response(201, json={"tiqueteSolicitacao": ticket, "tEASegundos": 0}))
    with pytest.raises(FalhaCBS, match="TIQUETE_INVALIDO"):
        c.cliente.abrir(TipoConsultaCBS.DEBITOS)
    assert len(c.chamadas) == 2 and not c.controle.consultas


@pytest.mark.parametrize("url", [
    URL_TESTE.replace("https:", "http:"),
    URL_TESTE.replace(HOST_TESTE, "127.0.0.1"),
    URL_TESTE.replace(HOST_TESTE, f"{HOST_TESTE}.malicioso.example"),
    URL_TESTE.replace(HOST_TESTE, f"usuario@{HOST_TESTE}"),
    URL_TESTE.replace(HOST_TESTE, f"{HOST_TESTE}:444"),
    URL_TESTE.replace("X-Amz-Signature=", "foo="),
    URL_TESTE + "&X-Amz-Signature=SEGUNDA",
])
def test_download_url_nao_autorizada(url):
    c = Cenario()
    consulta = c.abrir()
    c.terminar(url=url)
    with pytest.raises(FalhaCBS, match="URL_RETORNO_INVALIDA"):
        c.cliente.baixar(consulta.id)
    assert len(c.chamadas) == 4


def test_expiracao_da_url_antes_de_tentar_download():
    c = Cenario()
    consulta = c.abrir()
    c.terminar(prazo="2026-12-27T11:59:59Z")
    with pytest.raises(FalhaCBS, match="URL_RETORNO_EXPIRADA"):
        c.cliente.baixar(consulta.id)
    assert len(c.chamadas) == 4


def test_download_nao_segue_redirect_e_nao_expoe_link(caplog):
    c = Cenario()
    consulta = c.abrir()
    c.terminar(resposta_arquivo=httpx.Response(302, headers={"location": "https://malicioso.example"}))
    with caplog.at_level("INFO"), pytest.raises(FalhaCBS, match="^FALHA_HTTP$"):
        c.cliente.baixar(consulta.id)
    assert URL_TESTE not in caplog.text and "token-teste" not in caplog.text
    assert len(c.chamadas) == 5


@pytest.mark.parametrize("campo, valor", [("tiqueteSolicitacao", "outro"), ("ni", "87654321"),
                                          ("niConsumidor", "01234567890"), ("apuracao", {})])
def test_arquivo_de_outro_escopo_nao_retorna_dados(campo, valor):
    c = Cenario()
    consulta = c.abrir()
    dados = c.arquivo()
    dados[campo] = valor
    c.terminar(dados=dados)
    with pytest.raises(FalhaCBS, match="ARQUIVO_FORA_DO_ESCOPO"):
        c.cliente.baixar(consulta.id)


def test_decimais_exatos_e_estrutura_debitos():
    c = Cenario()
    consulta = c.abrir()
    dados = c.arquivo()
    dados["apuracao"] = [{"pa": "12/2026", "debitos": [{"cbs": {"apurado": 0.01, "saldoDevedor": 0.1}}]}]
    c.terminar(dados=dados)
    res = c.cliente.baixar(consulta.id)["apuracao"][0]["debitos"][0]["cbs"]
    assert res == {"apurado": Decimal("0.01"), "saldoDevedor": Decimal("0.1")}


def test_json_ambiguo_rejeitado():
    c = Cenario()
    consulta = c.abrir()
    c.terminar(resposta_arquivo=httpx.Response(200, content=b'{"ni":"12345678","ni":"87654321"}'))
    with pytest.raises(FalhaCBS, match="JSON_RETORNO_INVALIDO"):
        c.cliente.baixar(consulta.id)


def test_credencial_repr_nao_expoe_segredos():
    c = Cenario()
    assert all(v not in repr(c.credencial) for v in ("id-teste", "secret-teste", CONSUMIDOR))
    consulta = c.abrir()
    assert TICKET not in repr(consulta)


def test_darf_nao_e_operacao_deste_cliente():
    c = Cenario()
    with pytest.raises(FalhaCBS, match="TIPO_CONSULTA_INVALIDO"):
        c.cliente.abrir("darf")
    assert not c.chamadas


def test_cnpj_com_caracteres_e_rejeitado():
    with pytest.raises(FalhaCBS, match="ESCOPO_INVALIDO"):
        EscopoCBS(UUID(int=0), "1234/678")

def test_limite_de_tamanho_antes_de_ler_arquivo():
    c = Cenario()
    c.cliente._max_bytes = 10
    consulta = c.abrir()
    c.terminar(dados=c.arquivo())
    with pytest.raises(FalhaCBS, match="LIMITE_RETORNO"):
        c.cliente.baixar(consulta.id)


def test_codificacao_comprimida_nao_e_aceita():
    c = Cenario()
    consulta = c.abrir()
    # Stream em vez de conteúdo pré-decodificado.
    c.terminar(resposta_arquivo=httpx.Response(200, stream=httpx.ByteStream(b"x"),
                                             headers={"content-encoding": "gzip"}))
    with pytest.raises(FalhaCBS, match="CODIFICACAO_RETORNO_INVALIDA"):
        c.cliente.baixar(consulta.id)

