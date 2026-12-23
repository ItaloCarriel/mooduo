"""Recebe Pix/cartão no checkout da InfinitePay, sem tratar o aviso como prova."""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import logging
import re
import uuid
from datetime import datetime, timezone
from urllib.parse import urlsplit

from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb

from ... import db
from ...config import settings
from ...orm import Filter
from ..mooduo_infinitepay import credenciais
from ..mooduo_infinitepay.cliente import Cliente, InfinitePayErro, pagamento_valido, url_https
from . import servico as S

log = logging.getLogger(__name__)
OPCAO = uuid.UUID("83a48744-1a70-4350-982e-4760512d6cde")
ROTULO = "InfinitePay · Pix ou cartão"
DADOS_SEGUROS = re.compile(r"[a-zA-Z0-9_.-]{1,120}")


def checkout_url(valor):
    if not isinstance(valor,str) or not valor or any(c.isspace() or c == chr(92) for c in valor):
        return None
    try:
        url = urlsplit(valor)
        if (url.scheme == "https" and url.hostname in
                {"checkout.infinitepay.io","checkout.infinitepay.com.br","buy.infinitepay.io"}
                and url.port in (None,443) and "@" not in url.netloc and url.path.strip("/")):
            return valor
    except ValueError:
        return None
    return None


def _one(env, sql, args=()):
    rows = S._rows(env, sql, args)
    return rows[0] if rows else None


def _instalado(env):
    return env.conn.execute(
        "SELECT 1 FROM mooduo_module_state WHERE name='mooduo_infinitepay' AND state='installed'"
    ).fetchone() is not None


def _conta(env, *, validar=True, cfg_id=None, handle=None):
    if not _instalado(env):
        return None
    row = _one(env, """SELECT id,diario_id,handle,segredo_ref,url_publica
         FROM infinitepay_config WHERE company_id=%s AND (%s::uuid IS NULL OR id=%s)
         AND (ativo OR %s::text IS NOT NULL)""", (env.company_id,cfg_id,cfg_id,handle))
    if not row or (handle is not None and row["handle"] != handle):
        return None
    if validar:
        try:
            base = url_https(row["url_publica"])
            host = urlsplit(base).hostname or ""
            if urlsplit(base).path or "." not in host or host.endswith((".local",".internal",".localhost")):
                return None
            try:
                ip = ipaddress.ip_address(host)
            except ValueError:
                pass
            else:
                if not ip.is_global:
                    return None
            diario = env["fin.diario"].browse([row["diario_id"]])
            if not diario or diario.company_id != env.company_id or diario.tipo not in {"banco","caixa"}:
                return None
            if not DADOS_SEGUROS.fullmatch(row["handle"]):
                return None
            credenciais.chave_da_empresa(env,env.company_id,row["segredo_ref"])
        except (ValueError,TypeError):
            return None
    return row


def definicoes(env):
    linha = _one(env,"SELECT ativo,pix,baixa_automatica FROM ecommerce_infinitepay_config WHERE company_id=%s",(env.company_id,))
    return {**(linha or {"ativo":False,"pix":True,"baixa_automatica":False}),"pronta":_conta(env) is not None,
            "instalada":_instalado(env)}


def configurar(env, *, ativo, pix, baixar):
    if ativo and not _conta(env):
        raise S.LojaErro("Configure a conta InfinitePay da empresa, o diário e a URL pública antes de ativar.")
    if ativo and not settings.scheduler_interval_seconds:
        raise S.LojaErro("O agendador precisa estar ativo para confirmar e conciliar pagamentos.")
    env.conn.execute("""INSERT INTO ecommerce_infinitepay_config(company_id,ativo,pix,baixa_automatica)
        VALUES (%s,%s,%s,%s) ON CONFLICT(company_id) DO UPDATE SET ativo=EXCLUDED.ativo,pix=EXCLUDED.pix,
        baixa_automatica=EXCLUDED.baixa_automatica""", (env.company_id,ativo,pix,ativo and baixar))


def _selecionada(env):
    if not settings.scheduler_interval_seconds:
        return None
    dados = env.conn.execute("""SELECT pix FROM ecommerce_infinitepay_config WHERE company_id=%s AND ativo""",
                             (env.company_id,)).fetchone()
    conta = _conta(env) if dados else None
    return {**conta,"pix":dados[0]} if conta else None


def _centavos(total):
    return int(S.moeda(total)*100)


