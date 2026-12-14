"""Chat interno da equipe: canais e mensagens diretas (o ``discuss.channel`` do Odoo) em cima do chatter que já existe.

* O canal (``msg.canal``) é um registro com fio, como uma O.S.: ``msg_fio(modelo='msg.canal', registro_id=canal)``.
* Mensagem do canal = ``msg_mensagem`` com ``tipo='chat'``; membros = seguidores do fio (``msg_seguidor``).
* Mensagem direta = canal com ``tipo='direto'``: exatamente 2 membros, sem nome, sempre privado.
* O acesso vem do registro pai (``acesso.registro``), com o verificador deste arquivo: canal privado só para membros
  (a regra de registro do modelo já esconde o canal), alterar o canal só quem criou ou o administrador.
* Liga por empresa em Configurações › Módulos por empresa › "Chat interno" (opcional ``mooduo_mensagens`` em
  ``segmentos.py``; nenhum ramo liga sozinho). Desligado, toda função daqui recusa e as telas respondem 404.
* Não lidas: ``msg_seguidor.lido_ate`` de cada membro (abrir o canal marca até a última mensagem). Silenciado
  (``msg_seguidor.silenciado``): sem contador e sem aviso de menção.
* Reações (``msg_reacao``), favoritas (``msg_favorita``), fixadas (``msg_mensagem.fixada_em``), resposta
  (``msg_mensagem.pai_id``) e presença (``msg_presenca``, sem websocket) estão aqui também.
* Anexos: os do chatter (``msg_anexo`` + ``armazenamento.py``), aceitando também áudio e vídeo no canal.

Editar e apagar mensagem e as menções (``@nome``) são genéricos pelo fio: valem também para as notas do chatter dos
formulários (fase 2), sem mudar nada aqui.
"""

from __future__ import annotations

import re
import uuid
from datetime import timedelta

from mooduo import clock
from mooduo.orm import AccessError, Filter
from mooduo.uuid7 import uuid7

from . import acesso as AC
from . import servico as SV
from .acesso import MensagensErro

MODELO = "msg.canal"
MODULO = "mooduo_mensagens"               # o opcional de Módulos por empresa que liga o chat
POR_PAGINA = 50
MAX_ANEXOS = 10
MAX_NOME = 80
MAX_DESCRICAO = 1000
MAX_BUSCA = 100
MAX_FIXADAS = 200
RESUMO_RESPOSTA = 120                     # trecho da mensagem mostrado na citação
PRESENCA_MINUTOS = 5                      # "online" = abriu o chat nos últimos 5 minutos
EDITAVEIS = ("chat", "nota")              # mensagem que só existe no sistema; e-mail e WhatsApp já saíram, não se editam
EMOJIS = ("👍", "❤️", "😂", "😮", "😢", "🎉", "👀", "✅")   # as reações aceitas (lista fechada)

# colunas de uma mensagem no formato de _formatar (a ordem importa)
_COLUNAS = """m.id, m.autor_usuario_id, COALESCE(m.autor_nome, ''), m.corpo, m.criada_em, m.editada_em,
              m.mencionados, m.apagada_em IS NOT NULL, m.pai_id, m.fixada_em IS NOT NULL"""


# ------------------------------------------------------------------ ligado por empresa
def chat_ligado(env) -> bool:
    if not AC.instalado(env):
        return False
    try:
        from mooduo.addons.mooduo_core import segmentos

        return MODULO not in segmentos.desligados(env.conn, env.company_id)
    except Exception:  # noqa: BLE001 — sem como saber: fica desligado
        return False


def exigir_chat(env) -> None:
    if not chat_ligado(env):
        raise AccessError("O chat interno não está ligado nesta empresa.")


def _uuid(valor) -> uuid.UUID | None:
    if isinstance(valor, uuid.UUID):
        return valor
    try:
        return uuid.UUID(str(valor)) if valor else None
    except (TypeError, ValueError):
        return None


# ------------------------------------------------------------------ membros (seguidores do fio do canal)
def _fio_id(env, canal) -> uuid.UUID | None:
    linha = env.conn.execute("SELECT id FROM msg_fio WHERE company_id = %s AND modelo = %s AND registro_id = %s",
                             (canal.company_id, MODELO, canal.id)).fetchone()
    return linha[0] if linha else None


def eh_membro(env, canal, usuario_id=None) -> bool:
    uid = usuario_id or env.user_id
    if not uid:
        return False
    return bool(env.conn.execute(
        """SELECT 1 FROM msg_fio f JOIN msg_seguidor s ON s.fio_id = f.id
            WHERE f.company_id = %s AND f.modelo = %s AND f.registro_id = %s AND s.usuario_id = %s""",
        (canal.company_id, MODELO, canal.id, uid)).fetchone())


def eh_portal(env, usuario_id=None) -> bool:
    """Usuário do portal (cliente externo): entra só no chat, fala com a equipe por mensagem direta."""
    uid = usuario_id or env.user_id
    if not uid:
        return False
    try:
        linha = env.conn.execute("SELECT portal FROM core_user WHERE id = %s", (uid,)).fetchone()
    except Exception:  # noqa: BLE001 — banco sem a migração 0008: ninguém é do portal
        return False
    return bool(linha and linha[0])


def usuarios_da_empresa(env, company_id=None, *, incluir_portal: bool = True) -> list[dict]:
    """Usuários ativos com acesso à empresa (quem pode ser membro ou mencionado)."""
    cid = company_id or env.company_id
    try:
        linhas = env.conn.execute(
            """SELECT u.id, COALESCE(NULLIF(btrim(u.nome), ''), u.login), u.login, u.portal FROM core_user u
                WHERE u.ativo AND (u.is_admin OR EXISTS (SELECT 1 FROM core_user_company c
                                                         WHERE c.user_id = u.id AND c.company_id = %s))
                ORDER BY 2""", (cid,)).fetchall()
    except Exception:  # noqa: BLE001 — banco sem a migração 0008
        linhas = [(r[0], r[1], r[2], False) for r in env.conn.execute(
            """SELECT u.id, COALESCE(NULLIF(btrim(u.nome), ''), u.login), u.login FROM core_user u
                WHERE u.ativo AND (u.is_admin OR EXISTS (SELECT 1 FROM core_user_company c
                                                         WHERE c.user_id = u.id AND c.company_id = %s))
                ORDER BY 2""", (cid,)).fetchall()]
    return [{"id": r[0], "nome": r[1], "login": r[2], "portal": bool(r[3])} for r in linhas
            if incluir_portal or not r[3]]


def _membros_ids(env, fio_id) -> list[uuid.UUID]:
    return [r[0] for r in env.conn.execute(
        "SELECT usuario_id FROM msg_seguidor WHERE fio_id = %s AND usuario_id IS NOT NULL", (fio_id,)).fetchall()]


def _silenciados(env, fio_id) -> set:
    return {r[0] for r in env.conn.execute(
        "SELECT usuario_id FROM msg_seguidor WHERE fio_id = %s AND silenciado AND usuario_id IS NOT NULL",
        (fio_id,)).fetchall()}


