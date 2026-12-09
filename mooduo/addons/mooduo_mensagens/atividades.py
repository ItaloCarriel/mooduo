"""Atividades (``mail.activity``): tipo, prazo e responsável, ligadas a um registro ou pessoais (to-do).

* Concluir posta "atividade concluída" no fio, move os anexos da atividade para essa mensagem, arquiva a atividade e,
  se o tipo manda ``disparar``, cria a próxima (``sugerir`` só devolve o tipo sugerido).
* Estado terminal vence: concluída ou cancelada não volta a ficar aberta, nem conclui de novo.
* Estado (atrasada / hoje / planejada) no fuso da empresa (Configurações › Geral › Fuso horário).
"""

from __future__ import annotations

import calendar
import datetime as dt
import uuid

from mooduo import clock
from mooduo.orm import AccessError, Filter

from . import servico as SV
from .acesso import MensagensErro, registro

ESTADOS = {"atrasada": "Atrasada", "hoje": "Hoje", "planejada": "Planejada", "concluida": "Concluída",
           "cancelada": "Cancelada"}


# ------------------------------------------------------------------ prazos
def somar_prazo(inicio: dt.date, qtd: int, unidade: str) -> dt.date:
    """Prazo = início + qtd na unidade. Dias úteis pulam sábado e domingo (feriados ainda não: decisão D12)."""
    qtd = int(qtd or 0)
    if unidade == "semanas":
        return inicio + dt.timedelta(weeks=qtd)
    if unidade == "meses":
        mes = inicio.month - 1 + qtd
        ano, mes = inicio.year + mes // 12, mes % 12 + 1
        return dt.date(ano, mes, min(inicio.day, calendar.monthrange(ano, mes)[1]))
    if unidade == "dias_uteis":
        d, passo, falta = inicio, (1 if qtd >= 0 else -1), abs(qtd)
        while falta:
            d += dt.timedelta(days=passo)
            if d.weekday() < 5:
                falta -= 1
        return d
    return inicio + dt.timedelta(days=qtd)


def estado(env, atividade, hoje: dt.date | None = None) -> str:
    r = atividade._records[0] if hasattr(atividade, "_records") else atividade
    if r.get("concluida_em"):
        return "concluida"
    if r.get("cancelada_em"):
        return "cancelada"
    hoje = hoje or clock.hoje(env)
    prazo = r.get("prazo")
    if prazo is None:
        return "planejada"
    return "atrasada" if prazo < hoje else ("hoje" if prazo == hoje else "planejada")


# ------------------------------------------------------------------ tipos
def tipos(env, modelo: str | None = None):
    cond = [Filter.eq("ativo", True)]
    out = env["msg.atividade_tipo"].search(Filter.and_(*cond), order="sequencia, nome", limit=500)
    return [t for t in out if not t.modelo or t.modelo == modelo]


def _tipo(env, tipo):
    """Aceita o id, o código ("ligar") ou o registro."""
    if hasattr(tipo, "_records"):
        return tipo
    try:
        tid = tipo if isinstance(tipo, uuid.UUID) else uuid.UUID(str(tipo))
        t = env["msg.atividade_tipo"].browse([tid])
    except (TypeError, ValueError):
        t = env["msg.atividade_tipo"].search(Filter.and_(Filter.eq("codigo", str(tipo)), Filter.eq("ativo", True)),
                                             order="company_id", limit=1)
    if not t or not t.ativo:
        raise MensagensErro("Tipo de atividade não encontrado.")
    return t


def _usuario_da_empresa(env, uid, company_id) -> bool:
    return bool(env.conn.execute(
        """SELECT 1 FROM core_user u WHERE u.id = %s AND u.ativo
             AND (u.is_admin OR EXISTS (SELECT 1 FROM core_user_company c WHERE c.user_id = u.id AND c.company_id = %s))""",
        (uid, company_id)).fetchone())


