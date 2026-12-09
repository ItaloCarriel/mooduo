"""Chat interno da equipe, fase 1: canais (o ``discuss.channel`` do Odoo) em cima do chatter que já existe.

* O canal (``msg.canal``) é um registro com fio, como uma O.S.: ``msg_fio(modelo='msg.canal', registro_id=canal)``.
* Mensagem do canal = ``msg_mensagem`` com ``tipo='chat'``; membros = seguidores do fio (``msg_seguidor``).
* O acesso vem do registro pai (``acesso.registro``), com o verificador deste arquivo: canal privado só para membros
  (a regra de registro do modelo já esconde o canal), alterar o canal só quem criou ou o administrador.
* Liga por empresa em Configurações › Mensagens e atividades › Chat interno (``mensagens.chat_canais``, desligado por
  padrão). Desligado, toda função daqui recusa e as telas respondem 404.

Editar e apagar mensagem e as menções (``@nome``) são genéricos pelo fio: valem também para as notas do chatter dos
formulários (fase 2), sem mudar nada aqui.
"""

from __future__ import annotations

import re
import uuid

from mooduo import clock
from mooduo.orm import AccessError, Filter

from . import acesso as AC
from . import servico as SV
from .acesso import MensagensErro

MODELO = "msg.canal"
CHAVE = "mensagens.chat_canais"
POR_PAGINA = 50
MAX_NOME = 80
MAX_DESCRICAO = 1000
EDITAVEIS = ("chat", "nota")              # mensagem que só existe no sistema; e-mail e WhatsApp já saíram, não se editam


# ------------------------------------------------------------------ ligado por empresa
def chat_ligado(env) -> bool:
    if not AC.instalado(env):
        return False
    try:
        from mooduo.addons.mooduo_settings.models import get_value

        return get_value(env, CHAVE) is True
    except Exception:  # noqa: BLE001 — banco sem as configurações: fica desligado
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


def usuarios_da_empresa(env, company_id=None) -> list[dict]:
    """Usuários ativos com acesso à empresa (quem pode ser membro ou mencionado)."""
    cid = company_id or env.company_id
    return [{"id": r[0], "nome": r[1], "login": r[2]} for r in env.conn.execute(
        """SELECT u.id, COALESCE(NULLIF(btrim(u.nome), ''), u.login), u.login FROM core_user u
            WHERE u.ativo AND (u.is_admin OR EXISTS (SELECT 1 FROM core_user_company c
                                                     WHERE c.user_id = u.id AND c.company_id = %s))
            ORDER BY 2""", (cid,)).fetchall()]


def _membros_ids(env, fio_id) -> list[uuid.UUID]:
    return [r[0] for r in env.conn.execute(
        "SELECT usuario_id FROM msg_seguidor WHERE fio_id = %s AND usuario_id IS NOT NULL", (fio_id,)).fetchall()]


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
    if rec.privado and not eh_membro(env, rec):            # a regra do modelo já esconde; aqui é a segunda barreira
        return "Registro não encontrado ou sem acesso."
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
        """SELECT 1 FROM msg_canal WHERE company_id = %s AND ativo AND lower(btrim(nome)) = lower(btrim(%s))
              AND (%s::uuid IS NULL OR id <> %s::uuid)""", (company_id, nome, exceto, exceto)).fetchone()
    if achou:
        raise MensagensErro("Já existe um canal com este nome nesta empresa.")


def _validar_membros(env, company_id, ids) -> list[uuid.UUID]:
    pedidos = {u for u in (_uuid(x) for x in ids or ()) if u}
    validos = {u["id"] for u in usuarios_da_empresa(env, company_id)}
    if pedidos - validos:
        raise MensagensErro("Algum membro escolhido não tem acesso a esta empresa.")
    return sorted(pedidos, key=str)


def criar_canal(env, nome: str, *, descricao: str = "", privado: bool = False, membros=()):
    """Cria o canal na empresa ativa. Quem cria entra como membro (e é quem altera o canal depois)."""
    exigir_chat(env)
    nome, descricao = _validar(nome, descricao)
    cid = env.company_id
    _nome_livre(env, cid, nome)
    ids = _validar_membros(env, cid, membros)
    canal = env[MODELO].create({"company_id": cid, "nome": nome, "descricao": descricao, "privado": bool(privado),
                                "ativo": True})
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


def entrar(env, canal_id) -> bool:
    """Entrar num canal público (o privado nem aparece para quem não é membro)."""
    rec = AC.registro(env, MODELO, canal_id, "read")
    if not env.user_id:
        return False
    return SV._incluir_seguidor(env, SV.fio(env, rec), env.user_id)


def sair(env, canal_id) -> int:
    rec = AC.registro(env, MODELO, canal_id, "read")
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


def listar(env, q: str = "") -> list[dict]:
    """Canais que a pessoa vê (os públicos da empresa e os privados de que é membro), com ``membro`` e números.
    ``q``: busca pelo nome."""
    exigir_chat(env)
    cond = [Filter.eq("ativo", True), Filter.eq("company_id", env.company_id)]
    q = " ".join(str(q or "").split())[:MAX_NOME]
    if q:
        cond.append(Filter.ilike("nome", q))
    canais = env[MODELO].search(Filter.and_(*cond), order="nome", limit=500)
    if not canais:
        return []
    info = {r[0]: (bool(r[1]), int(r[2] or 0), r[3]) for r in env.conn.execute(
        """SELECT f.registro_id, EXISTS (SELECT 1 FROM msg_seguidor s WHERE s.fio_id = f.id AND s.usuario_id = %s),
                  f.qtd, f.ultima_mensagem_em
             FROM msg_fio f WHERE f.modelo = %s AND f.registro_id = ANY(%s)""",
        (env.user_id, MODELO, list(canais.ids))).fetchall()}
    out = []
    for c in canais:
        membro, qtd, ultima = info.get(c.id, (False, 0, None))
        out.append({"id": c.id, "nome": c.nome, "descricao": c.descricao or "", "privado": bool(c.privado),
                    "membro": membro, "qtd": qtd, "ultima": ultima, "criado_por": c.criado_por})
    return out