def opcoes(env, total):
    cfg = _selecionada(env) if 100 <= _centavos(total) <= 999999999 else None
    if cfg:
        return [{"id":OPCAO,"nome":ROTULO if cfg["pix"] else "InfinitePay · Cartão","tipo":"infinitepay",
                 "componentes": ("cartao_credito", "pix") if cfg["pix"] else ("cartao_credito",)}]
    return []


def reservar(env, pid, total):
    conta = _selecionada(env)
    centavos = _centavos(total)
    if not conta or not 100 <= centavos <= 999999999:
        raise S.LojaErro("O pagamento online não está disponível para este pedido.")
    env.conn.execute("""INSERT INTO ecommerce_infinitepay_checkout
       (id,company_id,pedido_id,config_id,diario_id,handle,segredo_ref,base_url,pix,centavos,expira_em)
       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,now()+interval '1 hour')""",
       (uuid.uuid4(),env.company_id,pid,conta["id"],conta["diario_id"],conta["handle"],conta["segredo_ref"],
        url_https(conta["url_publica"]),conta["pix"],centavos))


def para_pedido(env,pid):
    return _one(env,"""SELECT id,estado,url,expira_em,pago_em,metodo,pago_centavos,financeiro
                      FROM ecommerce_infinitepay_checkout WHERE company_id=%s AND pedido_id=%s""",(env.company_id,pid))


def para_visitante(env, site, numero, chave):
    try:
        chave = uuid.UUID(chave)
    except (ValueError, TypeError, AttributeError):
        return None
    pedido = _one(env,"""SELECT id FROM ecommerce_pedido WHERE company_id=%s AND site_id=%s AND numero=%s AND chave=%s""",
                  (env.company_id,site.id,numero,chave))
    if not pedido:
        return None
    ch = para_pedido(env,pedido["id"])
    if not ch:
        return None
    if ch["estado"] in {"fila","enviando"} and ch["expira_em"] <= datetime.now(timezone.utc):
        ch["estado"] = "expirado"
    ch["url"] = (checkout_url(ch["url"]) if ch["estado"] == "aberto"
                 and ch["expira_em"] > datetime.now(timezone.utc) else None)
    if not ch["url"] and ch["estado"] == "aberto":
        ch["estado"] = "expirado"
    return ch


def mac(cid, ref):
    return hmac.new(settings.secret_key.encode(),f"mooduo:ecommerce:infinitepay:{cid}:{ref}".encode(),hashlib.sha256).hexdigest()


def avisar(env, ref, assinatura, payload):
    if not re.fullmatch(r"[0-9a-f]{64}", assinatura) or not hmac.compare_digest(assinatura,mac(env.company_id,ref)):
        return False
    if not _instalado(env):
        return False
    ch = _one(env,"""SELECT id FROM ecommerce_infinitepay_checkout WHERE company_id=%s AND id=%s
                     AND estado IN ('enviando','aberto','incerto','pago','divergencia')""",(env.company_id,ref))
    if not ch:
        return False
    if not isinstance(payload,dict) or payload.get("order_nsu") != str(ref):
        return False
    nsu,slug = payload.get("transaction_nsu"),payload.get("invoice_slug") or payload.get("slug")
    if not all(isinstance(x,str) and DADOS_SEGUROS.fullmatch(x) for x in (nsu,slug)):
        return False
    if not env.conn.execute("""SELECT 1 FROM ecommerce_infinitepay_evento
            WHERE checkout_id=%s AND nsu=%s AND slug=%s""",(ref,nsu,slug)).fetchone():
        env.conn.execute("""INSERT INTO ecommerce_infinitepay_evento(checkout_id,company_id,nsu,slug)
            VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING""",(ref,env.company_id,nsu,slug))
    return True


