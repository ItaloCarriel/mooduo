"""Planos de atividades (``mail.activity.plan``): passos com tipo, prazo e responsável, iniciados à mão (assistente
"Iniciar plano") ou pelo processo — hoje, quando a O.S. entra numa situação (``gatilho_campo = situacao_id``).

* Prazo a partir do **início do plano** (criado na hora) ou da **conclusão do passo anterior** (criado quando o anterior
  é concluído ou cancelado, com o prazo contado desse dia).
* Responsável: escolhido ao iniciar (obrigatório no assistente), usuário fixo ou um **campo do registro** (ex.: o
  funcionário/técnico da O.S.; o funcionário vira o usuário ligado a ele em core_user.parceiro_id ou no acesso aos
  serviços). Sem usuário ligado, fica com quem iniciou o plano, e a mensagem do fio avisa.
* O gatilho dispara uma vez: não reinicia o plano numa O.S. que ainda tem atividade aberta dele.
"""

from __future__ import annotations

import datetime as dt
import logging
import uuid

from mooduo import clock
from mooduo.orm import Filter, registry
from mooduo.orm.registry import post_write_hooks, pre_write_hooks

from . import atividades as AT
from . import servico as SV
from .acesso import MensagensErro, exigir_configurar, instalado, registro


# ------------------------------------------------------------------ cadastro
def salvar_plano(env, dados: dict, passos: list[dict], plano_id=None):
    """Cria ou altera um plano e substitui os passos (administrador). ``dados``: nome, modelo, gatilho_campo, gatilho_valor."""
    exigir_configurar(env)
    nome = (dados.get("nome") or "").strip()
    if not nome:
        raise MensagensErro("Dê um nome ao plano.")
    modelo = dados.get("modelo") or "svc.ordem"
    if not env.conn.execute("SELECT 1 FROM msg_modelo WHERE modelo = %s AND ativo", (modelo,)).fetchone():
        raise MensagensErro("Este cadastro não tem mensagens.")
    campo = (dados.get("gatilho_campo") or "").strip() or None
    valor = dados.get("gatilho_valor") or None
    if campo:
        cls = registry.get(modelo)
        if campo not in cls._fields:
            raise MensagensErro("Campo do gatilho inválido.")
        if not valor:
            raise MensagensErro("Escolha o valor que inicia o plano (ex.: a situação).")
    else:
        valor = None
    if not passos:
        raise MensagensErro("Inclua ao menos um passo no plano.")
    vals = {"nome": nome, "modelo": modelo, "gatilho_campo": campo, "gatilho_valor": valor,
            "ativo": dados.get("ativo", True) is not False}
    if plano_id:
        plano = env["msg.plano"].browse([plano_id])
        if not plano:
            raise MensagensErro("Plano não encontrado.")
        plano.write(vals)
    else:
        plano = env["msg.plano"].create(vals)
    usados = {r[0] for r in env.conn.execute(
        "SELECT DISTINCT plano_passo_id FROM msg_atividade WHERE plano_passo_id IS NOT NULL AND plano_execucao_id IN "
        "(SELECT id FROM msg_plano_execucao WHERE plano_id = %s)", (plano.id,)).fetchall()}
    for p in env["msg.plano_passo"].search(Filter.and_(Filter.eq("plano_id", plano.id), Filter.eq("ativo", True)), limit=500):
        if p.id in usados:                                 # uma atividade aponta para ele: arquiva, não apaga
            p.write({"ativo": False})
        else:
            env.conn.execute("DELETE FROM msg_plano_passo WHERE id = %s", (p.id,))
    for i, p in enumerate(passos, start=1):
        rt = p.get("responsavel_tipo") or "ao_iniciar"
        if rt == "fixo" and not p.get("responsavel_id"):
            raise MensagensErro(f"Passo {i}: escolha o usuário responsável.")
        if rt == "campo" and not p.get("responsavel_campo"):
            raise MensagensErro(f"Passo {i}: escolha o campo do responsável.")
        if not p.get("tipo_id"):
            raise MensagensErro(f"Passo {i}: escolha o tipo de atividade.")
        env["msg.plano_passo"].create({
            "plano_id": plano.id, "sequencia": i * 10, "tipo_id": p["tipo_id"], "resumo": (p.get("resumo") or "").strip() or None,
            "nota": (p.get("nota") or "").strip() or None, "prazo_qtd": int(p.get("prazo_qtd") or 0),
            "prazo_unidade": p.get("prazo_unidade") or "dias", "prazo_a_partir": p.get("prazo_a_partir") or "inicio_plano",
            "responsavel_tipo": rt, "responsavel_id": p.get("responsavel_id") if rt == "fixo" else None,
            "responsavel_campo": p.get("responsavel_campo") if rt == "campo" else None})
    return env["msg.plano"].browse([plano.id])


