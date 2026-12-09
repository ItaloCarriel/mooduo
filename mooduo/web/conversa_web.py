"""Conversa e atividades da O.S. (módulo Mensagens): mensagens, notas internas, anexos, seguidores, atividades e planos.

Entra pelo roteador de ``servico_web`` (o registro de rotas sob demanda em ``app.py`` fica para o M1b). Sem o módulo
``mooduo_mensagens`` instalado, todo endereço daqui responde 404. Sem acesso ao registro dono do fio: 403 (AccessError)."""

from __future__ import annotations

import datetime as dt
import uuid
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from .. import clock
from ..orm import AccessError, Filter

router = APIRouter()

MODELO = "svc.ordem"
_LIMITE_LEITURA = 20 * 1024 * 1024 + 1          # lê no máximo isto de cada arquivo (o limite real vem da configuração)
FILTROS = [("tudo", "Tudo"), ("mensagens", "Mensagens"), ("notas", "Notas internas"), ("atividades", "Atividades"),
           ("alteracoes", "Alterações"), ("sistema", "Sistema")]


def _web():
    from .app import env_of, friendly_error, load_context, render, toast

    return env_of, friendly_error, load_context, render, toast


def _mods():
    from ..addons.mooduo_mensagens import acesso as AC
    from ..addons.mooduo_mensagens import atividades as AT
    from ..addons.mooduo_mensagens import planos as PL
    from ..addons.mooduo_mensagens import servico as SV

    return AC, SV, AT, PL


def _exigir_instalado(env) -> None:
    try:
        from ..addons.mooduo_mensagens.acesso import instalado
    except ImportError:                                        # pragma: no cover — código do módulo ausente
        raise HTTPException(404, "Módulo não instalado") from None
    if not instalado(env):
        raise HTTPException(404, "Módulo não instalado")


def _erro(friendly_error, exc) -> str:
    from ..addons.mooduo_mensagens.acesso import MensagensErro
    from ..addons.mooduo_service.servico import OsErro

    if isinstance(exc, (MensagensErro, OsErro, AccessError)):
        return str(exc)
    return friendly_error(exc)


def _volta(form, padrao: str) -> str:
    """Só volta para dentro dos Serviços (nada de redirecionar para fora)."""
    v = str(form.get("volta") or "") if form is not None else ""
    return v if v.startswith(("/servicos", "/x/")) and "//" not in v and "\\" not in v else padrao


_MAX_ARQUIVOS = 10


async def _arquivos(form) -> list[tuple[str, bytes]]:
    enviados = [f for f in form.getlist("arquivo") if hasattr(f, "read") and getattr(f, "filename", "")]
    if len(enviados) > _MAX_ARQUIVOS:
        from ..addons.mooduo_mensagens.acesso import MensagensErro

        raise MensagensErro(f"Envie no máximo {_MAX_ARQUIVOS} arquivos de uma vez.")
    return [(f.filename, await f.read(_LIMITE_LEITURA)) for f in enviados]


async def _ler_arquivos(request, form, volta: str):
    """(arquivos, None) ou ([], resposta de volta com o aviso)."""
    from ..addons.mooduo_mensagens.acesso import MensagensErro

    try:
        return await _arquivos(form), None
    except MensagensErro as exc:
        _web()[4](request, "error", str(exc))
        return [], RedirectResponse(volta, status_code=303)


def _data(txt) -> dt.date | None:
    txt = str(txt or "").strip()
    if not txt:
        return None
    try:
        return dt.date.fromisoformat(txt)
    except ValueError:
        from ..addons.mooduo_mensagens.acesso import MensagensErro

        raise MensagensErro("Data inválida.") from None


def _uuid(txt):
    try:
        return uuid.UUID(str(txt)) if txt else None
    except (TypeError, ValueError):
        return None


def usuarios(env) -> list[dict]:
    """Quem pode ser responsável: usuários ativos com acesso à empresa ativa."""
    return [{"id": r[0], "nome": r[1]} for r in env.conn.execute(
        """SELECT u.id, COALESCE(NULLIF(u.nome, ''), u.login) FROM core_user u
            WHERE u.ativo AND (u.is_admin OR EXISTS (SELECT 1 FROM core_user_company c
                                                     WHERE c.user_id = u.id AND c.company_id = %s))
            ORDER BY 2""", (env.company_id,)).fetchall()]


def _acao(request: Request, volta: str, fn, ok):
    """POST padrão: confere o módulo, roda ``fn(env)`` e volta com aviso de sucesso ou do erro."""
    env_of, friendly_error, load_context, _render, toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            _exigir_instalado(env)
            res = fn(env)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", _erro(friendly_error, exc))
        return RedirectResponse(volta, status_code=303)
    texto = ok(res) if callable(ok) else ok
    if texto:
        toast(request, "success", texto)
    return RedirectResponse(volta, status_code=303)