def membros(env, canal_id) -> list[dict]:
    rec = AC.registro(env, MODELO, canal_id, "read")
    fid = _fio_id(env, rec)
    if not fid:
        return []
    return [{"usuario_id": r[0], "nome": r[1]} for r in env.conn.execute(
        """SELECT u.id, COALESCE(NULLIF(btrim(u.nome), ''), u.login) FROM msg_seguidor s JOIN core_user u ON u.id = s.usuario_id
            WHERE s.fio_id = %s ORDER BY 2""", (fid,)).fetchall()]


# ------------------------------------------------------------------ verificador do registro pai
def _verificar_canal(env, rec, perm: str):
    if not chat_ligado(env):
        return "O chat interno não está ligado nesta empresa."
    if not rec.ativo:
        return "Este canal foi arquivado."
    if env.company_id and rec.company_id != env.company_id:  # o chat é da empresa ativa (a configuração também é)
        return "Este canal é de outra empresa. Troque a empresa ativa para vê-lo."
    if env.user_id is None:                                # sistema (semente, testes de serviço)
        return None
    if eh_portal(env) and (rec.tipo != "direto" or not eh_membro(env, rec)):
        return "Registro não encontrado ou sem acesso."     # portal: só as próprias mensagens diretas com a equipe
    if rec.privado and not eh_membro(env, rec):            # a regra do modelo já esconde; aqui é a segunda barreira
        return "Registro não encontrado ou sem acesso."
    if perm == "write" and rec.tipo == "direto":           # mensagem direta não tem nome, membros nem arquivo para mudar
        return "A mensagem direta não se altera."
    if perm == "write" and rec.criado_por != env.user_id and not env.acesso.e_super():
        return "Só quem criou o canal ou o administrador altera o canal e os membros."
    return None


AC.registrar_verificador(MODELO, _verificar_canal)


# ------------------------------------------------------------------ canais
def _validar(nome, descricao) -> tuple[str, str | None]:
    nome = " ".join(str(nome or "").split())
    if not nome:
        raise MensagensErro("Dê um nome ao canal.")
    if len(nome) > MAX_NOME:
        raise MensagensErro(f"Nome longo demais (máximo {MAX_NOME} caracteres).")
    descricao = str(descricao or "").replace("\r\n", "\n").strip()
    if len(descricao) > MAX_DESCRICAO:
        raise MensagensErro(f"Descrição longa demais (máximo {MAX_DESCRICAO} caracteres).")
    return nome, descricao or None


def _nome_livre(env, company_id, nome: str, exceto=None) -> None:
    """Nome único entre os canais ativos da empresa (inclui os privados que a pessoa não vê: a RLS só limita a empresa)."""
    achou = env.conn.execute(
        """SELECT 1 FROM msg_canal WHERE company_id = %s AND ativo AND tipo = 'canal' AND lower(btrim(nome)) = lower(btrim(%s))
              AND (%s::uuid IS NULL OR id <> %s::uuid)""", (company_id, nome, exceto, exceto)).fetchone()
    if achou:
        raise MensagensErro("Já existe um canal com este nome nesta empresa.")


def _validar_membros(env, company_id, ids) -> list[uuid.UUID]:
    pedidos = {u for u in (_uuid(x) for x in ids or ()) if u}
    validos = {u["id"] for u in usuarios_da_empresa(env, company_id, incluir_portal=False)}
    if pedidos - validos:
        raise MensagensErro("Algum membro escolhido não tem acesso a esta empresa.")
    return sorted(pedidos, key=str)


def criar_canal(env, nome: str, *, descricao: str = "", privado: bool = False, membros=()):
    """Cria o canal na empresa ativa. Quem cria entra como membro (e é quem altera o canal depois)."""
    exigir_chat(env)
    if eh_portal(env):
        raise AccessError("Usuário do portal fala com a equipe por mensagem direta, sem canais.")
    nome, descricao = _validar(nome, descricao)
    cid = env.company_id
    _nome_livre(env, cid, nome)
    ids = _validar_membros(env, cid, membros)
    canal = env[MODELO].create({"company_id": cid, "nome": nome, "descricao": descricao, "privado": bool(privado),
                                "tipo": "canal", "ativo": True})
    # criado_por e criado_em são só leitura na tela: gravados aqui, uma vez (o registro vem do RETURNING do create,
    # sem nova busca, então o canal privado ainda sem membro não some pela regra de registro)
    env.conn.execute("UPDATE msg_canal SET criado_por = %s, criado_em = %s WHERE id = %s",
                     (env.user_id, clock.now(), canal.id))
    f = SV.fio(env, canal)
    for uid in {*ids, *([env.user_id] if env.user_id else [])}:
        SV._incluir_seguidor(env, f, uid)
    return canal


def salvar_canal(env, canal_id, *, nome: str, descricao: str = "", privado: bool = False, membros=()):
    """Altera o canal e a lista de membros (quem criou ou o administrador). Quem criou e ainda está no canal continua
    membro; quem salva um canal privado também."""
    rec = AC.registro(env, MODELO, canal_id, "write")
    nome, descricao = _validar(nome, descricao)
    _nome_livre(env, rec.company_id, nome, exceto=rec.id)
    ids = set(_validar_membros(env, rec.company_id, membros))
    f = SV.fio(env, rec)
    if rec.criado_por and rec.criado_por in _membros_ids(env, f.id):
        ids.add(rec.criado_por)                            # quem criou e continua no canal não sai pelo formulário
    if privado and env.user_id:
        ids.add(env.user_id)                               # quem deixa o canal privado continua vendo o que salvou
    if privado and not ids:
        raise MensagensErro("O canal privado precisa de ao menos um membro.")
    # só sai quem estava na lista do formulário e foi desmarcado; membro desativado ou sem acesso agora (que o
    # formulário não mostra) continua no canal
    visiveis = {u["id"] for u in usuarios_da_empresa(env, rec.company_id)}
    atuais = {u for u in _membros_ids(env, f.id) if u in visiveis}
    for uid in ids - set(_membros_ids(env, f.id)):
        SV._incluir_seguidor(env, f, uid)
    removidos = list(atuais - ids)
    if removidos:
        env.conn.execute("DELETE FROM msg_seguidor WHERE fio_id = %s AND usuario_id = ANY(%s)", (f.id, removidos))
        env.conn.execute("""UPDATE msg_notificacao SET estado = 'cancelada'
                             WHERE usuario_id = ANY(%s) AND estado = 'pendente'
                               AND mensagem_id IN (SELECT id FROM msg_mensagem WHERE fio_id = %s)""", (removidos, f.id))
    rec.write({"nome": nome, "descricao": descricao, "privado": bool(privado)})
    return rec


def renomear(env, canal_id, nome: str):
    """Qualquer membro renomeia o canal (quem criou não precisa). A mensagem direta não tem nome."""
    rec = AC.registro(env, MODELO, canal_id, "read")
    if rec.tipo == "direto":
        raise MensagensErro("A mensagem direta não tem nome.")
    if not eh_membro(env, rec):
        raise MensagensErro("Entre no canal para renomeá-lo.")
    nome, _desc = _validar(nome, "")
    _nome_livre(env, rec.company_id, nome, exceto=rec.id)
    env.conn.execute("UPDATE msg_canal SET nome = %s WHERE id = %s", (nome, rec.id))
    return rec


