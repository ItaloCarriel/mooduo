"""Nenhuma identidade, callback ou operação Twilio real."""
import base64
import json
import time
import uuid
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from mooduo.addons.mooduo_ecommerce import conta as C, login_externo as L
from mooduo.addons.mooduo_website.servico import criar_site, site_da_empresa

GOOGLE = {"client_id": "cliente-google-teste", "client_secret": "segredo-teste",
          "redirect_uri": "https://loja.example.invalid/loja-online/conta/google/retorno"}
SMS = {"service_sid": "VA" + "a"*32, "account_sid": "AC" + "b"*32, "auth_token": "token-teste"}
E164 = "+5511999990001"


def _b64(dados):
    return base64.urlsafe_b64encode(dados).decode().rstrip("=")


def _mock_google(sub, email, nonce, *, aud=None, userinfo_sub=None, verificado=True):
    privada = rsa.generate_private_key(public_exponent=65537,key_size=2048)
    pub = privada.public_key().public_numbers()
    b64int = lambda n: _b64(n.to_bytes((n.bit_length()+7)//8, "big"))  # noqa: E731
    cab = {"alg":"RS256","kid":"teste"}
    agora = int(time.time())
    claims = {"iss":"https://accounts.google.com","sub":sub,
              "aud":aud or GOOGLE["client_id"],"iat":agora,"exp":agora+300,"nonce":nonce}
    entrada = ".".join(_b64(json.dumps(x).encode()) for x in (cab,claims))
    sig = privada.sign(entrada.encode(),padding.PKCS1v15(),hashes.SHA256())

    def fake(request):
        if request.url.host == "oauth2.googleapis.com":
            assert request.url.path == "/token"
            body = parse_qs(request.content.decode())
            assert body["redirect_uri"] == [GOOGLE["redirect_uri"]]
            assert len(body["code_verifier"][0]) >= 43
            return httpx.Response(200,json={"token_type":"Bearer","access_token":"mock-token",
                                            "id_token":entrada+"."+_b64(sig)})
        if request.url.host == "www.googleapis.com":
            assert request.url.path == "/oauth2/v3/certs"
            return httpx.Response(200,json={"keys":[{"kid":"teste","kty":"RSA","n":b64int(pub.n),"e":b64int(pub.e)}]})
        assert request.url.host == "openidconnect.googleapis.com" and request.url.path == "/v1/userinfo"
        assert request.headers["Authorization"] == "Bearer mock-token"
        return httpx.Response(200,json={"sub":userinfo_sub or sub,"email":email,
                                        "email_verified":verificado,"name":"Cliente simbolico"})
    return httpx.Client(transport=httpx.MockTransport(fake))


def _iniciar(env,site):
    url = L.iniciar_google(env,site,"navegador",GOOGLE,GOOGLE["redirect_uri"],"ip-teste")
    parsed = urlsplit(url)
    assert parsed.hostname == "accounts.google.com"
    query = parse_qs(parsed.query)
    assert query["code_challenge_method"] == ["S256"]
    assert len(query["code_challenge"][0]) == 43
    return query["state"][0],query["nonce"][0]


def test_google_estado_pkce_sub_assinatura_e_sem_link_por_email(make_env,monkeypatch):
    monkeypatch.setattr(L,"_LIM",{})
    with make_env("A") as env:
        site = site_da_empresa(env) or criar_site(env)
        state,nonce = _iniciar(env,site)
        email = uuid.uuid4().hex+"@example.invalid"
        with _mock_google("subject-100",email,nonce) as cliente:
            with pytest.raises(C.ContaErro):
                L.validar_google(env,site,"outro",GOOGLE,GOOGLE["redirect_uri"],state,"code","ip-teste",cliente=cliente)
            sessao = L.validar_google(env,site,"navegador",GOOGLE,GOOGLE["redirect_uri"],state,"code","ip-teste",cliente=cliente)
            conta = C.cliente_atual(env,site,sessao)
            assert conta["email"] == email
            with pytest.raises(C.ContaErro):
                L.validar_google(env,site,"navegador",GOOGLE,GOOGLE["redirect_uri"],state,"code","ip-teste",cliente=cliente)
        with pytest.raises(C.ContaErro):
            C.entrar(env,site,email=email,senha="senha-inventada",ip="ip-teste")
        state,nonce = _iniciar(env,site)
        with _mock_google("subject-falso",email,nonce) as cliente, pytest.raises(C.ContaErro):
            L.validar_google(env,site,"navegador",GOOGLE,GOOGLE["redirect_uri"],state,"code","ip-teste",cliente=cliente)
        state,nonce = _iniciar(env,site)
        with _mock_google("subject-100","mudou@example.invalid",nonce) as cliente:
            novo = L.validar_google(env,site,"navegador",GOOGLE,GOOGLE["redirect_uri"],state,"code","ip-teste",cliente=cliente)
            assert C.cliente_atual(env,site,novo)["id"] == conta["id"]
        state,nonce = _iniciar(env,site)
        with _mock_google("subject-100",email,nonce,aud="outra-audiencia") as cliente, pytest.raises(C.ContaErro):
            L.validar_google(env,site,"navegador",GOOGLE,GOOGLE["redirect_uri"],state,"code","ip-teste",cliente=cliente)
        state,nonce = _iniciar(env,site)
        with _mock_google("subject-100",email,nonce,verificado=False) as cliente, pytest.raises(C.ContaErro):
            L.validar_google(env,site,"navegador",GOOGLE,GOOGLE["redirect_uri"],state,"code","ip-teste",cliente=cliente)


def test_sms_vincula_desafio_exato_e_nao_vincula_email(make_env,monkeypatch):
    monkeypatch.setattr(L,"_LIM",{})
    sid = "VE" + "c"*32

    def fake(request):
        assert request.url.host == "verify.twilio.com"
        data = parse_qs(request.content.decode())
        resp = {"sid": sid,"service_sid": SMS["service_sid"],"account_sid": SMS["account_sid"],
                "channel":"sms","to":E164}
        if request.url.path.endswith("/Verifications"):
            assert data["To"] == [E164]
            return httpx.Response(200,json={**resp,"status":"pending"})
        assert data["VerificationSid"] == [sid] and "To" not in data
        if data["Code"] == ["343434"]:
            return httpx.Response(200,json={**resp,"sid":"VE"+"d"*32,"status":"approved","valid":True})
        return httpx.Response(200,json={**resp,"status":"approved","valid":True})

    with make_env("A") as env, httpx.Client(transport=httpx.MockTransport(fake)) as cliente:
        site = site_da_empresa(env) or criar_site(env)
        desafio = L.iniciar_sms(env,site,"nav",SMS,E164,"ip",cliente=cliente)
        with pytest.raises(C.ContaErro):
            L.validar_sms(env,site,"nav2",SMS,desafio,"123456","ip",cliente=cliente)
        with pytest.raises(C.ContaErro):
            L.validar_sms(env,site,"nav",SMS,desafio,"343434","ip",cliente=cliente)
        sessao = L.validar_sms(env,site,"nav",SMS,desafio,"123456","ip",cliente=cliente)
        assert C.cliente_atual(env,site,sessao)["email"] is None
        with pytest.raises(C.ContaErro):
            L.validar_sms(env,site,"nav",SMS,desafio,"123456","ip",cliente=cliente)
        for _ in range(2):
            L.iniciar_sms(env,site,"nav",SMS,E164,"ip",cliente=cliente)
        with pytest.raises(C.ContaErro):
            L.iniciar_sms(env,site,"nav",SMS,E164,"ip",cliente=cliente)


def test_google_inicio_e_retorno_http_preservam_a_loja(make_env, monkeypatch,request):
    from fastapi.testclient import TestClient

    from mooduo.addons.mooduo_website.servico import publicar_site, remover_site
    from mooduo.web import app

    telefone = "+5511999990001"
    criado = False
    with make_env("A",rollback=False) as env:
        site = site_da_empresa(env)
        if not site:
            site = criar_site(env)
            criado = True
        publicar_site(env)
        base = f"/s/{site.subdominio}/loja-online"
        cfg = {**GOOGLE,"redirect_uri":f"https://testserver{base}/conta/google/retorno"}
        estrutura = {str(env.company_id):{str(site.id):{"google":{**cfg,"ativo":True},"sms":{**SMS,"ativo":True}}}}
    if criado:
        def limpar():
            with make_env("A",rollback=False) as env:
                remover_site(env)
        request.addfinalizer(limpar)
    monkeypatch.setenv("MOODUO_LOJA_LOGIN_JSON",json.dumps(estrutura))
    monkeypatch.setattr(L,"_LIM",{})
    browser = TestClient(app.app,base_url="https://testserver")
    from tests.test_ecommerce_site import _token
    resposta = browser.get(base+"/conta")
    assert resposta.status_code == 200, resposta.text[:800]
    assert "Entrar com Google" in resposta.text and "Enviar código por SMS" in resposta.text
    token = _token(resposta)
    inicio = browser.post(base+"/acao",data={"acao":"google_iniciar","loja_token":token},follow_redirects=False)
    assert inicio.status_code == 303
    query = parse_qs(urlsplit(inicio.headers["location"]).query)
    assert query["redirect_uri"] == [cfg["redirect_uri"]]

    def simular(env,site,navegador,cfg,callback,state,code,ip):
        assert state == query["state"][0] and code == "mock-code" and callback == cfg["redirect_uri"]
        L._abrir(env,site,navegador,"google",state,consumir=True)
        return L._cliente(env,site,"sms",telefone,"Cliente da loja")

    monkeypatch.setattr(L,"validar_google",simular)
    fim = browser.get(base+"/conta/google/retorno",params={"state":query["state"][0],"code":"mock-code"})
    assert fim.status_code == 200 and "Conta da loja" in fim.text
    assert browser.post(base+"/acao",data={"acao":"sair","loja_token":token}).status_code == 403