# ------------------------------------------------------------------ página da conversa
_MUITO_ANTES = dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc)


def _telefone_fmt(destino: str) -> str:
    """Telefone brasileiro legível: "69988887777" vira "(69) 98888-7777". E-mail e outros formatos voltam como vieram."""
    if not destino or "@" in destino:
        return destino
    d = "".join(ch for ch in destino if ch.isdigit())
    if d.startswith("55") and len(d) in (12, 13):
        d = d[2:]
    if len(d) == 11:
        return f"({d[:2]}) {d[2:7]}-{d[7:]}"
    if len(d) == 10:
        return f"({d[:2]}) {d[2:6]}-{d[6:]}"
    return destino


def _alteracoes(env, rid, modelo: str = MODELO) -> list[dict]:
    """Histórico de alterações do registro que já existe (``record_log``, lido da outbox), no formato das mensagens."""
    from .app import record_log

    nomes = dict(env.conn.execute("SELECT id, nome_fantasia FROM core_company").fetchall())
    out = []
    for e in record_log(env, modelo, rid, nomes):
        out.append({"id": None, "classe": "alteracao", "tipo": "alteracao", "interno": True, "autor": "", "corpo": e["title"],
                    "quando": e["when"], "anexos": [], "changes": e["changes"], "migrada": False, "direcao": "interna",
                    "canal": None, "status_entrega": None, "destino": None})
    return out


def _tipo_msg(m: dict) -> str:
    if m["tipo"] == "nota":
        return "nota"
    if m["tipo"] in ("sistema", "alteracao"):
        return "sistema"
    if m["tipo"] == "atividade_concluida":
        return "atividade"
    return "mensagem"


_MESES = ("jan.", "fev.", "mar.", "abr.", "mai.", "jun.", "jul.", "ago.", "set.", "out.", "nov.", "dez.")


def _dia_extenso(dia: dt.date) -> str:
    """"8 de dez. de 2026": o separador por dia da linha do tempo."""
    return f"{dia.day} de {_MESES[dia.month - 1]} de {dia.year}"


def _rotulos_quando(quando, env, hoje: dt.date) -> tuple[str, str]:
    """(separador do dia, hora): "Hoje às 09:10", "Ontem às 11:36" ou só a hora. Vazio se a data não for datetime."""
    local = clock.local(quando, env)                               # no fuso da empresa
    if not isinstance(local, dt.datetime):
        return "", ""
    dia, hora = local.date(), local.strftime("%H:%M")
    if dia == hoje:
        return _dia_extenso(dia), f"Hoje às {hora}"
    if dia == hoje - dt.timedelta(days=1):
        return _dia_extenso(dia), f"Ontem às {hora}"
    return _dia_extenso(dia), hora


def opcoes_studio(env, modelo: str) -> dict | None:
    """As opções da ficha (Studio › Modelos) de um modelo criado no Studio, se o chatter estiver ligado; senão ``None``.
    Garante a linha do módulo Mensagens (``msg_modelo``) que o fio exige: a opção pode ter sido gravada antes de instalá-lo."""
    from ..addons.mooduo_studio import models as S

    op = S.model_options(env.conn, modelo)
    if not op or not op["chatter"]:
        return None
    ativo = env.conn.execute("SELECT ativo FROM msg_modelo WHERE modelo = %s", (modelo,)).fetchone()
    if not ativo or not ativo[0]:
        S.sincronizar_chatter(env.conn, modelo, op["label"], True)
    return op


def _modulo_instalado(env, nome: str) -> bool:
    linha = env.conn.execute("SELECT state FROM mooduo_module_state WHERE name = %s", (nome,)).fetchone()
    return bool(linha and linha[0] == "installed")


