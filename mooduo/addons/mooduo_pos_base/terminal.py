"""Caixa do PDV ligado a um computador, com série própria da NFC-e e impressora por tipo de impressão.

* **Computador (terminal):** quem cria o vínculo é o administrador, no cadastro do caixa, com o botão **Vincular
  este computador**. Aí o navegador recebe um token (cookie) e o banco guarda só o hash dele (``pos.terminal``) e os
  dados do computador no próprio caixa (nome, IP, identificador). Visitar o PDV não cadastra computador nenhum: o PDV
  só reconhece o token que já foi vinculado, e daí o PDV desse computador abre só o caixa dele.
* **Série da NFC-e:** cada caixa tem a sua (caixa 1 = série 1, caixa 2 = série 2…). A numeração de cada série segue
  sozinha, uma série não interfere na outra (``faturamento.proximo_numero`` conta por série).
* **Impressoras:** cada caixa guarda a impressora (nome no Windows), o papel e as cópias de cada tipo de impressão.

O controle de computador só vale quando a empresa liga ``pdv.controle_terminal`` (ligado por padrão) e ao menos um
caixa já tem computador vinculado. Antes disso o PDV funciona como sempre funcionou.
"""

from __future__ import annotations

import contextvars
import hashlib
import ipaddress
import secrets
import socket
from contextlib import nullcontext

from mooduo import clock
from mooduo.addons.mooduo_pos_base.models import Caixa, _Empresa
from mooduo.orm import Filter, fields

TIPOS_IMPRESSAO = [
    ("nfce", "Cupom NFC-e (DANFE)"),
    ("comprovante", "Comprovante não fiscal"),
    ("abertura", "Abertura de caixa"),
    ("sangria", "Sangria"),
    ("suprimento", "Suprimento"),
    ("fechamento", "Relatório de fechamento"),
    ("cancelamento", "Comprovante de cancelamento"),
    ("relatorio", "Relatório gerencial do turno"),
]
PAPEIS = [("80mm", "Bobina 80 mm"), ("58mm", "Bobina 58 mm"), ("a4", "Folha A4")]
ESTADOS_TERMINAL = [("pendente", "Aguardando vínculo"), ("ativo", "Ativo"), ("bloqueado", "Bloqueado")]
SERIE_MAX = 889          # 890 a 999 a SEFAZ reserva (NF-e avulsa e contingência SCAN)
COOKIE = "mooduo_terminal"
CONTROLE = "pdv.controle_terminal"
_RENOVA_ACESSO_S = 60    # o "último acesso" do computador não vira escrita a cada página
# Só ``transferir_caixa_aberto`` liga: troca o computador de um caixa aberto (o gerente já conferiu e registrou).
_TROCA_COM_CAIXA_ABERTO: contextvars.ContextVar[bool] = contextvars.ContextVar("mooduo_troca_caixa_aberto",
                                                                              default=False)


class Terminal(_Empresa):
    """Computador que opera um caixa. Identificado pelo hash do token que o navegador guarda."""

    _name = "pos.terminal"
    _description = "Computador do PDV"
    _order = "nome"
    _rec_name = "nome"

    nome = fields.Char("Nome", required=True, help="Como o computador aparece na lista. Ex.: PC do balcão.")
    token_hash = fields.Char("Identificação")
    estado = fields.Selection(ESTADOS_TERMINAL, "Situação", required=True, default="pendente")
    navegador = fields.Char("Navegador")
    ultimo_ip = fields.Char("Último endereço")
    ultimo_acesso = fields.Datetime("Último acesso")
    registrado_em = fields.Datetime("Registrado em")
    ativo = fields.Boolean("Ativo", default=True, help="Desmarcado: sai da lista de computadores. O cadastro continua salvo.")
    caixa_ids = fields.One2many("fin.caixa", "terminal_id", "Caixa")


class CaixaImpressora(_Empresa):
    """Impressora de um tipo de impressão do caixa. Sem nome, vale a impressora padrão do computador."""

    _name = "pos.caixa_impressora"
    _description = "Impressora do caixa"
    _order = "tipo"
    _rec_name = "tipo"
    _embedded = True

    caixa_id = fields.Many2one("fin.caixa", "Caixa", required=True)
    tipo = fields.Selection(TIPOS_IMPRESSAO, "Impressão", required=True)
    impressora = fields.Char(
        "Impressora", help="Nome da impressora no Windows. Vazio usa a impressora padrão do computador.")
    papel = fields.Selection(PAPEIS, "Papel", required=True, default="80mm")
    copias = fields.Integer("Cópias", default=1)
    automatico = fields.Boolean("Imprime sozinho", default=True,
                                help="Sai na impressora assim que o documento é gerado, sem pedir confirmação.")