def convidar(env, canal_id, usuario_ids) -> int:
    """Membro convida pessoas da empresa para o canal. Devolve quantas entraram agora (as que já estavam, não contam)."""
    rec = AC.registro(env, MODELO, canal_id, "read")
    if rec.tipo == "direto":
        raise MensagensErro("A mensagem direta é só entre as duas pessoas.")
    if not eh_membro(env, rec):
        raise MensagensErro("Entre no canal para convidar pessoas.")
    ids = _validar_membros(env, rec.company_id, usuario_ids)
    if not ids:
        raise MensagensErro("Escolha ao menos uma pessoa para convidar.")
    f = SV.fio(env, rec)
    return sum(1 for uid in ids if SV._incluir_seguidor(env, f, uid))


def entrar(env, canal_id) -> bool:
    """Entrar num canal público (o privado nem aparece para quem não é membro)."""
    rec = AC.registro(env, MODELO, canal_id, "read")
    if not env.user_id:
        return False
    return SV._incluir_seguidor(env, SV.fio(env, rec), env.user_id)


def sair(env, canal_id) -> int:
    rec = AC.registro(env, MODELO, canal_id, "read")
    if rec.tipo == "direto":
        raise MensagensErro("A mensagem direta não tem como sair: ela fica entre as duas pessoas.")
    fid = _fio_id(env, rec)
    if not fid or not env.user_id:
        return 0
    if rec.privado and rec.criado_por == env.user_id:
        raise MensagensErro("Quem criou o canal privado não pode sair dele (o canal ficaria sem dono).")
    ativos = env.conn.execute(
        """SELECT count(*) FROM msg_seguidor s JOIN core_user u ON u.id = s.usuario_id AND u.ativo
            WHERE s.fio_id = %s""", (fid,)).fetchone()[0]
    if rec.privado and ativos <= 1:
        raise MensagensErro("Você é o último membro deste canal privado: sem você, ninguém mais o veria.")
    return env.conn.execute("DELETE FROM msg_seguidor WHERE fio_id = %s AND usuario_id = %s", (fid, env.user_id)).rowcount


def silenciar(env, canal_id, silenciado: bool) -> bool:
    """Liga ou desliga os avisos do canal para quem é membro: sem contador de não lidas e sem aviso de menção."""
    rec = AC.registro(env, MODELO, canal_id, "read")
    if not eh_membro(env, rec):
        raise MensagensErro("Entre no canal para mudar os avisos dele.")
    env.conn.execute("UPDATE msg_seguidor SET silenciado = %s WHERE fio_id = %s AND usuario_id = %s",
                     (bool(silenciado), _fio_id(env, rec), env.user_id))
    return bool(silenciado)


def arquivar(env, canal_id):
    """Arquiva o canal (quem criou ou o administrador). Some da lista e fica fechado; as mensagens ficam guardadas."""
    rec = AC.registro(env, MODELO, canal_id, "write")
    rec.write({"ativo": False})
    return rec


def arquivados(env) -> list[dict]:
    """Canais arquivados que a pessoa pode reabrir (criou ou é administrador; privado só se ainda é membro)."""
    exigir_chat(env)
    if eh_portal(env):
        return []
    canais = env[MODELO].search(Filter.and_(Filter.eq("ativo", False), Filter.eq("company_id", env.company_id),
                                            Filter.eq("tipo", "canal")), order="nome", limit=500)
    pode = env.acesso.e_super()
    return [{"id": c.id, "nome": c.nome, "privado": bool(c.privado)} for c in canais
            if pode or (env.user_id and c.criado_por == env.user_id)]


def desarquivar(env, canal_id):
    """Reabre o canal arquivado (quem criou ou o administrador). O nome não pode estar em uso por outro canal ativo."""
    exigir_chat(env)
    cid = _uuid(canal_id)
    achado = env[MODELO].search(Filter.and_(Filter.eq("id", cid), Filter.eq("ativo", False),
                                            Filter.eq("company_id", env.company_id)), limit=1) if cid else None
    if not achado:
        raise AccessError("Registro não encontrado ou sem acesso.")
    if env.user_id is not None and achado.criado_por != env.user_id and not env.acesso.e_super():
        raise AccessError("Só quem criou o canal ou o administrador altera o canal e os membros.")
    _nome_livre(env, achado.company_id, achado.nome, exceto=achado.id)
    achado.write({"ativo": True})
    return achado


def marcar_lido(env, canal, ate=None) -> None:
    """O membro leu o canal até ``ate`` (a hora da mensagem mais nova que a tela mostrou; sem ``ate``, até a última do
    canal). Nunca volta para trás."""
    if not env.user_id:
        return
    env.conn.execute(
        """UPDATE msg_seguidor s SET lido_ate = GREATEST(COALESCE(s.lido_ate, '-infinity'), COALESCE(%s::timestamptz,
                  (SELECT max(m.criada_em) FROM msg_mensagem m WHERE m.fio_id = s.fio_id), s.criado_em))
            FROM msg_fio f
           WHERE s.fio_id = f.id AND f.company_id = %s AND f.modelo = %s AND f.registro_id = %s AND s.usuario_id = %s""",
        (ate, canal.company_id, MODELO, canal.id, env.user_id))


def _info(env, ids) -> dict:
    """Por canal: membro, quantidade, última mensagem (hora e prévia para a lista de conversas), não lidas e
    silenciado. Não lidas = mensagens dos outros depois do ``lido_ate`` (quem nunca abriu conta a partir de quando
    entrou); silenciado não conta. Prévia de mensagem apagada vem vazia, com ``ultima_apagada``."""
    out: dict = {}
    if not ids or not env.user_id:
        return out
    for (rid, membro, qtd, ultima, silenciado, nao_lidas,
         u_autor_id, u_autor, u_corpo, u_apagada, u_anexos) in env.conn.execute(
        """SELECT f.registro_id, s.id IS NOT NULL, f.qtd, f.ultima_mensagem_em, COALESCE(s.silenciado, false),
                  CASE WHEN s.id IS NULL OR s.silenciado THEN 0 ELSE (
                      SELECT count(*) FROM msg_mensagem m
                       WHERE m.fio_id = f.id AND m.tipo = 'chat' AND m.apagada_em IS NULL
                         AND m.autor_usuario_id IS DISTINCT FROM s.usuario_id
                         AND m.criada_em > COALESCE(s.lido_ate, s.criado_em)) END,
                  u.autor_usuario_id, COALESCE(u.autor_nome, ''),
                  CASE WHEN u.apagada_em IS NULL THEN COALESCE(u.corpo, '') ELSE '' END,
                  u.apagada_em IS NOT NULL,
                  COALESCE((SELECT count(*) FROM msg_anexo a WHERE a.mensagem_id = u.id), 0)
             FROM msg_fio f LEFT JOIN msg_seguidor s ON s.fio_id = f.id AND s.usuario_id = %s
             LEFT JOIN LATERAL (SELECT * FROM msg_mensagem m WHERE m.fio_id = f.id AND m.tipo = 'chat'
                                 ORDER BY m.criada_em DESC, m.id DESC LIMIT 1) u ON true
            WHERE f.company_id = %s AND f.modelo = %s AND f.registro_id = ANY(%s)""",
        (env.user_id, env.company_id, MODELO, list(ids))).fetchall():
        out[rid] = {"membro": bool(membro), "qtd": int(qtd or 0), "ultima": ultima, "silenciado": bool(silenciado),
                    "nao_lidas": int(nao_lidas or 0), "ultima_autor_id": u_autor_id, "ultima_autor": u_autor or "",
                    "ultima_texto": _resumo(u_corpo or ""), "ultima_apagada": bool(u_apagada),
                    "ultima_anexos": int(u_anexos or 0)}
    return out


