"""API do chatter: fio do registro, mensagens, notas, anexos, seguidores e o histórico migrado da O.S.

Uso (o acesso é sempre conferido pelo registro pai)::

    from mooduo.addons.mooduo_mensagens import servico as M
    M.nota(env, "svc.ordem", os_id, "Cliente pediu orçamento por WhatsApp")
    M.postar(env, "svc.ordem", os_id, "Seu aparelho está pronto", anexos=[("laudo.pdf", pdf)])   # canal simulado
    M.seguir(env, "svc.ordem", os_id)

Modelos com ``_mensagens = True`` ganham também os métodos ``rec.postar(...)``, ``rec.nota(...)``,
``rec.registrar_sistema(...)`` e ``rec.seguir(...)`` (atividades.py e planos.py incluem os deles).
"""

from __future__ import annotations

import uuid

from mooduo import clock
from mooduo.orm import Filter, registry
from mooduo.uuid7 import uuid7

from . import armazenamento as ARM
from .acesso import MensagensErro, instalado, perm_nota, registro

MAX_CORPO = 20000
TIPOS_ARQUIVO = ("foto", "documento", "assinatura")


# ------------------------------------------------------------------ apoio
def nome_usuario(env, user_id) -> str | None:
    if not user_id:
        return None
    linha = env.conn.execute("SELECT nome FROM core_user WHERE id = %s", (user_id,)).fetchone()
    return linha[0] if linha else None


def _texto(corpo) -> str:
    corpo = (corpo or "").replace("\r\n", "\n").strip()
    if len(corpo) > MAX_CORPO:
        raise MensagensErro(f"Mensagem longa demais (máximo {MAX_CORPO} caracteres).")
    return corpo


def subtipo_id(env, codigo: str):
    linha = env.conn.execute(
        "SELECT id FROM msg_subtipo WHERE codigo = %s AND ativo ORDER BY company_id NULLS LAST LIMIT 1", (codigo,)).fetchone()
    return linha[0] if linha else None


def _empresa_do_registro(env, rec):
    cid = rec._records[0].get("company_id") if rec else None
    return cid or env.company_id


def fio(env, rec, *, criar: bool = True):
    """O fio do registro (já conferido pelo chamador). Cria na primeira vez, sem corrida (ON CONFLICT)."""
    modelo, cid = rec._name, _empresa_do_registro(env, rec)
    achado = env["msg.fio"].search(Filter.and_(Filter.eq("company_id", cid), Filter.eq("modelo", modelo),
                                               Filter.eq("registro_id", rec.id)), limit=1)
    if achado or not criar:
        return achado
    env.conn.execute(
        """INSERT INTO msg_fio (id, company_id, modelo, registro_id, criado_em) VALUES (%s, %s, %s, %s, %s)
           ON CONFLICT (company_id, modelo, registro_id) DO NOTHING""", (uuid7(), cid, modelo, rec.id, clock.now()))
    return env["msg.fio"].search(Filter.and_(Filter.eq("company_id", cid), Filter.eq("modelo", modelo),
                                             Filter.eq("registro_id", rec.id)), limit=1)


def garantir_legado(env, modelo: str, registro_id) -> int:
    """Confere o histórico antigo do registro (hoje só a O.S.: svc.evento e svc.anexo) e copia o que faltar para o fio.
    Idempotente. Também marca como removido o anexo que saiu da O.S. depois de copiado."""
    if modelo != "svc.ordem" or not instalado(env):
        return 0
    return int(env.conn.execute("SELECT msg_migrar_legado_servicos(%s)", (registro_id,)).fetchone()[0] or 0)


def _contar(env, fio_rec) -> None:
    env.conn.execute(
        """UPDATE msg_fio SET qtd = (SELECT count(*) FROM msg_mensagem WHERE fio_id = %s AND apagada_em IS NULL),
                              ultima_mensagem_em = %s WHERE id = %s""", (fio_rec.id, clock.now(), fio_rec.id))