if "numero" not in Caixa._fields:
    Caixa._add_field("numero", fields.Integer(
        "Número do caixa", help="Caixa 1, caixa 2… Vazio, o sistema usa o próximo número livre da empresa."))
    Caixa._add_field("serie_nfce", fields.Integer(
        "Série da NFC-e",
        help="Série própria deste caixa: caixa 1 emite na série 1, caixa 2 na série 2… Cada série tem a sua numeração."))
    Caixa._add_field("nfce_numero_inicial", fields.Integer(
        "Primeiro número da NFC-e", default=1,
        help="A série começa neste número se ainda não tem nota. Use para continuar a numeração de outro sistema."))
    Caixa._add_field("terminal_id", fields.Many2one(
        "pos.terminal", "Computador", check_company=True, domain=[["estado", "!=", "bloqueado"]],
        help="O PDV desse computador abre só este caixa."))
    Caixa._add_field("impressora_ids", fields.One2many(
        "pos.caixa_impressora", "caixa_id", "Impressoras", editable=True))

# Emissão da NFC-e ao finalizar, por caixa. "empresa" segue Configurações › PDV › Emitir NFC-e ao finalizar a venda
# (o padrão, e o valor dos caixas que já existiam); "sim" e "nao" valem só para este caixa. Em qualquer caso a empresa
# precisa estar habilitada para NFC-e. Desligado, a venda fecha sem nota e o cupom mostra o botão Emitir NFC-e.
EMITIR_NFCE = [("empresa", "Como na empresa"), ("sim", "Sim, emite sozinha"), ("nao", "Não, emitir pelo cupom")]
if "emitir_nfce" not in Caixa._fields:
    Caixa._add_field("emitir_nfce", fields.Selection(
        EMITIR_NFCE, "Emitir NFC-e ao finalizar a venda", required=True, default="empresa",
        help="Sim: a nota sai sozinha assim que a venda é paga. Não: a venda fecha sem nota e o operador emite pelo "
             "botão Emitir NFC-e do cupom. Como na empresa: segue Configurações › PDV."))


if "nfce_contingencia_manual" not in Caixa._fields:
    Caixa._add_field("nfce_contingencia_manual", fields.Boolean(
        "Permitir NFC-e em contingência pelo cupom", default=False,
        help="Mostra a ação no cupom de uma venda recente quando o servidor local detectar falha na SEFAZ. "
             "Não altera a emissão automática nem funciona sem acesso ao servidor local."))


# ------------------------------------------------------------------ identificação do computador
def novo_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(str(token or "").encode("utf-8")).hexdigest()


def _nome_do_navegador(user_agent: str) -> str:
    ua = (user_agent or "").lower()
    so = next((n for k, n in (("windows", "Windows"), ("android", "Android"), ("iphone", "iPhone"), ("ipad", "iPad"),
                               ("mac os", "macOS"), ("linux", "Linux")) if k in ua), "computador")
    nav = next((n for k, n in (("edg/", "Edge"), ("opr/", "Opera"), ("firefox", "Firefox"), ("chrome", "Chrome"),
                               ("safari", "Safari")) if k in ua), "navegador")
    return f"{nav} em {so}"


def achar_terminal(env, token: str | None):
    """O terminal da empresa ativa com este token, ou ``None``."""
    if not token or not env.company_id:
        return None
    return env["pos.terminal"].search(Filter.and_(
        Filter.eq("company_id", env.company_id), Filter.eq("token_hash", hash_token(token))), limit=1) or None


def registrar_terminal(env, token: str, user_agent: str = "", ip: str = ""):
    """Cadastra o computador como pendente se este token é novo na empresa (a web não chama: o cadastro sai do botão
    Vincular este computador; fica para testes e rotinas)."""
    agora = clock.now()
    rec = achar_terminal(env, token)
    if rec is None:
        quantos = env["pos.terminal"].search_count(Filter.eq("company_id", env.company_id))
        return env["pos.terminal"].create({
            "company_id": env.company_id, "nome": f"Computador {quantos + 1}", "token_hash": hash_token(token),
            "estado": "pendente", "navegador": _nome_do_navegador(user_agent)[:120], "ultimo_ip": (ip or "")[:60],
            "ultimo_acesso": agora, "registrado_em": agora})
    visto = rec.ultimo_acesso
    if visto is None or (agora - visto).total_seconds() > _RENOVA_ACESSO_S or (ip and ip != rec.ultimo_ip):
        rec.write({"ultimo_acesso": agora, "ultimo_ip": (ip or rec.ultimo_ip or "")[:60],
                   "navegador": _nome_do_navegador(user_agent)[:120] or rec.navegador})
    return rec


def _renovar_acesso(rec, user_agent: str = "", ip: str = "") -> None:
    agora = clock.now()
    visto = rec.ultimo_acesso
    if visto is None or (agora - visto).total_seconds() > _RENOVA_ACESSO_S or (ip and ip != rec.ultimo_ip):
        rec.write({"ultimo_acesso": agora, "ultimo_ip": (ip or rec.ultimo_ip or "")[:60],
                   "navegador": _nome_do_navegador(user_agent)[:120] or rec.navegador})