def _outros(env, ids) -> dict:
    """Mensagem direta: (id, nome) da outra pessoa, por canal."""
    if not ids or not env.user_id:
        return {}
    return {r[0]: (r[1], r[2]) for r in env.conn.execute(
        """SELECT f.registro_id, u.id, COALESCE(NULLIF(btrim(u.nome), ''), u.login)
             FROM msg_fio f JOIN msg_seguidor s ON s.fio_id = f.id AND s.usuario_id <> %s
             JOIN core_user u ON u.id = s.usuario_id
            WHERE f.company_id = %s AND f.modelo = %s AND f.registro_id = ANY(%s)""",
        (env.user_id, env.company_id, MODELO, list(ids))).fetchall()}


def situacao(env, canal_id) -> dict:
    """Como a pessoa está neste canal: membro, silenciado e não lidas (a tela usa para os botões e o aviso)."""
    rec = AC.registro(env, MODELO, canal_id, "read")
    return _info(env, [rec.id]).get(rec.id, {})


def listar(env, q: str = "") -> list[dict]:
    """Canais que a pessoa vê (os públicos da empresa e os privados de que é membro), com ``membro`` e números.
    ``q``: busca pelo nome. As mensagens diretas ficam em ``diretos``."""
    exigir_chat(env)
    if eh_portal(env):
        return []                                          # portal não vê canais, nem os públicos
    cond = [Filter.eq("ativo", True), Filter.eq("company_id", env.company_id), Filter.eq("tipo", "canal")]
    q = " ".join(str(q or "").split())[:MAX_NOME]
    if q:
        cond.append(Filter.ilike("nome", q))
    canais = env[MODELO].search(Filter.and_(*cond), order="nome", limit=500)
    if not canais:
        return []
    info = _info(env, canais.ids)
    out = []
    for c in canais:
        i = info.get(c.id, {})
        out.append({"id": c.id, "nome": c.nome, "descricao": c.descricao or "", "privado": bool(c.privado),
                    "membro": i.get("membro", False), "qtd": i.get("qtd", 0), "ultima": i.get("ultima"),
                    "criado_por": c.criado_por, "nao_lidas": i.get("nao_lidas", 0),
                    "silenciado": i.get("silenciado", False),
                    "ultima_autor_id": i.get("ultima_autor_id"), "ultima_autor": i.get("ultima_autor", ""),
                    "ultima_texto": i.get("ultima_texto", ""), "ultima_apagada": i.get("ultima_apagada", False),
                    "ultima_anexos": i.get("ultima_anexos", 0)})
    return out


def diretos(env) -> list[dict]:
    """As mensagens diretas da pessoa, com a outra pessoa (nome e se está online), não lidas e silenciado."""
    exigir_chat(env)
    if not env.user_id:
        return []
    dms = env[MODELO].search(Filter.and_(Filter.eq("ativo", True), Filter.eq("company_id", env.company_id),
                                         Filter.eq("tipo", "direto")), limit=500)
    if not dms:
        return []
    info = _info(env, dms.ids)
    outros = _outros(env, dms.ids)
    vistos = online(env, [uid for uid, _nome in outros.values()])
    out = []
    for d in dms:
        i = info.get(d.id, {})
        if not i.get("membro"):                              # a regra de registro já esconde; aqui é a conferência
            continue
        uid, nome = outros.get(d.id, (None, "Sem nome"))
        out.append({"id": d.id, "outro_id": uid, "nome": nome, "online": uid in vistos,
                    "nao_lidas": i.get("nao_lidas", 0), "silenciado": i.get("silenciado", False),
                    "ultima": i.get("ultima"), "ultima_autor_id": i.get("ultima_autor_id"),
                    "ultima_autor": i.get("ultima_autor", ""), "ultima_texto": i.get("ultima_texto", ""),
                    "ultima_apagada": i.get("ultima_apagada", False), "ultima_anexos": i.get("ultima_anexos", 0)})
    # como num mensageiro: conversa com mensagem mais nova primeiro; sem mensagem, pelo nome
    out.sort(key=lambda x: (x["ultima"] is not None, x["ultima"].timestamp() if x["ultima"] else 0), reverse=True)
    return out


def leituras(env, canal_id) -> dict:
    """Até quando cada membro leu o canal (``{usuario_id: lido_ate}``): a tela usa para o visto de lida (✓✓)
    nas mensagens próprias. Quem nunca abriu não aparece."""
    rec = AC.registro(env, MODELO, canal_id, "read")
    fid = _fio_id(env, rec)
    if not fid:
        return {}
    return {uid: ate for uid, ate in env.conn.execute(
        "SELECT usuario_id, lido_ate FROM msg_seguidor WHERE fio_id = %s AND lido_ate IS NOT NULL",
        (fid,)).fetchall()}


def recentes(env, tipo: str = "tudo", q: str = "") -> list[dict]:
    """Apenas conversas ativas da empresa em que a pessoa é membro.

    O menu não descobre canais públicos nem marca mensagens como lidas.
    Os filtros são aplicados antes do limite, inclusive na busca pelo nome.
    """
    exigir_chat(env)
    if not env.user_id or not env.company_id:
        return []
    env.acesso.exigir(MODELO, "read")
    q = " ".join(q.split())[:MAX_NOME]
    rows = env.conn.execute(
        """SELECT c.id, c.tipo, nome.rotulo, ult.criada_em, ult.autor_usuario_id,
                  left(ult.corpo, 180), ult.id
             FROM msg_canal c
             JOIN msg_fio f ON f.registro_id=c.id AND f.modelo=%s AND f.company_id=c.company_id
             JOIN msg_seguidor eu ON eu.fio_id=f.id AND eu.usuario_id=%s
             LEFT JOIN LATERAL (
                 SELECT u.nome FROM msg_seguidor s JOIN core_user u ON u.id=s.usuario_id
                  WHERE s.fio_id=f.id AND s.usuario_id<>eu.usuario_id AND c.tipo='direto'
                  ORDER BY u.id LIMIT 1
             ) outro ON true
             CROSS JOIN LATERAL (
                 SELECT CASE WHEN c.tipo='direto' THEN COALESCE(NULLIF(btrim(outro.nome), ''), 'Conversa individual')
                             ELSE COALESCE(NULLIF(btrim(c.nome), ''), 'Canal') END AS rotulo
             ) nome
             LEFT JOIN LATERAL (
                 SELECT m.id,m.criada_em,m.autor_usuario_id,m.corpo
                   FROM msg_mensagem m WHERE m.fio_id=f.id AND m.tipo='chat' AND m.apagada_em IS NULL
                  ORDER BY m.criada_em DESC,m.id DESC LIMIT 1
             ) ult ON true
            WHERE c.company_id=%s AND c.ativo AND (%s='tudo' OR c.tipo=%s)
              AND strpos(lower(nome.rotulo), lower(%s))>0
            ORDER BY COALESCE(ult.criada_em,c.criado_em) DESC NULLS LAST,c.id
            LIMIT 40""",
        (MODELO, env.user_id, env.company_id, tipo, tipo, q),
    ).fetchall()
    info = _info(env, [r[0] for r in rows])
    return [
        {"id": str(cid), "tipo": classe, "nome": nome, "quando": quando.isoformat() if quando else "",
         "previa": ("Você: " if autor == env.user_id else "") + (" ".join((corpo or "").split()) or "Anexo")
         if mid is not None else "", "nao_lidas": info.get(cid, {}).get("nao_lidas", 0)}
        for cid, classe, nome, quando, autor, corpo, mid in rows
    ]


