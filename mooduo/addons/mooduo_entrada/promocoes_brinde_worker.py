"""Worker privado de remessa de brinde em homologação, DESLIGADO por padrão.

Nenhuma rota, agendamento, CLI ou canal invoca este serviço. Só um processo
dedicado, com segredo inacessível ao ERP web, poderá ativá-lo depois do
laboratório mTLS. A rede nunca é usada nos testes. Retorno assinado não é
autorização fiscal e não consome a reserva.
"""
from __future__ import annotations

import hashlib
import os
import ssl
import stat
from contextlib import contextmanager
from time import monotonic
from uuid import UUID

import httpx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from psycopg.pq import TransactionStatus

from mooduo import clock
from mooduo.addons.mooduo_catalogo import promocoes_uso as U
from mooduo.addons.mooduo_entrada import promocoes_brinde_atestado as A
from mooduo.addons.mooduo_entrada import promocoes_brinde_execucao as E
from mooduo.addons.mooduo_entrada import promocoes_brinde_intencao as I
from mooduo.addons.mooduo_entrada import promocoes_brinde_retorno as R
from mooduo.addons.mooduo_entrada import promocoes_brinde_tentativa as T

_FLAG = "MOODUO_BRINDE_WORKER_HOMOLOGACAO"
_KEY_FILE = "MOODUO_BRINDE_WORKER_CHAVE_PRIVADA_ARQUIVO"


