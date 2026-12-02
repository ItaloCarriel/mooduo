"""Termos e documentos para o tutor, com assinatura (simples agora; gov.br quando houver credenciais).

* **Termo**: o modelo, com campos que são preenchidos na emissão: {cliente}, {cpf}, {pet}, {empresa}, {data}.
* **Documento**: o termo emitido para um tutor (e um pet). O texto é gravado como foi emitido, com o hash SHA-256 dele:
  depois de assinado, qualquer alteração no texto aparece na conferência.
* **Assinatura simples**: o tutor abre o link (com um código aleatório), confere o texto, digita nome e CPF e marca "li e concordo".
  Gravamos as evidências: data e hora, IP, navegador e o hash do documento. Isso é a assinatura eletrônica simples (Lei 14.063/2020).
* **Assinatura avançada/qualificada (gov.br)**: fica como provedor separado. Sem credenciais configuradas ela não aparece.
"""

from __future__ import annotations

import hashlib
import re
import secrets
from datetime import timedelta

from mooduo import clock
from mooduo.orm import Model, fields

from ..mooduo_service import models as _servico  # noqa: F401  (o pet e a empresa precisam estar registrados)

VALIDADE_LINK_DIAS = 30
CAMPOS = ("cliente", "cpf", "pet", "empresa", "data", "atendimento")


class _Empresa(Model):
    _company_scoped = True
    company_id = fields.Many2one("core.company", "Empresa", required=True)


class Termo(_Empresa):
    _name = "petshop.termo"
    _description = "Termo ou documento modelo"
    _order = "nome"
    _rec_name = "nome"

    nome = fields.Char("Nome do termo", required=True, help="Ex.: Termo de responsabilidade do banho, autorização de vacina.")
    categoria = fields.Selection([("termo", "Termo"), ("consentimento", "Consentimento"), ("documento", "Documento")],
                                 "Tipo", default="termo")
    texto = fields.Text("Texto", required=True,
                        help="Use {cliente}, {cpf}, {pet}, {empresa} e {data}; eles são preenchidos na emissão.")
    ativo = fields.Boolean("Ativo", default=True)
    padrao = fields.Boolean("Modelo do sistema", default=False,
                            help="Modelo padrão do Mooduo. Pode ser usado e desativado; o texto pode ser ajustado pela empresa.")


class Documento(_Empresa):
    _name = "petshop.documento"
    _description = "Documento emitido ao tutor"
    _order = "criado_em desc, id"
    _rec_name = "nome"

    termo_id = fields.Many2one("petshop.termo", "Termo", check_company=True)
    nome = fields.Char("Documento", required=True)
    parceiro_id = fields.Many2one("core.parceiro", "Tutor", check_company=True)
    ativo_id = fields.Many2one("svc.ativo", "Pet", check_company=True)
    ordem_id = fields.Many2one("svc.ordem", "Atendimento", check_company=True,
                               help="A consulta ou o banho e tosa em que o termo foi emitido (vazio se foi emitido na ficha do pet).")
    texto = fields.Text("Texto emitido", help="O texto como foi emitido. Não muda depois de emitido; quem usa a tela só lê.")
    hash_texto = fields.Char("Hash do texto (SHA-256)")
    codigo = fields.Char("Código do link")
    estado = fields.Selection([("pendente", "Aguardando assinatura"), ("assinado", "Assinado"),
                               ("cancelado", "Cancelado")], "Situação", default="pendente")
    criado_em = fields.Datetime("Emitido em")
    expira_em = fields.Datetime("Link válido até")
    assinado_em = fields.Datetime("Assinado em")
    assinado_nome = fields.Char("Nome de quem assinou")
    assinado_cpf = fields.Char("CPF de quem assinou")
    assinado_ip = fields.Char("IP")
    assinado_agente = fields.Char("Navegador")
    assinatura_hash = fields.Char("Prova da assinatura (SHA-256)")
    metodo = fields.Char("Tipo de assinatura", default="simples")


def _cpf_digitos(texto: str | None) -> str:
    return re.sub(r"\D", "", texto or "")


def _sha(texto: str) -> str:
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