def dados_conversa(env, rid, filtro: str = "tudo", *, embutido: bool = False, modelo: str = MODELO) -> dict:
    """Tudo o que a conversa do registro mostra (página própria da O.S. e aba do formulário). Não confere o módulo:
    quem chama confere. ``modelo``: a O.S. (padrão) ou um modelo do Studio com o chatter ligado (``opcoes_studio``).
    ``embutido``: a conversa está no painel lateral da ficha; sem a barra de filtros e voltando para a ficha."""
    AC, SV, AT, PL = _mods()
    studio = modelo != MODELO
    opcoes = opcoes_studio(env, modelo) if studio else None
    if studio and opcoes is None:
        raise AccessError("Este cadastro não tem conversa.")
    filtro = filtro if filtro in dict(FILTROS) else "tudo"
    ordem = AC.registro(env, modelo, rid, "read")                  # 403 sem acesso; técnico só nas dele
    if not studio:
        SV.garantir_legado(env, MODELO, rid)                        # histórico antigo (svc.evento/svc.anexo) no fio
    msgs = [] if filtro == "alteracoes" else SV.mensagens(env, modelo, rid, filtro=filtro)
    hoje = clock.hoje(env)
    for m in msgs:
        m["classe"] = _tipo_msg(m)
        m["dia"], m["hora"] = _rotulos_quando(m["quando"], env, hoje)
    alteracoes = _alteracoes(env, rid, modelo)                      # vazio se o cadastro não publica na outbox
    if filtro in ("tudo", "alteracoes"):
        msgs = sorted(msgs + alteracoes, key=lambda m: m["quando"] or _MUITO_ANTES, reverse=True)
    filtros = [f for f in FILTROS if f[0] != "alteracoes" or alteracoes or filtro == "alteracoes"]
    pode_escrever = AC.pode(env, modelo, rid, "write")
    pode_nota = AC.pode(env, modelo, rid, AC.perm_nota(env))
    # atividades: sempre na O.S.; no modelo do Studio, só com a opção "Atividades" ligada
    pode_atividade = pode_escrever and (not studio or bool(opcoes["atividades"]))
    # e-mail: só no modelo do Studio com a opção ligada e o módulo E-mail instalado
    pode_email = studio and bool(opcoes["email"]) and pode_escrever and _modulo_instalado(env, "mooduo_email")
    segs = SV.seguidores(env, modelo, rid)
    atividades = AT.do_registro(env, modelo, rid) if (not studio or opcoes["atividades"]) else []
    if studio:
        info = {"id": ordem.id, "nome": ordem.display_name or "", "cliente": "", "destino": "", "destino_fmt": "",
                "situacao": ""}
    else:
        info = {"id": ordem.id, "nome": ordem.nome or "", "cliente": getattr(ordem, "cliente_nome", "") or "",
                "destino": SV.destino_do_registro(env, ordem) or ""}
        info["destino_fmt"] = _telefone_fmt(info["destino"])
        sid = getattr(ordem, "situacao_id", None)
        with env.acesso.interno():                                  # só o nome da situação (Status do agendamento)
            sit = env["svc.situacao"].browse([getattr(sid, "id", sid)]) if sid else None
        info["situacao"] = sit.nome if sit else ""
    from ..views import ramo_do_env
    from ..addons.mooduo_mensagens import armazenamento as ARM

    pet = ramo_do_env(env) in ("petshop", "salao", "barbearia")
    tipos = AT.tipos(env, modelo) if pode_atividade else []
    return dict(
        os=info, msgs=msgs, filtro=filtro, filtros=filtros, seguidores=segs,
        eu_sigo=any(s["usuario_id"] == env.user_id for s in segs), atividades=atividades,
        # prazo_padrao: a data de vencimento que o modal sugere (hoje + prazo do tipo), igual ao agendar sem data
        tipos=[{"id": t.id, "nome": t.nome,
                "prazo_padrao": AT.somar_prazo(hoje, t.prazo_qtd or 0, t.prazo_unidade or "dias").isoformat()}
               for t in tipos],
        usuarios=usuarios(env) if pode_escrever else [],
        planos=([{"id": p.id, "nome": p.nome} for p in PL.planos_do_modelo(env, MODELO)]
                if pode_escrever and not studio else []),
        pode_escrever=pode_escrever, pode_nota=pode_nota, pode_configurar=AC.pode_configurar(env),
        pode_atividade=pode_atividade, pode_email=pode_email, conv_studio=studio,
        eu=env.user_id, limite_mb=ARM.limite_bytes(env) // (1024 * 1024), hoje=hoje, pet=pet,
        embutido=embutido,
        # onde os formulários postam e para onde voltam: a O.S. ou o registro do Studio
        conv_base=f"/x/{modelo}/{rid}" if studio else f"/servicos/{rid}",
        volta=(f"/x/{modelo}/{rid}" if studio else f"/servicos/{rid}") if embutido or studio
        else f"/servicos/{rid}/conversa",
        url_tela=None if studio else f"/servicos/{rid}/conversa")


def aba_do_formulario(env, modelo: str, rid) -> dict | None:
    """A aba "Conversa e atividades" do painel lateral da ficha (``record_form.html``): para a O.S. (``MODELO``) e para os
    modelos do Studio com o chatter ligado, com o módulo instalado e com acesso de leitura ao registro. Sem isso, ``None``
    (a ficha mostra só o histórico). Quem não pode ver o registro não recebe nem os dados da conversa."""
    if not _instalado_ou_falso(env):
        return None
    if modelo != MODELO and opcoes_studio(env, modelo) is None:
        return None
    AC = _mods()[0]
    if not AC.pode(env, modelo, rid, "read"):
        return None
    dados = dados_conversa(env, rid, embutido=True, modelo=modelo)
    dados["conversa_ativa"] = True
    return dados