# ------------------------------------------------------------------ criar
def _criar(env, *, fio_rec, company_id, tipo, prazo, responsavel_id, resumo, nota, automatica=False,
           plano_execucao_id=None, plano_passo_id=None, anterior_id=None):
    if not responsavel_id:
        raise MensagensErro("Escolha o responsável pela atividade.")
    if not _usuario_da_empresa(env, responsavel_id, company_id):
        raise MensagensErro("O responsável não tem acesso a esta empresa.")
    with env.acesso.sistema():
        a = env["msg.atividade"].create({
            "company_id": company_id, "fio_id": fio_rec.id if fio_rec else None, "tipo_id": tipo.id,
            "resumo": ((resumo or "").strip() or tipo.resumo_padrao or None),
            "nota": ((nota or "").strip() or tipo.nota_padrao or None), "prazo": prazo, "responsavel_id": responsavel_id,
            "criado_por": env.user_id, "criado_em": clock.now(), "automatica": automatica,
            "plano_execucao_id": plano_execucao_id, "plano_passo_id": plano_passo_id, "anterior_id": anterior_id})
        if responsavel_id != env.user_id:
            env["msg.notificacao"].create({"company_id": company_id, "atividade_id": a.id, "usuario_id": responsavel_id,
                                           "canal": "app", "estado": "pendente"})
    return a


def agendar(env, modelo: str, registro_id, tipo, *, prazo: dt.date | None = None, responsavel_id=None, resumo: str = "",
            nota: str = "", checar: bool = True, **extra):
    """Agenda uma atividade no registro. Exige poder alterar o registro (``checar=False``: efeito automático)."""
    if checar:
        rec = registro(env, modelo, registro_id, "write")
    else:
        rec = env[modelo].browse([registro_id])
        if not rec:
            raise MensagensErro("Registro não encontrado.")
    t = _tipo(env, tipo)
    if t.modelo and t.modelo != modelo:
        raise MensagensErro("Este tipo de atividade não vale para este cadastro.")
    f = SV.fio(env, rec)
    if prazo is None:
        prazo = somar_prazo(clock.hoje(env), t.prazo_qtd or 0, t.prazo_unidade or "dias")
    resp = responsavel_id or t.responsavel_padrao_id or env.user_id
    return _criar(env, fio_rec=f, company_id=f.company_id, tipo=t, prazo=prazo, responsavel_id=resp, resumo=resumo,
                  nota=nota, **extra)


def tarefa_pessoal(env, tipo, *, prazo: dt.date | None = None, resumo: str = "", nota: str = ""):
    """To-do pessoal (``mail.activity.todo.create``): sem registro; só o dono vê e conclui."""
    if not env.user_id or not env.company_id:
        raise MensagensErro("Entre com um usuário para criar tarefa pessoal.")
    t = _tipo(env, tipo)
    if not (resumo or "").strip():
        raise MensagensErro("Escreva o que precisa ser feito.")
    if prazo is None:
        prazo = somar_prazo(clock.hoje(env), t.prazo_qtd or 0, t.prazo_unidade or "dias")
    return _criar(env, fio_rec=None, company_id=env.company_id, tipo=t, prazo=prazo, responsavel_id=env.user_id,
                  resumo=resumo, nota=nota)


# ------------------------------------------------------------------ agir numa atividade
def _carregar(env, atividade_id):
    try:
        aid = atividade_id if isinstance(atividade_id, uuid.UUID) else uuid.UUID(str(atividade_id))
    except (TypeError, ValueError):
        raise AccessError("Atividade não encontrada.") from None
    a = env["msg.atividade"].browse([aid])
    if not a:
        raise AccessError("Atividade não encontrada.")
    return a