def reconhecer_terminal(env, token: str | None, user_agent: str = "", ip: str = ""):
    """O computador que já foi vinculado por este token, ou ``None``. Nunca cadastra: visitar o PDV não cria computador."""
    rec = achar_terminal(env, token)
    if rec is not None:
        _renovar_acesso(rec, user_agent, ip)
    return rec


def caixa_do_terminal(env, terminal):
    if terminal is None:
        return None
    return env["fin.caixa"].search(Filter.eq("terminal_id", terminal.id), limit=1) or None


def _sessao_aberta(env, caixa_id):
    return env["fin.sessao_caixa"].search(
        Filter.and_(Filter.eq("caixa_id", caixa_id), Filter.eq("estado", "aberta")), limit=1) or None


def caixa_esta_aberto(env, caixa_id) -> bool:
    return _sessao_aberta(env, caixa_id) is not None


def controle_ligado(env) -> bool:
    """A empresa quer o controle de computador? (configuração; ligada por padrão)."""
    from mooduo.addons.mooduo_settings.models import get_values

    try:
        v = get_values(env, [CONTROLE]).get(CONTROLE)
    except Exception:  # noqa: BLE001 — configuração ainda não carregada: segue o padrão (ligado)
        return True
    return True if v is None else bool(v)


def controle_ativo(env) -> bool:
    """Liga quando a configuração está ligada e algum caixa ativo da empresa já tem computador vinculado."""
    if not env.company_id or not controle_ligado(env):
        return False
    return env["fin.caixa"].search_count(Filter.and_(
        Filter.eq("company_id", env.company_id), Filter.eq("ativo", True), Filter.not_null("terminal_id"))) > 0


def verificar_acesso(env, token: str | None, caixa_id=None) -> str | None:
    """Motivo da recusa (texto para a tela) ou ``None`` se este computador pode operar o caixa."""
    if not controle_ativo(env):
        return None
    terminal = achar_terminal(env, token)
    if terminal is None:
        return ("Este computador ainda não está registrado. Peça a um administrador abrir o cadastro do caixa "
                "(PDV › Caixas) neste computador e clicar em Vincular este computador.")
    if terminal.estado == "bloqueado":
        return "Este computador está bloqueado no PDV. Peça a um administrador."
    meu = caixa_do_terminal(env, terminal)
    if meu is None:
        return ("Este computador não está vinculado a um caixa. Peça a um administrador abrir o cadastro do caixa "
                "(PDV › Caixas) neste computador e clicar em Vincular este computador.")
    if caixa_id is not None and str(caixa_id) != str(meu.id):
        outro = env["fin.caixa"].browse([caixa_id])
        if outro and outro.terminal_id:
            dono = env["pos.terminal"].browse([outro.terminal_id])
            onde = f" Ele é operado em {dono.nome}." if dono else ""
            if _sessao_aberta(env, outro.id):
                onde = f" Ele está aberto em {dono.nome}." if dono else " Ele está aberto em outro computador."
            return f"Este computador opera o {meu.nome}. O {outro.nome} é de outro computador.{onde}"
        return f"Este computador opera o {meu.nome}."
    return None


# ------------------------------------------------------------------ vínculo (só administrador)
def _admin(env, o_que: str) -> None:
    from mooduo.addons.mooduo_core.models import _so_admin

    _so_admin(env, o_que)


def _exigir_sem_sessao(env, caixa, acao: str) -> None:
    if _sessao_aberta(env, caixa.id):
        raise ValueError(f"O {caixa.nome} está aberto. Feche o caixa antes de {acao}.")


def vincular(env, terminal_id, caixa_id):
    """Liga o computador ao caixa. O computador já ligado a outro caixa passa para este (se aquele estiver fechado)."""
    _admin(env, "o computador de cada caixa")
    terminal = env["pos.terminal"].browse([terminal_id])
    caixa = env["fin.caixa"].browse([caixa_id])
    if not terminal or not caixa:
        raise ValueError("Computador ou caixa não encontrado nesta empresa.")
    if terminal.estado == "bloqueado":
        raise ValueError("Este computador está bloqueado. Libere o computador antes de vincular.")
    if caixa.terminal_id == terminal.id:
        return caixa
    antigo = None
    if caixa.terminal_id:
        _exigir_sem_sessao(env, caixa, "trocar o computador dele")
        antigo = env["pos.terminal"].browse([caixa.terminal_id])
    anterior = caixa_do_terminal(env, terminal)
    if anterior is not None and anterior.id != caixa.id:
        _exigir_sem_sessao(env, anterior, "mudar este computador de caixa")
        anterior.write({"terminal_id": None})
    caixa.write({"terminal_id": terminal.id})
    if antigo and antigo.estado == "ativo":                     # o computador que saiu fica esperando um novo vínculo
        antigo.write({"estado": "pendente"})
    if terminal.estado != "ativo":
        terminal.write({"estado": "ativo"})
    return caixa


