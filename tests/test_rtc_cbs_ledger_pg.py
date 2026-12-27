"""Integração PostgreSQL real; fixture nativa exige banco mooduo_test*.

HTTP via MockTransport. Não há credenciais reais, envio fiscal ou DARF.
"""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Lock
from uuid import uuid4

import httpx
import pytest

from mooduo import db
from mooduo.addons.mooduo_rtc_cbs.servico import CodecCBS, RepositorioCBS, ServicoCBS
from mooduo.integrations.apuracao_cbs import EscopoCBS, FalhaCBS, SituacaoCBS, TipoConsultaCBS


HOST = "download.ficticio.example"
URL = f"https://{HOST}/arquivo?X-Amz-Algorithm=AWS4-HMAC-SHA256&X-Amz-Signature=FICTICIO"
CODEC = CodecCBS("chave-ficticia-4567-laboratorio-somente-teste")
TICKET = "TQ-LAB-0001"
TITULAR = "00000000000000"


def test_consultas_cbs_postgres_duravel_e_rls(conn, companies, monkeypatch):
    monkeypatch.setenv("MOODUO_RTC_CBS_LAB", "1")
    a, b, c = (companies[k] for k in "ABC")
    admin = conn.execute("SELECT id FROM core_user WHERE login='admin'").fetchone()[0]
    ana = conn.execute("SELECT id FROM core_user WHERE login='ana'").fetchone()[0]
    ra, rb, rc = [conn.execute("SELECT cnpj_raiz FROM core_company WHERE id=%s", (e,)).fetchone()[0]
                  for e in (a, b, c)]
    esc_a, esc_b, esc_c = (EscopoCBS(e,r) for e,r in ((a,ra), (b,rb), (c,rc)))

    def repo(esc=esc_a, ator=admin, uid=None):
        return RepositorioCBS(escopo=esc, ator=ator, intencao=uid or uuid4(),
                              conectar=db.connect, codec=CODEC)

    def svc(r, handler):
        return ServicoCBS(r, transport=httpx.MockTransport(handler), download_hosts=frozenset({HOST}))

    def token():
        return httpx.Response(200, json={"access_token": "token-ficticio", "token_type": "Bearer",
                                         "expires_in": 3600})

    def credito(esc=esc_a):
        return {"tiqueteSolicitacao": TICKET, "ni": esc.cnpj_base, "niConsumidor": TITULAR,
                "geradoEm": "2026-12-27T12:00:00Z", "apuracao": []}

    def adiantar(r, uid):
        with r._tx() as cx:
            cx.execute("UPDATE rtc_cbs_consulta SET proxima_consulta_em=clock_timestamp()-interval '1s' WHERE id=%s",
                       (uid,))

    # Matriz ativa e admin com associação nativa; filial e usuário comuns recusados.
    rr = repo()
    with pytest.raises(FalhaCBS, match="ACESSO_NEGADO"):
        repo(esc_b).status_credencial()
    with pytest.raises(FalhaCBS, match="ACESSO_NEGADO"):
        repo(esc_a, ana).status_credencial()
    with pytest.raises(FalhaCBS, match="ACESSO_NEGADO"):
        repo(EscopoCBS(a, "00000000")).status_credencial()

    client_a = f"cliente-lab-{uuid4()}"
    cred_a = rr.definir_credencial(ni_consumidor=TITULAR, client_id=client_a, client_secret="segredo-lab")
    assert rr.status_credencial()
    with pytest.raises(FalhaCBS, match="CREDENCIAL_JA_VINCULADA"):
        repo(esc_c).definir_credencial(ni_consumidor=TITULAR, client_id=client_a, client_secret="outro")
    repo(esc_c).definir_credencial(ni_consumidor=TITULAR, client_id=f"outro-lab-{uuid4()}",
                                  client_secret="outro")
    with rr._tx() as cx:
        linhas = cx.execute("SELECT company_id,segredo_enc FROM rtc_cbs_credencial").fetchall()
        assert len(linhas) == 1 and linhas[0][0] == a and b"segredo-lab" not in linhas[0][1]
        # Mesmo com contexto de visualização múltipla, a política extra é empresa ativa.
        cx.execute("SELECT set_config('mooduo.allowed_company_ids',%s,true)", ("{" + str(a) + "," + str(c) + "}",))
        assert cx.execute("SELECT count(*) FROM rtc_cbs_credencial WHERE company_id=%s", (c,)).fetchone()[0] == 0
    # Não basta setar allowed_company_ids ou GUC de escopo se o ator não é administrador.
    with conn.transaction():
        conn.execute("SELECT set_config('mooduo.allowed_company_ids',%s,true),"
                     "set_config('mooduo.rtc_cbs_company',%s,true),set_config('mooduo.user_id',%s,true)",
                     ("{" + str(a) + "}", str(a), str(ana)))
        assert conn.execute("SELECT count(*) FROM rtc_cbs_credencial").fetchone()[0] == 0

    posts = []
    original = httpx.Response(200, json=credito()).content

    def fluxo(req):
        if req.url.path == "/token": return token()
        if req.method == "POST":
            # Outra conexão testemunha que intenção está realmente COMMITADA
            # no instante anterior ao primeiro efeito externo simulado.
            posts.append(req.url.path)
            with rr._tx() as cx:
                assert cx.execute("SELECT estado FROM rtc_cbs_consulta WHERE id=%s",
                                  (rr.intencao,)).fetchone() == ("incerta",)
            return httpx.Response(201, json={"tiqueteSolicitacao": TICKET, "tEASegundos": 0})
        if "/situacao/" in req.url.path: return httpx.Response(200, json={"situacao": "CONCLUIDA"})
        if "/download/" in req.url.path: return httpx.Response(200, json={"urlAssinada": URL})
        assert str(req.url) == URL and "authorization" not in req.headers
        return httpx.Response(200, content=original)

    service = svc(rr, fluxo)
    uid = service.abrir(TipoConsultaCBS.DEBITOS)
    assert uid == rr.intencao and rr.estado(uid) == "pendente"
    with pytest.raises(FalhaCBS, match="CONSULTA_JA_RESERVADA"):
        service.abrir(TipoConsultaCBS.DEBITOS)
    with pytest.raises(FalhaCBS, match="CONSULTA_ANTERIOR_NAO_RESOLVIDA"):
        svc(repo(), fluxo).abrir(TipoConsultaCBS.DEBITOS)
    with pytest.raises(FalhaCBS, match="CONSULTA_FORA_DO_ESCOPO"):
        repo(esc_c).estado(uid)
    assert len(posts) == 1

    # Job retomado por outra instância/conexão; lease é exclusiva e fencing
    # impede que um resultado atrasado sobrescreva o estado.
    adiantar(rr, uid)
    retomada = repo(uid=uid)
    lease = retomada.adquirir(uid, "poll")
    with pytest.raises(FalhaCBS, match="CONSULTA_EM_USO"):
        repo(uid=uid).adquirir(uid, "poll")
    with pytest.raises(FalhaCBS, match="LEASE_OU_SITUACAO_INVALIDA"):
        retomada.concluir_poll(uid, uuid4(), SituacaoCBS.CONCLUIDA)
    retomada.liberar_com_falha(uid, lease)
    adiantar(rr, uid)
    service2 = svc(retomada, fluxo)
    assert service2.consultar(uid) is SituacaoCBS.CONCLUIDA
    assert service2.baixar(uid) == uid and retomada.estado(uid) == "baixada"
    with retomada._tx() as cx:
        enc, ticket_enc, digest, tamanho = cx.execute(
            "SELECT arquivo_enc,tiquete_enc,arquivo_sha256,arquivo_bytes FROM rtc_cbs_consulta WHERE id=%s",
            (uid,)).fetchone()
        import hashlib
        assert original not in enc and TICKET.encode() not in ticket_enc
        assert CODEC.decifrar(esc_a, uid, "arquivo", enc) == original
        assert digest == hashlib.sha256(original).hexdigest() and tamanho == len(original)
        assert cx.execute("SELECT count(*) FROM rtc_cbs_auditoria WHERE alvo_id=%s AND acao='download'",
                          (uid,)).fetchone()[0] == 1
        assert cx.execute("UPDATE rtc_cbs_auditoria SET acao='poll' WHERE alvo_id=%s", (uid,)).rowcount == 0
        from psycopg.errors import RaiseException
        with pytest.raises(RaiseException), cx.transaction():
            cx.execute("UPDATE rtc_cbs_consulta SET estado='incerta' WHERE id=%s", (uid,))
    with pytest.raises(FalhaCBS, match="DOWNLOAD_NAO_DISPONIVEL"):
        service2.baixar(uid)

    # Reserva conta inclusive em rejeição determinística; trocar segredo do
    # mesmo Client ID não reseta a cota. 1 sucesso + 3 rejeições = 4.
    def rejeitar(req):
        if req.url.path == "/token": return token()
        posts.append(req.url.path)
        return httpx.Response(400, json={"mensagemErro": "ficticio"})
    for _ in range(3):
        r = repo()
        with pytest.raises(FalhaCBS, match="REQUISICAO_INVALIDA"):
            svc(r, rejeitar).abrir(TipoConsultaCBS.DEBITOS)
        assert r.estado(r.intencao) == "rejeitada"
    assert rr.definir_credencial(ni_consumidor=TITULAR, client_id=client_a, client_secret="rotacao-lab") == cred_a
    with pytest.raises(FalhaCBS, match="COTA_LOCAL_ESGOTADA"):
        svc(repo(), rejeitar).abrir(TipoConsultaCBS.DEBITOS)
    assert len(posts) == 4

    # Timeout após intenção confirmada: nunca abrir novamente o mesmo tipo,
    # inclusive se a tentativa posterior só falhar na autenticação.
    r = repo()
    modo = ["timeout"]
    def incerto(req):
        if req.url.path == "/token":
            return token() if modo[0] == "timeout" else httpx.Response(401)
        posts.append(req.url.path)
        raise httpx.ReadTimeout("rede fictícia")
    s = svc(r, incerto)
    with pytest.raises(FalhaCBS, match="ABERTURA_INCERTA"):
        s.abrir(TipoConsultaCBS.CREDITOS)
    assert r.estado(r.intencao) == "incerta"
    with pytest.raises(FalhaCBS, match="CONSULTA_ANTERIOR_NAO_RESOLVIDA"):
        svc(repo(), fluxo).abrir(TipoConsultaCBS.CREDITOS)
    modo[0] = "unauth"
    # Força renovação do token temporário na MESMA instância após timeout.
    s._cliente._token = None
    with pytest.raises(FalhaCBS, match="NAO_AUTORIZADO"):
        s.abrir(TipoConsultaCBS.CREDITOS)
    assert r.estado(r.intencao) == "incerta" and len(posts) == 5

    # Duas conexões competem pelo mesmo tipo de consulta da empresa C.
    barrier, lock = Barrier(2), Lock()
    concorrentes = []
    def concorrente():
        rep = repo(esc_c)
        def trafego(req):
            if req.url.path == "/token":
                barrier.wait(timeout=10)
                return token()
            with lock:
                concorrentes.append(req.url.path)
            return httpx.Response(201, json={"tiqueteSolicitacao": "TC-LAB-concorrente", "tEASegundos": 0})
        try:
            return svc(rep, trafego).abrir(TipoConsultaCBS.PAGAMENTOS)
        except FalhaCBS as exc:
            return exc.codigo
    with ThreadPoolExecutor(max_workers=2) as pool:
        resultados = list(pool.map(lambda _: concorrente(), range(2)))
    assert len(concorrentes) == 1
    assert "CONSULTA_ANTERIOR_NAO_RESOLVIDA" in resultados

    rr.revogar_credencial()
    assert not rr.status_credencial()
    with pytest.raises(FalhaCBS, match="CREDENCIAL_NAO_CONFIGURADA"):
        rr.resolver(esc_a)