def preencher(texto: str, dados: dict) -> str:
    """Substitui {campo} pelos dados da emissão; campo desconhecido fica como está (não inventa valor)."""
    class _D(dict):
        def __missing__(self, k):
            return "{" + k + "}"

    return texto.format_map(_D({k: v for k, v in dados.items() if v is not None}))


def emitir(env, termo, parceiro=None, pet=None, ordem=None) -> object:
    """Cria o documento para o tutor: texto preenchido, hash, código do link e validade.

    Emitido a partir de um atendimento (``ordem``), o tutor e o pet vêm da OS quando não forem informados."""
    if not termo or not termo.ativo:
        raise ValueError("Escolha um termo ativo.")
    if ordem:
        if not parceiro and ordem.parceiro_id:
            parceiro = env["core.parceiro"].browse([ordem.parceiro_id])
        if not pet and ordem.ativo_id:
            pet = env["svc.ativo"].browse([ordem.ativo_id])
    agora = clock.now()
    empresa = env["core.company"].browse([env.company_id]) if env.company_id else None
    dados = {
        "cliente": (parceiro.nome if parceiro else "") or "",
        "cpf": _cpf_digitos(getattr(parceiro, "cpf_cnpj", "") if parceiro else ""),
        "pet": (pet.nome if pet else "") or "",
        "empresa": (empresa.nome_fantasia or empresa.razao_social) if empresa else "",
        "data": clock.local(agora, env).strftime("%d/%m/%Y"),
        "atendimento": (ordem.nome if ordem else "") or "",
    }
    texto = preencher(termo.texto, dados)
    return env["petshop.documento"].create({
        "termo_id": termo.id, "nome": termo.nome, "parceiro_id": parceiro.id if parceiro else None,
        "ativo_id": pet.id if pet else None, "ordem_id": ordem.id if ordem else None, "texto": texto, "hash_texto": _sha(texto),
        "codigo": secrets.token_urlsafe(18), "estado": "pendente", "criado_em": agora,
        "expira_em": agora + timedelta(days=VALIDADE_LINK_DIAS),
    })


def assinar_simples(env, documento, *, nome: str, cpf: str, ip: str = "", agente: str = "", aceito: bool = False):
    """Assinatura eletrônica simples: o tutor confirma o texto, o nome e o CPF. Grava a prova."""
    doc = env["petshop.documento"].browse([documento.id])
    if not doc:
        raise ValueError("Documento não encontrado.")
    if doc.estado != "pendente":
        raise ValueError("Este documento já foi assinado." if doc.estado == "assinado" else "Este documento não está mais disponível.")
    if doc.expira_em and doc.expira_em < clock.now():
        raise ValueError("O link deste documento expirou. Peça um novo ao atendimento.")
    if not aceito:
        raise ValueError("Marque que leu e concorda com o texto.")
    nome = (nome or "").strip()
    if len(nome) < 5:
        raise ValueError("Digite o nome completo.")
    cpf_d = _cpf_digitos(cpf)
    if len(cpf_d) != 11:
        raise ValueError("CPF precisa ter 11 números.")
    agora = clock.now()
    prova = _sha("|".join([doc.hash_texto or "", nome, cpf_d, agora.isoformat(), ip or "", agente or ""]))
    doc.write({"estado": "assinado", "assinado_em": agora, "assinado_nome": nome, "assinado_cpf": cpf_d,
               "assinado_ip": (ip or "")[:64], "assinado_agente": (agente or "")[:200], "assinatura_hash": prova,
               "metodo": "simples"})
    return env["petshop.documento"].browse([doc.id])


def conferir(doc) -> bool:
    """O texto guardado ainda é o que foi assinado? (detecta alteração depois da emissão)."""
    return bool(doc.texto) and _sha(doc.texto) == (doc.hash_texto or "")


# ----- o documento dentro do pet e do atendimento (abas "Termos e documentos")
def _acrescentar_nas_fichas() -> None:
    """A ficha do pet e a OS ganham a lista dos documentos deles (somente leitura; a emissão é pelo botão da ficha)."""
    from mooduo.orm import registry

    for modelo, campo, ligacao in (("svc.ativo", "documento_ids", "ativo_id"), ("svc.ordem", "documento_ids", "ordem_id")):
        cls = registry.get(modelo)
        if campo not in cls._fields:
            cls._add_field(campo, fields.One2many("petshop.documento", ligacao, "Termos e documentos", editable=False))