def _instalado_ou_falso(env) -> bool:
    try:
        from ..addons.mooduo_mensagens.acesso import instalado
    except ImportError:                                            # pragma: no cover — código do módulo ausente
        return False
    return instalado(env)


@router.get("/servicos/{rid}/conversa", response_class=HTMLResponse)
def conversa(request: Request, rid: uuid.UUID, filtro: str = "tudo"):
    env_of, _fe, load_context, render, _toast = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        _exigir_instalado(env)
        dados = dados_conversa(env, rid, filtro)
    return render(request, "servicos_conversa.html", ctx, **dados)


@router.post("/servicos/{rid}/conversa/nota")
async def conversa_nota(request: Request, rid: uuid.UUID):
    form = await request.form()
    volta = _volta(form, f"/servicos/{rid}/conversa")
    arquivos, erro = await _ler_arquivos(request, form, volta)
    if erro:
        return erro
    corpo = str(form.get("corpo") or "")
    _AC, SV, _AT, _PL = _mods()
    return _acao(request, volta, lambda env: SV.nota(env, MODELO, rid, corpo, anexos=arquivos),
                 "Nota registrada.")


@router.post("/servicos/{rid}/conversa/mensagem")
async def conversa_mensagem(request: Request, rid: uuid.UUID):
    form = await request.form()
    volta = _volta(form, f"/servicos/{rid}/conversa")
    arquivos, erro = await _ler_arquivos(request, form, volta)
    if erro:
        return erro
    corpo = str(form.get("corpo") or "")
    _AC, SV, _AT, _PL = _mods()
    return _acao(request, volta, lambda env: SV.postar(env, MODELO, rid, corpo, anexos=arquivos),
                 "Mensagem registrada. O envio real (e-mail/WhatsApp) entra no M2 — por enquanto fica no canal simulado.")


@router.post("/servicos/{rid}/conversa/seguir")
async def conversa_seguir(request: Request, rid: uuid.UUID):
    form = await request.form()
    ids = [u for u in (_uuid(x) for x in form.getlist("usuario_id")) if u] or None
    _AC, SV, _AT, _PL = _mods()
    return _acao(request, _volta(form, f"/servicos/{rid}/conversa"), lambda env: SV.seguir(env, MODELO, rid, ids),
                 lambda n: "Seguidor incluído." if ids else "Agora você segue esta OS.")


@router.post("/servicos/{rid}/conversa/deixar")
async def conversa_deixar(request: Request, rid: uuid.UUID):
    form = await request.form()
    uid = _uuid(form.get("usuario_id"))
    _AC, SV, _AT, _PL = _mods()
    return _acao(request, _volta(form, f"/servicos/{rid}/conversa"), lambda env: SV.deixar_de_seguir(env, MODELO, rid, uid),
                 "Seguidor removido.")


@router.post("/servicos/{rid}/conversa/atividade")
async def conversa_atividade(request: Request, rid: uuid.UUID):
    form = await request.form()
    _AC, _SV, AT, _PL = _mods()
    concluir = str(form.get("acao") or "") == "concluir"            # "Agendar e marcar como concluído"

    def fazer(env):
        tipo = _uuid(form.get("tipo_id"))
        if not tipo:
            from ..addons.mooduo_mensagens.acesso import MensagensErro

            raise MensagensErro("Escolha o tipo de atividade.")
        atividade = AT.agendar(env, MODELO, rid, tipo, prazo=_data(form.get("prazo")),
                               responsavel_id=_uuid(form.get("responsavel_id")), resumo=str(form.get("resumo") or ""),
                               nota=str(form.get("nota") or ""))
        if concluir:                                                # a nota vira o retorno no fio, como no concluir
            AT.concluir(env, atividade.id, str(form.get("nota") or ""))
        return atividade

    return _acao(request, _volta(form, f"/servicos/{rid}/conversa"), fazer,
                 lambda _res: "Atividade agendada e marcada como concluída." if concluir else "Atividade agendada.")


@router.post("/servicos/{rid}/conversa/plano")
async def conversa_plano(request: Request, rid: uuid.UUID):
    form = await request.form()
    _AC, _SV, _AT, PL = _mods()

    def fazer(env):
        pid = _uuid(form.get("plano_id"))
        if not pid:
            from ..addons.mooduo_mensagens.acesso import MensagensErro

            raise MensagensErro("Escolha o plano.")
        return PL.iniciar_plano(env, MODELO, rid, pid, responsavel_ao_iniciar=_uuid(form.get("responsavel_id")))

    return _acao(request, _volta(form, f"/servicos/{rid}/conversa"), fazer, "Plano iniciado.")


