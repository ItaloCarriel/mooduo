"""Serviço de e-mail: a API que os módulos chamam, a fila com novas tentativas, o worker e o descadastro (LGPD).

API para os módulos (veja ``docs/email/GUIA_EMAIL.md``)::

    enviar_email(env, para, modelo, contexto, anexos)     # modelo = código (agenda_lembrete, nfe, cobranca…)
    enviar_email(env, para, assunto="…", html="…")        # sem modelo: texto livre

A mensagem entra na fila (``estado='fila'``) e o agendador do servidor chama ``tick_email`` a cada volta.
Falhas temporárias voltam para a fila com espera crescente (1, 5, 15, 60 e 240 minutos); depois de
``max_tentativas`` (6) ou de uma recusa definitiva (destinatário inexistente), fica em ``erro``.
"""

from __future__ import annotations

import datetime as dt
import logging
import os

from jinja2 import StrictUndefined, Undefined  # noqa: F401
from jinja2.sandbox import SandboxedEnvironment
from markupsafe import Markup

from mooduo import clock
from mooduo.orm import Filter

from . import transporte as T
from .modelos_padrao import LAYOUT, MODELOS

log = logging.getLogger("mooduo.email")

ESPERAS_MIN = (1, 5, 15, 60, 240)     # espera depois da 1ª, 2ª, 3ª… falha
MAX_TENTATIVAS = 6
LOTE = 50
TAMANHO_MAX_ANEXOS = 20 * 1024 * 1024  # 20 MB somados (Gmail aceita 25 MB com a codificação)


class EmailErro(ValueError):
    pass


# ------------------------------------------------------------------ dados da empresa e endereço público
def _empresa(env) -> dict:
    emp = env["core.company"].browse([env.company_id]) if env.company_id else None
    if not emp:
        return {"nome": "", "email": "", "telefone": ""}
    return {"nome": (emp.nome_fantasia or emp.razao_social or ""), "email": emp.email or "", "telefone": emp.telefone or ""}


def _cfg(env, chave: str):
    try:
        from ..mooduo_settings.models import get_value

        return get_value(env, chave)
    except Exception:  # noqa: BLE001 — chave de módulo não instalado
        return None


def url_publica(env) -> str:
    for v in (_cfg(env, "email.url_publica"), _cfg(env, "servicos.url_publica"), _cfg(env, "geral.url_publica"),
              os.getenv("MOODUO_URL_PUBLICA")):
        if v and str(v).strip():
            return str(v).strip().rstrip("/")
    return ""


def _usuario(env):
    try:
        if env.user_id:
            linha = env.conn.execute("SELECT nome FROM core_user WHERE id = %s", (env.user_id,)).fetchone()
            return linha[0] if linha else None
    except Exception:  # noqa: BLE001
        return None
    return None


def _assinatura(env) -> str:
    """Assinatura (HTML) do usuário que está enviando, como a do Odoo; vazia se ele não definiu."""
    try:
        if env.user_id:
            linha = env.conn.execute("SELECT assinatura FROM core_user WHERE id = %s", (env.user_id,)).fetchone()
            return (linha[0] or "").strip() if linha else ""
    except Exception:  # noqa: BLE001
        return ""
    return ""


# ------------------------------------------------------------------ servidor
def servidor_ativo(env):
    r = env["email.servidor"].search(Filter.eq("ativo", True), limit=1)
    return r if r else None


def config_servidor(srv) -> dict:
    from . import cripto

    row = srv._records[0]
    senha = cripto.decifrar(row["senha_enc"]) if row.get("senha_enc") else None
    return {"origem": "empresa", "nome_servidor": srv.nome, "host": srv.host, "porta": int(srv.porta or 587),
            "seguranca": srv.seguranca or "starttls", "verificar_tls": bool(srv.verificar_tls),
            "usuario": srv.usuario or None, "senha": senha, "remetente_email": srv.remetente_email,
            "remetente_nome": srv.remetente_nome or None, "responder_para": srv.responder_para or None,
            "limite_por_minuto": int(srv.limite_por_minuto or 30)}