def _com_acesso(env, atividade_id):
    """A atividade, se a pessoa pode agir nela: o responsável (lendo o registro) ou quem altera o registro.
    Tarefa pessoal: só o dono (responsável ou quem criou)."""
    a = _carregar(env, atividade_id)
    if not a.fio_id:
        if env.user_id not in (a.responsavel_id, a.criado_por) and not env.acesso.e_super():
            raise AccessError("Esta tarefa é pessoal de outra pessoa.")
        return a, None
    with env.acesso.interno():
        f = env["msg.fio"].browse([a.fio_id])
    from .acesso import FICHAS_NATIVAS

    if f.modelo in FICHAS_NATIVAS and f.company_id != env.company_id:
        raise AccessError("Atividade não encontrada.")
    perm = "read" if a.responsavel_id == env.user_id else "write"
    rec = registro(env, f.modelo, f.registro_id, perm)
    return a, (f, rec)


def _exigir_aberta(a) -> None:
    if a.concluida_em:
        raise MensagensErro("Esta atividade já foi concluída.")
    if a.cancelada_em or not a.ativo:
        raise MensagensErro("Esta atividade foi cancelada.")


def _nome_tipo(env, tipo_id) -> str:
    with env.acesso.interno():
        t = env["msg.atividade_tipo"].browse([tipo_id])
    return t.nome if t else "Atividade"


def concluir(env, atividade_id, retorno: str = "", anexos=()):
    """Conclui: mensagem no fio (com os anexos), atividade arquivada e, se for o caso, a próxima criada.

    Devolve ``{"atividade", "mensagem", "proxima", "sugerida"}``."""
    a, ligado = _com_acesso(env, atividade_id)
    linha = env.conn.execute("SELECT concluida_em, cancelada_em, ativo FROM msg_atividade WHERE id = %s FOR UPDATE",
                             (a.id,)).fetchone()
    if linha and (linha[0] or linha[1] or not linha[2]):                   # terminal vence (outra aba, outra pessoa)
        _exigir_aberta(env["msg.atividade"].browse([a.id]))
    retorno = (retorno or "").strip()
    if len(retorno) > SV.MAX_CORPO:
        raise MensagensErro("Retorno longo demais.")
    mensagem = None
    agora = clock.now()
    nome_tipo = _nome_tipo(env, a.tipo_id)
    if ligado:
        f, _rec = ligado
        corpo = f"{nome_tipo} concluída" + (f": {a.resumo}" if a.resumo else "") + (f"\n{retorno}" if retorno else "")
        mensagem = SV.criar_mensagem(env, f, tipo="atividade_concluida", corpo=corpo, interno=True,
                                     atividade_tipo_id=a.tipo_id)
        SV._anexar(env, f, anexos, mensagem_id=mensagem.id, atividade_id=a.id)
        env.conn.execute("UPDATE msg_anexo SET mensagem_id = %s WHERE atividade_id = %s AND mensagem_id IS NULL",
                         (mensagem.id, a.id))
    with env.acesso.sistema():
        a.write({"ativo": False, "concluida_em": agora, "concluida_por": env.user_id, "retorno": retorno or None,
                 "mensagem_id": mensagem.id if mensagem else None})
        env.conn.execute("UPDATE msg_notificacao SET estado = 'cancelada' WHERE atividade_id = %s AND estado = 'pendente'",
                         (a.id,))
    proxima = sugerida = None
    with env.acesso.interno():
        t = env["msg.atividade_tipo"].browse([a.tipo_id])
    if t and t.proximo_tipo_id:
        if t.encadeamento == "disparar" and ligado:
            nt = env["msg.atividade_tipo"].browse([t.proximo_tipo_id])
            if nt and nt.ativo:
                base = clock.hoje(env) if (nt.prazo_a_partir or "conclusao") == "conclusao" else a.prazo
                f, rec = ligado
                proxima = _criar(env, fio_rec=f, company_id=f.company_id, tipo=nt,
                                 prazo=somar_prazo(base, nt.prazo_qtd or 0, nt.prazo_unidade or "dias"),
                                 responsavel_id=a.responsavel_id, resumo="", nota="", automatica=True, anterior_id=a.id)
        else:
            sugerida = t.proximo_tipo_id
    if a.plano_execucao_id:
        from .planos import liberar_proximos

        liberar_proximos(env, a)
    return {"atividade": env["msg.atividade"].browse([a.id]), "mensagem": mensagem, "proxima": proxima,
            "sugerida": sugerida}