def gerar_um(cid):
    with db.pooled_env(user_id=None,company_id=cid,company_ids=[cid]) as env:
        if not S.instalada(env) or not _selecionada(env):
            return False
        ch = _one(env,"""SELECT c.*,p.numero,s.subdominio FROM ecommerce_infinitepay_checkout c
              JOIN ecommerce_pedido p ON p.id=c.pedido_id AND p.company_id=c.company_id
              JOIN site_site s ON s.id=p.site_id AND s.company_id=c.company_id
              WHERE c.company_id=%s AND c.estado='fila' AND c.expira_em>now() AND p.estado IN ('pendente','recebido') AND s.no_ar
              ORDER BY c.criado_em LIMIT 1 FOR UPDATE OF c SKIP LOCKED""",(cid,))
        if not ch:
            return False
        cfg = _conta(env,cfg_id=ch["config_id"],handle=ch["handle"])
        if not cfg:
            return False
        chave = credenciais.chave_da_empresa(env,cid,cfg["segredo_ref"])
        env.conn.execute("UPDATE ecommerce_infinitepay_checkout SET estado='enviando',enviado_em=now() WHERE id=%s",(ch["id"],))
    ref = ch["id"]
    # Sem dados de contato no payload: o provedor coleta os necessários no checkout hospedado.
    params = {"handle":ch["handle"],"order_nsu":str(ref),
              "items":[{"quantity":1,"price":ch["centavos"],"description":"Pedido " + ch["numero"]}],
              "webhook_url":f'{ch["base_url"]}/api/ecommerce/infinitepay/{cid}/{ref}/{mac(cid,ref)}',
              "redirect_url":f'{ch["base_url"]}/s/{ch["subdominio"]}{S.LOJA}/pedido-recebido',
              "options":{"single_payment":True,"valid_until":ch["expira_em"].isoformat(),
                         "payment_methods_enabled":["credit_card","pix"] if ch["pix"] else ["credit_card"],
                         "require_delivery_address":False}}
    try:
        resposta = Cliente(ch["segredo_ref"],chave_api=chave)._post("/links",params)
        url = checkout_url(resposta.get("url"))
    except InfinitePayErro:
        url = None
    with db.pooled_env(user_id=None,company_id=cid,company_ids=[cid]) as env:
        env.conn.execute("""UPDATE ecommerce_infinitepay_checkout SET url=%s,
            estado=CASE WHEN estado='enviando' THEN %s ELSE estado END
            WHERE company_id=%s AND id=%s""",(url,"aberto" if url else "incerto",cid,ref))
    return True


def _evento(env,e,estado):
    env.conn.execute("""UPDATE ecommerce_infinitepay_evento SET estado=%s,
        tentativas=tentativas+1,proxima_em=now()+%s*interval '1 second'
        WHERE company_id=%s AND checkout_id=%s AND nsu=%s AND slug=%s""",
        (estado,min(1800,30*2**e["tentativas"]),env.company_id,e["checkout_id"],e["nsu"],e["slug"]))


def confirmar_um(env):
    e = _one(env,"""SELECT * FROM ecommerce_infinitepay_evento
        WHERE company_id=%s AND estado='fila' AND proxima_em<=now()
        ORDER BY proxima_em LIMIT 1 FOR UPDATE SKIP LOCKED""",(env.company_id,))
    if not e:
        return False
    ch = _one(env,"SELECT * FROM ecommerce_infinitepay_checkout WHERE id=%s AND company_id=%s FOR UPDATE",
              (e["checkout_id"],env.company_id))
    if ch["pago_em"] and ch["nsu"] == e["nsu"] and ch["slug"] == e["slug"]:
        _evento(env,e,"ok")
        return True
    cfg = _conta(env,cfg_id=ch["config_id"],handle=ch["handle"],validar=False)
    try:
        data = Cliente(cfg["segredo_ref"],chave_api=credenciais.chave_da_empresa(env,env.company_id,cfg["segredo_ref"])).consultar(
            ch["handle"],str(ch["id"]),e["nsu"],e["slug"]) if cfg else {}
    except InfinitePayErro:
        data = {}
    if not data or data.get("paid") is False or data.get("success") is False:
        _evento(env,e,"fila" if e["tentativas"]<7 else "divergencia")
    elif ch["pago_em"] or not pagamento_valido(data,ch["centavos"]):
        _evento(env,e,"divergencia")
        env.conn.execute("""UPDATE ecommerce_infinitepay_checkout SET estado='divergencia'
            WHERE company_id=%s AND id=%s""",(env.company_id,ch["id"]))
    else:
        try:
            with env.conn.transaction():
                env.conn.execute("""UPDATE ecommerce_infinitepay_checkout SET estado='pago',
                    nsu=%s,slug=%s,pago_em=now(),metodo=%s,pago_centavos=%s
                    WHERE company_id=%s AND id=%s""",
                    (e["nsu"],e["slug"],data["capture_method"],data["paid_amount"],env.company_id,ch["id"]))
                from . import promocoes
                promocoes.finalizar(env, ch["pedido_id"], "confirmado")
                env.conn.execute("""UPDATE ecommerce_pedido SET estado='pago'
                    WHERE company_id=%s AND id=%s""",(env.company_id,ch["pedido_id"]))
        except UniqueViolation:
            _evento(env,e,"divergencia")
            env.conn.execute("UPDATE ecommerce_infinitepay_checkout SET estado='divergencia' WHERE id=%s",(ch["id"],))
        else:
            _evento(env,e,"ok")
    return True