def passos(env, plano_id) -> list:
    return list(env["msg.plano_passo"].search(Filter.and_(Filter.eq("plano_id", plano_id),
                                                          Filter.eq("ativo", True)), order="sequencia, id", limit=200))


def planos_do_modelo(env, modelo: str) -> list:
    return list(env["msg.plano"].search(Filter.and_(Filter.eq("modelo", modelo), Filter.eq("ativo", True)),
                                        order="nome", limit=200))


# ------------------------------------------------------------------ responsável
def _usuario_do_parceiro(env, parceiro_id, company_id):
    linha = env.conn.execute(
        """SELECT u.id FROM core_user u WHERE u.parceiro_id = %s AND u.ativo
             AND (u.is_admin OR EXISTS (SELECT 1 FROM core_user_company c WHERE c.user_id = u.id AND c.company_id = %s))
            ORDER BY u.nome LIMIT 1""", (parceiro_id, company_id)).fetchone()
    if linha:
        return linha[0]
    if env.conn.execute("SELECT to_regclass('svc_papel') IS NOT NULL").fetchone()[0]:
        linha = env.conn.execute(
            """SELECT p.user_id FROM svc_papel p JOIN core_user u ON u.id = p.user_id AND u.ativo
                WHERE p.tecnico_id = %s AND p.company_id = %s AND p.ativo LIMIT 1""", (parceiro_id, company_id)).fetchone()
        if linha:
            return linha[0]
    return None


def _responsavel(env, passo, rec, ao_iniciar, company_id) -> tuple:
    """(usuario_id, aviso). ``aviso`` explica quando o campo não tinha usuário e ficou com quem iniciou."""
    if passo.responsavel_tipo == "fixo":
        return passo.responsavel_id, None
    if passo.responsavel_tipo == "campo":
        campo = passo.responsavel_campo or ""
        fld = type(rec)._fields.get(campo)
        valor = rec._records[0].get(campo) if fld is not None else None
        if valor and getattr(fld, "comodel", None) == "core.user":
            return valor, None
        if valor and getattr(fld, "comodel", None) == "core.parceiro":
            uid = _usuario_do_parceiro(env, valor, company_id)
            if uid:
                return uid, None
            nome = env.conn.execute("SELECT nome FROM core_parceiro WHERE id = %s", (valor,)).fetchone()
            return ao_iniciar, f"{nome[0] if nome else 'O funcionário'} não tem usuário ligado"
        return ao_iniciar, f"o campo {fld.string if fld is not None else campo} está vazio"
    return ao_iniciar, None


# ------------------------------------------------------------------ iniciar
def _ja_aberto(env, plano_id, fio_id) -> bool:
    return bool(env.conn.execute(
        """SELECT 1 FROM msg_plano_execucao e
            WHERE e.plano_id = %s AND e.fio_id = %s
              AND (EXISTS (SELECT 1 FROM msg_atividade a WHERE a.plano_execucao_id = e.id AND a.ativo)
                   OR NOT EXISTS (SELECT 1 FROM msg_atividade a WHERE a.plano_execucao_id = e.id))
            LIMIT 1""", (plano_id, fio_id)).fetchone())