def adiar(env, atividade_id, dias: int = 1):
    a, _l = _com_acesso(env, atividade_id)
    _exigir_aberta(a)
    dias = int(dias)
    if not 1 <= dias <= 365:
        raise MensagensErro("Adie de 1 a 365 dias.")
    with env.acesso.sistema():
        a.write({"prazo": a.prazo + dt.timedelta(days=dias)})
    return env["msg.atividade"].browse([a.id])


def cancelar(env, atividade_id):
    a, ligado = _com_acesso(env, atividade_id)
    _exigir_aberta(a)
    with env.acesso.sistema():
        a.write({"ativo": False, "cancelada_em": clock.now()})
        env.conn.execute("UPDATE msg_notificacao SET estado = 'cancelada' WHERE atividade_id = %s AND estado = 'pendente'",
                         (a.id,))
    if ligado:
        f, _rec = ligado
        SV.criar_mensagem(env, f, tipo="sistema", corpo=f"Atividade cancelada: {_nome_tipo(env, a.tipo_id)}"
                          + (f" — {a.resumo}" if a.resumo else ""), interno=True, notificar=False)
    if a.plano_execucao_id:
        from .planos import liberar_proximos

        liberar_proximos(env, a)
    return env["msg.atividade"].browse([a.id])


# ------------------------------------------------------------------ listas
def _linha(env, a, hoje, fios: dict, tipos_nome: dict) -> dict:
    f = fios.get(a.fio_id)
    return {"id": a.id, "tipo": tipos_nome.get(a.tipo_id, "Atividade"), "tipo_id": a.tipo_id, "resumo": a.resumo or "",
            "nota": a.nota or "", "prazo": a.prazo, "responsavel_id": a.responsavel_id,
            "responsavel": SV.nome_usuario(env, a.responsavel_id) or "", "estado": estado(env, a, hoje),
            "automatica": bool(a.automatica), "modelo": f["modelo"] if f else None,
            "registro_id": f["registro_id"] if f else None, "concluida_em": a.concluida_em, "retorno": a.retorno or "",
            "plano": bool(a.plano_execucao_id)}


def _tipos_nome(env) -> dict:
    with env.acesso.interno():
        return {t.id: t.nome for t in env["msg.atividade_tipo"].search(Filter.TRUE, limit=1000)}


def do_registro(env, modelo: str, registro_id, *, abertas: bool = True) -> list[dict]:
    rec = registro(env, modelo, registro_id, "read")
    f = SV.fio(env, rec, criar=False)
    if not f:
        return []
    cond = [Filter.eq("fio_id", f.id)]
    if abertas:
        cond.append(Filter.eq("ativo", True))
    hoje = clock.hoje(env)
    nomes = _tipos_nome(env)
    fios = {f.id: {"modelo": f.modelo, "registro_id": f.registro_id}}
    return [_linha(env, a, hoje, fios, nomes)
            for a in env["msg.atividade"].search(Filter.and_(*cond), order="prazo, id", limit=500)]


def minhas(env, *, usuario_id=None, incluir_concluidas: bool = False, limite: int = 500, so_empresa_ativa: bool = False) -> list[dict]:
    """Atividades do responsável (padrão: quem está logado) nas empresas permitidas, as atrasadas primeiro."""
    uid = usuario_id or env.user_id
    cond = [Filter.eq("responsavel_id", uid)]
    if so_empresa_ativa:
        cond.append(Filter.eq("company_id", env.company_id))
    if not incluir_concluidas:
        cond.append(Filter.eq("ativo", True))
    ativs = env["msg.atividade"].search(Filter.and_(*cond), order="prazo, id", limit=limite)
    fio_ids = list({a.fio_id for a in ativs if a.fio_id})
    with env.acesso.interno():
        fios = {f.id: {"modelo": f.modelo, "registro_id": f.registro_id}
                for f in (env["msg.fio"].browse(fio_ids) if fio_ids else [])}
    hoje = clock.hoje(env)
    nomes = _tipos_nome(env)
    return [_linha(env, a, hoje, fios, nomes) for a in ativs]