def _loopback(ip: str | None) -> bool:
    try:
        return ipaddress.ip_address((ip or "").strip()).is_loopback
    except ValueError:
        return False


def impressao_digital(token: str) -> str:
    """Identificador do computador que fica no caixa: início do hash do token (o token em si nunca é guardado)."""
    return hash_token(token)[:32]


def dados_do_computador(token: str, user_agent: str = "", ip: str = "") -> dict:
    """O que o servidor consegue saber de quem está pedindo: o navegador não entrega nome da máquina nem MAC.

    * ``identificador_dispositivo``: impressão digital do token que este navegador guarda (único por computador/perfil);
    * ``ip_local``: o endereço de onde o pedido veio (de um navegador na rede) ou, se o navegador está no próprio
      servidor, o da placa de rede dele;
    * ``nome_computador``: o nome da máquina quando o navegador está no próprio servidor; senão o navegador e o
      sistema (Chrome em Windows). O administrador corrige no cadastro."""
    from mooduo.addons.mooduo_pos_base import identidade

    navegador = _nome_do_navegador(user_agent)
    nome = (socket.gethostname() if (_loopback(ip) or not ip) else "") or navegador
    return {"nome_computador": nome[:60], "ip_local": identidade.ip_local(ip or None),
            "identificador_dispositivo": impressao_digital(token), "navegador": navegador}


def aviso_de_ip(caixa, ip_atual: str | None) -> str | None:
    """Texto de alerta quando o IP de hoje não é o que o caixa guardou. Não bloqueia: quem reconhece é o token."""
    guardado = (caixa.ip_local or "").strip() if caixa is not None else ""
    ip_atual = (ip_atual or "").strip()
    if not guardado or not ip_atual or _loopback(ip_atual) or ip_atual == guardado:
        return None
    return (f"Este computador está com o IP {ip_atual}, e o {caixa.nome} foi vinculado com o IP {guardado}. "
            "Deixe o IP fixo (reserva no roteador ou IP manual no Windows) e, se mudou de vez, use Buscar dados deste computador.")


def registrar_computador(env, token: str | None, user_agent: str = "", ip: str = "", nome: str = "Computador"):
    """Cadastra o computador de quem pede (ou reconhece, se o token já é conhecido). Só por ação explícita do
    administrador: vincular ao caixa ou receber um caixa aberto. Devolve ``(terminal, token)``."""
    token = token or novo_token()
    agora = clock.now()
    navegador = _nome_do_navegador(user_agent)[:120]
    terminal = achar_terminal(env, token)
    if terminal is None:
        terminal = env["pos.terminal"].create({
            "company_id": env.company_id, "nome": (nome or "Computador")[:60], "token_hash": hash_token(token),
            "estado": "pendente", "navegador": navegador, "ultimo_ip": (ip or "")[:60],
            "ultimo_acesso": agora, "registrado_em": agora})
    else:
        vals = {"ultimo_acesso": agora, "ultimo_ip": (ip or terminal.ultimo_ip or "")[:60],
                "navegador": navegador or terminal.navegador}
        if terminal.ativo is False:
            vals["ativo"] = True
        terminal.write(vals)
    return terminal, token


def vincular_este_computador(env, caixa_id, token: str | None, user_agent: str = "", ip: str = ""):
    """Botão do cadastro do caixa: liga o computador de quem clicou a este caixa e guarda os dados dele no caixa.

    O computador é cadastrado aqui, por escolha do administrador, e só aqui. Sem token ainda, cria um e o chamador
    entrega no cookie. Clicar de novo no mesmo computador só atualiza os dados (IP, nome). Clicar noutro computador
    passa o caixa para ele (se o caixa está fechado). Devolve ``(caixa, terminal, token, trocou)``."""
    _admin(env, "o computador de cada caixa")
    caixa = env["fin.caixa"].browse([caixa_id])
    if not caixa:
        raise ValueError("Caixa não encontrado nesta empresa.")
    terminal, token = registrar_computador(env, token, user_agent, ip, f"Computador do {caixa.nome}")
    dados = dados_do_computador(token, user_agent, ip)
    trocou = caixa.terminal_id != terminal.id
    vincular(env, terminal.id, caixa.id)
    caixa = env["fin.caixa"].browse([caixa_id])
    caixa.write({"nome_computador": dados["nome_computador"], "ip_local": dados["ip_local"],
                 "identificador_dispositivo": dados["identificador_dispositivo"]})
    return caixa, terminal, token, trocou