@router.get("/servicos/conversa/anexos/{aid}")
def conversa_anexo(request: Request, aid: uuid.UUID, baixar: int = 0):
    env_of, _fe, load_context, _render, _toast = _web()
    _AC, SV, _AT, _PL = _mods()
    ctx = load_context(request)
    with env_of(ctx) as env:
        _exigir_instalado(env)
        achado = SV.anexo_para_baixar(env, aid)                    # None: não existe ou sem acesso ao registro
    if not achado:
        return Response(status_code=404)
    dados, mime, nome = achado
    inline = mime.startswith("image/") or mime == "application/pdf"
    disp = "attachment" if baixar or not inline else "inline"
    seguro = nome.replace("\\", "_").replace("/", "_").replace('"', "")
    # o cabeçalho vai em latin-1: o filename= leva só ASCII; o nome de verdade (acentos, emoji) vai no filename*
    ascii_ = "".join(ch if 32 <= ord(ch) < 127 else "_" for ch in seguro) or "anexo"
    return Response(dados, media_type=mime, headers={
        "Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; sandbox",
        "Content-Disposition": f"{disp}; filename=\"{ascii_}\"; filename*=UTF-8''{quote(seguro)}"})


# ------------------------------------------------------------------ ações na atividade
@router.post("/servicos/atividades/{aid}/concluir")
async def atividade_concluir(request: Request, aid: uuid.UUID):
    form = await request.form()
    arquivos, erro = await _ler_arquivos(request, form, _volta(form, "/servicos/atividades"))
    if erro:
        return erro
    retorno = str(form.get("retorno") or "")
    _AC, _SV, AT, _PL = _mods()

    def ok(res):
        if res.get("proxima"):
            return "Atividade concluída. A próxima já foi agendada."
        if res.get("sugerida"):
            return "Atividade concluída. Sugestão: agende a próxima atividade."
        return "Atividade concluída."

    return _acao(request, _volta(form, "/servicos/atividades"),
                 lambda env: AT.concluir(env, aid, retorno, anexos=arquivos), ok)


@router.post("/servicos/atividades/{aid}/adiar")
async def atividade_adiar(request: Request, aid: uuid.UUID):
    form = await request.form()
    _AC, _SV, AT, _PL = _mods()
    try:
        dias = int(form.get("dias") or 1)
    except (TypeError, ValueError):
        dias = 1
    return _acao(request, _volta(form, "/servicos/atividades"), lambda env: AT.adiar(env, aid, dias),
                 f"Prazo adiado em {dias} dia(s).")


@router.post("/servicos/atividades/{aid}/cancelar")
async def atividade_cancelar(request: Request, aid: uuid.UUID):
    form = await request.form()
    _AC, _SV, AT, _PL = _mods()
    return _acao(request, _volta(form, "/servicos/atividades"), lambda env: AT.cancelar(env, aid), "Atividade cancelada.")


# ------------------------------------------------------------------ minhas atividades
@router.get("/servicos/atividades", response_class=HTMLResponse)
def minhas_atividades(request: Request, concluidas: int = 0):
    env_of, _fe, load_context, render, _toast = _web()
    AC, _SV, AT, _PL = _mods()
    ctx = load_context(request)
    with env_of(ctx) as env:
        _exigir_instalado(env)
        lista = AT.minhas(env, incluir_concluidas=bool(concluidas))
        nomes = {}
        ids = [a["registro_id"] for a in lista if a["modelo"] == MODELO and a["registro_id"]]
        if ids:
            nomes = {o.id: o.nome for o in env["svc.ordem"].search(Filter.in_("id", ids), limit=len(ids))}
        for a in lista:
            a["registro_nome"] = nomes.get(a["registro_id"]) if a["modelo"] == MODELO else None
            a["url"] = f"/servicos/{a['registro_id']}/conversa" if a["registro_nome"] else None
        grupos = {k: [a for a in lista if a["estado"] == k] for k in ("atrasada", "hoje", "planejada", "concluida", "cancelada")}
        dados = dict(grupos=grupos, total=len(lista), concluidas=bool(concluidas),
                     tipos=[{"id": t.id, "nome": t.nome} for t in AT.tipos(env)],
                     pode_configurar=AC.pode_configurar(env),
                     relatorio=AT.relatorio(env) if AC.pode_configurar(env) else [])
    return render(request, "servicos_atividades.html", ctx, **dados)


@router.post("/servicos/atividades/tarefa")
async def tarefa_pessoal(request: Request):
    form = await request.form()
    _AC, _SV, AT, _PL = _mods()

    def fazer(env):
        tipo = _uuid(form.get("tipo_id")) or "a_fazer"
        return AT.tarefa_pessoal(env, tipo, prazo=_data(form.get("prazo")), resumo=str(form.get("resumo") or ""),
                                 nota=str(form.get("nota") or ""))

    return _acao(request, "/servicos/atividades", fazer, "Tarefa criada.")