def relatorio(env) -> list[dict]:
    """Atividades por tipo e responsável: abertas, atrasadas, concluídas (e no prazo) e canceladas (VIEW com RLS)."""
    rows = env.conn.execute(
        """SELECT tipo_nome, responsavel_id,
                  count(*) FILTER (WHERE situacao = 'aberta'),
                  count(*) FILTER (WHERE situacao = 'aberta' AND prazo < %s),
                  count(*) FILTER (WHERE situacao = 'concluida'),
                  count(*) FILTER (WHERE situacao = 'concluida' AND NOT concluida_com_atraso),
                  count(*) FILTER (WHERE situacao = 'cancelada')
             FROM msg_atividade_relatorio GROUP BY tipo_nome, responsavel_id ORDER BY tipo_nome""",
        (clock.hoje(env),)).fetchall()
    return [{"tipo": r[0], "responsavel_id": r[1], "responsavel": SV.nome_usuario(env, r[1]) or "", "abertas": r[2],
             "atrasadas": r[3], "concluidas": r[4], "no_prazo": r[5], "canceladas": r[6]} for r in rows]


# ------------------------------------------------------------------ configurar tipos
def salvar_tipo(env, dados: dict, tipo_id=None):
    """Cria ou altera um tipo de atividade da empresa (administrador). Os tipos padrão (sem empresa) só são lidos:
    para mudar um deles, crie um tipo da empresa com o mesmo nome e desative o uso do padrão no plano."""
    from .acesso import exigir_configurar

    exigir_configurar(env)
    nome = (dados.get("nome") or "").strip()
    if not nome:
        raise MensagensErro("Dê um nome ao tipo de atividade.")
    from .models import UNIDADES_PRAZO

    unidades = {u for u, _r in UNIDADES_PRAZO}
    unidade = dados.get("prazo_unidade") or "dias"
    if unidade not in unidades:
        raise MensagensErro("Unidade de prazo inválida.")
    try:
        qtd = int(dados.get("prazo_qtd") or 0)
    except (TypeError, ValueError):
        raise MensagensErro("Prazo inválido.") from None
    if not 0 <= qtd <= 365:
        raise MensagensErro("O prazo vai de 0 a 365.")
    encad = dados.get("encadeamento") or "sugerir"
    if encad not in ("sugerir", "disparar"):
        raise MensagensErro("Encadeamento inválido.")
    proximo = dados.get("proximo_tipo_id") or None
    if encad == "disparar" and not proximo:
        raise MensagensErro("Para criar a próxima sozinho, escolha o próximo tipo.")
    vals = {"nome": nome, "resumo_padrao": (dados.get("resumo_padrao") or "").strip() or None, "prazo_qtd": qtd,
            "prazo_unidade": unidade, "encadeamento": encad, "proximo_tipo_id": proximo,
            "responsavel_padrao_id": dados.get("responsavel_padrao_id") or None,
            "ativo": dados.get("ativo", True) is not False}
    if tipo_id:
        t = env["msg.atividade_tipo"].browse([tipo_id])
        if not t:
            raise MensagensErro("Tipo não encontrado.")
        if not t.company_id:
            raise MensagensErro("Os tipos padrão não se alteram. Crie um tipo da empresa.")
        if proximo and str(proximo) == str(t.id):
            raise MensagensErro("O próximo tipo não pode ser o próprio tipo.")
        t.write(vals)
        return t
    return env["msg.atividade_tipo"].create(vals)


# método de mixin nos modelos com _mensagens = True: rec.agendar_atividade("ligar", resumo=...)
SV.METODOS["agendar_atividade"] = lambda self, tipo, **kw: agendar(self.env, self._name, self.ensure_one().id, tipo, **kw)