def arquivar_pendentes(env) -> int:
    """Tira da lista os computadores que só visitaram o PDV (aguardando vínculo, sem caixa). Não apaga nada:
    o cadastro continua salvo e o computador volta sozinho se for vinculado de novo."""
    _admin(env, "os computadores do PDV")
    n = 0
    for t in env["pos.terminal"].search(Filter.and_(Filter.eq("estado", "pendente"), Filter.eq("ativo", True)),
                                        limit=1000):
        if caixa_do_terminal(env, t) is None:
            t.write({"ativo": False})
            n += 1
    return n


def desvincular(env, caixa_id):
    _admin(env, "o computador de cada caixa")
    caixa = env["fin.caixa"].browse([caixa_id])
    if not caixa or not caixa.terminal_id:
        raise ValueError("Este caixa não tem computador vinculado.")
    _exigir_sem_sessao(env, caixa, "tirar o computador dele")
    terminal = env["pos.terminal"].browse([caixa.terminal_id])
    caixa.write({"terminal_id": None})
    if terminal and terminal.estado == "ativo":
        terminal.write({"estado": "pendente"})
    return caixa


def bloquear(env, terminal_id):
    _admin(env, "os computadores do PDV")
    terminal = env["pos.terminal"].browse([terminal_id])
    if not terminal:
        raise ValueError("Computador não encontrado nesta empresa.")
    caixa = caixa_do_terminal(env, terminal)
    if caixa is not None:
        _exigir_sem_sessao(env, caixa, "bloquear o computador dele")
        caixa.write({"terminal_id": None})
    terminal.write({"estado": "bloqueado"})
    return terminal


def liberar(env, terminal_id):
    _admin(env, "os computadores do PDV")
    terminal = env["pos.terminal"].browse([terminal_id])
    if not terminal:
        raise ValueError("Computador não encontrado nesta empresa.")
    terminal.write({"estado": "pendente"})
    return terminal


def renomear(env, terminal_id, nome: str):
    _admin(env, "os computadores do PDV")
    nome = (nome or "").strip()
    if not nome:
        raise ValueError("Dê um nome ao computador.")
    terminal = env["pos.terminal"].browse([terminal_id])
    if not terminal:
        raise ValueError("Computador não encontrado nesta empresa.")
    terminal.write({"nome": nome[:60]})
    return terminal


# ------------------------------------------------------------------ caixa órfão (computador perdido com o caixa aberto)
MOTIVO_MIN = 5


def pode_gerenciar_caixas(env) -> bool:
    """Gerente do caixa: administrador da empresa ou do grupo "PDV › Administrador"."""
    from mooduo.addons.mooduo_core.models import is_admin

    if is_admin(env):
        return True
    acesso = getattr(env, "acesso", None)
    try:
        return bool(acesso and acesso.tem_grupo("pdv", "Administrador"))
    except Exception:  # noqa: BLE001 — sem perfil carregado: não é gerente
        return False


def _exigir_gerente(env, o_que: str) -> None:
    if not pode_gerenciar_caixas(env):
        from mooduo.orm import AccessError

        raise AccessError(f"Só o administrador ou o gerente do PDV pode {o_que}.")


def _motivo(motivo) -> str:
    texto = " ".join(str(motivo or "").split())
    if len(texto) < MOTIVO_MIN:
        raise ValueError("Diga o motivo (por exemplo: o computador do caixa quebrou). Ele fica no histórico do caixa.")
    return texto[:500]


def _nome_terminal(env, terminal_id) -> str:
    if not terminal_id:
        return ""
    t = env["pos.terminal"].browse([terminal_id])
    return t.nome if t else ""


def _log_computador(env, sessao, usuario_id, motivo: str, detalhe: dict) -> None:
    env["pos.log"].create({"tipo": "computador", "sessao_id": sessao.id, "usuario_id": usuario_id,
                           "justificativa": motivo, "detalhe": detalhe})


def caixas_abertos_em_outro_computador(env, terminal_atual=None) -> list[dict]:
    """Caixas abertos ligados a um computador que não é este: os que o gerente pode transferir ou fechar daqui."""
    saida = []
    for c in env["fin.caixa"].search(Filter.and_(Filter.eq("ativo", True), Filter.not_null("terminal_id")),
                                     order="codigo, nome", limit=200):
        if terminal_atual is not None and c.terminal_id == terminal_atual.id:
            continue
        s = _sessao_aberta(env, c.id)
        if s is None:
            continue
        t = env["pos.terminal"].browse([c.terminal_id])
        saida.append({"id": str(c.id), "nome": f"{c.codigo} {c.nome}", "sessao_id": str(s.id),
                      "aberta_em": s.aberta_em, "terminal_id": str(c.terminal_id), "computador": t.nome if t else "",
                      "ultimo_acesso": t.ultimo_acesso if t else None})
    return saida