def abrir_direto(env, usuario_id):
    """Mensagem direta com outra pessoa da empresa: a que já existe ou uma nova (2 membros, sem nome, privada).
    Devolve o id do canal."""
    exigir_chat(env)
    if not env.user_id:
        raise AccessError("Entre para mandar mensagem direta.")
    alvo = _uuid(usuario_id)
    if not alvo or alvo == env.user_id:
        raise MensagensErro("Escolha outra pessoa da equipe para a mensagem direta.")
    pessoas = {u["id"]: u for u in usuarios_da_empresa(env)}
    if alvo not in pessoas:
        raise MensagensErro("Esta pessoa não tem acesso a esta empresa.")
    if eh_portal(env) and pessoas[alvo]["portal"]:
        raise MensagensErro("Escolha uma pessoa da equipe para conversar.")
    cid = env.company_id
    achado = env.conn.execute(
        """SELECT c.id FROM msg_canal c JOIN msg_fio f ON f.registro_id = c.id AND f.modelo = %s AND f.company_id = c.company_id
            WHERE c.company_id = %s AND c.tipo = 'direto' AND c.ativo
              AND (SELECT count(*) FROM msg_seguidor s WHERE s.fio_id = f.id) = 2
              AND EXISTS (SELECT 1 FROM msg_seguidor s WHERE s.fio_id = f.id AND s.usuario_id = %s)
              AND EXISTS (SELECT 1 FROM msg_seguidor s WHERE s.fio_id = f.id AND s.usuario_id = %s)
            LIMIT 1""", (MODELO, cid, env.user_id, alvo)).fetchone()
    if achado:
        return achado[0]
    canal = env[MODELO].create({"company_id": cid, "nome": None, "tipo": "direto", "privado": True, "ativo": True})
    env.conn.execute("UPDATE msg_canal SET criado_por = %s, criado_em = %s WHERE id = %s",
                     (env.user_id, clock.now(), canal.id))
    f = SV.fio(env, canal)
    SV._incluir_seguidor(env, f, env.user_id)
    SV._incluir_seguidor(env, f, alvo)
    return canal.id


# ------------------------------------------------------------------ presença ("online")
def marcar_presenca(env) -> None:
    """Registra que a pessoa está no chat agora (chamado ao abrir a tela e no aviso periódico da tela)."""
    if not env.user_id or not env.company_id:
        return
    env.conn.execute(
        """INSERT INTO msg_presenca (company_id, usuario_id, visto_em) VALUES (%s, %s, %s)
           ON CONFLICT (company_id, usuario_id) DO UPDATE SET visto_em = EXCLUDED.visto_em""",
        (env.company_id, env.user_id, clock.now()))


def online(env, usuario_ids) -> set:
    """Quem dessa lista abriu o chat nos últimos minutos (ver ``PRESENCA_MINUTOS``)."""
    ids = [u for u in usuario_ids if u]
    if not ids:
        return set()
    limite = clock.now() - timedelta(minutes=PRESENCA_MINUTOS)
    return {r[0] for r in env.conn.execute(
        """SELECT usuario_id FROM msg_presenca WHERE company_id = %s AND usuario_id = ANY(%s) AND visto_em > %s""",
        (env.company_id, ids, limite)).fetchall()}


# ------------------------------------------------------------------ menções
def _candidatos(env, f, rec) -> list[dict]:
    """Quem pode ser mencionado: no canal privado (e na mensagem direta), os membros; no público, os usuários da
    empresa. Nos outros fios (chatter dos formulários, fase 2) ainda ninguém: lá a menção precisa conferir quem lê o
    registro antes de avisar."""
    if f.modelo != MODELO:
        return []
    if rec.privado:
        ids = set(_membros_ids(env, f.id))
        return [u for u in usuarios_da_empresa(env, f.company_id) if u["id"] in ids]
    return usuarios_da_empresa(env, f.company_id)


def resolver_mencoes(corpo: str, candidatos: list[dict]) -> list[uuid.UUID]:
    """Usuários citados como ``@Nome Completo`` ou ``@login`` (sem diferença de maiúsculas). Nomes maiores primeiro, para
    "@Ana Souza" não contar também a "Ana". Pontuação depois do nome ("@Ana.") não atrapalha. Duas pessoas com o mesmo
    nome: as duas contam (o login desfaz a dúvida)."""
    texto = corpo or ""
    if "@" not in texto:
        return []
    por_chave: dict[str, tuple[str, list]] = {}
    for u in candidatos:
        for k in {(u.get("nome") or "").strip(), (u.get("login") or "").strip()}:
            if k:
                por_chave.setdefault(k.casefold(), (k, []))[1].append(u["id"])
    achados: list[uuid.UUID] = []
    for chave, uids in sorted(por_chave.values(), key=lambda kv: len(kv[0]), reverse=True):
        padrao = re.compile(r"(?<![\w.])@" + re.escape(chave) + r"(?![\w@]|[.-]\w)", re.IGNORECASE)
        if padrao.search(texto):
            texto = padrao.sub(lambda m: " " * len(m.group(0)), texto)
            achados.extend(u for u in uids if u not in achados)
    return achados


def _gravar_mencoes(env, mensagem_id, company_id, novos, antigos=(), autor=None, silenciados=()) -> None:
    env.conn.execute("UPDATE msg_mensagem SET mencionados = %s WHERE id = %s", (list(novos), mensagem_id))
    tirados = [u for u in antigos if u not in set(novos)]
    if tirados:                                           # a menção saiu na edição: o aviso ainda não lido também sai
        env.conn.execute("""UPDATE msg_notificacao SET estado = 'cancelada'
                             WHERE mensagem_id = %s AND usuario_id = ANY(%s) AND estado = 'pendente'""",
                         (mensagem_id, tirados))
    # quem silenciou a conversa não recebe o aviso (a menção continua marcada na mensagem)
    avisar = [u for u in novos if u not in set(antigos) and u != autor and u not in set(silenciados)]
    if avisar:
        with env.acesso.sistema():
            env["msg.notificacao"].create_batch([{"company_id": company_id, "mensagem_id": mensagem_id, "usuario_id": u,
                                                  "canal": "app", "estado": "pendente"} for u in avisar])