def _notificar(env, mensagem, fio_rec, *, excluir=()) -> int:
    """Notificação no sistema (sino, etapa M4b) para os seguidores (usuários) do fio, menos o autor."""
    fora = {u for u in excluir if u}
    ids = [r[0] for r in env.conn.execute(
        """SELECT s.usuario_id FROM msg_seguidor s JOIN core_user u ON u.id = s.usuario_id AND u.ativo
            WHERE s.fio_id = %s AND s.usuario_id IS NOT NULL""", (fio_rec.id,)).fetchall() if r[0] not in fora]
    if not ids:
        return 0
    env["msg.notificacao"].create_batch([{"company_id": fio_rec.company_id, "mensagem_id": mensagem.id, "usuario_id": u,
                                          "canal": "app", "estado": "pendente"} for u in ids])
    return len(ids)


def criar_mensagem(env, fio_rec, *, tipo: str, corpo: str, interno: bool = True, direcao: str = "interna",
                   canal: str | None = None, autor_id=None, atividade_tipo_id=None, notificar: bool = True,
                   status_entrega: str | None = None, id_externo: str | None = None, destino: str | None = None,
                   pai_id=None):
    """Grava a mensagem no fio (sem conferir acesso: use as funções públicas abaixo). ``pai_id``: a mensagem que ela
    responde (a citação no chat)."""
    autor = autor_id if autor_id is not None else env.user_id
    codigo_sub = {"comentario": "comentario", "nota": "nota", "sistema": "sistema",
                  "atividade_concluida": "atividade", "alteracao": "alteracao"}.get(tipo, "comentario")
    with env.acesso.sistema():
        m = env["msg.mensagem"].create({
            "company_id": fio_rec.company_id, "fio_id": fio_rec.id, "tipo": tipo, "subtipo_id": subtipo_id(env, codigo_sub),
            "interno": interno, "direcao": direcao, "canal": canal, "autor_usuario_id": autor,
            "autor_nome": nome_usuario(env, autor) if autor else ("Sistema" if tipo == "sistema" else None),
            "corpo": corpo, "atividade_tipo_id": atividade_tipo_id, "criada_em": clock.now(),
            "status_entrega": status_entrega, "id_externo": id_externo, "destino": destino, "pai_id": pai_id})
        _contar(env, fio_rec)
        if notificar:
            _notificar(env, m, fio_rec, excluir=[autor])
    return m


def _anexar(env, fio_rec, arquivos, *, mensagem_id=None, atividade_id=None, tipo: str = "documento", legenda: str = "",
            midia: bool = False):
    """Guarda os arquivos e liga ao fio (e à mensagem ou atividade). ``arquivos``: [(nome, bytes)].

    ``midia=True`` (chat interno): aceita também áudio e vídeo, e a imagem vira ``foto`` sozinha."""
    if tipo not in TIPOS_ARQUIVO:
        raise MensagensErro("Tipo de anexo inválido.")
    out = []
    for nome, dados in arquivos or ():
        arq_id, _h, mime, tamanho = ARM.guardar(env, fio_rec.company_id, dados, nome or "", midia=midia)
        tipo_final = "foto" if midia and tipo == "documento" and (mime or "").startswith("image/") else tipo
        if tipo == "foto" and not (mime or "").startswith("image/"):
            raise MensagensErro("Foto: envie uma imagem PNG, JPG, WEBP ou GIF.")
        with env.acesso.sistema():
            out.append(env["msg.anexo"].create({
                "company_id": fio_rec.company_id, "arquivo_id": arq_id, "fio_id": fio_rec.id, "mensagem_id": mensagem_id,
                "atividade_id": atividade_id, "nome": (nome or "anexo")[:180], "tipo": tipo_final,
                "legenda": (legenda or "").strip()[:200] or None, "mime": mime, "tamanho": tamanho,
                "criado_por": env.user_id, "autor_nome": nome_usuario(env, env.user_id), "criado_em": clock.now()}))
    return out


def _seguir_autor(env, fio_rec) -> None:
    if env.user_id:
        _incluir_seguidor(env, fio_rec, env.user_id)


def _incluir_seguidor(env, fio_rec, usuario_id) -> bool:
    cur = env.conn.execute(
        """INSERT INTO msg_seguidor (id, company_id, fio_id, usuario_id, criado_em) VALUES (%s, %s, %s, %s, %s)
           ON CONFLICT (fio_id, usuario_id) WHERE usuario_id IS NOT NULL DO NOTHING""",
        (uuid7(), fio_rec.company_id, fio_rec.id, usuario_id, clock.now()))
    return cur.rowcount > 0


