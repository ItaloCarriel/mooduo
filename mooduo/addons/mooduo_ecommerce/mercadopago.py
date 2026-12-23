"""Checkout Pro: preferências e confirmações assinadas; sem cartão no ERP."""

from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import logging
import re
import time
import uuid
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit

import httpx
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb

from ... import db
from ...config import settings
from ...orm import Filter
from . import servico as S

log = logging.getLogger(__name__)
PIX = uuid.UUID("4e82f262-6250-4128-8031-0c1343475fa1")
CARTAO = uuid.UUID("94a611b3-67db-4d89-8fc3-42d701b9a3c7")
IDS = {PIX: "pix", CARTAO: "cartao"}
ROTULOS = {"pix": "Mercado Pago · Pix", "cartao": "Mercado Pago · Cartão de crédito"}
CHECKOUT_HOSTS = {"www.mercadopago.com.br", "mercadopago.com.br", "www.mercadopago.com", "mercadopago.com"}
API = "https://api.mercadopago.com"
TIPOS = {"credit_card", "debit_card", "prepaid_card", "ticket", "bank_transfer", "digital_currency",
         "account_money", "voucher_card", "crypto_transfer"}
ID_PAGAMENTO = re.compile(r"[0-9]{1,24}", re.ASCII)
ID_PROVEDOR = re.compile(r"[A-Za-z0-9_.-]{1,120}", re.ASCII)


class ErroMercadoPago(S.LojaErro):
    pass


def _one(env, sql, args=()):
    rows = S._rows(env, sql, args)
    return rows[0] if rows else None


def _fernet():
    derivada = HKDF(algorithm=hashes.SHA256(), length=32, salt=None,
                    info=b"mooduo:ecommerce:mercadopago:v1").derive(settings.secret_key.encode())
    return Fernet(base64.urlsafe_b64encode(derivada))


def _cifrar(valor):
    return _fernet().encrypt(valor.encode()).decode()


def _abrir(cifra):
    try:
        return _fernet().decrypt(cifra.encode("ascii")).decode()
    except (ValueError, InvalidToken) as exc:
        raise ErroMercadoPago("A credencial salva precisa ser atualizada.") from exc


def _segredo(valor):
    if not isinstance(valor,str) or not re.fullmatch(r"[A-Za-z0-9_.-]{16,500}",valor):
        raise ErroMercadoPago("Informe o Access Token e a assinatura fornecidos pelo Mercado Pago.")
    return valor


def origem_publica(valor):
    try:
        p = urlsplit(valor.strip())
        host = p.hostname or ""
        if host and "." in host:
            try:
                ipaddress.ip_address(host)
            except ValueError:
                if (p.scheme == "https" and p.path in {"","/"} and not (p.username or p.password or p.query or p.fragment)
                        and p.port in (443,None) and re.fullmatch(r"[a-z0-9.-]{4,253}",host)
                        and all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?",parte)
                                for parte in host.split(".")) and not host.endswith((".local",".localhost",".test",".invalid",".internal"))):
                    return "https://" + host
    except ValueError:
        pass
    raise ErroMercadoPago("Informe a origem pública do Mooduo, somente HTTPS e sem caminho.")


def url_checkout(valor):
    if not isinstance(valor,str) or any(ord(c)<33 or c=="\\" for c in valor):
        return None
    try:
        p = urlsplit(valor)
        if (p.scheme == "https" and p.hostname in CHECKOUT_HOSTS and p.port in (443,None)
                and p.username is None and p.password is None
                and p.path.startswith(("/checkout/","/mlb/checkout/")) and not p.fragment):
            return valor
    except ValueError:
        pass
    return None