def iniciar_plano(env, modelo: str, registro_id, plano, *, responsavel_ao_iniciar=None, data: dt.date | None = None,
                  gatilho: str = "manual", checar: bool = True):
    """Inicia o plano no registro: cria as atividades e posta "Plano X iniciado" no fio. Devolve a execução."""
    if checar:
        rec = registro(env, modelo, registro_id, "write")
    else:
        rec = env[modelo].browse([registro_id])
        if not rec:
            raise MensagensErro("Registro não encontrado.")
    pid = plano.id if hasattr(plano, "_records") else plano
    try:
        pid = pid if isinstance(pid, uuid.UUID) else uuid.UUID(str(pid))
    except (TypeError, ValueError):
        raise MensagensErro("Plano não encontrado.") from None
    with env.acesso.interno():
        p = env["msg.plano"].browse([pid])
    if not p or not p.ativo:
        raise MensagensErro("Plano não encontrado.")
    if p.modelo != modelo:
        raise MensagensErro("Este plano é de outro cadastro.")
    lista = passos(env, p.id)
    if not lista:
        raise MensagensErro("O plano não tem passos.")
    if any(x.responsavel_tipo == "ao_iniciar" for x in lista) and not responsavel_ao_iniciar:
        if gatilho == "manual":
            raise MensagensErro("Escolha o responsável pelos passos sem responsável definido.")
        responsavel_ao_iniciar = env.user_id
    responsavel_ao_iniciar = responsavel_ao_iniciar or env.user_id
    f = SV.fio(env, rec)
    with env.acesso.sistema():
        exe = env["msg.plano_execucao"].create({
            "company_id": f.company_id, "plano_id": p.id, "fio_id": f.id, "iniciado_por": env.user_id,
            "iniciado_em": clock.now(), "gatilho": gatilho, "responsavel_ao_iniciar": responsavel_ao_iniciar})
    inicio = data or clock.hoje(env)
    criadas, avisos = [], []
    for i, passo in enumerate(lista):
        if i > 0 and passo.prazo_a_partir == "conclusao_anterior":
            continue                                       # nasce quando o passo anterior terminar (liberar_proximos)
        a, aviso = _criar_passo(env, exe, passo, rec, f, inicio, responsavel_ao_iniciar)
        criadas.append(a)
        if aviso:
            avisos.append(aviso)
    texto = f"Plano {p.nome} iniciado" + (" (situação)" if gatilho == "situacao" else "") + ": " + ", ".join(
        f"{AT._nome_tipo(env, a.tipo_id)}{(' — ' + a.resumo) if a.resumo else ''} até {a.prazo:%d/%m/%Y}" for a in criadas)
    if avisos:
        texto += ". Atenção: " + "; ".join(avisos) + ", então a atividade ficou com quem iniciou o plano."
    SV.criar_mensagem(env, f, tipo="sistema", corpo=texto[:SV.MAX_CORPO], interno=True, notificar=False)
    return exe


def _criar_passo(env, exe, passo, rec, f, inicio: dt.date, ao_iniciar):
    resp, aviso = _responsavel(env, passo, rec, ao_iniciar, f.company_id)
    with env.acesso.interno():
        tipo = env["msg.atividade_tipo"].browse([passo.tipo_id])
    if not tipo:
        raise MensagensErro("Tipo de atividade do plano não encontrado.")
    a = AT._criar(env, fio_rec=f, company_id=f.company_id, tipo=tipo,
                  prazo=AT.somar_prazo(inicio, passo.prazo_qtd or 0, passo.prazo_unidade or "dias"),
                  responsavel_id=resp, resumo=passo.resumo or "", nota=passo.nota or "", automatica=True,
                  plano_execucao_id=exe.id, plano_passo_id=passo.id)
    return a, aviso


def liberar_proximos(env, atividade) -> list:
    """Depois que a atividade de um passo termina, cria o passo seguinte que conta "da conclusão do anterior"."""
    with env.acesso.interno():
        exe = env["msg.plano_execucao"].browse([atividade.plano_execucao_id])
        if not exe or not atividade.plano_passo_id:
            return []
        lista = passos(env, exe.plano_id)
    ids = [p.id for p in lista]
    if atividade.plano_passo_id not in ids:
        return []
    i = ids.index(atividade.plano_passo_id)
    if i + 1 >= len(lista) or lista[i + 1].prazo_a_partir != "conclusao_anterior":
        return []
    prox = lista[i + 1]
    if env.conn.execute("SELECT 1 FROM msg_atividade WHERE plano_execucao_id = %s AND plano_passo_id = %s",
                        (exe.id, prox.id)).fetchone():
        return []
    with env.acesso.interno():
        f = env["msg.fio"].browse([exe.fio_id])
        rec = env[f.modelo].browse([f.registro_id])
    if not rec:
        return []
    a, aviso = _criar_passo(env, exe, prox, rec, f, clock.hoje(env), exe.responsavel_ao_iniciar or env.user_id)
    if aviso:
        SV.criar_mensagem(env, f, tipo="sistema", corpo=f"Atenção: {aviso}, então a atividade ficou com quem iniciou o plano.",
                          interno=True, notificar=False)
    return [a]


# ------------------------------------------------------------------ gatilho pelo processo (post_write_hooks)
def _planos_com_gatilho(env, modelo: str, campos: set) -> list:
    if not campos:
        return []
    return env.conn.execute(
        """SELECT id, gatilho_campo, gatilho_valor, company_id FROM msg_plano
            WHERE ativo AND modelo = %s AND gatilho_campo = ANY(%s) AND gatilho_valor IS NOT NULL""",
        (modelo, list(campos))).fetchall()