_acrescentar_nas_fichas()


# ----- link curto: /t/<codigo>
ALFABETO_CURTO = "abcdefghjkmnpqrstuvwxyz23456789"       # sem 0, o, 1, l e i, que se confundem ao digitar
TAMANHO_CURTO = 10                                        # 31^10 combinações: não dá para adivinhar nem listar


def _novo_codigo_curto() -> str:
    return "".join(secrets.choice(ALFABETO_CURTO) for _ in range(TAMANHO_CURTO))


def codigo_curto(env, documento) -> str:
    """O código curto do documento (cria na primeira vez; documentos antigos também ganham o seu)."""
    conn = env.conn
    achou = conn.execute("SELECT codigo FROM petshop_link_curto WHERE documento_id = %s", (documento.id,)).fetchone()
    if achou:
        return achou[0]
    for _ in range(8):
        conn.execute(
            "INSERT INTO petshop_link_curto (codigo, company_id, documento_id) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
            (_novo_codigo_curto(), env.company_id, documento.id))
        achou = conn.execute("SELECT codigo FROM petshop_link_curto WHERE documento_id = %s", (documento.id,)).fetchone()
        if achou:
            return achou[0]
    raise RuntimeError("Não foi possível gerar o link curto.")


def achar_por_codigo_curto(conn, codigo: str):
    """(empresa, documento) do código curto, ou None. Roda sem empresa: a tabela do link não tem RLS."""
    codigo = (codigo or "").strip().lower()
    if not (6 <= len(codigo) <= 16) or any(c not in ALFABETO_CURTO for c in codigo):
        return None
    row = conn.execute("SELECT company_id, documento_id FROM petshop_link_curto WHERE codigo = %s", (codigo,)).fetchone()
    return (row[0], row[1]) if row else None


def endereco_publico(env, base: str = "") -> tuple[str, bool]:
    """Endereço base dos links: o configurado em Configurações › Serviços ("Endereço público do sistema") ou, na falta,
    o endereço em que a tela foi aberta. O segundo valor diz se é o configurado (só ele serve para o tutor fora da loja)."""
    from ..mooduo_settings.models import endereco_publico

    try:
        from ..mooduo_service import envio as EV

        cfg = (EV._cfg(env, "url_publica") or "").strip()
    except Exception:  # noqa: BLE001
        cfg = ""
    if cfg:
        if "://" not in cfg:
            cfg = "https://" + cfg
        return cfg.rstrip("/"), True
    return endereco_publico(env, base=base)          # Configurações › Geral, MOODUO_URL_PUBLICA ou o endereço da tela


def link_do_tutor(env, documento, base: str = "") -> dict:
    """O link curto do documento: caminho, endereço completo e se o endereço é o público configurado."""
    caminho = "/t/" + codigo_curto(env, documento)
    raiz, publico = endereco_publico(env, base)
    return {"caminho": caminho, "url": raiz + caminho, "publico": publico}


# ----- WhatsApp e e-mail
def telefone_whatsapp(parceiro) -> tuple[str, str]:
    """(número com 55 para o wa.me, aviso). Número vazio quando o tutor não tem telefone utilizável."""
    bruto = re.sub(r"\D", "", (getattr(parceiro, "telefone", "") or "")) if parceiro else ""
    bruto = bruto.lstrip("0")
    if bruto.startswith("55") and len(bruto) in (12, 13):
        local = bruto[2:]
    elif len(bruto) in (10, 11):
        local = bruto
    else:
        return "", ("O tutor não tem telefone cadastrado." if not bruto else
                    "O telefone do tutor está incompleto. Confira o cadastro (DDD + número).")
    aviso = ""
    if len(local) == 10 and local[2] in "2345":
        aviso = "O telefone do tutor parece fixo, e o WhatsApp só funciona em celular. Confira o cadastro."
    return "55" + local, aviso