def config_envio(env) -> dict:
    """Por onde a empresa envia agora.

    * envio real desligado (padrão): sempre o servidor padrão da instalação, que em teste só captura (Mailpit);
    * envio real ligado: o servidor ativo da empresa; sem ele, o servidor padrão (o servidor próprio do Mooduo).
    """
    padrao = T.config_padrao()
    if T.envio_real():
        srv = servidor_ativo(env)
        if srv:
            return config_servidor(srv)
        if padrao:
            return padrao
    elif padrao:
        return {**padrao, "teste": True}
    raise T.TransporteErro("Nenhum servidor de e-mail configurado. Cadastre um em Configurações › Comunicação › "
                           "Servidor de e-mail (ou defina MOODUO_SMTP_HOST na instalação).")


def situacao(env) -> dict:
    """Para a tela: modo (teste/real), por onde sai e se a empresa tem servidor próprio."""
    srv = servidor_ativo(env)
    padrao = T.config_padrao()
    real = T.envio_real()
    if not real:
        via = f"{padrao['nome_servidor']} ({padrao['host']}:{padrao['porta']})" if padrao else "nenhum"
    elif srv:
        via = f"{srv.nome} ({srv.host}:{srv.porta})"
    else:
        via = f"{padrao['nome_servidor']} ({padrao['host']}:{padrao['porta']})" if padrao else "nenhum"
    return {"real": real, "via": via, "tem_servidor_empresa": bool(srv), "tem_padrao": bool(padrao)}


# ------------------------------------------------------------------ modelos (Jinja)
_jinja_html = SandboxedEnvironment(autoescape=True)
_jinja_txt = SandboxedEnvironment(autoescape=False)


def _render(jenv, fonte: str, dados: dict) -> str:
    try:
        return jenv.from_string(fonte or "").render(**dados)
    except Exception as exc:  # noqa: BLE001 — erro do modelo vira aviso legível
        raise EmailErro(f"O modelo de e-mail tem um erro: {exc}") from None


def _modelo(env, codigo: str) -> dict:
    rec = env["email.modelo"].search(Filter.and_(Filter.eq("codigo", codigo), Filter.eq("ativo", True)), limit=1) \
        if "email.modelo" in env else None
    if rec:
        return {"assunto": rec.assunto, "html": rec.corpo_html or "", "texto": rec.corpo_texto or "",
                "categoria": rec.categoria or "aviso", "marketing": bool(rec.marketing)}
    if codigo in MODELOS:
        m = MODELOS[codigo]
        return {"assunto": m["assunto"], "html": m.get("html", ""), "texto": m.get("texto", ""),
                "categoria": m.get("categoria", "aviso"), "marketing": bool(m.get("marketing"))}
    raise EmailErro(f"Modelo de e-mail '{codigo}' não existe.")


def renderizar(env, codigo: str | None, contexto: dict | None, *, assunto: str | None = None, html: str | None = None,
               texto: str | None = None) -> dict:
    """Assunto, HTML (já com a moldura) e texto do modelo ``codigo`` com as variáveis de ``contexto``.

    Todo modelo pode usar ``{{ assinatura }}``: a assinatura do usuário que envia (aba Assinatura
    no cadastro do usuário), em HTML no corpo e em texto puro na versão texto.
    """
    dados = {"empresa": _empresa(env), "hoje": f"{dt.date.today():%d/%m/%Y}", **(contexto or {})}
    if "assinatura" not in dados:
        dados["assinatura"] = Markup(_assinatura(env))
    base = _modelo(env, codigo) if codigo else {"assunto": assunto or "", "html": html or "", "texto": texto or "",
                                                 "categoria": "aviso", "marketing": False}
    fonte_assunto = assunto if (assunto and codigo) else base["assunto"]
    out_assunto = _render(_jinja_txt, fonte_assunto, dados).strip()
    corpo = _render(_jinja_html, base["html"], dados) if base["html"] else ""
    dados_txt = {**dados, "assinatura": T.html_para_texto(str(dados["assinatura"]))}
    out_texto = _render(_jinja_txt, base["texto"], dados_txt).strip() if base["texto"] else ""
    return {"assunto": out_assunto, "conteudo_html": corpo, "texto": out_texto, "categoria": base["categoria"],
            "marketing": base["marketing"], "dados": dados}


def _moldura(dados: dict, assunto: str, conteudo: str, link_descadastro: str | None) -> str:
    return _jinja_html.from_string(LAYOUT).render(**{**dados, "assunto": assunto, "conteudo": Markup(conteudo),
                                                     "link_descadastro": link_descadastro})