def _ligado(env) -> bool:
    try:
        from mooduo.addons.mooduo_settings.models import get_value

        return get_value(env, "mensagens.planos_por_situacao") is not False
    except Exception:  # noqa: BLE001
        return True


def disparar_por_gatilho(rs, antes: dict, campos: set) -> int:
    """Chamado depois de gravar um registro com mensagens: inicia os planos cujo gatilho o registro acabou de atingir.
    ``antes``: {registro_id: {campo: valor antigo}} (vazio na criação); ``campos``: campos de gatilho em jogo."""
    env = rs.env
    planos_ = _planos_com_gatilho(env, rs._name, set(campos))
    if not planos_ or not _ligado(env):
        return 0
    n = 0
    for rec in rs:
        r = rec._records[0]
        for pid, campo, valor, cid in planos_:
            if r.get("company_id") not in (None, cid) or r.get(campo) != valor:
                continue
            velho = (antes.get(rec.id) or {}).get(campo, None)
            if rec.id in antes and campo in antes[rec.id] and velho == valor:
                continue                                    # o valor não mudou nesta gravação
            f = SV.fio(env, rec)
            if _ja_aberto(env, pid, f.id):
                continue
            iniciar_plano(env, rs._name, rec.id, pid, gatilho="situacao", checar=False)
            n += 1
    return n


def disponivel(env) -> bool:
    return instalado(env)


# ------------------------------------------------------------------ gatilho: ganchos do ORM (mesma transação da gravação)
# O registro com mensagens que entra no valor do gatilho (ex.: situacao_id da O.S.) inicia o plano. Uma falha aqui nunca
# derruba a gravação do registro: fica num savepoint e vai para o log.
log = logging.getLogger("mooduo.mensagens")


def _tem_mensagens(rs) -> bool:
    return bool(getattr(type(rs), "_mensagens", False))


def _campos_gatilho(env, modelo: str) -> set:
    cache = env.__dict__.setdefault("_msg_cache", {})
    chave = ("gatilhos", modelo)
    if chave not in cache:
        cache[chave] = {r[0] for r in env.conn.execute(
            "SELECT DISTINCT gatilho_campo FROM msg_plano WHERE ativo AND modelo = %s AND gatilho_campo IS NOT NULL",
            (modelo,)).fetchall()}
    return cache[chave]


def antes_de_gravar(rs, vals) -> None:
    if not _tem_mensagens(rs) or not rs._records or not instalado(rs.env):
        return
    try:
        campos = _campos_gatilho(rs.env, rs._name) & set(vals)
    except Exception:  # noqa: BLE001 — tabela ausente (módulo a meio caminho)
        return
    if not campos:
        return
    guard = rs.env.__dict__.setdefault("_msg_antes", {})
    for r in rs._records:
        guard[(rs._name, r.get("id"))] = {c: r.get(c) for c in campos}


def depois_de_gravar(rs, action) -> None:
    nome = getattr(rs, "_name", "")
    if nome == "msg.plano":                              # gatilhos mudaram: relê na próxima gravação
        for k in [k for k in rs.env.__dict__.get("_msg_cache", {}) if isinstance(k, tuple) and k[0] == "gatilhos"]:
            rs.env.__dict__["_msg_cache"].pop(k, None)
        return
    if action not in ("criado", "alterado") or not _tem_mensagens(rs) or not rs._records or not instalado(rs.env):
        return
    env = rs.env
    guard = env.__dict__.get("_msg_antes", {})
    antes = {}
    for r in rs._records:
        v = guard.pop((nome, r.get("id")), None)
        if v is not None:
            antes[r.get("id")] = v
    if action == "alterado":
        if not antes:
            return                                       # nenhum campo de gatilho mudou nesta gravação
        campos = {c for v in antes.values() for c in v}
    else:
        try:
            campos = _campos_gatilho(env, nome)
        except Exception:  # noqa: BLE001
            return
        if not campos:
            return
    try:
        with env.conn.transaction():
            disparar_por_gatilho(rs, antes, campos)
    except Exception:  # noqa: BLE001 — o plano nunca impede a O.S. de mudar de situação
        log.warning("plano de atividades não iniciado em %s", nome, exc_info=True)


if antes_de_gravar not in pre_write_hooks:
    pre_write_hooks.append(antes_de_gravar)
if depois_de_gravar not in post_write_hooks:
    post_write_hooks.append(depois_de_gravar)

# método de mixin nos modelos com _mensagens = True: rec.iniciar_plano(plano_id, responsavel_ao_iniciar=...)
SV.METODOS["iniciar_plano"] = lambda self, plano, **kw: iniciar_plano(self.env, self._name, self.ensure_one().id, plano, **kw)