def _credencial_worker():
    if os.environ.get(_FLAG) != "1":
        raise RuntimeError("Worker de brinde em homologação ainda desabilitado.")
    # Chave privada RAW de 32 bytes, montada SOMENTE no processo independente.
    # Nunca aceitar chave, caminho ou dados de captura do chamador.
    filename = os.environ.get(_KEY_FILE, "")
    if not os.path.isabs(filename) or not hasattr(os, "getuid") or not hasattr(os, "O_NOFOLLOW"):
        raise RuntimeError("Credencial privada isolada do worker não configurada.")
    try:
        fd = os.open(filename, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as f:
            info = os.fstat(f.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or stat.S_IMODE(info.st_mode) not in (0o400, 0o600) or info.st_size != 32):
                raise ValueError
            raw = f.read(33)
        if len(raw) != 32:
            raise ValueError
        key = Ed25519PrivateKey.from_private_bytes(raw)
    except (OSError, ValueError) as exc:
        raise RuntimeError("Credencial privada protegida do worker inválida.") from exc
    _, fingerprint = A._chave_fixa()
    pub = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    if hashlib.sha256(pub).hexdigest() != fingerprint:
        raise RuntimeError("Chave do worker não corresponde à chave pública fixada.")
    return key, fingerprint


@contextmanager
def _travas_sessao(conn, empresa):
    """Mantém as travas de cota e cenário fiscal entre os dois commits.

    A conexão deve ser dedicada (não emprestada de uma transação web).
    Falha ao desbloquear fecha a conexão, não a devolve com locks vivos.
    """
    if not conn.autocommit or conn.info.transaction_status != TransactionStatus.IDLE:
        raise RuntimeError("Worker exige conexão independente e ociosa.")
    cid = str(UUID(str(empresa)))
    adquiridas = []
    try:
        for k in (f"catalogo.promocao.uso:{cid}", f"mooduo:brinde:fiscal:{cid}"):
            if not conn.execute("SELECT pg_try_advisory_lock(hashtextextended(%s,0))", (k,)).fetchone()[0]:
                raise ValueError("Operação de brinde concorrente; não iniciar transmissão.")
            adquiridas.append(k)
        yield
    finally:
        try:
            for k in reversed(adquiridas):
                if not conn.execute("SELECT pg_advisory_unlock(hashtextextended(%s,0))", (k,)).fetchone()[0]:
                    raise RuntimeError("Trava de execução não liberada.")
        except Exception:
            conn.close()
            raise


def _requisicao_exata(envelope, url, execucao):
    parsed = httpx.URL(url)
    if (parsed.scheme != "https" or not parsed.host or parsed.userinfo or parsed.fragment
            or hashlib.sha256(str(parsed).encode()).hexdigest() != execucao["destino_sha256"]
            or hashlib.sha256(envelope).hexdigest() != execucao["requisicao_sha256"]):
        raise ValueError("Destino ou envelope não corresponde ao compromisso.")


def _preparar(env, canal, referencia, tentativa_id):
    """Núcleo transacional, sem rede ou chave de atestado.

    O uso e o certificado são novamente validados antes de criar o contexto
    TLS. A identidade retornada só poderá sair do worker após o COMMIT.
    """
    from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import confianca

    res = E._reservar_execucao(env, canal, referencia, tentativa_id=tentativa_id)
    uso = T._uso(env, canal, referencia)
    x = U._rows(env, "SELECT * FROM estoque_brinde_execucao WHERE company_id=%s AND id=%s",
                (env.company_id, res["execucao_id"]))[0]
    t = U._rows(env, "SELECT * FROM estoque_brinde_tentativa WHERE company_id=%s AND id=%s",
                (env.company_id, x["tentativa_id"]))[0]
    row = env.conn.execute("SELECT xml_assinado FROM estoque_brinde_xml_preparado WHERE company_id=%s AND uso_id=%s",
                           (env.company_id, uso["id"])).fetchone()
    if not row:
        raise ValueError("XML de execução indisponível.")
    xml = bytes(row[0])
    dados = I.persistir_preparacao(env, canal, referencia, documento=uso["snapshot"]["documento"], xml_assinado=xml)
    agora = clock.now()
    cert = I._certificado_objeto(env, dados["emitente_cnpj"], agora)
    der = cert.certificado_x509.public_bytes(serialization.Encoding.DER)
    if hashlib.sha256(der).hexdigest() != x["certificado_sha256"] or dados["ambiente"] != 2:
        raise ValueError("Certificado ou ambiente da execução mudou.")
    envelope, url, acao, prova = T._requisicao(dados, xml, operacao=t["operacao"], lote=t["lote"],
                                               agora=agora.astimezone(clock.fuso(env)))
    if (any(t[k] != v for k, v in prova.items()) or
            any(x[k] != dados[k] for k in ("xml_sha256", "certificado_sha256"))):
        raise ValueError("Compromissos da execução não conferem.")
    _requisicao_exata(envelope, url, x)
    tls = confianca.aplicar(cert.contexto_ssl())
    _conferir_tls(tls)
    return x, envelope, url, acao, tls


def _conferir_tls(tls):
    if (not isinstance(tls, ssl.SSLContext) or tls.verify_mode != ssl.CERT_REQUIRED
            or not tls.check_hostname or tls.minimum_version < ssl.TLSVersion.TLSv1_2):
        raise ValueError("Contexto TLS sem autenticação obrigatória do servidor.")


def _capturar_sessao(sessao, *, envelope, url, acao, execucao):
    """Núcleo de leitura, testado APENAS com MockTransport.

    Não assina e não persiste. A função operacional cria ela própria o
    transporte real, não aceita uma sessão fornecida pelo chamador.
    """
    _requisicao_exata(envelope, url, execucao)
    status = corpo = None
    estado = "falha"
    limite = monotonic() + 60
    cab = {"Content-Type": f'application/soap+xml; charset=utf-8; action="{acao}"',
           "Accept": "application/soap+xml, text/xml", "Accept-Encoding": "identity"}
    try:
        with sessao.stream("POST", url, content=envelope, headers=cab, follow_redirects=False) as resp:
            status = resp.status_code
            acumulado = bytearray()
            for bloco in resp.iter_raw():
                if monotonic() > limite:
                    estado, status = "timeout", None
                    break
                if len(acumulado)+len(bloco) > R._MAX_RESPOSTA:
                    estado = "excedeu_limite"
                    break
                acumulado.extend(bloco)
            else:
                if monotonic() > limite:
                    estado, status = "timeout", None
                else:
                    corpo, estado = bytes(acumulado), "resposta"
    except httpx.TimeoutException:
        estado, status, corpo = "timeout", None, None
    except httpx.HTTPError:
        estado, status, corpo = "falha", None, None
    return {"estado_transporte": estado, "status_http": status, "resposta": corpo,
            "resposta_sha256": hashlib.sha256(corpo).hexdigest() if corpo is not None else None}


def _capturar_mtls(tls, *, envelope, url, acao, execucao):
    _conferir_tls(tls)
    _requisicao_exata(envelope, url, execucao)
    # Sem transporte injetável no worker, proxy, redirect ou retry.
    with httpx.HTTPTransport(verify=tls, retries=0, trust_env=False, http2=False,
                             limits=httpx.Limits(max_connections=1, max_keepalive_connections=0)) as tr:
        with httpx.Client(transport=tr, trust_env=False, follow_redirects=False,
                          timeout=httpx.Timeout(15.0, connect=10.0)) as sessao:
            return _capturar_sessao(sessao, envelope=envelope, url=url, acao=acao, execucao=execucao)


def _guardar(env, registro):
    rows = U._rows(env, "SELECT * FROM estoque_brinde_execucao WHERE company_id=%s AND id=%s",
                   (env.company_id, registro["execucao_id"]))
    if len(rows) != 1:
        raise ValueError("Execução não pertence à empresa ativa.")
    ret = A.verificar_atestado(rows[0], registro, agora=clock.now())
    campos = (*A._IDS, "operacao", *A._HASHES, "execucao_criada_em", "recebido_em", "origem",
              "chave_atestado_sha256", "assinatura", "status_http", "estado_transporte",
              "resposta", "resposta_sha256", "autor_id")
    registro = {**registro, "autor_id": env.user_id}
    env.conn.execute("INSERT INTO estoque_brinde_retorno_atestado(" + ",".join(campos) + ") VALUES(" +
                     ",".join(["%s"]*len(campos)) + ")", tuple(registro[k] for k in campos))
    # Até a conciliação fiscal independente, todo resultado é incerto:
    # consulta posterior supervisionada pode usar a mesma chave, nunca reenviar.
    if registro["operacao"] == "autorizacao":
        env.conn.execute("INSERT INTO estoque_brinde_intencao_evento(company_id,uso_id,acao,autor_id) "
                         "VALUES(%s,%s,'retorno_desconhecido',%s) ON CONFLICT DO NOTHING",
                         (env.company_id, registro["uso_id"], env.user_id))
    return ret


def executar(conn, *, empresa, autor, canal, referencia, tentativa_id):
    """Entrada privada do worker dedicado, não é chamada por nenhum canal.

    ATENÇÃO: o futuro processo só pode ser ativado em homologação após
    validações operacionais. A execução comprometida não é repetível, mesmo
    se a captura ou o COMMIT posterior falhar. Não aceita corpo, URL, XML,
    chave, transporte injetado ou retorno arbitrário.
    """
    key, fingerprint = _credencial_worker()
    with _travas_sessao(conn, empresa):
        with T._transacao_duravel(conn, empresa=empresa, autor=autor) as env:
            x, envelope, url, acao, tls = _preparar(env, canal, referencia, tentativa_id)
        # A transação de topo já comitou; nunca se comunica em savepoint.
        # Nenhum certificado, número ou XML é criado depois deste ponto.
        captura = _capturar_mtls(tls, envelope=envelope, url=url, acao=acao, execucao=x)
        registro = {k: x[k] for k in (*A._IDS[1:], *A._HASHES, "operacao")}
        registro.update(execucao_id=x["id"], execucao_criada_em=x["criado_em"], recebido_em=clock.now(),
                        origem="worker_mtls_v1", chave_atestado_sha256=fingerprint, **captura)
        # O único signer está aqui, depois da própria captura mTLS. Não há
        # serviço genérico de assinatura ou caminho de fixture até este bloco.
        registro["assinatura"] = key.sign(A._payload(registro))
        with T._transacao_duravel(conn, empresa=empresa, autor=autor) as env:
            ret = _guardar(env, registro)
        return {**ret, "estado": "retorno_atestado_pendente_conciliacao", "permite_consumir": False}