def destinos_para_transferir(env, caixa_id) -> list[dict]:
    """Computadores que podem receber o caixa aberto: não bloqueados e sem outro caixa aberto."""
    saida = []
    for t in env["pos.terminal"].search(Filter.and_(Filter.ne("estado", "bloqueado"), Filter.ne("ativo", False)),
                                        order="nome", limit=500):
        atual = caixa_do_terminal(env, t)
        if atual is not None and str(atual.id) == str(caixa_id):
            continue
        if atual is not None and _sessao_aberta(env, atual.id):
            continue
        saida.append({"id": str(t.id), "nome": t.nome, "caixa": f"{atual.codigo} {atual.nome}" if atual else ""})
    return saida


def transferir_caixa_aberto(env, caixa_id, terminal_id, motivo, usuario_id=None):
    """Passa um caixa ABERTO para outro computador (o dele quebrou, sumiu, travou). O turno continua o mesmo:
    vendas, gaveta e numeração da NFC-e seguem. O computador antigo fica aguardando vínculo e a troca vai para o
    histórico do caixa com o motivo."""
    _exigir_gerente(env, "transferir um caixa aberto para outro computador")
    motivo = _motivo(motivo)
    caixa = env["fin.caixa"].browse([caixa_id])
    terminal = env["pos.terminal"].browse([terminal_id])
    if not caixa or not terminal:
        raise ValueError("Computador ou caixa não encontrado nesta empresa.")
    sessao = _sessao_aberta(env, caixa.id)
    if sessao is None:
        raise ValueError(f"O {caixa.nome} está fechado. Para trocar o computador de um caixa fechado use Vincular.")
    if terminal.estado == "bloqueado":
        raise ValueError(f"{terminal.nome} está bloqueado. Libere o computador antes de passar o caixa para ele.")
    if caixa.terminal_id == terminal.id:
        raise ValueError(f"O {caixa.nome} já está em {terminal.nome}.")
    anterior = caixa_do_terminal(env, terminal)
    if anterior is not None and anterior.id != caixa.id:
        if _sessao_aberta(env, anterior.id):
            raise ValueError(f"{terminal.nome} está com o {anterior.nome} aberto. Feche aquele caixa antes.")
        anterior.write({"terminal_id": None})
    de_id = caixa.terminal_id
    de_nome = _nome_terminal(env, de_id)
    marca = _TROCA_COM_CAIXA_ABERTO.set(True)
    try:
        caixa.write({"terminal_id": terminal.id})
    finally:
        _TROCA_COM_CAIXA_ABERTO.reset(marca)
    if de_id:
        antigo = env["pos.terminal"].browse([de_id])
        if antigo and antigo.estado == "ativo":
            antigo.write({"estado": "pendente"})
    if terminal.estado != "ativo":
        terminal.write({"estado": "ativo"})
    _log_computador(env, sessao, usuario_id, motivo, {
        "acao": "transferir", "de_terminal_id": str(de_id or ""), "de": de_nome,
        "para_terminal_id": str(terminal.id), "para": terminal.nome,
        "anterior_caixa_id": str(anterior.id) if anterior is not None and anterior.id != caixa.id else ""})
    return caixa


def fechar_de_outro_computador(env, sessao_id, contagens: dict, motivo, usuario_id=None) -> list[dict]:
    """Fecha um caixa aberto a partir de qualquer computador (o dele não volta). É o fechamento normal, com a
    conferência por forma; antes fica no histórico quem fechou, de onde e por quê."""
    _exigir_gerente(env, "fechar um caixa a partir de outro computador")
    motivo = _motivo(motivo)
    sessao = env["fin.sessao_caixa"].browse([sessao_id])
    if not sessao:
        raise ValueError("Sessão de caixa não encontrada.")
    from .caixa import (exigir_loja_ativa_no_lab, fechar_sessao, financeiro_em_revisao,
                        validar_fechamento_remoto_no_lab)

    exigir_loja_ativa_no_lab(env, sessao)
    if sessao.estado != "aberta":
        raise ValueError("Este turno já foi fechado.")
    with env.conn.transaction() if financeiro_em_revisao(env) else nullcontext():
        validar_fechamento_remoto_no_lab(env, sessao.id, contagens)
        caixa = env["fin.caixa"].browse([sessao.caixa_id])
        _log_computador(env, sessao, usuario_id, motivo, {
            "acao": "fechar", "terminal_id": str(caixa.terminal_id or "") if caixa else "",
            "computador": _nome_terminal(env, caixa.terminal_id) if caixa else ""})
        return fechar_sessao(env, sessao.id, contagens, usuario_id)


def historico_computador(env, sessao_id) -> list[dict]:
    """O que o gerente fez no turno por outro computador (transferência e fechamento), do mais antigo ao mais novo."""
    saida = []
    for g in env["pos.log"].search(Filter.and_(Filter.eq("sessao_id", sessao_id), Filter.eq("tipo", "computador")),
                                   limit=200):
        d = g.detalhe or {}
        if d.get("acao") == "transferir":
            texto = f"Caixa aberto passado de {d.get('de') or 'outro computador'} para {d.get('para') or '—'}"
        else:
            texto = f"Fechado de outro computador (o caixa estava em {d.get('computador') or 'outro computador'})"
        u = env["core.user"].browse([g.usuario_id]) if g.usuario_id else None
        saida.append({"quando": g.criado_em, "texto": texto, "motivo": g.justificativa or "",
                      "usuario": (u.display_name if u else "") or "—"})
    saida.sort(key=lambda x: str(x["quando"] or ""))
    return saida


