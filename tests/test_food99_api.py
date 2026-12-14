"""Cliente da API da 99Food com HTTP simulado (nenhuma chamada real)."""

import io
import json
import urllib.error
import urllib.parse

import pytest

from mooduo.addons.mooduo_food99.api import Cliente, Food99Erro

APP_ID = 3458764610605350993          # maior que 2**53: precisa chegar sem perder dígitos
ORDER_ID = 5764607801871631353
SECRET = "segredo-de-teste-99food"


class Resposta(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


class Falso:
    """Substitui urlopen: guarda cada requisição e devolve a resposta preparada."""

    def __init__(self, *respostas):
        self.respostas = list(respostas)
        self.enviadas = []

    def __call__(self, req, timeout=None):
        self.enviadas.append(req)
        corpo = self.respostas.pop(0)
        if isinstance(corpo, Exception):
            raise corpo
        return Resposta(json.dumps(corpo).encode())


def _ok(data=None):
    return {"errno": 0, "errmsg": "ok", "data": data}


def test_token_da_loja_manda_credenciais_na_query_e_le_o_token():
    f = Falso(_ok({"app_id": APP_ID, "app_shop_id": "loja-1", "auth_token": "tok-abc", "token_expiration_time": 1800}))
    c = Cliente(APP_ID, SECRET, abrir=f)
    assert c.token_da_loja("loja-1") == {"auth_token": "tok-abc", "expira_em": 1800}
    req = f.enviadas[0]
    assert req.get_method() == "GET" and "/v1/auth/authtoken/get" in req.full_url
    consulta = urllib.parse.parse_qs(urllib.parse.urlsplit(req.full_url).query)
    assert consulta == {"app_id": [str(APP_ID)], "app_secret": [SECRET], "app_shop_id": ["loja-1"]}


def test_chamadas_usam_o_dominio_atual_da_99food():
    f = Falso(_ok({"auth_token": "t"}))
    Cliente(APP_ID, SECRET, abrir=f).token_da_loja("loja-1")
    assert f.enviadas[0].full_url.startswith("https://openapi.99food.com/")


def test_pedido_preserva_id_de_64_bits_na_consulta():
    f = Falso(_ok({"order_id": ORDER_ID, "status": 200}))
    pedido = Cliente(APP_ID, SECRET, abrir=f).pedido("tok", ORDER_ID)
    assert pedido["order_id"] == ORDER_ID
    consulta = urllib.parse.parse_qs(urllib.parse.urlsplit(f.enviadas[0].full_url).query)
    assert consulta["order_id"] == [str(ORDER_ID)]


def test_confirmar_manda_post_json_com_token_e_pedido():
    f = Falso(_ok(True))
    Cliente(APP_ID, SECRET, abrir=f).confirmar("tok", ORDER_ID)
    req = f.enviadas[0]
    assert req.get_method() == "POST" and req.full_url.endswith("/v1/order/order/confirm")
    assert json.loads(req.data) == {"auth_token": "tok", "order_id": ORDER_ID}


def test_cancelar_exige_motivo_aceito_pela_api():
    c = Cliente(APP_ID, SECRET, abrir=Falso())
    with pytest.raises(Food99Erro):
        c.cancelar("tok", ORDER_ID, 9999, "x")


def test_cancelar_manda_reason_id_e_texto_limitado():
    f = Falso(_ok(True))
    Cliente(APP_ID, SECRET, abrir=f).cancelar("tok", ORDER_ID, 1010, "x" * 300)
    corpo = json.loads(f.enviadas[0].data)
    assert corpo["reason_id"] == 1010 and len(corpo["reason"]) == 200


def test_erro_de_negocio_vira_excecao_sem_vazar_o_secret():
    f = Falso({"errno": 10102, "errmsg": "token expirado", "data": None})
    with pytest.raises(Food99Erro) as exc:
        Cliente(APP_ID, SECRET, abrir=f).pedido("tok", ORDER_ID)
    assert exc.value.errno == 10102
    assert SECRET not in str(exc.value)


def test_falha_http_e_conexao_viram_erro_de_negocio():
    recusa = urllib.error.HTTPError("u", 401, "nao", {}, None)
    with pytest.raises(Food99Erro, match="401"):
        Cliente(APP_ID, SECRET, abrir=Falso(recusa)).token_da_loja("loja-1")
    with pytest.raises(Food99Erro, match="conexão"):
        Cliente(APP_ID, SECRET, abrir=Falso(OSError("sem rede"))).token_da_loja("loja-1")


def test_sem_credenciais_nao_chama_a_api():
    with pytest.raises(Food99Erro):
        Cliente(0, "", abrir=Falso())


@pytest.mark.parametrize("corpo", [None, [], "texto"])
def test_resposta_que_nao_e_objeto_vira_erro_de_negocio(corpo):
    with pytest.raises(Food99Erro):
        Cliente(APP_ID, SECRET, abrir=Falso(corpo)).pedido("tok", ORDER_ID)


def test_app_id_invalido_vira_erro_com_mensagem_em_portugues():
    with pytest.raises(Food99Erro, match="Client ID"):
        Cliente("3458 764", SECRET, abrir=Falso())


def test_motivo_de_cancelamento_nao_numerico_vira_erro_de_negocio():
    with pytest.raises(Food99Erro):
        Cliente(APP_ID, SECRET, abrir=Falso()).cancelar("tok", ORDER_ID, "abc")


def test_resposta_sem_token_e_erro_claro():
    with pytest.raises(Food99Erro, match="token"):
        Cliente(APP_ID, SECRET, abrir=Falso(_ok({}))).token_da_loja("loja-1")