# ------------------------------------------------------------------ API pública (confere o acesso pelo registro)
def nota(env, modelo: str, registro_id, corpo: str, *, anexos=(), tipo_anexo: str = "documento"):
    """Nota interna: só a equipe vê (nunca o contato externo). Quem lê o registro pode escrever (D13, configurável)."""
    rec = registro(env, modelo, registro_id, perm_nota(env))
    corpo = _texto(corpo)
    if not corpo and not anexos:
        raise MensagensErro("Escreva a nota ou anexe um arquivo.")
    f = fio(env, rec)
    m = criar_mensagem(env, f, tipo="nota", corpo=corpo, interno=True)
    _anexar(env, f, anexos, mensagem_id=m.id, tipo=tipo_anexo)
    _seguir_autor(env, f)
    return m


def comentario_interno(env, modelo: str, registro_id, corpo: str, *, anexos=()):
    """Comunica aos seguidores internos sem enviar e-mail ou simular envio externo."""
    rec = registro(env, modelo, registro_id, "write")
    corpo = _texto(corpo)
    if not corpo and not anexos:
        raise MensagensErro("Escreva a mensagem ou anexe um arquivo.")
    f = fio(env, rec)
    m = criar_mensagem(env, f, tipo="comentario", corpo=corpo, interno=True, direcao="interna")
    _anexar(env, f, anexos, mensagem_id=m.id)
    _seguir_autor(env, f)
    return m


def postar(env, modelo: str, registro_id, corpo: str, *, anexos=(), canal: str = "simulado", destino: str | None = None):
    """Mensagem ao cliente. Nesta etapa só pelo canal **simulado** (nada sai do sistema). Exige poder alterar o registro."""
    from .adaptadores import adaptador

    rec = registro(env, modelo, registro_id, "write")
    corpo = _texto(corpo)
    if not corpo:
        raise MensagensErro("Escreva a mensagem.")
    ad = adaptador(canal)                                     # outro canal ainda não existe: ValueError
    destino = destino or destino_do_registro(env, rec)
    f = fio(env, rec)
    id_ext = ad.enviar({"modelo": modelo, "registro_id": str(rec.id), "corpo": corpo, "destino": destino,
                        "anexos": [n for n, _d in anexos or ()]})
    m = criar_mensagem(env, f, tipo="comentario", corpo=corpo, interno=False, direcao="saida", canal=ad.codigo,
                       status_entrega="enviado", id_externo=id_ext, destino=destino)
    _anexar(env, f, anexos, mensagem_id=m.id)
    _seguir_autor(env, f)
    return m


def destino_do_registro(env, rec) -> str | None:
    """E-mail ou telefone do cliente do registro (só para mostrar a quem a mensagem simulada iria)."""
    pid = rec._records[0].get("parceiro_id") if rec else None
    if not pid:
        return None
    linha = env.conn.execute("SELECT to_jsonb(p) FROM core_parceiro p WHERE id = %s", (pid,)).fetchone()
    p = (linha[0] if linha else None) or {}
    return p.get("email") or p.get("celular") or p.get("telefone") or None


def registrar_sistema(env, modelo: str, registro_id, corpo: str, *, checar: bool = True):
    """Mensagem do sistema no fio (ex.: "Plano X iniciado"). ``checar=False`` só para efeitos automáticos já autorizados."""
    if checar:
        rec = registro(env, modelo, registro_id, "read")
    else:
        rec = env[modelo].browse([registro_id])
        if not rec:
            return None
    return criar_mensagem(env, fio(env, rec), tipo="sistema", corpo=_texto(corpo), interno=True, notificar=False)


def anexar(env, modelo: str, registro_id, arquivos, *, tipo: str = "documento", legenda: str = ""):
    """Anexos soltos no fio (uma mensagem do sistema "Arquivo anexado" leva os arquivos, como o chatter do Odoo)."""
    rec = registro(env, modelo, registro_id, perm_nota(env))
    if not arquivos:
        raise MensagensErro("Escolha ao menos um arquivo.")
    f = fio(env, rec)
    nomes = ", ".join((n or "anexo") for n, _d in arquivos)
    rotulo = {"foto": "Foto anexada", "assinatura": "Assinatura anexada"}.get(tipo, "Arquivo anexado")
    corpo = f"{rotulo}: {nomes}" + (f" — {legenda.strip()}" if (legenda or "").strip() else "")
    m = criar_mensagem(env, f, tipo="nota", corpo=corpo[:MAX_CORPO], interno=True)
    out = _anexar(env, f, arquivos, mensagem_id=m.id, tipo=tipo, legenda=legenda)
    _seguir_autor(env, f)
    return out