# ------------------------------------------------------------------ configurar: tipos de atividade
def _opcoes_tipo():
    from ..addons.mooduo_mensagens.models import ENCADEAMENTO, UNIDADES_PRAZO

    return {"unidades": UNIDADES_PRAZO, "encadeamentos": ENCADEAMENTO, "nomes_unidade": dict(UNIDADES_PRAZO),
            "nomes_encad": dict(ENCADEAMENTO)}


@router.get("/servicos/atividades/tipos", response_class=HTMLResponse)
def tipos_pagina(request: Request, editar: str = ""):
    env_of, _fe, load_context, render, _toast = _web()
    AC, _SV, _AT, _PL = _mods()
    ctx = load_context(request)
    with env_of(ctx) as env:
        _exigir_instalado(env)
        AC.exigir_configurar(env)
        todos = env["msg.atividade_tipo"].search(Filter.TRUE, order="sequencia, nome", limit=500)
        nomes = {t.id: t.nome for t in todos}
        lista = [{"id": t.id, "nome": t.nome, "padrao": not t.company_id, "ativo": t.ativo, "prazo_qtd": t.prazo_qtd or 0,
                  "prazo_unidade": t.prazo_unidade, "encadeamento": t.encadeamento, "proximo_tipo_id": t.proximo_tipo_id,
                  "proximo": nomes.get(t.proximo_tipo_id) or "", "resumo_padrao": t.resumo_padrao or "",
                  "responsavel_padrao_id": t.responsavel_padrao_id} for t in todos]
        atual = next((t for t in lista if str(t["id"]) == editar and not t["padrao"]), None)
        dados = dict(tipos=lista, atual=atual, usuarios=usuarios(env), **_opcoes_tipo())
    return render(request, "servicos_atividade_tipos.html", ctx, **dados)


def _form_tipo(form) -> dict:
    return {"nome": form.get("nome"), "resumo_padrao": form.get("resumo_padrao"), "prazo_qtd": form.get("prazo_qtd"),
            "prazo_unidade": form.get("prazo_unidade"), "encadeamento": form.get("encadeamento"),
            "proximo_tipo_id": _uuid(form.get("proximo_tipo_id")),
            "responsavel_padrao_id": _uuid(form.get("responsavel_padrao_id")), "ativo": bool(form.get("ativo"))}


@router.post("/servicos/atividades/tipos")
async def tipo_criar(request: Request):
    form = await request.form()
    _AC, _SV, AT, _PL = _mods()
    dados = _form_tipo(form)
    dados["ativo"] = True
    return _acao(request, "/servicos/atividades/tipos", lambda env: AT.salvar_tipo(env, dados), "Tipo criado.")


@router.post("/servicos/atividades/tipos/{tid}")
async def tipo_salvar(request: Request, tid: uuid.UUID):
    form = await request.form()
    _AC, _SV, AT, _PL = _mods()
    return _acao(request, "/servicos/atividades/tipos", lambda env: AT.salvar_tipo(env, _form_tipo(form), tid),
                 "Tipo salvo.")


# ------------------------------------------------------------------ configurar: planos
def _campos_responsavel() -> list[tuple[str, str]]:
    """Campos da O.S. que apontam para um usuário ou um funcionário (parceiro com usuário ligado)."""
    from ..orm import registry

    cls = registry.get(MODELO)
    out = []
    for nome, f in cls._fields.items():
        alvo = getattr(f, "comodel_name", None) or getattr(f, "comodel", None)
        if alvo in ("core.user", "core.parceiro") and nome not in ("parceiro_id", "company_id", "write_uid", "create_uid"):
            out.append((nome, getattr(f, "string", None) or nome))
    return out


def _situacoes(env) -> list[dict]:
    try:
        return [{"id": s.id, "nome": s.nome} for s in env["svc.situacao"].search(Filter.eq("ativo", True), order="sequencia, nome", limit=200)]
    except Exception:  # noqa: BLE001
        return [{"id": s.id, "nome": s.nome} for s in env["svc.situacao"].search(Filter.TRUE, limit=200)]