# ------------------------------------------------------------------ série e numeração da NFC-e
def serie_do_caixa(env, caixa_id) -> int | None:
    """Série da NFC-e do caixa; ``None`` se o caixa não existe ou ainda não tem série."""
    if not caixa_id:
        return None
    caixa = env["fin.caixa"].browse([caixa_id])
    return int(caixa.serie_nfce) if caixa and caixa.serie_nfce else None


def serie_da_venda(env, venda_id) -> int | None:
    venda = env["pos.venda"].browse([venda_id])
    return serie_do_caixa(env, venda.caixa_id) if venda else None


def numero_inicial_da_serie(env, serie: int) -> int:
    """Primeiro número da série: o que o caixa dono dela configurou (1 se nenhum)."""
    row = env.conn.execute(
        "SELECT nfce_numero_inicial FROM fin_caixa WHERE company_id = %s AND serie_nfce = %s",
        (env.company_id, serie)).fetchone()
    return int(row[0]) if row and row[0] else 1


# ------------------------------------------------------------------ impressoras
def impressoras_do_caixa(env, caixa_id) -> dict[str, dict]:
    """``{tipo: {impressora, papel, copias, automatico}}`` só dos tipos configurados."""
    out = {}
    for i in env["pos.caixa_impressora"].search(Filter.eq("caixa_id", caixa_id), limit=50):
        out[i.tipo] = {"impressora": i.impressora or "", "papel": i.papel or "80mm", "copias": int(i.copias or 1),
                       "automatico": bool(i.automatico)}
    return out


def impressora_para(env, caixa_id, tipo: str) -> dict | None:
    """Como imprimir este tipo no caixa. ``None``: não configurado (usa a impressora padrão do computador)."""
    return impressoras_do_caixa(env, caixa_id).get(tipo)


# ------------------------------------------------------------------ regras de gravação
def _proximo_numero(env, company_id) -> int:
    usados = {r[0] for r in env.conn.execute(
        "SELECT numero FROM fin_caixa WHERE company_id = %s AND numero IS NOT NULL", (company_id,))}
    n = 1
    while n in usados:
        n += 1
    return n


def _serie_livre(env, company_id, preferida: int) -> int:
    usadas = {r[0] for r in env.conn.execute(
        "SELECT serie_nfce FROM fin_caixa WHERE company_id = %s AND serie_nfce IS NOT NULL", (company_id,))}
    s = preferida
    while s in usadas and s < SERIE_MAX:
        s += 1
    return s


def garantir_numeracao(env) -> int:
    """Dá número e série da NFC-e aos caixas da empresa que ainda não têm (criados antes deste cadastro).

    A migration não enxerga essas linhas (o RLS esconde a empresa dela), então a numeração sai aqui, na primeira
    vez que o PDV ou o cadastro abrem. O caixa mais antigo fica com a série da NFC-e que a empresa já usava.
    Devolve quantos caixas numerou."""
    empresa = env.company_id
    ids = [r[0] for r in env.conn.execute(
        "SELECT id FROM fin_caixa WHERE company_id = %s AND numero IS NULL ORDER BY local_created_at, codigo, id",
        (empresa,)).fetchall()]
    if not ids:
        return 0
    from mooduo.addons.mooduo_fiscal_br.faturamento import serie_padrao

    ja_tem_serie = env.conn.execute(
        "SELECT 1 FROM fin_caixa WHERE company_id = %s AND serie_nfce IS NOT NULL LIMIT 1", (empresa,)).fetchone()
    for i, caixa_id in enumerate(ids):
        numero = _proximo_numero(env, empresa)
        if i == 0 and not ja_tem_serie:
            preferida = min(max(int(serie_padrao(env, "nfce") or 1), 1), SERIE_MAX)
        else:
            preferida = min(numero, SERIE_MAX)
        env["fin.caixa"].browse([caixa_id]).write({"numero": numero, "serie_nfce": _serie_livre(env, empresa, preferida)})
    return len(ids)


def _inteiro(vals, campo, rotulo, minimo, maximo, motivo=""):
    if campo not in vals or vals[campo] in (None, ""):
        return
    try:
        n = int(vals[campo])
    except (TypeError, ValueError):
        raise ValueError(f"{rotulo}: use um número inteiro.") from None
    if n < minimo or n > maximo:
        raise ValueError(f"{rotulo}: use um valor de {minimo} a {maximo}.{motivo}")
    vals[campo] = n