def seguir(env, modelo: str, registro_id, usuario_ids=None) -> int:
    """Segue o registro. Sem ``usuario_ids``: a própria pessoa (quem lê o registro). Outros: quem altera o registro."""
    proprio = not usuario_ids or list(usuario_ids) == [env.user_id]
    rec = registro(env, modelo, registro_id, "read" if proprio else "write")
    f = fio(env, rec)
    alvo = [env.user_id] if proprio else list(usuario_ids)
    n = 0
    for uid in alvo:
        if not uid:
            continue
        ok = env.conn.execute(
            """SELECT 1 FROM core_user u WHERE u.id = %s AND u.ativo
                 AND (u.is_admin OR EXISTS (SELECT 1 FROM core_user_company c WHERE c.user_id = u.id AND c.company_id = %s))""",
            (uid, f.company_id)).fetchone()
        if not ok:
            raise MensagensErro("Este usuário não tem acesso a esta empresa.")
        n += int(_incluir_seguidor(env, f, uid))
    return n


def deixar_de_seguir(env, modelo: str, registro_id, usuario_id=None) -> int:
    proprio = usuario_id is None or usuario_id == env.user_id
    rec = registro(env, modelo, registro_id, "read" if proprio else "write")
    f = fio(env, rec, criar=False)
    if not f:
        return 0
    return env.conn.execute("DELETE FROM msg_seguidor WHERE fio_id = %s AND usuario_id = %s",
                            (f.id, env.user_id if proprio else usuario_id)).rowcount


def seguidores(env, modelo: str, registro_id) -> list[dict]:
    rec = registro(env, modelo, registro_id, "read")
    f = fio(env, rec, criar=False)
    if not f:
        return []
    return [{"usuario_id": r[0], "nome": r[1]} for r in env.conn.execute(
        """SELECT u.id, u.nome FROM msg_seguidor s JOIN core_user u ON u.id = s.usuario_id
            WHERE s.fio_id = %s ORDER BY u.nome""", (f.id,)).fetchall()]


def mensagens(env, modelo: str, registro_id, *, filtro: str = "tudo", externo: bool = False, limite: int = 300) -> list[dict]:
    """Mensagens do fio, da mais nova para a mais antiga, com os anexos.

    ``filtro``: tudo | mensagens | notas | sistema | atividades. ``externo=True`` (portal/contato de fora): só o que não
    é interno — nota interna e evento do sistema nunca aparecem."""
    rec = registro(env, modelo, registro_id, "read")
    garantir_legado(env, modelo, rec.id)
    f = fio(env, rec, criar=False)
    if not f:
        return []
    cond = [Filter.eq("fio_id", f.id), Filter.is_null("apagada_em")]
    if externo:
        cond.append(Filter.eq("interno", False))
    tipos = {"mensagens": ["comentario", "email_entrada", "email_saida", "whatsapp_entrada", "whatsapp_saida", "chat"],
             "notas": ["nota"], "sistema": ["sistema", "alteracao"], "atividades": ["atividade_concluida"]}.get(filtro)
    if tipos:
        cond.append(Filter.in_("tipo", tipos))
    with env.acesso.interno():
        ms = env["msg.mensagem"].search(Filter.and_(*cond), order="criada_em desc, id desc", limit=limite)
        ids = ms.ids
        por_msg: dict = {}
        if ids:
            for a in env["msg.anexo"].search(Filter.in_("mensagem_id", ids), order="criado_em, id", limit=2000):
                por_msg.setdefault(a.mensagem_id, []).append({
                    "id": a.id, "nome": a.nome or "anexo", "tipo": a.tipo, "mime": a.mime or "", "tamanho": a.tamanho or 0,
                    "legenda": a.legenda or "", "removido": bool(a.removido_em)})
    out = []
    for m in ms:
        out.append({"id": m.id, "tipo": m.tipo, "interno": bool(m.interno), "direcao": m.direcao, "canal": m.canal,
                    "autor": m.autor_nome or "", "corpo": m.corpo or "", "quando": m.criada_em,
                    "status_entrega": m.status_entrega, "destino": m.destino, "migrada": bool(m.origem_id),
                    "anexos": por_msg.get(m.id, [])})
    return out