@router.get("/servicos/atividades/planos", response_class=HTMLResponse)
def planos_pagina(request: Request, editar: str = ""):
    env_of, _fe, load_context, render, _toast = _web()
    AC, _SV, AT, PL = _mods()
    from ..addons.mooduo_mensagens.models import A_PARTIR_PASSO, RESPONSAVEL_TIPO, UNIDADES_PRAZO

    ctx = load_context(request)
    with env_of(ctx) as env:
        _exigir_instalado(env)
        AC.exigir_configurar(env)
        sits = _situacoes(env)
        nomes_sit = {s["id"]: s["nome"] for s in sits}
        planos = env["msg.plano"].search(Filter.eq("modelo", MODELO), order="nome", limit=200)
        lista = [{"id": p.id, "nome": p.nome, "ativo": p.ativo, "gatilho": nomes_sit.get(p.gatilho_valor) if p.gatilho_campo else None,
                  "passos": len(PL.passos(env, p.id))} for p in planos]
        atual, passos = None, []
        pid = _uuid(editar)
        if pid:
            p = env["msg.plano"].browse([pid])
            if p:
                atual = {"id": p.id, "nome": p.nome, "ativo": p.ativo, "gatilho_valor": p.gatilho_valor if p.gatilho_campo else None}
                passos = [{"tipo_id": s.tipo_id, "resumo": s.resumo or "", "prazo_qtd": s.prazo_qtd or 0,
                           "prazo_unidade": s.prazo_unidade, "prazo_a_partir": s.prazo_a_partir,
                           "responsavel_tipo": s.responsavel_tipo, "responsavel_id": s.responsavel_id,
                           "responsavel_campo": s.responsavel_campo or ""} for s in PL.passos(env, p.id)]
        linhas = passos + [{} for _ in range(3 if passos else 4)]
        dados = dict(planos=lista, atual=atual, editar=bool(editar), linhas=linhas, situacoes=sits,
                     tipos=[{"id": t.id, "nome": t.nome} for t in AT.tipos(env, MODELO)], usuarios=usuarios(env),
                     campos=_campos_responsavel(), unidades=UNIDADES_PRAZO, a_partir=A_PARTIR_PASSO,
                     responsavel_tipos=RESPONSAVEL_TIPO)
    return render(request, "servicos_planos.html", ctx, **dados)


def _form_plano(form) -> tuple[dict, list[dict]]:
    gatilho = _uuid(form.get("gatilho_valor"))
    dados = {"nome": form.get("nome"), "modelo": MODELO, "gatilho_campo": "situacao_id" if gatilho else None,
             "gatilho_valor": gatilho, "ativo": bool(form.get("ativo")) or form.get("novo") == "1"}
    passos = []
    try:
        n = min(int(form.get("linhas") or 0), 50)
    except (TypeError, ValueError):
        n = 0
    for i in range(n):
        tipo = _uuid(form.get(f"p{i}_tipo_id"))
        if not tipo:
            continue                                            # linha em branco
        passos.append({"tipo_id": tipo, "resumo": form.get(f"p{i}_resumo"), "prazo_qtd": form.get(f"p{i}_prazo_qtd") or 0,
                       "prazo_unidade": form.get(f"p{i}_prazo_unidade"), "prazo_a_partir": form.get(f"p{i}_prazo_a_partir"),
                       "responsavel_tipo": form.get(f"p{i}_responsavel_tipo"),
                       "responsavel_id": _uuid(form.get(f"p{i}_responsavel_id")),
                       "responsavel_campo": form.get(f"p{i}_responsavel_campo") or None})
    return dados, passos


@router.post("/servicos/atividades/planos")
async def plano_criar(request: Request):
    form = await request.form()
    _AC, _SV, _AT, PL = _mods()
    dados, passos = _form_plano(form)
    return _acao(request, "/servicos/atividades/planos", lambda env: PL.salvar_plano(env, dados, passos), "Plano criado.")


@router.post("/servicos/atividades/planos/{pid}")
async def plano_salvar(request: Request, pid: uuid.UUID):
    form = await request.form()
    _AC, _SV, _AT, PL = _mods()
    dados, passos = _form_plano(form)
    return _acao(request, f"/servicos/atividades/planos?editar={pid}",
                 lambda env: PL.salvar_plano(env, dados, passos, plano_id=pid), "Plano salvo.")


# ------------------------------------------------------------------ registro do Studio (modelo com o chatter ligado)
# Mesmo fio e mesmas regras da O.S.: quem não lê o registro recebe 403 (AccessError); quem não altera não envia.
# Sem o chatter ligado no modelo (Studio › Modelos), a resposta é o aviso "Este cadastro não tem conversa.".
def _cadastro_com_conversa(env, modelo: str) -> dict:
    from ..addons.mooduo_mensagens.acesso import MensagensErro
    op = opcoes_studio(env, modelo)
    if op is None:
        raise MensagensErro("Este cadastro não tem conversa.")
    return op


@router.post("/x/{model}/{rid}/conversa/mensagem")
async def studio_mensagem(request: Request, model: str, rid: uuid.UUID):
    form = await request.form()
    volta = _volta(form, f"/x/{model}/{rid}")
    arquivos, erro = await _ler_arquivos(request, form, volta)
    if erro:
        return erro
    corpo = str(form.get("corpo") or "")
    _AC, SV, _AT, _PL = _mods()

    def fazer(env):
        _cadastro_com_conversa(env, model)
        return SV.postar(env, model, rid, corpo, anexos=arquivos)

    return _acao(request, volta, fazer, "Mensagem registrada.")