def garantir_modelos(env) -> int:
    """Cria na empresa ativa as cópias editáveis dos modelos que vêm com o sistema. Devolve quantos criou."""
    if not env.company_id:
        return 0
    existentes = {r.codigo for r in env["email.modelo"].search(Filter.TRUE, limit=1000)}
    n = 0
    for codigo, m in MODELOS.items():
        if codigo in existentes:
            continue
        env["email.modelo"].create({"codigo": codigo, "nome": m["nome"], "categoria": m.get("categoria", "aviso"),
                                    "assunto": m["assunto"], "corpo_html": m.get("html"), "corpo_texto": m.get("texto"),
                                    "marketing": bool(m.get("marketing")), "variaveis": m.get("variaveis"),
                                    "ativo": True})
        n += 1
    return n


# ------------------------------------------------------------------ descadastro (LGPD)
def _serializador():
    from itsdangerous import URLSafeSerializer

    from mooduo.config import settings

    return URLSafeSerializer(settings.secret_key, salt="mooduo-email-descadastro")


def token_descadastro(company_id, email: str) -> str:
    return _serializador().dumps([str(company_id), (email or "").strip().lower()])


def ler_token(token: str):
    try:
        cid, email = _serializador().loads(token)
        return cid, email
    except Exception:  # noqa: BLE001
        return None


def link_descadastro(env, email: str) -> str | None:
    base = url_publica(env)
    return f"{base}/email/sair/{token_descadastro(env.company_id, email)}" if base else None


def descadastrado(env, email: str) -> bool:
    linha = env.conn.execute(
        "SELECT 1 FROM email_descadastro WHERE ativo AND company_id = %s AND lower(email) = lower(%s) LIMIT 1",
        (env.company_id, (email or "").strip())).fetchone()
    return bool(linha)


_descadastrado_sql = descadastrado


def descadastrar(env, email: str, *, origem: str = "link", motivo: str | None = None):
    email = (email or "").strip().lower()
    if not T.email_valido(email):
        raise EmailErro("E-mail inválido.")
    if _descadastrado_sql(env, email):
        return None
    return env["email.descadastro"].create({"email": email, "origem": origem, "motivo": motivo,
                                            "criado_em": clock.now(), "ativo": True})


# ------------------------------------------------------------------ API: pôr na fila
def _log(env, msg, evento: str, detalhe: str | None = None) -> None:
    env["email.log"].create({"mensagem_id": msg.id, "momento": clock.now(), "evento": evento,
                             "detalhe": (detalhe or None) and str(detalhe)[:500]})


def _normalizar_anexos(anexos) -> list[tuple[str, bytes, str]]:
    import mimetypes

    out = []
    for a in anexos or []:
        if isinstance(a, dict):
            nome, conteudo, mime = a.get("nome") or a.get("filename"), a.get("conteudo") or a.get("content"), \
                a.get("mimetype")
        else:
            nome, conteudo, mime = (list(a) + [None])[:3]
        if not nome or conteudo is None:
            raise EmailErro("Anexo sem nome ou sem conteúdo.")
        if isinstance(conteudo, str):
            conteudo = conteudo.encode("utf-8")
        mime = mime or mimetypes.guess_type(str(nome))[0] or "application/octet-stream"
        out.append((str(nome), bytes(conteudo), mime))
    if sum(len(c) for _n, c, _m in out) > TAMANHO_MAX_ANEXOS:
        raise EmailErro("Os anexos passam de 20 MB. Envie um link para o arquivo.")
    return out