def anexo_para_baixar(env, anexo_id) -> tuple[bytes, str, str] | None:
    """(conteúdo, mime, nome) do anexo, se a pessoa lê o registro dono do fio. Senão ``None``."""
    try:
        aid = anexo_id if isinstance(anexo_id, uuid.UUID) else uuid.UUID(str(anexo_id))
    except (TypeError, ValueError):
        return None
    with env.acesso.interno():
        a = env["msg.anexo"].browse([aid])
        f = env["msg.fio"].browse([a.fio_id]) if a else None
    if not a or not f:
        return None
    from .acesso import FICHAS_NATIVAS
    if f.modelo in FICHAS_NATIVAS and f.company_id != env.company_id:
        return None
    if a.mensagem_id and env.conn.execute(
            "SELECT 1 FROM msg_mensagem WHERE id = %s AND apagada_em IS NOT NULL", (a.mensagem_id,)).fetchone():
        return None                                            # a mensagem foi apagada: o anexo dela também sai
    from mooduo.orm import AccessError

    try:
        registro(env, f.modelo, f.registro_id, "read")
    except AccessError:
        return None
    lido = ARM.ler(env, a.arquivo_id)
    if not lido:
        return None
    dados, mime = lido
    return dados, (a.mime or mime or "application/octet-stream"), (a.nome or "anexo")


def contagem(env, rec) -> dict:
    """Números do fio do registro (sem conferir acesso: quem chama já conferiu)."""
    if not instalado(env) or not rec:
        return {"mensagens": 0}
    linha = env.conn.execute("SELECT qtd FROM msg_fio WHERE company_id = %s AND modelo = %s AND registro_id = %s",
                             (_empresa_do_registro(env, rec), rec._name, rec.id)).fetchone()
    return {"mensagens": int(linha[0] or 0) if linha else 0}


# ------------------------------------------------------------------ "mixin": métodos e campos nos modelos com _mensagens = True
# atividades.py e planos.py incluem os deles (agendar_atividade, iniciar_plano, botões da ficha) ao serem importados.
METODOS: dict = {
    "postar": lambda self, corpo, **kw: postar(self.env, self._name, self.ensure_one().id, corpo, **kw),
    "nota": lambda self, corpo, **kw: nota(self.env, self._name, self.ensure_one().id, corpo, **kw),
    "registrar_sistema": lambda self, corpo: registrar_sistema(self.env, self._name, self.ensure_one().id, corpo),
    "seguir": lambda self, usuarios=None: seguir(self.env, self._name, self.ensure_one().id, usuarios),
}
CAMPOS: dict = {}           # nome → função que cria o campo sem coluna (botões inteligentes da ficha)


def _instalar_metodos() -> None:
    for cls in list(registry.values()):
        if getattr(cls, "_mensagens", False):
            for nome, fn in METODOS.items():
                if nome not in cls._fields and not hasattr(cls, nome):
                    setattr(cls, nome, fn)
            for nome, fabrica in CAMPOS.items():
                if nome not in cls._fields:
                    cls._add_field(nome, fabrica())


def _qtd_mensagens(rec) -> int:
    """Mensagens no fio do registro (botão inteligente da ficha; uma consulta pelo índice do fio, 0 sem o módulo)."""
    row = rec._records[0] if rec._records else {}
    if not row.get("id") or not instalado(rec.env):
        return 0
    achou = rec.env.conn.execute("SELECT qtd FROM msg_fio WHERE company_id = %s AND modelo = %s AND registro_id = %s",
                                 (row.get("company_id"), rec._name, row["id"])).fetchone()
    return int(achou[0] or 0) if achou else 0


def _campo_mensagens():
    from mooduo.orm import fields as F

    return F.Integer("Conversa", readonly=True, compute=_qtd_mensagens)


CAMPOS["mensagens_qtd"] = _campo_mensagens