def _caixa_terminal_hook(model, vals, rec):
    env = model.env
    cur = dict(rec._records[0]) if rec else {}
    empresa = vals.get("company_id") or cur.get("company_id") or env.company_id
    _inteiro(vals, "numero", "Número do caixa", 1, 999)
    _inteiro(vals, "serie_nfce", "Série da NFC-e", 1, SERIE_MAX, " As séries 890 a 999 são reservadas pela SEFAZ.")
    _inteiro(vals, "nfce_numero_inicial", "Primeiro número da NFC-e", 1, 999_999_999)
    if rec is None:
        if not vals.get("numero"):
            vals["numero"] = _proximo_numero(env, empresa)
        if not vals.get("serie_nfce"):
            vals["serie_nfce"] = _serie_livre(env, empresa, int(vals["numero"]))
    for campo, rotulo in (("numero", "O número"), ("serie_nfce", "A série da NFC-e")):
        if vals.get(campo) and (rec is None or vals[campo] != cur.get(campo)):
            outro = env.conn.execute(
                f"SELECT nome FROM fin_caixa WHERE company_id = %s AND {campo} = %s AND id IS DISTINCT FROM %s",
                (empresa, vals[campo], cur.get("id"))).fetchone()
            if outro:
                raise ValueError(f"{rotulo} {vals[campo]} já é do caixa {outro[0]}. Cada caixa tem o seu.")
    if "terminal_id" in vals and vals["terminal_id"] and (rec is None or str(vals["terminal_id"]) != str(cur.get("terminal_id"))):
        term = env["pos.terminal"].browse([vals["terminal_id"]])
        if not term:
            raise ValueError("O computador não existe nesta empresa.")
        if term.estado == "bloqueado":
            raise ValueError("Este computador está bloqueado. Libere antes de vincular.")
        outro = env.conn.execute(
            "SELECT nome FROM fin_caixa WHERE terminal_id = %s AND id IS DISTINCT FROM %s",
            (term.id, cur.get("id"))).fetchone()
        if outro:
            raise ValueError(f"{term.nome} já opera o caixa {outro[0]}. Um computador opera um caixa só.")
        if rec is not None and cur.get("terminal_id") and not _TROCA_COM_CAIXA_ABERTO.get() \
                and _sessao_aberta(env, cur["id"]):
            raise ValueError(f"O caixa {cur.get('nome')} está aberto. Feche o caixa antes de trocar o computador dele.")
    if rec is not None and vals.get("ativo") is False and cur.get("ativo") and _sessao_aberta(env, cur["id"]):
        raise ValueError(f"O caixa {cur.get('nome')} está aberto. Feche o caixa antes de desativar.")
    if "terminal_id" in vals and not vals["terminal_id"] and rec is not None and cur.get("terminal_id") \
            and _sessao_aberta(env, cur["id"]):
        raise ValueError(f"O caixa {cur.get('nome')} está aberto. Feche o caixa antes de tirar o computador dele.")
    return vals


def _terminal_hook(model, vals, rec):
    if "nome" in vals:
        nome = str(vals["nome"] or "").strip()
        if not nome:
            raise ValueError("Dê um nome ao computador.")
        vals["nome"] = nome[:60]
    if rec is None:
        vals.setdefault("registrado_em", clock.now())
    return vals


def _impressora_hook(model, vals, rec):
    cur = dict(rec._records[0]) if rec else {}
    if "impressora" in vals:
        vals["impressora"] = str(vals["impressora"] or "").strip()[:120] or None
    _inteiro(vals, "copias", "Cópias", 1, 5)
    if rec is None and not vals.get("copias"):
        vals["copias"] = 1
    caixa = vals.get("caixa_id", cur.get("caixa_id"))
    tipo = vals.get("tipo", cur.get("tipo"))
    if caixa and tipo and ("tipo" in vals or "caixa_id" in vals):
        outro = model.env.conn.execute(
            "SELECT 1 FROM pos_caixa_impressora WHERE caixa_id = %s AND tipo = %s AND id IS DISTINCT FROM %s",
            (caixa, tipo, cur.get("id"))).fetchone()
        if outro:
            rotulo = dict(TIPOS_IMPRESSAO).get(tipo, tipo)
            raise ValueError(f"{rotulo} já tem impressora neste caixa. Edite a linha que existe.")
    return vals


Caixa._vals_hooks.append(_caixa_terminal_hook)
Terminal._vals_hooks.append(_terminal_hook)
CaixaImpressora._vals_hooks.append(_impressora_hook)


def _registrar_no_fiscal() -> None:
    """A NFC-e do PDV sai na série do caixa e a série começa no número que o caixa mandou."""
    from mooduo.addons.mooduo_fiscal_br import faturamento

    if hasattr(faturamento, "registrar_serie_pdv"):
        faturamento.registrar_serie_pdv(serie_da_venda, numero_inicial_da_serie)


_registrar_no_fiscal()