def _responder_a(env, fio_id, mensagem_id):
    """A mensagem que esta responde: tem de ser uma mensagem viva deste canal."""
    mid = _uuid(mensagem_id)
    if not mid:
        return None
    linha = env.conn.execute(
        """SELECT id FROM msg_mensagem WHERE id = %s AND fio_id = %s AND tipo = 'chat' AND apagada_em IS NULL""",
        (mid, fio_id)).fetchone()
    if not linha:
        raise MensagensErro("A mensagem que você quer responder não está mais neste canal.")
    return linha[0]


# ------------------------------------------------------------------ mensagens do canal
def postar(env, canal_id, corpo: str, *, anexos=(), responde_a=None):
    """Mensagem no canal (só membro escreve; no público, entre primeiro). Avisa no sistema só quem foi mencionado
    (e não quem silenciou a conversa).

    ``anexos``: [(nome, bytes)] — imagem, vídeo, áudio ou documento, no limite de tamanho do chatter
    (``mensagens.limite_anexo_mb``). Texto ou anexo: um dos dois basta. ``responde_a``: id de uma mensagem do canal."""
    rec = AC.registro(env, MODELO, canal_id, "read")
    if not eh_membro(env, rec):
        raise MensagensErro("Entre no canal para escrever.")
    corpo = SV._texto(corpo)
    anexos = [(n, d) for n, d in (anexos or ()) if d]
    if not corpo and not anexos:
        raise MensagensErro("Escreva a mensagem ou anexe um arquivo.")
    if len(anexos) > MAX_ANEXOS:
        raise MensagensErro(f"Envie no máximo {MAX_ANEXOS} arquivos de uma vez.")
    f = SV.fio(env, rec)
    pai = _responder_a(env, f.id, responde_a) if responde_a else None
    m = SV.criar_mensagem(env, f, tipo="chat", corpo=corpo, interno=True, notificar=False, pai_id=pai)
    SV._anexar(env, f, anexos, mensagem_id=m.id, midia=True)
    _gravar_mencoes(env, m.id, f.company_id, resolver_mencoes(corpo, _candidatos(env, f, rec)), autor=env.user_id,
                    silenciados=_silenciados(env, f.id))
    return m


def tipo_de_midia(mime: str | None) -> str:
    """Como a conversa mostra o anexo: imagem, video e audio tocam na tela; o resto é arquivo para baixar."""
    m = (mime or "").lower()
    for prefixo, tipo in (("image/", "imagem"), ("video/", "video"), ("audio/", "audio")):
        if m.startswith(prefixo):
            return tipo
    return "arquivo"


def anexo_do_canal(env, canal_id, anexo_id) -> tuple[bytes, str, str] | None:
    """(conteúdo, mime, nome) do anexo de uma mensagem viva deste canal, se a pessoa vê o canal. Senão ``None``."""
    rec = AC.registro(env, MODELO, canal_id, "read")
    aid = _uuid(anexo_id)
    fid = _fio_id(env, rec)
    if not aid or not fid:
        return None
    linha = env.conn.execute(
        """SELECT a.arquivo_id, a.mime, a.nome FROM msg_anexo a JOIN msg_mensagem m ON m.id = a.mensagem_id
            WHERE a.id = %s AND a.fio_id = %s AND m.apagada_em IS NULL""", (aid, fid)).fetchone()
    if not linha:
        return None
    from . import armazenamento as ARM

    lido = ARM.ler(env, linha[0])
    if not lido:
        return None
    dados, mime = lido
    return dados, (linha[1] or mime or "application/octet-stream"), (linha[2] or "anexo")


def _resumo(texto: str) -> str:
    """Trecho de uma mensagem para a citação (uma linha, com reticências se cortar)."""
    limpo = " ".join((texto or "").split())
    return limpo if len(limpo) <= RESUMO_RESPOSTA else limpo[:RESUMO_RESPOSTA - 1].rstrip() + "…"


def _formatar(env, linhas) -> list[dict]:
    """Mensagens (linhas de ``_COLUNAS``) no formato da tela: menções, anexos, reações, citação da resposta, fixada e
    favorita. Apagada fica sem texto, menções, anexos, reações e citação."""
    if not linhas:
        return []
    ids = [ln[0] for ln in linhas]
    vivas = [ln[0] for ln in linhas if not ln[7]]
    canal_de = {r[0]: r[1] for r in env.conn.execute(
        "SELECT m.id, f.registro_id FROM msg_mensagem m JOIN msg_fio f ON f.id = m.fio_id WHERE m.id = ANY(%s)",
        (ids,)).fetchall()}
    mencoes = {u for ln in linhas if not ln[7] for u in (ln[6] or [])}
    nomes = dict(env.conn.execute(
        "SELECT id, COALESCE(NULLIF(btrim(nome), ''), login) FROM core_user WHERE id = ANY(%s)", (list(mencoes),)).fetchall()) \
        if mencoes else {}
    anexos: dict = {}
    if vivas:
        for aid, mid, nome, mime, tamanho in env.conn.execute(
                """SELECT id, mensagem_id, COALESCE(nome, 'anexo'), mime, tamanho FROM msg_anexo
                    WHERE mensagem_id = ANY(%s) ORDER BY criado_em, id""", (vivas,)).fetchall():
            anexos.setdefault(mid, []).append({"id": aid, "nome": nome, "mime": mime or "", "tamanho": int(tamanho or 0),
                                               "tipo": tipo_de_midia(mime)})
    reacoes: dict = {}
    for mid, emoji, qtd, eu in env.conn.execute(
            """SELECT r.mensagem_id, r.emoji, count(*), bool_or(r.usuario_id = %s) FROM msg_reacao r
                WHERE r.mensagem_id = ANY(%s) GROUP BY r.mensagem_id, r.emoji ORDER BY min(r.criado_em), r.emoji""",
            (env.user_id, vivas or [None])).fetchall() if vivas else []:
        reacoes.setdefault(mid, []).append({"emoji": emoji, "qtd": int(qtd), "eu": bool(eu)})
    favoritas = {r[0] for r in env.conn.execute(
        "SELECT mensagem_id FROM msg_favorita WHERE usuario_id = %s AND mensagem_id = ANY(%s)",
        (env.user_id, vivas or [None])).fetchall()} if (vivas and env.user_id) else set()
    pais_ids = [ln[8] for ln in linhas if ln[8]]
    pais = {r[0]: (r[1], r[2], r[3]) for r in env.conn.execute(
        "SELECT id, COALESCE(autor_nome, ''), corpo, apagada_em IS NOT NULL FROM msg_mensagem WHERE id = ANY(%s)",
        (pais_ids,)).fetchall()} if pais_ids else {}
    out = []
    for i, a, n, c, q, e, mm, apagada, pai, fixada in linhas:
        mm = [] if apagada else (mm or [])
        resposta = None
        if pai and not apagada and pai in pais:
            p_autor, p_corpo, p_apagada = pais[pai]
            resposta = {"id": pai, "autor": p_autor, "corpo": "" if p_apagada else _resumo(p_corpo),
                        "apagada": bool(p_apagada)}
        out.append({"id": i, "canal_id": canal_de.get(i), "autor_id": a, "autor": n or "",
                    "corpo": "" if apagada else (c or ""), "quando": q, "editada_em": None if apagada else e,
                    "apagada": bool(apagada), "mencionados": [nomes[u] for u in mm if u in nomes],
                    "eu_mencionado": env.user_id in mm, "meu": bool(env.user_id) and a == env.user_id and not apagada,
                    "anexos": anexos.get(i, []), "reacoes": reacoes.get(i, []), "responde_a": resposta,
                    "fixada": bool(fixada) and not apagada, "favorita": i in favoritas})
    return out