@router.post("/x/{model}/{rid}/conversa/nota")
async def studio_nota(request: Request, model: str, rid: uuid.UUID):
    form = await request.form()
    volta = _volta(form, f"/x/{model}/{rid}")
    arquivos, erro = await _ler_arquivos(request, form, volta)
    if erro:
        return erro
    corpo = str(form.get("corpo") or "")
    _AC, SV, _AT, _PL = _mods()

    def fazer(env):
        _cadastro_com_conversa(env, model)
        return SV.nota(env, model, rid, corpo, anexos=arquivos)

    return _acao(request, volta, fazer, "Nota registrada.")


@router.post("/x/{model}/{rid}/conversa/seguir")
async def studio_seguir(request: Request, model: str, rid: uuid.UUID):
    form = await request.form()
    ids = [u for u in (_uuid(x) for x in form.getlist("usuario_id")) if u] or None
    _AC, SV, _AT, _PL = _mods()

    def fazer(env):
        _cadastro_com_conversa(env, model)
        return SV.seguir(env, model, rid, ids)

    return _acao(request, _volta(form, f"/x/{model}/{rid}"), fazer,
                 lambda n: "Seguidor incluído." if ids else "Agora você segue este registro.")


@router.post("/x/{model}/{rid}/conversa/deixar")
async def studio_deixar(request: Request, model: str, rid: uuid.UUID):
    form = await request.form()
    uid = _uuid(form.get("usuario_id"))
    _AC, SV, _AT, _PL = _mods()

    def fazer(env):
        _cadastro_com_conversa(env, model)
        return SV.deixar_de_seguir(env, model, rid, uid)

    return _acao(request, _volta(form, f"/x/{model}/{rid}"), fazer, "Seguidor removido.")


@router.post("/x/{model}/{rid}/conversa/atividade")
async def studio_atividade(request: Request, model: str, rid: uuid.UUID):
    form = await request.form()
    _AC, _SV, AT, _PL = _mods()
    concluir = str(form.get("acao") or "") == "concluir"            # "Agendar e marcar como concluído"

    def fazer(env):
        from ..addons.mooduo_mensagens.acesso import MensagensErro
        if not _cadastro_com_conversa(env, model)["atividades"]:
            raise MensagensErro("Este cadastro não usa atividades (Studio › Modelos › Atividades).")
        tipo = _uuid(form.get("tipo_id"))
        if not tipo:
            raise MensagensErro("Escolha o tipo de atividade.")
        atividade = AT.agendar(env, model, rid, tipo, prazo=_data(form.get("prazo")),
                               responsavel_id=_uuid(form.get("responsavel_id")), resumo=str(form.get("resumo") or ""),
                               nota=str(form.get("nota") or ""))
        if concluir:
            AT.concluir(env, atividade.id, str(form.get("nota") or ""))
        return atividade

    return _acao(request, _volta(form, f"/x/{model}/{rid}"), fazer,
                 lambda _res: "Atividade agendada e marcada como concluída." if concluir else "Atividade agendada.")


@router.post("/x/{model}/{rid}/conversa/email")
async def studio_email(request: Request, model: str, rid: uuid.UUID):
    """E-mail ao destinatário digitado, pela fila do módulo E-mail (``mooduo_email``). Fica registrado no fio."""
    form = await request.form()
    _AC, SV, _AT, _PL = _mods()

    def fazer(env):
        from ..addons.mooduo_mensagens.acesso import MensagensErro
        op = _cadastro_com_conversa(env, model)
        if not op["email"]:
            raise MensagensErro("O e-mail não está ligado neste cadastro (Studio › Modelos › E-mail).")
        if not _modulo_instalado(env, "mooduo_email"):
            raise MensagensErro("O módulo E-mail não está instalado.")
        _AC.registro(env, model, rid, "write")                     # quem não altera o registro não envia
        para = str(form.get("para") or "").strip()
        assunto = str(form.get("assunto") or "").strip()[:200] or "(sem assunto)"
        corpo = str(form.get("corpo") or "").strip()
        if not para:
            raise MensagensErro("Informe o e-mail do destinatário.")
        if not corpo:
            raise MensagensErro("Escreva o texto do e-mail.")
        from ..addons.mooduo_email import servico as EM

        try:
            EM.enviar_email(env, para, assunto=assunto, texto=corpo, origem=(model, str(rid)))
        except EM.EmailErro as exc:
            raise MensagensErro(str(exc)) from None
        SV.registrar_sistema(env, model, rid, f"E-mail para {para} entrou na fila: {assunto}")
        return None

    return _acao(request, _volta(form, f"/x/{model}/{rid}"), fazer, "E-mail entrou na fila de envio.")