class ClienteMP:
    def __init__(self, acesso):
        self.acesso = acesso

    def _http(self, metodo, path, *, dados=None):
        try:
            with httpx.Client(timeout=8,follow_redirects=False,trust_env=False) as c:
                r = c.request(metodo,API+path,json=dados,headers={"Authorization":"Bearer "+self.acesso})
            r.raise_for_status()
            return r.json(parse_float=Decimal)
        except (httpx.HTTPError,ValueError) as exc:
            raise ErroMercadoPago("Não foi possível confirmar a operação com o Mercado Pago.") from exc

    def vendedor(self):
        dados = self._http("GET","/users/me")
        cid = str(dados.get("id","")) if isinstance(dados,dict) else ""
        if not ID_PAGAMENTO.fullmatch(cid) or dados.get("site_id") != "MLB":
            raise ErroMercadoPago("A credencial não pertence a uma conta brasileira do Mercado Pago.")
        return cid

    def meios(self):
        dados = self._http("GET","/v1/payment_methods")
        if not isinstance(dados,list):
            raise ErroMercadoPago("Não foi possível conferir os meios do Mercado Pago.")
        return [m for m in dados if isinstance(m,dict) and isinstance(m.get("id"),str)
                and ID_PROVEDOR.fullmatch(m["id"]) and isinstance(m.get("payment_type_id"),str)
                and ID_PROVEDOR.fullmatch(m["payment_type_id"])]

    def criar(self,dados):
        return self._http("POST","/checkout/preferences",dados=dados)

    def consultar(self,pagamento_id):
        if not ID_PAGAMENTO.fullmatch(pagamento_id):
            raise ErroMercadoPago("Código de pagamento inválido.")
        return self._http("GET","/v1/payments/"+pagamento_id)


def _ativa(env):
    return _one(env,"SELECT * FROM ecommerce_mp_config WHERE company_id=%s AND ativo",(env.company_id,))


def definicoes(env):
    row = _ativa(env)
    if row:
        return {k:row[k] for k in ("ativo","pix","cartao","origem","vendedor","diario_id","baixa_automatica")}
    return {"ativo":False,"pix":False,"cartao":False,"origem":"","vendedor":"","diario_id":None,"baixa_automatica":False}


def diarios(env):
    return env["fin.diario"].search(Filter.and_(Filter.eq("company_id",env.company_id),
                                                Filter.in_("tipo",["banco","caixa"])),order="nome")