def mensagens(env, canal_id, *, pagina: int = 0, por_pagina: int = POR_PAGINA) -> dict:
    """As mais recentes primeiro na busca, devolvidas em ordem cronológica (a mais antiga em cima, como no Discuss).

    ``pagina`` 0 = as ``por_pagina`` mais recentes; 1 = as anteriores a essas, e assim por diante."""
    rec = AC.registro(env, MODELO, canal_id, "read")
    pagina = max(0, min(int(pagina or 0), 10000))
    por_pagina = max(1, min(int(por_pagina or POR_PAGINA), 200))
    fid = _fio_id(env, rec)
    if not fid:
        return {"mensagens": [], "tem_anteriores": False, "pagina": pagina}
    linhas = env.conn.execute(
        f"""SELECT {_COLUNAS} FROM msg_mensagem m
            WHERE m.fio_id = %s AND m.tipo = 'chat'
            ORDER BY m.criada_em DESC, m.id DESC LIMIT %s OFFSET %s""",
        (fid, por_pagina + 1, pagina * por_pagina)).fetchall()
    tem_anteriores = len(linhas) > por_pagina
    linhas = list(reversed(linhas[:por_pagina]))
    return {"mensagens": _formatar(env, linhas), "tem_anteriores": tem_anteriores, "pagina": pagina}


def mensagem_para_responder(env, canal_id, mensagem_id) -> dict | None:
    """A mensagem que a resposta vai citar (para a faixa "Respondendo a…" da tela). ``None`` se não é desta conversa."""
    rec = AC.registro(env, MODELO, canal_id, "read")
    mid = _uuid(mensagem_id)
    fid = _fio_id(env, rec)
    if not mid or not fid:
        return None
    linhas = env.conn.execute(
        f"SELECT {_COLUNAS} FROM msg_mensagem m WHERE m.id = %s AND m.fio_id = %s AND m.tipo = 'chat' AND m.apagada_em IS NULL",
        (mid, fid)).fetchall()
    formatadas = _formatar(env, linhas)
    return formatadas[0] if formatadas else None


def fixadas(env, canal_id) -> list[dict]:
    """As mensagens fixadas do canal (a mais recente fixação primeiro)."""
    rec = AC.registro(env, MODELO, canal_id, "read")
    fid = _fio_id(env, rec)
    if not fid:
        return []
    linhas = env.conn.execute(
        f"""SELECT {_COLUNAS} FROM msg_mensagem m
            WHERE m.fio_id = %s AND m.tipo = 'chat' AND m.fixada_em IS NOT NULL AND m.apagada_em IS NULL
            ORDER BY m.fixada_em DESC, m.id DESC LIMIT %s""", (fid, MAX_FIXADAS)).fetchall()
    return _formatar(env, linhas)


def buscar(env, canal_id, texto: str) -> list[dict]:
    """Mensagens vivas deste canal cujo texto contém ``texto`` (sem diferença de maiúsculas). Só o que a pessoa vê."""
    texto = " ".join(str(texto or "").split())[:200]
    if not texto:
        return []
    rec = AC.registro(env, MODELO, canal_id, "read")
    fid = _fio_id(env, rec)
    if not fid:
        return []
    padrao = "%" + texto.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    linhas = env.conn.execute(
        f"""SELECT {_COLUNAS} FROM msg_mensagem m
            WHERE m.fio_id = %s AND m.tipo = 'chat' AND m.apagada_em IS NULL AND m.corpo ILIKE %s
            ORDER BY m.criada_em DESC, m.id DESC LIMIT %s""", (fid, padrao, MAX_BUSCA)).fetchall()
    return _formatar(env, linhas)


def anexos_do_canal(env, canal_id) -> list[dict]:
    """Os arquivos das mensagens vivas do canal, mais novos primeiro (para a lista de anexos da conversa)."""
    rec = AC.registro(env, MODELO, canal_id, "read")
    fid = _fio_id(env, rec)
    if not fid:
        return []
    linhas = env.conn.execute(
        """SELECT a.id, a.mensagem_id, COALESCE(a.nome, 'anexo'), a.mime, a.tamanho, COALESCE(a.autor_nome, ''), a.criado_em
             FROM msg_anexo a JOIN msg_mensagem m ON m.id = a.mensagem_id
            WHERE a.fio_id = %s AND m.apagada_em IS NULL ORDER BY a.criado_em DESC, a.id DESC LIMIT 300""",
        (fid,)).fetchall()
    return [{"id": r[0], "mensagem_id": r[1], "nome": r[2], "mime": r[3] or "", "tamanho": int(r[4] or 0),
             "tipo": tipo_de_midia(r[3]), "autor": r[5], "quando": r[6]} for r in linhas]


def _mensagem_viva(env, rec, mensagem_id):
    """Id da mensagem se ela é viva e deste canal (senão ``AccessError``, como uma mensagem que não existe)."""
    mid = _uuid(mensagem_id)
    linha = env.conn.execute(
        """SELECT m.id FROM msg_mensagem m JOIN msg_fio f ON f.id = m.fio_id
            WHERE m.id = %s AND f.modelo = %s AND f.registro_id = %s AND m.tipo = 'chat' AND m.apagada_em IS NULL""",
        (mid, MODELO, rec.id)).fetchone() if mid else None
    if not linha:
        raise AccessError("Mensagem não encontrada.")
    return linha[0]


def reagir(env, canal_id, mensagem_id, emoji: str) -> bool:
    """Põe ou tira a reação da pessoa (uma por emoji). Devolve True se reagiu, False se tirou. Só membro."""
    rec = AC.registro(env, MODELO, canal_id, "read")
    if not eh_membro(env, rec):
        raise MensagensErro("Entre no canal para reagir.")
    emoji = (emoji or "").strip()
    if emoji not in EMOJIS:
        raise MensagensErro("Esta reação não está disponível.")
    mid = _mensagem_viva(env, rec, mensagem_id)
    tirou = env.conn.execute("DELETE FROM msg_reacao WHERE mensagem_id = %s AND usuario_id = %s AND emoji = %s",
                             (mid, env.user_id, emoji)).rowcount
    if tirou:
        return False
    env.conn.execute(
        """INSERT INTO msg_reacao (id, company_id, mensagem_id, usuario_id, emoji, criado_em) VALUES (%s, %s, %s, %s, %s, %s)
           ON CONFLICT (mensagem_id, usuario_id, emoji) DO NOTHING""",
        (uuid7(), rec.company_id, mid, env.user_id, emoji, clock.now()))
    return True