def _baixa(env,ch):
    from ..mooduo_fatura.servico import pagar_ou_receber, residual_da_linha
    from ..mooduo_infinitepay.servico import titulo

    pedido = _one(env,"SELECT venda_id FROM ecommerce_pedido WHERE id=%s AND company_id=%s FOR UPDATE",
                  (ch["pedido_id"],env.company_id))
    if not pedido or not pedido["venda_id"]:
        return "pendente",None
    # Não no pedido e não com diário divergente; o contador lança a fatura antes do recebimento.
    movs = env["fin.movimento"].search(Filter.and_(Filter.eq("company_id",env.company_id),
        Filter.eq("venda_id",pedido["venda_id"]),Filter.eq("estado","lancado"),Filter.eq("tipo","venda")),limit=2)
    if not movs:
        return "pendente",None
    if len(movs)!=1 or movs.diario_id != ch["diario_id"]:
        return "divergencia",None
    env.conn.execute("SELECT id FROM fin_movimento WHERE id=%s FOR UPDATE",(movs.id,))
    linhas = env.conn.execute("""SELECT id FROM fin_movimento_linha WHERE movimento_id=%s
        AND tipo_linha='contrapartida' ORDER BY id FOR UPDATE""",(movs.id,)).fetchall()
    saldos = []
    for (lid,) in linhas:
        ln,mov = titulo(env,lid)
        saldo = residual_da_linha(env,ln,mov)
        if saldo<=0:
            return "divergencia",None
        saldos.append((lid,saldo))
    if not saldos or _centavos(sum(s for _,s in saldos))!=ch["centavos"]:
        return "divergencia",None
    ids = [str(pagar_ou_receber(env,lid,ch["diario_id"],valor=saldo).id) for lid,saldo in saldos]
    return "baixada",ids


def tentar_baixa(env,pid=None):
    cfg = definicoes(env)
    if pid is None and not cfg["baixa_automatica"]:
        return None
    ch = _one(env,"""SELECT c.* FROM ecommerce_infinitepay_checkout c
       JOIN ecommerce_pedido p ON p.id=c.pedido_id AND p.company_id=c.company_id
       WHERE c.company_id=%s AND c.estado='pago' AND c.financeiro!='baixada' AND p.venda_id IS NOT NULL
        AND (%s::uuid IS NOT NULL AND p.id=%s OR %s::uuid IS NULL AND c.financeiro='pendente'
          AND (c.financeiro_tentado_em IS NULL OR c.financeiro_tentado_em<now()-interval '2 minutes'))
       ORDER BY c.pago_em LIMIT 1 FOR UPDATE OF c SKIP LOCKED""",(env.company_id,pid,pid,pid))
    if not ch:
        return None
    try:
        with env.conn.transaction():
            estado,ids = _baixa(env,ch)
    except ValueError:
        estado,ids = "divergencia",None
    env.conn.execute("""UPDATE ecommerce_infinitepay_checkout SET financeiro=%s,baixa_ids=%s,
        financeiro_tentado_em=now() WHERE id=%s AND company_id=%s""",
        (estado,Jsonb(ids) if ids is not None else None,ch["id"],env.company_id))
    return estado


def tick():
    with db.init_pool().connection() as conn:
        empresas = [row[0] for row in conn.execute("SELECT id FROM core_company")]
    for cid in empresas:
        try:
            with db.pooled_env(user_id=None,company_id=cid,company_ids=[cid]) as env:
                env.conn.execute("""UPDATE ecommerce_infinitepay_checkout SET estado='incerto'
                    WHERE company_id=%s AND estado='enviando' AND (enviado_em<now()-interval '2 minutes')""",(cid,))
            for _ in range(5):
                if not gerar_um(cid):
                    break
            for _ in range(10):
                with db.pooled_env(user_id=None,company_id=cid,company_ids=[cid]) as env:
                    if not confirmar_um(env):
                        break
            with db.pooled_env(user_id=None,company_id=cid,company_ids=[cid]) as env:
                tentar_baixa(env)
        except Exception:  # noqa: BLE001 - não registra o corpo, URL ou contato
            log.error("Checkout da loja pendente de processamento nesta empresa.")