def configurar(env, *, ativo, pix, cartao, origem, acesso, assinatura, diario_id=None, baixar=False):
    if not env.company_id:
        raise ErroMercadoPago("Selecione a empresa da loja.")
    if not ativo:
        env.conn.execute("UPDATE ecommerce_mp_config SET ativo=false WHERE company_id=%s AND ativo",(env.company_id,))
        return
    if not (pix or cartao):
        raise ErroMercadoPago("Habilite pelo menos uma forma de pagamento.")
    if not settings.scheduler_interval_seconds:
        raise ErroMercadoPago("Ative o agendador antes de receber pelo Mercado Pago.")
    base = origem_publica(origem)
    if baixar and not diario_id:
        raise ErroMercadoPago("Escolha o diário para a baixa automática.")
    if diario_id:
        diario = env["fin.diario"].browse([diario_id])
        if not diario or diario.company_id!=env.company_id or diario.tipo not in {"banco","caixa"}:
            raise ErroMercadoPago("Selecione um diário bancário ou caixa desta empresa.")
        if not (diario.conta_padrao_id or diario.conta_bancaria_id):
            raise ErroMercadoPago("O diário precisa ter uma conta bancária ou conta padrão.")
    env.conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",("ecommerce-mp:"+str(env.company_id),))
    anterior = _ativa(env)
    acesso = _segredo(acesso or (_abrir(anterior["acesso_cifrado"]) if anterior else ""))
    assinatura = _segredo(assinatura or (_abrir(anterior["assinatura_cifrada"]) if anterior else ""))
    if acesso.startswith("TEST-"):
        raise ErroMercadoPago("Cadastre o Access Token de produção no ambiente da loja.")
    cliente = ClienteMP(acesso)
    vendedor = cliente.vendedor()
    # Confere que os métodos escolhidos constam para a credencial usada no checkout.
    disponiveis = cliente.meios()
    for metodo, habilitado in (("pix",pix),("cartao",cartao)):
        if habilitado:
            _filtros(metodo,disponiveis)
    env.conn.execute("UPDATE ecommerce_mp_config SET ativo=false WHERE company_id=%s AND ativo",(env.company_id,))
    env.conn.execute("""INSERT INTO ecommerce_mp_config
        (id,company_id,ativo,pix,cartao,origem,vendedor,acesso_cifrado,assinatura_cifrada,diario_id,baixa_automatica)
        VALUES (%s,%s,true,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (uuid.uuid4(),env.company_id,pix,cartao,base,vendedor,_cifrar(acesso),_cifrar(assinatura),diario_id,baixar))


def _centavos(total):
    return int(S.moeda(total)*100)


def opcoes(env,total):
    if not settings.scheduler_interval_seconds or not 100<=_centavos(total)<=999999999:
        return []
    cfg = _ativa(env)
    return [{"id":pid,"nome":ROTULOS[metodo],"tipo":"mercado_pago",
             "componentes": ("pix",) if metodo == "pix" else ("cartao_credito",)} for pid,metodo in IDS.items()
            if cfg and cfg[metodo]]


def reservar(env,pid,total,pagamento_id):
    metodo = IDS.get(pagamento_id)
    cfg = _ativa(env)
    centavos = _centavos(total)
    if not cfg or not metodo or not cfg[metodo] or not settings.scheduler_interval_seconds or not 100<=centavos<=999999999:
        raise ErroMercadoPago("O meio Mercado Pago não está disponível para este pedido.")
    env.conn.execute("""INSERT INTO ecommerce_mp_checkout
        (id,company_id,pedido_id,config_id,metodo,centavos,expira_em,diario_id,baixa_automatica)
        VALUES (%s,%s,%s,%s,%s,%s,now()+interval '1 hour',%s,%s)""",
        (uuid.uuid4(),env.company_id,pid,cfg["id"],metodo,centavos,cfg["diario_id"],cfg["baixa_automatica"]))


def para_pedido(env,pid):
    ch = _one(env,"""SELECT id,estado,url,expira_em,pago_em,metodo,pagamento_id,financeiro,diario_id,reembolsado_centavos,reembolso_verificado_em,centavos
        FROM ecommerce_mp_checkout WHERE company_id=%s AND pedido_id=%s""",(env.company_id,pid))
    if ch is not None:
        if ch["estado"] in {"fila","aberto"} and ch["expira_em"] <= datetime.now(timezone.utc):
            ch["estado"] = "expirado"
        ch["url"] = url_checkout(ch["url"]) if ch["estado"] == "aberto" else None
        ch["provedor"] = "Mercado Pago"
    return ch


def _filtros(metodo, meios):
    def permitido(item):
        return (item["id"]=="pix" and item["payment_type_id"]=="bank_transfer") if metodo=="pix" else (
            item["payment_type_id"]=="credit_card")
    if not any(permitido(m) and m.get("status")=="active" for m in meios):
        raise ErroMercadoPago("O meio selecionado não está disponível na conta Mercado Pago.")
    tipo = "bank_transfer" if metodo=="pix" else "credit_card"
    return {
        "excluded_payment_types":[{"id":t} for t in sorted((TIPOS|{m["payment_type_id"] for m in meios})-{tipo})],
        "excluded_payment_methods":[{"id":m} for m in sorted(
            {x["id"] for x in meios if x["payment_type_id"]==tipo and not permitido(x)})],
        **({"default_payment_method_id":"pix"} if metodo=="pix" else {}),
    }


def _preferencia(ch,cliente):
    data = cliente.meios()
    aviso = f'{ch["origem"]}/api/ecommerce/mercado-pago/{ch["company_id"]}/{ch["id"]}?source_news=webhooks'
    volta = f'{ch["origem"]}/s/{ch["subdominio"]}{S.LOJA}/pedido-recebido'
    if ch["dominio_status"] == "verificado" and ch["dominio_personalizado"]:
        volta = origem_publica("https://"+ch["dominio_personalizado"])+S.LOJA+"/pedido-recebido"
    return {"items":[{"id":ch["numero"],"title":"Pedido "+ch["numero"],"currency_id":"BRL","quantity":1,
                      "unit_price":float(Decimal(ch["centavos"])/100)}],
            "payment_methods":_filtros(ch["metodo"],data),
            "external_reference":str(ch["id"]),"notification_url":aviso,
            "back_urls":{"success":volta,"failure":volta,"pending":volta},"auto_return":"approved",
            "binary_mode":True,"expires":True,
            "expiration_date_from":ch["criado_em"].isoformat(timespec="milliseconds"),
            "expiration_date_to":ch["expira_em"].isoformat(timespec="milliseconds")}


def gerar_um(cid):
    with db.pooled_env(user_id=None,company_id=cid,company_ids=[cid]) as env:
        ch = _one(env,"""SELECT c.*,p.numero,s.subdominio,s.dominio_status,s.dominio_personalizado,g.origem,g.vendedor,g.acesso_cifrado
            FROM ecommerce_mp_checkout c JOIN ecommerce_pedido p ON p.company_id=c.company_id AND p.id=c.pedido_id
            JOIN ecommerce_mp_config g ON g.company_id=c.company_id AND g.id=c.config_id
            JOIN site_site s ON s.company_id=p.company_id AND s.id=p.site_id
            WHERE c.company_id=%s AND c.estado='fila' AND c.expira_em>now()+interval '1 minute'
            AND p.estado IN ('pendente','recebido') AND g.ativo AND s.no_ar
            ORDER BY c.criado_em LIMIT 1 FOR UPDATE OF c SKIP LOCKED""",(cid,))
        if not ch:
            return False
        env.conn.execute("UPDATE ecommerce_mp_checkout SET estado='enviando',enviado_em=now() WHERE company_id=%s AND id=%s",
                         (cid,ch["id"]))
    url = preferencia = None
    try:
        cliente = ClienteMP(_abrir(ch["acesso_cifrado"]))
        r = cliente.criar(_preferencia(ch,cliente))
        if isinstance(r,dict) and str(r.get("collector_id"))==ch["vendedor"] and r.get("external_reference")==str(ch["id"]):
            pid = r.get("id")
            if isinstance(pid,str) and ID_PROVEDOR.fullmatch(pid):
                preferencia, url = pid,url_checkout(r.get("init_point"))
    except ErroMercadoPago:
        pass
    with db.pooled_env(user_id=None,company_id=cid,company_ids=[cid]) as env:
        env.conn.execute("""UPDATE ecommerce_mp_checkout SET url=%s,preferencia=%s,
            estado=CASE WHEN estado='enviando' THEN %s ELSE estado END WHERE company_id=%s AND id=%s""",
            (url,preferencia,"aberto" if url else "incerto",cid,ch["id"]))
    return True


def assinatura_valida(segredo,valor,request_id,pagamento_id,*,agora=None):
    if (not ID_PAGAMENTO.fullmatch(pagamento_id) or not ID_PROVEDOR.fullmatch(request_id)
            or len(valor)>300):
        return False
    partes = {}
    for parte in valor.split(","):
        k,sep,v = parte.strip().partition("=")
        if not sep or k in partes:
            return False
        partes[k] = v
    ts, mac = partes.get("ts",""),partes.get("v1","")
    if not re.fullmatch(r"[0-9]{10}(?:[0-9]{3})?",ts) or not re.fullmatch(r"[a-f0-9]{64}",mac):
        return False
    segundos = int(ts)/(1000 if len(ts)==13 else 1)
    if abs((time.time() if agora is None else agora)-segundos)>900:
        return False
    mensagem = f"id:{pagamento_id};request-id:{request_id};ts:{ts};"
    esperado = hmac.new(segredo.encode(),mensagem.encode(),hashlib.sha256).hexdigest()
    return hmac.compare_digest(esperado,mac)


def avisar(env,checkout,signature,request_id,pagamento_id):
    ch = _one(env,"""SELECT g.assinatura_cifrada FROM ecommerce_mp_checkout c
        JOIN ecommerce_mp_config g ON g.company_id=c.company_id AND g.id=c.config_id
        WHERE c.company_id=%s AND c.id=%s AND c.estado!='fila'""",(env.company_id,checkout))
    if not ch or not assinatura_valida(_abrir(ch["assinatura_cifrada"]),signature,request_id,pagamento_id):
        return False
    env.conn.execute("""INSERT INTO ecommerce_mp_evento(id,company_id,checkout_id,pagamento_id,request_id)
        VALUES (%s,%s,%s,%s,%s) ON CONFLICT(checkout_id,request_id) DO NOTHING""",
        (uuid.uuid4(),env.company_id,checkout,pagamento_id,request_id))
    return True


def _identidade_pagamento(data,ch,pagamento_id):
    try:
        montante = Decimal(str(data["transaction_amount"]))*100
        return (str(data["id"])==pagamento_id and data["external_reference"]==str(ch["id"])
                and str(data["collector_id"])==ch["vendedor"] and data["live_mode"] is True
                and data["currency_id"]=="BRL" and montante==ch["centavos"]
                and ((ch["metodo"]=="pix" and data["payment_method_id"]=="pix" and data["payment_type_id"]=="bank_transfer")
                     or (ch["metodo"]=="cartao" and data["payment_type_id"]=="credit_card")))
    except (KeyError,TypeError,InvalidOperation,ValueError):
        return False


def _valida_pagamento(data,ch,pagamento_id):
    try:
        return (_identidade_pagamento(data,ch,pagamento_id)
                and Decimal(str(data.get("transaction_amount_refunded") or 0)) == 0)
    except (TypeError,InvalidOperation,ValueError):
        return False


def _reembolso_verificado(data,ch,pagamento_id):
    """Só o GET do pagamento original pode comprovar reembolso, em centavos."""
    if not ch.get("pago_em") or ch.get("pagamento_id") != pagamento_id or not _identidade_pagamento(data,ch,pagamento_id):
        return 0
    try:
        valor = Decimal(str(data["transaction_amount_refunded"]))*100
        if not valor.is_finite() or valor != valor.to_integral_value() or not 0 < valor <= ch["centavos"]:
            return 0
        if data.get("status") == "refunded" and valor == ch["centavos"]:
            return int(valor)
        if (data.get("status") == "approved" and data.get("status_detail") == "partially_refunded"
                and valor < ch["centavos"]):
            return int(valor)
    except (KeyError,TypeError,InvalidOperation,ValueError):
        pass
    return 0


def _registrar_reembolso(env,ch,valor):
    """Preserva a evidência financeira sem inventar cancelamento da venda vinculada."""
    if valor < ch["reembolsado_centavos"]:
        return
    env.conn.execute("""UPDATE ecommerce_mp_checkout SET estado='divergencia',
        reembolsado_centavos=%s,reembolso_verificado_em=CASE
            WHEN reembolsado_centavos < %s THEN now() ELSE reembolso_verificado_em END
        WHERE company_id=%s AND id=%s""", (valor,valor,env.company_id,ch["id"]))
    if valor != ch["centavos"]:
        return
    # O savepoint interno conserva a evidência acima mesmo que a venda esteja
    # em processamento ou precise de conciliação do Financeiro/Estoque.
    from . import promocoes
    from ..mooduo_fatura.servico import FaturaErro
    from psycopg.errors import LockNotAvailable

    try:
        promocoes.estornar_reembolsado(env,ch["pedido_id"],ch["id"])
    except (FaturaErro, LockNotAvailable):
        pass  # reprocessamento pelo operador após conferir os documentos


def _evento(env,e,estado):
    espera = min(1800,30*2**min(e["tentativas"],6))
    env.conn.execute("""UPDATE ecommerce_mp_evento SET estado=%s,tentativas=tentativas+1,
            proxima_em=now()+%s*interval '1 second' WHERE company_id=%s AND id=%s""",
        (estado,espera,env.company_id,e["id"]))


def confirmar_um(env):
    e = _one(env,"""SELECT * FROM ecommerce_mp_evento
        WHERE company_id=%s AND estado='fila' AND proxima_em<=now()
        ORDER BY proxima_em LIMIT 1 FOR UPDATE SKIP LOCKED""",(env.company_id,))
    if not e:
        return False
    ch = _one(env,"""SELECT c.*,g.vendedor,g.acesso_cifrado,p.estado AS pedido_estado FROM ecommerce_mp_checkout c
        JOIN ecommerce_mp_config g ON g.company_id=c.company_id AND g.id=c.config_id
        JOIN ecommerce_pedido p ON p.company_id=c.company_id AND p.id=c.pedido_id
        WHERE c.company_id=%s AND c.id=%s FOR UPDATE OF c,p""",(env.company_id,e["checkout_id"]))
    try:
        data = ClienteMP(_abrir(ch["acesso_cifrado"])).consultar(e["pagamento_id"])
    except ErroMercadoPago:
        data = None
    if not isinstance(data,dict):
        _evento(env,e,"fila" if e["tentativas"]<7 else "divergencia")
        return True
    # O MAC do provedor autentica o ID, não o endereço que recebeu o aviso.
    # Um aviso válido entregue no checkout errado não deve alterar o outro pedido.
    if (str(data.get("id")) != e["pagamento_id"] or data.get("external_reference") != str(ch["id"])
            or str(data.get("collector_id")) != ch["vendedor"]):
        _evento(env,e,"divergencia")
        return True
    st = data.get("status")
    mesmo = ch["pagamento_id"]==e["pagamento_id"]
    reembolso = _reembolso_verificado(data,ch,e["pagamento_id"])
    if reembolso:
        with env.conn.transaction():
            _registrar_reembolso(env,ch,reembolso)
        _evento(env,e,"ok")
        return True
    # Um evento antigo de aprovação não reativa uma cobrança já reembolsada.
    if mesmo and ch["reembolsado_centavos"]:
        _evento(env,e,"divergencia")
        return True
    if st in {"pending","in_process","authorized","in_mediation"}:
        _evento(env,e,"fila" if e["tentativas"]<7 else "divergencia")
        return True
    if st in {"rejected","cancelled","refunded","charged_back"} and not mesmo:
        _evento(env,e,"ok")
        return True
    if st != "approved" or data.get("status_detail") != "accredited" or not _valida_pagamento(data,ch,e["pagamento_id"]) or (
            ch["pedido_estado"] in {"cancelado","pago"} and not mesmo) or (ch["pago_em"] and not mesmo):
        _evento(env,e,"divergencia")
        env.conn.execute("UPDATE ecommerce_mp_checkout SET estado='divergencia' WHERE company_id=%s AND id=%s",
                         (env.company_id,ch["id"]))
        return True
    if mesmo:
        _evento(env,e,"ok")
        return True
    try:
        with env.conn.transaction():
            env.conn.execute("""UPDATE ecommerce_mp_checkout SET estado='pago',pagamento_id=%s,pago_em=now()
                WHERE company_id=%s AND id=%s""",(e["pagamento_id"],env.company_id,ch["id"]))
            from . import promocoes
            promocoes.finalizar(env, ch["pedido_id"], "confirmado")
            env.conn.execute("UPDATE ecommerce_pedido SET estado='pago' WHERE company_id=%s AND id=%s",
                             (env.company_id,ch["pedido_id"]))
    except UniqueViolation:
        _evento(env,e,"divergencia")
        env.conn.execute("UPDATE ecommerce_mp_checkout SET estado='divergencia' WHERE company_id=%s AND id=%s",
                        (env.company_id,ch["id"]))
    else:
        _evento(env,e,"ok")
    return True


def tentar_baixa(env,pid=None):
    """Aplicar ao contas a receber é idempotente e separado da confirmação do gateway."""
    if pid is None:
        cfg = _ativa(env)
        if not cfg or not cfg["baixa_automatica"]:
            return None
    ch = _one(env,"""SELECT c.* FROM ecommerce_mp_checkout c
       JOIN ecommerce_pedido p ON p.id=c.pedido_id AND p.company_id=c.company_id
       WHERE c.company_id=%s AND c.estado='pago' AND c.diario_id IS NOT NULL
         AND c.financeiro!='baixada' AND p.venda_id IS NOT NULL
         AND ((%s::uuid IS NOT NULL AND p.id=%s) OR (%s::uuid IS NULL AND c.baixa_automatica
              AND c.financeiro='pendente'
              AND (c.financeiro_tentado_em IS NULL OR c.financeiro_tentado_em<now()-interval '2 minutes')))
       ORDER BY c.pago_em LIMIT 1 FOR UPDATE OF c SKIP LOCKED""",(env.company_id,pid,pid,pid))
    if not ch:
        return None
    from .online import _baixa

    try:
        with env.conn.transaction():
            estado,ids = _baixa(env,ch)
    except ValueError:
        estado,ids = "divergencia",None
    env.conn.execute("""UPDATE ecommerce_mp_checkout SET financeiro=%s,baixa_ids=%s,financeiro_tentado_em=now()
                      WHERE company_id=%s AND id=%s""",(estado,Jsonb(ids) if ids is not None else None,env.company_id,ch["id"]))
    return estado


def tick():
    with db.init_pool().connection() as conn:
        empresas = [r[0] for r in conn.execute("SELECT id FROM core_company")]
    for cid in empresas:
        try:
            with db.pooled_env(user_id=None,company_id=cid,company_ids=[cid]) as env:
                env.conn.execute("""UPDATE ecommerce_mp_checkout SET estado='incerto'
                    WHERE company_id=%s AND estado='enviando' AND enviado_em<now()-interval '3 minutes'""",(cid,))
            for _ in range(3):
                if not gerar_um(cid):
                    break
            for _ in range(8):
                with db.pooled_env(user_id=None,company_id=cid,company_ids=[cid]) as env:
                    if not confirmar_um(env):
                        break
            with db.pooled_env(user_id=None,company_id=cid,company_ids=[cid]) as env:
                tentar_baixa(env)
        except Exception:  # noqa: BLE001 - nunca registra URL assinada, token ou resposta do provedor
            log.error("Fila Mercado Pago da loja aguarda conferência.")