def fixar(env, canal_id, mensagem_id, fixar_: bool) -> bool:
    """Fixa ou desfixa a mensagem no canal (qualquer membro). A lista "Mensagens fixadas" é do canal."""
    rec = AC.registro(env, MODELO, canal_id, "read")
    if not eh_membro(env, rec):
        raise MensagensErro("Entre no canal para fixar mensagens.")
    mid = _mensagem_viva(env, rec, mensagem_id)
    if fixar_:
        env.conn.execute("UPDATE msg_mensagem SET fixada_em = %s, fixada_por = %s WHERE id = %s",
                         (clock.now(), env.user_id, mid))
    else:
        env.conn.execute("UPDATE msg_mensagem SET fixada_em = NULL, fixada_por = NULL WHERE id = %s", (mid,))
    return bool(fixar_)


def favoritar(env, canal_id, mensagem_id, favorita: bool) -> bool:
    """Marca ou desmarca a mensagem como favorita de quem está logado (cada um vê as suas). Quem lê o canal pode."""
    rec = AC.registro(env, MODELO, canal_id, "read")
    mid = _mensagem_viva(env, rec, mensagem_id)
    if not env.user_id:
        return False
    if favorita:
        env.conn.execute(
            """INSERT INTO msg_favorita (id, company_id, mensagem_id, usuario_id, criado_em) VALUES (%s, %s, %s, %s, %s)
               ON CONFLICT (mensagem_id, usuario_id) DO NOTHING""",
            (uuid7(), rec.company_id, mid, env.user_id, clock.now()))
    else:
        env.conn.execute("DELETE FROM msg_favorita WHERE mensagem_id = %s AND usuario_id = %s", (mid, env.user_id))
    return bool(favorita)


def favoritas(env) -> list[dict]:
    """As mensagens favoritas da pessoa, de todos os canais e mensagens diretas que ela ainda vê (e não arquivados)."""
    exigir_chat(env)
    if not env.user_id:
        return []
    canais = env[MODELO].search(Filter.and_(Filter.eq("ativo", True), Filter.eq("company_id", env.company_id)), limit=1000)
    if not canais:
        return []
    nomes = {c.id: (c.nome or "") for c in canais if c.tipo != "direto"}
    for cid, (_uid, nome) in _outros(env, [c.id for c in canais if c.tipo == "direto"]).items():
        nomes[cid] = nome
    linhas = env.conn.execute(
        f"""SELECT {_COLUNAS} FROM msg_favorita fv JOIN msg_mensagem m ON m.id = fv.mensagem_id
                JOIN msg_fio f ON f.id = m.fio_id
            WHERE fv.usuario_id = %s AND f.modelo = %s AND f.registro_id = ANY(%s)
              AND m.tipo = 'chat' AND m.apagada_em IS NULL
            ORDER BY fv.criado_em DESC LIMIT 200""",
        (env.user_id, MODELO, list(nomes.keys()))).fetchall() if nomes else []
    out = _formatar(env, linhas)
    for m in out:
        m["canal_nome"] = nomes.get(m["canal_id"], "")
    return out


def _minha_mensagem(env, mensagem_id, canal_id=None):
    """(mensagem, fio, registro) se a pessoa é a autora e ainda pode escrever no registro dono do fio (no canal: ler;
    no chatter de um formulário: a mesma permissão da nota). ``canal_id``: a mensagem tem de ser deste canal."""
    mid = _uuid(mensagem_id)
    if not mid:
        raise AccessError("Mensagem não encontrada.")
    with env.acesso.interno():
        m = env["msg.mensagem"].browse([mid])
        f = env["msg.fio"].browse([m.fio_id]) if m else None
    if not m or not f:
        raise AccessError("Mensagem não encontrada.")
    if canal_id is not None and (f.modelo != MODELO or f.registro_id != _uuid(canal_id)):
        raise AccessError("Mensagem não encontrada.")
    rec = AC.registro(env, f.modelo, f.registro_id, "read" if f.modelo == MODELO else AC.perm_nota(env))
    if m.apagada_em:
        raise MensagensErro("Esta mensagem já foi apagada.")
    if not env.user_id or m.autor_usuario_id != env.user_id:
        raise AccessError("Só quem escreveu a mensagem pode editá-la ou apagá-la.")
    if f.modelo == MODELO and not eh_membro(env, rec):
        raise MensagensErro("Entre no canal para editar ou apagar suas mensagens.")
    if m.tipo not in EDITAVEIS:
        raise MensagensErro("Esta mensagem não pode ser editada.")
    return m, f, rec


def editar_mensagem(env, mensagem_id, corpo: str, *, canal_id=None):
    """O autor corrige o texto (fica marcada como editada). As menções novas recebem aviso; as antigas, não de novo."""
    m, f, rec = _minha_mensagem(env, mensagem_id, canal_id)
    corpo = SV._texto(corpo)
    if not corpo and not env.conn.execute("SELECT 1 FROM msg_anexo WHERE mensagem_id = %s LIMIT 1", (m.id,)).fetchone():
        raise MensagensErro("A mensagem não pode ficar vazia. Para tirar, use Apagar.")
    antigos = env.conn.execute("SELECT mencionados FROM msg_mensagem WHERE id = %s", (m.id,)).fetchone()[0] or []
    with env.acesso.sistema():
        m.write({"corpo": corpo, "editada_em": clock.now()})
    _gravar_mencoes(env, m.id, f.company_id, resolver_mencoes(corpo, _candidatos(env, f, rec)), antigos, autor=env.user_id,
                    silenciados=_silenciados(env, f.id))
    return m


def apagar_mensagem(env, mensagem_id, *, canal_id=None) -> None:
    """O autor apaga: só marca ``apagada_em`` (a mensagem fica no banco; na conversa vira "Mensagem apagada", com autor
    e hora, sem o texto nem os anexos, que também deixam de ser baixados)."""
    m, f, _rec = _minha_mensagem(env, mensagem_id, canal_id)
    with env.acesso.sistema():
        m.write({"apagada_em": clock.now()})
        env.conn.execute("UPDATE msg_notificacao SET estado = 'cancelada' WHERE mensagem_id = %s AND estado = 'pendente'",
                         (m.id,))
        # recontar sem mexer em ultima_mensagem_em (apagar não é atividade nova no canal)
        env.conn.execute("""UPDATE msg_fio SET qtd = (SELECT count(*) FROM msg_mensagem
                                                       WHERE fio_id = %s AND apagada_em IS NULL) WHERE id = %s""",
                         (f.id, f.id))