def enviar_email(env, para, modelo: str | None = None, contexto: dict | None = None, anexos=None, *,
                 assunto: str | None = None, html: str | None = None, texto: str | None = None, cc=None, bcc=None,
                 responder_para: str | None = None, categoria: str | None = None, marketing: bool | None = None,
                 origem: tuple | None = None, imediato: bool = False, rascunho: bool = False, smtp_cls=None):
    """Põe um e-mail na fila da empresa ativa e devolve o registro ``email.mensagem``.

    ``para``/``cc``/``bcc``: texto ("a@b.com, c@d.com") ou lista. ``modelo``: código do modelo (ou None com
    ``assunto`` + ``html``/``texto``). ``anexos``: [(nome, bytes, mimetype)] ou [{"nome","conteudo","mimetype"}].
    ``origem``: (modelo, id) do registro que gerou o e-mail (venda, OS, agendamento…). ``imediato``: tenta enviar já.

    Marketing com vários destinatários vira um e-mail por pessoa (cada um com o seu link de descadastro); nesse caso
    a função devolve a lista de registros.
    """
    if not env.company_id:
        raise EmailErro("Escolha uma empresa para enviar e-mail.")
    destinos = T.lista_emails(", ".join(para) if isinstance(para, (list, tuple)) else para)
    invalidos = [e for e in destinos if not T.email_valido(e)]
    if invalidos:
        raise EmailErro(f"E-mail inválido: {', '.join(invalidos)}.")
    if not destinos:
        raise EmailErro("Informe o e-mail do destinatário.")
    if not modelo and not (assunto and (html or texto)):
        raise EmailErro("Informe o modelo do e-mail ou o assunto e o texto.")
    cc_l = T.lista_emails(", ".join(cc) if isinstance(cc, (list, tuple)) else cc)
    bcc_l = T.lista_emails(", ".join(bcc) if isinstance(bcc, (list, tuple)) else bcc)
    for e in cc_l + bcc_l:
        if not T.email_valido(e):
            raise EmailErro(f"E-mail inválido: {e}.")
    r = renderizar(env, modelo, contexto, assunto=assunto, html=html, texto=texto)
    eh_marketing = r["marketing"] if marketing is None else bool(marketing)
    cat = categoria or ("marketing" if eh_marketing and not modelo else r["categoria"])
    arquivos = _normalizar_anexos(anexos)
    if eh_marketing and not url_publica(env):
        raise EmailErro("E-mail de marketing precisa do link de descadastro (LGPD): informe o endereço público do "
                        "sistema em Configurações › Comunicação.")
    grupos = [[d] for d in destinos] if eh_marketing and len(destinos) > 1 else [destinos]
    criados = []
    for grupo in grupos:
        link = link_descadastro(env, grupo[0]) if eh_marketing else None
        corpo_html = _moldura(r["dados"], r["assunto"], r["conteudo_html"], link) if r["conteudo_html"] else None
        corpo_texto = r["texto"] or (T.html_para_texto(r["conteudo_html"]) if r["conteudo_html"] else "")
        if link:
            corpo_texto += f"\n\nPara não receber mais: {link}"
        estado, erro = ("rascunho" if rascunho else "fila"), None
        if eh_marketing and _descadastrado_sql(env, grupo[0]):
            estado, erro = "cancelado", "O destinatário pediu para não receber e-mail de marketing (LGPD)."
        msg = env["email.mensagem"].create({
            "estado": estado, "modelo_codigo": modelo, "categoria": cat, "marketing": eh_marketing,
            "para": ", ".join(grupo), "cc": ", ".join(cc_l) or None, "bcc": ", ".join(bcc_l) or None,
            "responder_para": responder_para, "assunto": r["assunto"] or "(sem assunto)", "corpo_html": corpo_html,
            "corpo_texto": corpo_texto, "origem_modelo": origem[0] if origem else None,
            "origem_id": origem[1] if origem else None, "tentativas": 0, "max_tentativas": MAX_TENTATIVAS,
            "proxima_tentativa": clock.now() if estado == "fila" else None, "ultimo_erro": erro,
            "criado_em": clock.now(), "usuario": _usuario(env)})
        for nome, conteudo, mime in arquivos:
            env["email.anexo"].create({"mensagem_id": msg.id, "nome": nome, "mimetype": mime, "tamanho": len(conteudo),
                                       "conteudo": conteudo})
        _log(env, msg, {"fila": "Na fila", "rascunho": "Rascunho", "cancelado": "Cancelado"}[estado], erro)
        if imediato and estado == "fila":
            enviar_uma(env, msg, smtp_cls=smtp_cls)
            msg = env["email.mensagem"].browse([msg.id])
        criados.append(msg)
    return criados if len(criados) > 1 else criados[0]


# ------------------------------------------------------------------ envio de uma mensagem
def _enviados_no_ultimo_minuto(env) -> int:
    return env["email.mensagem"].search_count(Filter.and_(
        Filter.eq("estado", "enviado"), Filter.ge("enviado_em", clock.now() - dt.timedelta(minutes=1))))