def mensagem_tutor(env, documento, link: str) -> dict:
    """Texto pronto (pt-BR) para o WhatsApp e para o e-mail: tutor, pet, termo e o link."""
    parceiro = env["core.parceiro"].browse([documento.parceiro_id]) if documento.parceiro_id else None
    pet = env["svc.ativo"].browse([documento.ativo_id]) if documento.ativo_id else None
    empresa = env["core.company"].browse([env.company_id]) if env.company_id else None
    nome_tutor = ((parceiro.nome if parceiro else "") or "").strip()
    primeiro = nome_tutor.split()[0] if nome_tutor else ""
    nome_pet = ((pet.nome if pet else "") or "").strip()
    loja = ((empresa.nome_fantasia or empresa.razao_social) if empresa else "") or ""
    termo = documento.nome or "documento"
    do_pet = f" do(a) {nome_pet}" if nome_pet else ""
    ola = f"Olá, {primeiro}!" if primeiro else "Olá!"
    de = f" Aqui é da {loja}." if loja else ""
    whatsapp = (f"{ola}{de} Segue o documento \"{termo}\"{do_pet} para você ler e assinar pelo celular: {link}\n"
                "Se tiver qualquer dúvida, é só responder esta mensagem.")
    assunto = f"{termo}{(' - ' + nome_pet) if nome_pet else ''}: para assinar"
    linhas = [ola, ""]
    if loja:
        linhas += [f"Aqui é da {loja}.", ""]
    linhas += [f"Enviamos o documento \"{termo}\"{do_pet} para você ler e assinar. É rápido e dá para fazer pelo celular:", "",
               link, "", "Se tiver qualquer dúvida, é só responder este e-mail."]
    if loja:
        linhas += ["", loja]
    corpo = "\n".join(linhas) + "\n"
    return {"whatsapp": whatsapp, "assunto": assunto, "corpo": corpo, "tutor": nome_tutor,
            "email": ((getattr(parceiro, "email", "") or "").strip() if parceiro else "")}


def url_whatsapp(telefone: str, texto: str) -> str:
    from urllib.parse import quote

    return f"https://wa.me/{telefone}?text={quote(texto)}" if telefone else ""


def url_mailto(email: str, assunto: str, corpo: str) -> str:
    from urllib.parse import quote

    return f"mailto:{quote(email)}?subject={quote(assunto)}&body={quote(corpo)}" if email and "@" in email else ""


def email_direto_ligado(env) -> bool:
    """Há SMTP configurado e ligado (Configurações › Serviços › Envio automático por e-mail)?"""
    try:
        from ..mooduo_service import envio as EV

        return "email" in EV.canais_ligados(env)
    except Exception:  # noqa: BLE001
        return False


def enviar_por_email(env, documento, base: str = "", *, smtp_cls=None) -> str:
    """Envia o link ao e-mail do tutor pelo SMTP da empresa. Devolve o e-mail de destino. ValueError se não der."""
    from ..mooduo_service import envio as EV

    if documento.estado != "pendente":
        raise ValueError("Só dá para enviar o documento que ainda está aguardando assinatura.")
    if not email_direto_ligado(env):
        raise ValueError("O envio direto por e-mail não está configurado. Use o botão que abre o seu programa de e-mail.")
    link = link_do_tutor(env, documento, base)
    if not link["publico"]:
        raise ValueError("Informe o endereço público do sistema em Configurações › Serviços para enviar o link por e-mail.")
    msg = mensagem_tutor(env, documento, link["url"])
    if not msg["email"] or "@" not in msg["email"]:
        raise ValueError("O tutor não tem e-mail cadastrado.")
    try:
        EV.enviar_email(EV._config_email(env), msg["email"], msg["assunto"], msg["corpo"], smtp_cls=smtp_cls)
    except EV.EnvioErro as exc:
        raise ValueError(str(exc)) from None
    return msg["email"]


# ----- assinatura gov.br: provedor separado; sem credenciais, não há assinatura por ele
class GovBrNaoConfigurado(RuntimeError):
    pass


def assinatura_govbr_disponivel(env) -> bool:
    """Liga só quando as credenciais do gov.br estão configuradas (Configurações › Pet shop). Hoje: não."""
    return False


def assinar_govbr(env, documento, **_kw):
    if not assinatura_govbr_disponivel(env):
        raise GovBrNaoConfigurado("A assinatura gov.br ainda não está configurada nesta empresa.")
    raise GovBrNaoConfigurado("Integração gov.br ainda não implementada.")