# ------------------------------------------------------------------ menções
def _candidatos(env, f, rec) -> list[dict]:
    """Quem pode ser mencionado: no canal privado, os membros; no público, os usuários da empresa. Nos outros fios
    (chatter dos formulários, fase 2) ainda ninguém: lá a menção precisa conferir quem lê o registro."""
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


def _gravar_mencoes(env, mensagem_id, company_id, novos, antigos=(), autor=None) -> None:
    env.conn.execute("UPDATE msg_mensagem SET mencionados = %s WHERE id = %s", (list(novos), mensagem_id))
    tirados = [u for u in antigos if u not in set(novos)]
    if tirados:                                           # a menção saiu na edição: o aviso ainda não lido também sai
        env.conn.execute("""UPDATE msg_notificacao SET estado = 'cancelada'
                             WHERE mensagem_id = %s AND usuario_id = ANY(%s) AND estado = 'pendente'""",
                         (mensagem_id, tirados))
    avisar = [u for u in novos if u not in set(antigos) and u != autor]
    if avisar:
        with env.acesso.sistema():
            env["msg.notificacao"].create_batch([{"company_id": company_id, "mensagem_id": mensagem_id, "usuario_id": u,
                                                  "canal": "app", "estado": "pendente"} for u in avisar])


# ------------------------------------------------------------------ mensagens do canal
def postar(env, canal_id, corpo: str):
    """Mensagem no canal (só membro escreve; no público, entre primeiro). Avisa no sistema só quem foi mencionado."""
    rec = AC.registro(env, MODELO, canal_id, "read")
    if not eh_membro(env, rec):
        raise MensagensErro("Entre no canal para escrever.")
    corpo = SV._texto(corpo)
    if not corpo:
        raise MensagensErro("Escreva a mensagem.")
    f = SV.fio(env, rec)
    m = SV.criar_mensagem(env, f, tipo="chat", corpo=corpo, interno=True, notificar=False)
    _gravar_mencoes(env, m.id, f.company_id, resolver_mencoes(corpo, _candidatos(env, f, rec)), autor=env.user_id)
    return m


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
        """SELECT m.id, m.autor_usuario_id, COALESCE(m.autor_nome, ''), m.corpo, m.criada_em, m.editada_em, m.mencionados
             FROM msg_mensagem m
            WHERE m.fio_id = %s AND m.apagada_em IS NULL AND m.tipo = 'chat'
            ORDER BY m.criada_em DESC, m.id DESC LIMIT %s OFFSET %s""",
        (fid, por_pagina + 1, pagina * por_pagina)).fetchall()
    tem_anteriores = len(linhas) > por_pagina
    linhas = list(reversed(linhas[:por_pagina]))
    ids = {u for ln in linhas for u in (ln[6] or [])}
    nomes = dict(env.conn.execute(
        "SELECT id, COALESCE(NULLIF(btrim(nome), ''), login) FROM core_user WHERE id = ANY(%s)", (list(ids),)).fetchall()) if ids else {}
    out = [{"id": i, "autor_id": a, "autor": n or "", "corpo": c or "", "quando": q, "editada_em": e,
            "mencionados": [nomes[u] for u in (mm or []) if u in nomes], "eu_mencionado": env.user_id in (mm or []),
            "meu": bool(env.user_id) and a == env.user_id}
           for i, a, n, c, q, e, mm in linhas]
    return {"mensagens": out, "tem_anteriores": tem_anteriores, "pagina": pagina}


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
    if not corpo:
        raise MensagensErro("A mensagem não pode ficar vazia. Para tirar, use Apagar.")
    antigos = env.conn.execute("SELECT mencionados FROM msg_mensagem WHERE id = %s", (m.id,)).fetchone()[0] or []
    with env.acesso.sistema():
        m.write({"corpo": corpo, "editada_em": clock.now()})
    _gravar_mencoes(env, m.id, f.company_id, resolver_mencoes(corpo, _candidatos(env, f, rec)), antigos, autor=env.user_id)
    return m


def apagar_mensagem(env, mensagem_id, *, canal_id=None) -> None:
    """O autor apaga: só marca ``apagada_em`` (a mensagem fica no banco e some da conversa)."""
    m, f, _rec = _minha_mensagem(env, mensagem_id, canal_id)
    with env.acesso.sistema():
        m.write({"apagada_em": clock.now()})
        env.conn.execute("UPDATE msg_notificacao SET estado = 'cancelada' WHERE mensagem_id = %s AND estado = 'pendente'",
                         (m.id,))
        # recontar sem mexer em ultima_mensagem_em (apagar não é atividade nova no canal)
        env.conn.execute("""UPDATE msg_fio SET qtd = (SELECT count(*) FROM msg_mensagem
                                                       WHERE fio_id = %s AND apagada_em IS NULL) WHERE id = %s""",
                         (f.id, f.id))