def _anexos_de(env, msg) -> list[tuple]:
    return [(a.nome, bytes(a.conteudo), a.mimetype or "application/octet-stream")
            for a in env["email.anexo"].search(Filter.eq("mensagem_id", msg.id), order="nome", limit=200)]


def enviar_uma(env, msg, *, smtp_cls=None, cfg: dict | None = None) -> bool:
    """Tenta entregar uma mensagem da fila. Devolve True se saiu. Grava tentativa, erro, próxima tentativa e log."""
    msg = env["email.mensagem"].browse([msg.id])
    if msg.estado not in ("fila", "enviando"):
        return False
    tentativa = (msg.tentativas or 0) + 1
    try:
        cfg = cfg or config_envio(env)
        destinos = T.lista_emails(msg.para) + T.lista_emails(msg.cc) + T.lista_emails(msg.bcc)
        cab = {"X-Mooduo-Mensagem": str(msg.id), "Auto-Submitted": "auto-generated" if not msg.marketing else None}
        if msg.marketing:
            link = link_descadastro(env, T.lista_emails(msg.para)[0])
            if link:
                cab["List-Unsubscribe"] = f"<{link}>"
                cab["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
        mime = T.montar(cfg, para=T.lista_emails(msg.para), assunto=msg.assunto, html=msg.corpo_html,
                        texto=msg.corpo_texto, cc=T.lista_emails(msg.cc), responder_para=msg.responder_para
                        or cfg.get("responder_para") or (_empresa(env)["email"] if cfg.get("origem") == "padrao" else None),
                        anexos=_anexos_de(env, msg), cabecalhos=cab,
                        nome_remetente=cfg.get("remetente_nome") or _empresa(env)["nome"] or None)
        message_id = T.enviar(cfg, mime, destinos, smtp_cls=smtp_cls)
    except Exception as exc:  # noqa: BLE001
        definitivo = isinstance(exc, T.TransporteErro) and exc.definitivo
        texto = str(exc) if isinstance(exc, (T.TransporteErro, EmailErro)) or type(exc).__name__ == "SenhaIlegivel" \
            else f"Falha inesperada ({type(exc).__name__})."
        if not isinstance(exc, (T.TransporteErro, EmailErro)):
            log.warning("e-mail %s: %s", msg.id, type(exc).__name__)
        maximo = msg.max_tentativas or MAX_TENTATIVAS
        if definitivo or tentativa >= maximo:
            msg.write({"estado": "erro", "tentativas": tentativa, "ultimo_erro": texto[:300], "proxima_tentativa": None})
            _log(env, msg, "Erro (sem novas tentativas)", texto)
        else:
            espera = ESPERAS_MIN[min(tentativa - 1, len(ESPERAS_MIN) - 1)]
            msg.write({"estado": "fila", "tentativas": tentativa, "ultimo_erro": texto[:300],
                       "proxima_tentativa": clock.now() + dt.timedelta(minutes=espera)})
            _log(env, msg, f"Erro na tentativa {tentativa}; nova tentativa em {espera} min", texto)
        return False
    via = f"{cfg.get('nome_servidor')} ({cfg['host']}:{cfg['porta']})" + (" · modo de teste" if cfg.get("teste") else "")
    msg.write({"estado": "enviado", "tentativas": tentativa, "ultimo_erro": None, "proxima_tentativa": None,
               "enviado_em": clock.now(), "message_id": message_id, "servidor_usado": via[:200]})
    _log(env, msg, "Enviado", via)
    return True


def processar_fila(env, *, limite: int = LOTE, smtp_cls=None) -> dict:
    """Envia o que está vencido na fila da empresa, respeitando o limite por minuto do servidor."""
    res = {"enviados": 0, "falhas": 0, "adiados": 0}
    dom = Filter.and_(Filter.eq("estado", "fila"),
                      Filter.or_(Filter.is_null("proxima_tentativa"), Filter.le("proxima_tentativa", clock.now())))
    fila = list(env["email.mensagem"].search(dom, order="proxima_tentativa, criado_em", limit=limite))
    if not fila:
        return res
    try:
        cfg = config_envio(env)
    except Exception:  # noqa: BLE001 — cada mensagem grava o erro na sua tentativa
        cfg = None
    folga = max(0, int((cfg or {}).get("limite_por_minuto") or 30) - _enviados_no_ultimo_minuto(env))
    for msg in fila:
        if cfg and folga <= 0:
            res["adiados"] += 1
            continue
        ok = enviar_uma(env, msg, smtp_cls=smtp_cls, cfg=cfg)
        res["enviados" if ok else "falhas"] += 1
        folga -= 1 if ok else 0
    return res


def reenviar(env, msg):
    """Erro/cancelado/rascunho: volta para a fila. Enviado: cria uma cópia (com os anexos) e põe na fila."""
    msg = env["email.mensagem"].browse([msg.id])
    if not msg:
        raise EmailErro("E-mail não encontrado nesta empresa.")
    if msg.estado in ("fila", "enviando"):
        return msg
    if msg.marketing and _descadastrado_sql(env, T.lista_emails(msg.para)[0] if msg.para else ""):
        raise EmailErro("O destinatário pediu para não receber e-mail de marketing (LGPD).")
    if msg.estado == "enviado":
        row = {k: msg._records[0].get(k) for k in ("modelo_codigo", "categoria", "marketing", "para", "cc", "bcc",
                                                     "responder_para", "assunto", "corpo_html", "corpo_texto",
                                                     "origem_modelo", "origem_id")}
        novo = env["email.mensagem"].create({**row, "estado": "fila", "tentativas": 0, "max_tentativas": MAX_TENTATIVAS,
                                             "proxima_tentativa": clock.now(), "criado_em": clock.now(),
                                             "usuario": _usuario(env)})
        for nome, conteudo, mime in _anexos_de(env, msg):
            env["email.anexo"].create({"mensagem_id": novo.id, "nome": nome, "mimetype": mime, "tamanho": len(conteudo),
                                       "conteudo": conteudo})
        _log(env, novo, "Na fila (reenvio)", f"cópia do e-mail {msg.id}")
        return novo
    msg.write({"estado": "fila", "tentativas": 0, "ultimo_erro": None, "proxima_tentativa": clock.now()})
    _log(env, msg, "Na fila (reenvio)", _usuario(env))
    return env["email.mensagem"].browse([msg.id])


def cancelar(env, msg):
    msg = env["email.mensagem"].browse([msg.id])
    if msg.estado in ("fila", "rascunho", "erro"):
        msg.write({"estado": "cancelado", "proxima_tentativa": None})
        _log(env, msg, "Cancelado", _usuario(env))
    return env["email.mensagem"].browse([msg.id])


def enviar_teste(env, para: str, *, smtp_cls=None):
    """O botão "Enviar e-mail de teste": envia na hora pelo servidor em uso e devolve a mensagem."""
    return enviar_email(env, para, "teste", {"usuario": _usuario(env)}, categoria="teste", imediato=True,
                        smtp_cls=smtp_cls)


def testar_servidor(env, srv, *, smtp_cls=None) -> str:
    """Conecta e faz login no servidor da empresa, sem enviar nada. Grava o resultado no cadastro."""
    srv = env["email.servidor"].browse([srv.id])
    try:
        texto = T.testar_conexao(config_servidor(srv), smtp_cls=smtp_cls)
        ok = True
    except Exception as exc:  # noqa: BLE001
        texto, ok = str(exc) if isinstance(exc, T.TransporteErro) or type(exc).__name__ == "SenhaIlegivel" \
            else f"Falha ({type(exc).__name__}).", False
    srv.write({"ultimo_teste_em": clock.now(), "ultimo_teste": ("OK: " if ok else "Erro: ") + texto[:250]})
    if not ok:
        raise EmailErro(texto)
    return texto


# ------------------------------------------------------------------ worker (agendador do servidor)
def tick_email() -> dict:
    """Chamado pelo agendador: percorre as empresas e envia a fila vencida de cada uma."""
    from mooduo import db

    total = {"enviados": 0, "falhas": 0, "adiados": 0}
    with db.init_pool().connection() as conn:
        empresas = [r[0] for r in conn.execute("SELECT id FROM core_company").fetchall()]
    for cid in empresas:
        try:
            with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
                if "email.mensagem" not in env:
                    return total
                res = processar_fila(env)
                for k in total:
                    total[k] += res[k]
        except Exception:  # noqa: BLE001 — o envio nunca derruba o agendador
            log.exception("fila de e-mail falhou (empresa %s)", cid)
    return total
