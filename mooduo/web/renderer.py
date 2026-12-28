"""Renderizador genérico das visões (form, list, kanban, search) e leitura do POST.

A arquitetura vem de ``mooduo.views.resolve`` (base + herança). Os templates
``_arch.html`` percorrem os elementos; aqui ficam os ajudantes que eles chamam:
metadados dos campos, valores formatados, opções de many2one e as expressões
``invisible``/``readonly``/``required`` (avaliadas no avaliador seguro).
"""

from __future__ import annotations

import base64
import binascii
import datetime as dt
import json
import logging
import os
import uuid
import xml.etree.ElementTree as ET
from decimal import Decimal, InvalidOperation
from typing import Any

from ..orm import Filter, fields as F
from ..orm.safe_api import parse_domain
from ..orm.safe_eval import _PLAIN, SandboxError, safe_eval

log = logging.getLogger("mooduo.web.renderer")

SYNC_FIELDS = {"sync_status", "version", "local_updated_at", "cloud_synced_at", "hlc", "local_created_at"}

# Cor da etiqueta de uma seleção (widget badge / many2many_tags num campo de situação).
_BADGE_TONE = {
    "rascunho": "wait", "pendente": "wait", "aberta": "wait", "aberto": "wait",
    "confirmado": "info", "confirmada": "info",
    "faturado": "ok", "faturada": "ok", "pago": "ok", "paga": "ok", "lancado": "ok",
    "autorizada": "ok", "concluido": "ok", "concluida": "ok",
    "cancelado": "err", "cancelada": "err", "denegada": "err", "erro": "err",
    # situações das listas de escrituração, MDF-e/CT-e, comanda e agenda
    "validando": "wait", "gerado": "ok", "invalido": "err",
    "emitido": "ok", "emitida": "ok", "encerrada": "muted",
    "fechada": "ok", "agendado": "info", "chegou": "wait", "faltou": "err",
    # bens e contratos de locação
    "disponivel": "ok", "locado": "info", "manutencao": "wait",
    "assinado": "info", "em_andamento": "info", "encerrado": "muted",
    # fila de e-mails
    "fila": "wait", "enviando": "info", "enviado": "ok",
}


def _form_list(form, key) -> list:
    """Todos os valores de um campo repetido (várias etiquetas com o mesmo name)."""
    getlist = getattr(form, "getlist", None)
    if callable(getlist):
        return [x for x in getlist(key) if x not in (None, "")]
    v = form.get(key)
    if isinstance(v, list):
        return [x for x in v if x not in (None, "")]
    return [v] if v not in (None, "") else []


def _id_ok(v) -> bool:
    """Id de relação que o banco aceita. Valor digitado à toa não entra no browse."""
    if isinstance(v, uuid.UUID):
        return True
    if v in (None, "", []):
        return False
    try:
        uuid.UUID(str(v))
    except (ValueError, TypeError, AttributeError):
        return False
    return True


def brl(v) -> str:
    try:
        d = Decimal(str(v or 0)).quantize(Decimal("0.01"))
    except InvalidOperation:
        return str(v)
    s = f"{d:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {s}"


def parse_money(s) -> Decimal | None:
    s = (s or "").strip().replace("R$", "").replace(" ", "")
    if not s:
        return None
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        d = Decimal(s)
    except InvalidOperation:
        raise ValueError("Valor inválido: use números, como 12,50.") from None
    if d < 0:
        raise ValueError("O valor não pode ser negativo.")
    return d.quantize(Decimal("0.01"))


# Data e hora digitadas na tela e guardadas como "hora de parede" (10:00 digitado = 10:00 guardado, sem conversão de fuso):
# a agenda do Serviços. Os demais Datetime são instantes reais (UTC no banco) e aparecem no fuso da empresa.
HORA_DE_PAREDE = {("svc.agendamento", "inicio"), ("svc.agendamento", "fim")}


def fmt_datetime(modelo: str, campo: str, v) -> str:
    """Data e hora para leitura: agenda como foi digitada; o resto no fuso da empresa (Configurações › Geral)."""
    if isinstance(v, dt.datetime) and (modelo, campo) in HORA_DE_PAREDE:
        return v.strftime("%d/%m/%Y %H:%M")
    from .app import fmt_dt

    return fmt_dt(v)


def fmt_input(f, v) -> str:
    """Valor de um campo como texto para um <input> (pt-BR)."""
    if v is None:
        return ""
    if isinstance(f, F.Monetary) or (isinstance(f, F.Numeric) and (f.name or "").startswith("preco")):
        return brl(v)[3:]
    if isinstance(f, F.Numeric):
        txt = format(Decimal(str(v)), "f")
        if "." in txt:
            txt = txt.rstrip("0").rstrip(".")
        return txt.replace(".", ",")
    if isinstance(f, F.Datetime) and isinstance(v, dt.datetime):
        return v.strftime("%Y-%m-%dT%H:%M")
    if isinstance(f, F.Date) and isinstance(v, dt.date):
        return v.isoformat()
    if isinstance(f, F.Float):
        return f"{v:g}".replace(".", ",")
    return str(v)


def parse_input(f, raw):
    """Texto do formulário → valor do campo (mesmas regras do formulário principal)."""
    if isinstance(f, F.Boolean):
        return bool(raw)
    raw = raw.strip() if isinstance(raw, str) else raw
    if raw in (None, ""):
        return None
    if isinstance(f, F.Monetary) or (isinstance(f, F.Numeric) and (f.name or "").startswith("preco")):
        return parse_money(raw)
    if isinstance(f, F.Many2one):
        try:
            return uuid.UUID(raw)
        except ValueError:
            raise ValueError(f"{f.string}: escolha uma opção da lista.") from None
    if isinstance(f, (F.Float, F.Numeric)):
        raw = raw.replace(".", "").replace(",", ".") if "," in raw else raw
        return f.convert(raw)
    if isinstance(f, (F.Integer, F.Date, F.Datetime, F.Selection)):
        return f.convert(raw)
    return raw


def nested_fields(root: ET.Element) -> set:
    """Elementos <field> que são colunas de uma grade (não são campos do modelo principal)."""
    out = set()
    for fel in root.iter("field"):
        for sub in fel:
            if sub.tag == "list":
                out.update(x for x in sub.iter() if x is not sub)
    return out


def _plain_names(values: dict) -> dict:
    out = {}
    for k, v in values.items():
        if isinstance(k, str) and not k.startswith("_") and isinstance(v, _PLAIN):
            out[k] = v
    out.setdefault("id", values.get("id"))
    return out


def eval_attr(el: ET.Element, attr: str, values: dict) -> bool:
    v = el.get(attr)
    if v is None or v in ("0", "False", ""):
        return False
    if v in ("1", "True"):
        return True
    try:
        return bool(safe_eval(v, _plain_names(values), max_steps=2000))
    except SandboxError:
        return False


# --------------------------------------------------------------------------- grupos (quem vê cada elemento)
# Como o ``groups=`` do Odoo: o elemento só existe para quem é do grupo. Vale em form, lista, kanban e busca, e
# o campo que sai da tela também não é gravado pelo formulário (o valor do banco fica como está).
#   groups="base.group_system" (ou "admin"): só administradores;
#   groups="base.group_no_one" (ou "dev"): só no modo desenvolvedor (a baratinha), para campos técnicos;
#   groups="mooduo_financeiro.group_contabilidade" (ou "contabil"): só o grupo de acesso Financeiro › Contabilidade
#   (e o administrador), para a parte contábil: contas contábeis, diário e a aba Contabilizações.
# Vários grupos separados por vírgula: basta ser de um deles.
GRUPOS_ADMIN = frozenset({"admin", "base.group_system", "base.group_erp_manager"})
GRUPOS_DEV = frozenset({"dev", "base.group_no_one"})
GRUPOS_CONTABIL = frozenset({"contabil", "mooduo_financeiro.group_contabilidade"})
# groups="comissao": quem grava a comissão (salão e barbearia: administrador ou gerente; nos outros ramos, todos).
# groups="sem_comissao": o contrário, para mostrar o mesmo campo só para leitura a quem não grava.
GRUPO_COMISSAO, GRUPO_SEM_COMISSAO = "comissao", "sem_comissao"


def _e_contabil(env) -> bool:
    from ..addons.mooduo_settings.acesso_padrao import GRUPO_CONTABILIDADE

    try:
        return bool(env.acesso.tem_grupo(*GRUPO_CONTABILIDADE))
    except Exception:  # noqa: BLE001 — sem a conferência de acesso (banco antigo): a tela fica como era
        log.warning("grupo contábil não conferido", exc_info=True)
        return True


def _pode_comissao(env) -> bool:
    try:
        from ..addons.mooduo_service.acesso import pode_mexer_comissao

        return bool(pode_mexer_comissao(env))
    except Exception:  # noqa: BLE001 — sem o módulo Serviços: a tela fica como era
        return True


def perfil_do_env(env) -> dict:
    """{"admin", "dev", "contabil", "comissao"} de quem usa a tela. Sem usuário (sistema, testes): vê tudo."""
    cache = getattr(env, "_perfil_visao", None)
    if cache is not None:
        return cache
    if getattr(env, "user_id", None) is None:
        perfil = {"admin": True, "dev": True, "contabil": True, "comissao": True}
    else:
        r = env.conn.execute("SELECT is_admin, is_developer AND developer_mode FROM core_user WHERE id = %s",
                             (env.user_id,)).fetchone()
        admin = bool(r and r[0])
        perfil = {"admin": admin, "dev": bool(r and r[1]), "contabil": admin or _e_contabil(env),
                  "comissao": admin or _pode_comissao(env)}
    try:
        env._perfil_visao = perfil
    except AttributeError:          # env sem atributos livres: só não guarda
        pass
    return perfil


def tem_grupos(spec: str | None, perfil: dict) -> bool:
    nomes = [t.strip() for t in (spec or "").split(",") if t.strip()]
    if not nomes:
        return True
    return any((n in GRUPOS_ADMIN and perfil.get("admin")) or (n in GRUPOS_DEV and perfil.get("dev"))
               or (n in GRUPOS_CONTABIL and perfil.get("contabil"))
               or (n == GRUPO_COMISSAO and perfil.get("comissao", True))
               or (n == GRUPO_SEM_COMISSAO and not perfil.get("comissao", True)) for n in nomes)


def podar_grupos(root: ET.Element, perfil: dict) -> ET.Element:
    """Tira da arquitetura os elementos cujo ``groups`` a pessoa não tem (no lugar; ``resolve`` devolve uma cópia nova)."""
    for pai in list(root.iter()):
        for filho in list(pai):
            if isinstance(filho.tag, str) and filho.get("groups") and not tem_grupos(filho.get("groups"), perfil):
                pai.remove(filho)
    return root


# Widgets que só dizem "de qual empresa é". Quem trabalha com uma empresa só não precisa da coluna.
WIDGETS_EMPRESA = frozenset({"company_label", "company_tag"})


def filtro_empresa(f, comodel_cls, company_id, env):
    """Campo com check_company: só oferece o que a gravação aceita (compartilhado ou da empresa do registro).

    Vendo várias empresas no seletor do topo, a lista trazia cadastros das outras e o salvar recusava com
    "registro de outra empresa" (log de 18/11). Igual ao domínio de check_company do Odoo."""
    if not getattr(f, "check_company", False) or "company_id" not in comodel_cls._fields:
        return Filter.TRUE
    cid = company_id or getattr(env, "company_id", None)
    if not cid:
        return Filter.TRUE
    return Filter.or_(Filter.is_null("company_id"), Filter.eq("company_id", cid))


class FieldMeta(dict):
    __getattr__ = dict.get


def field_meta(cls, name: str) -> FieldMeta:
    f = cls._fields.get(name)
    if f is None:
        return FieldMeta(name=name, string=name, ttype="char", missing=True)
    return FieldMeta(name=name, string=f.string, ttype=f.ttype, readonly=f.readonly, required=f.required,
                     help=f.help, selection=getattr(f, "selection", None), comodel=getattr(f, "comodel", None),
                     company_dependent=f.company_dependent, computed=f.compute is not None, column=f.column)


# Cadastros que um ramo de serviços não oferece nas listas de escolha dos formulários: (modelo, ramo) → função
# (env) → filtro. Ex.: no pet shop o tipo de atendimento não oferece "Oficina" nem "Assistência técnica".
DOMINIO_OPCOES_RAMO: dict[tuple[str, str], object] = {}


def dominio_do_ramo(env, modelo: str):
    """Filtro extra para as opções de um campo que aponta para ``modelo``, conforme o ramo da empresa (ou TRUE)."""
    from .. import views as _V

    ramo = _V.ramo_do_env(env)
    fn = DOMINIO_OPCOES_RAMO.get((modelo, ramo)) if ramo else None
    return fn(env) if fn else Filter.TRUE


def aplicar_opcoes(selection, spec: str | None, atual=None) -> list:
    """Rótulos das opções de um campo de lista de opções, como a visão do ramo pede.

    ``opcoes="peca:Produto;garantia:"``: ``chave:Rótulo`` troca o rótulo; ``chave:`` (sem rótulo) tira a opção da
    tela, menos quando é o valor que o registro já tem (o dado antigo não some). As demais opções ficam como estão."""
    if not selection or not spec:
        return list(selection or [])
    novos: dict[str, str] = {}
    for par in spec.split(";"):
        chave, _, rotulo = par.partition(":")
        if chave.strip():
            novos[chave.strip()] = rotulo.strip()
    out = []
    for k, rotulo in selection:
        if k in novos:
            if not novos[k] and k != atual:
                continue
            out.append((k, novos[k] or rotulo))
        else:
            out.append((k, rotulo))
    return out


def meta_da_visao(meta: FieldMeta, el, atual=None) -> FieldMeta:
    """Ajustes que a própria visão faz no campo: ``dica`` (texto de ajuda) e ``opcoes`` (rótulos da lista de opções)."""
    if el is None:
        return meta
    out = FieldMeta(meta)
    if el.get("dica") is not None:
        out["help"] = el.get("dica")
    if el.get("opcoes") and meta.get("selection"):
        out["selection"] = aplicar_opcoes(meta["selection"], el.get("opcoes"), atual)
    return out


def image_type(data: bytes) -> str | None:
    """Tipo pela assinatura do arquivo (não pelo nome): PNG, JPEG, WEBP ou GIF."""
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    return None


def _rubrica_do_canvas(rotulo: str, data_uri: str) -> bytes:
    """Desenho da rubrica vindo do canvas: só PNG em data URI, até 2 MB."""
    prefixo = "data:image/png;base64,"
    if not data_uri.startswith(prefixo):
        raise ValueError(f"{rotulo}: desenho inválido. Desenhe de novo no quadro.")
    try:
        dados = base64.b64decode(data_uri[len(prefixo):], validate=True)
    except (binascii.Error, ValueError):
        raise ValueError(f"{rotulo}: desenho inválido. Desenhe de novo no quadro.") from None
    if image_type(dados) != "image/png":
        raise ValueError(f"{rotulo}: desenho inválido. Desenhe de novo no quadro.")
    if len(dados) > 2 * 1024 * 1024:
        raise ValueError(f"{rotulo}: desenho grande demais (máximo 2 MB).")
    return dados


def _documento_em_revisao(env, modelo):
    # O renderizador recebe registros completos para cálculos internos.
    # Antes de dereferenciar opções/rótulos/grades, aplicar a fronteira
    # temporária de documentos, inclusive se o helper já tem cache.
    if os.getenv("MOODUO_ACESSO_OPERACIONAL_LAB") != "1":
        return False
    from ..orm.custo_entrada_lab import MODELOS_FINANCEIROS_RESTRITOS
    from ..orm.operacoes import modo_lab

    return modelo in MODELOS_FINANCEIROS_RESTRITOS and modo_lab(env.conn)


def nome_empresa_curto(rec) -> str:
    """Rótulo de empresa na ficha de usuário, sem documento; preserva o nome cadastrado."""
    return (rec.nome_fantasia or "").strip() or (rec.razao_social or "").strip()


class ViewHelper:
    """Base comum de form/list/kanban."""

    def __init__(self, env, cls, *, names: dict, active_company: str):
        self.env, self.cls, self.names, self.active_company = env, cls, names, active_company
        self._opts: dict[str, list] = {}
        self._labels: dict[tuple, str] = {}

    def badge_tone(self, value) -> str:
        """Tom da etiqueta: ok, info, wait, err ou muted."""
        return _BADGE_TONE.get(str(value or ""), "muted")

    def f(self, name: str) -> FieldMeta:
        m = field_meta(self.cls, name)
        over = getattr(self, "_over", None)
        if over and name in over:
            return meta_da_visao(m, over[name], (getattr(self, "values", None) or {}).get(name))
        return m

    def company_label(self, row: dict | None) -> str:
        if not row or not row.get("id"):
            return self.active_company
        if row.get("shared") or ("shared" in self.cls._fields and row.get("company_id") is None):
            return "Todas as empresas"
        return self.names.get(row.get("company_id"), "Compartilhado com você")

    def options(self, name: str) -> list[tuple]:
        if _documento_em_revisao(self.env, self.cls._fields[name].comodel):
            return []
        if name not in self._opts:
            f = self.cls._fields[name]
            if f.comodel not in self.env:
                self._opts[name] = []
                return []
            co = self.env[f.comodel]
            extra = Filter.TRUE
            if getattr(f, "domain", None):
                extra = parse_domain(f.domain, self.env, type(co))
            act = co._active_field
            if "deleted_at" not in co._fields and isinstance(co._fields.get(act), F.Boolean):
                base = Filter.eq(act, True)  # arquivados não aparecem para escolher
            else:
                base = Filter.TRUE
            emp = filtro_empresa(f, type(co), (getattr(self, "values", None) or {}).get("company_id"), self.env)
            extra = Filter.and_(extra, dominio_do_ramo(self.env, f.comodel))
            recs = co.search(Filter.and_(base, extra, emp), limit=300)
            opts = [(r.id, self._ref_display(f.comodel, r)) for r in recs]
            cur = (getattr(self, "values", None) or {}).get(name)
            for rid in (cur if isinstance(cur, list) else [cur] if cur else []):
                if rid not in {o[0] for o in opts}:
                    opts.append((rid, self.ref_label(f.comodel, rid) + " (arquivado)"))
            self._opts[name] = opts
        return self._opts[name]

    def options_grouped(self, name: str, group_field: str) -> list[tuple[str, list[tuple]]]:
        """Opções do many2many_checkboxes agrupadas por um campo texto do cadastro
        (ex.: grupos de acesso por aplicativo, como a aba de direitos do Odoo).
        Devolve [(título do grupo, [(id, rótulo), ...]), ...] ordenado por grupo e,
        dentro dele, por ``nivel`` quando o cadastro tem esse campo."""
        if _documento_em_revisao(self.env, self.cls._fields[name].comodel):
            return []
        opts = self.options(name)
        f = self.cls._fields[name]
        if f.comodel not in self.env or group_field not in self.env[f.comodel]._fields:
            return [("", opts)] if opts else []
        recs = {r.id: r for r in self.env[f.comodel].browse([rid for rid, _ in opts])}
        grupos: dict[str, list[tuple]] = {}
        for rid, lbl in opts:
            rec = recs.get(rid)
            chave = (getattr(rec, group_field, None) or "").strip() if rec else ""
            titulo = chave.replace("_", " ").strip().capitalize() or "Outros"
            nivel = getattr(rec, "nivel", 0) if rec else 0
            grupos.setdefault(titulo, []).append((nivel if isinstance(nivel, int) else 0, lbl, rid))
        return [(titulo, [(rid, lbl) for _, lbl, rid in sorted(itens, key=lambda x: (x[0], x[1].lower()))])
                for titulo, itens in sorted(grupos.items(), key=lambda kv: kv[0].lower())]

    def _ref_display(self, comodel: str, rec) -> str:
        if comodel == "core.company" and getattr(self.cls, "_name", None) == "core.user":
            return nome_empresa_curto(rec)
        return rec.display_name

    def ref_label(self, comodel: str, rid) -> str:
        if not _id_ok(rid):
            return ""
        if _documento_em_revisao(self.env, comodel):
            return "(em revisão)"
        key = (comodel, rid)
        if key not in self._labels:
            if comodel not in self.env:
                # cadastro sem modelo registrado (ex.: core.company_group, só tabela): mostra vazio em vez de 500
                # (log de 21/11 em Configurações › Empresas)
                self._labels[key] = ""
                return ""
            rec = self.env[comodel].browse([rid])
            self._labels[key] = self._ref_display(comodel, rec) if rec else "(sem acesso)"
        return self._labels[key]

    def ref_cor(self, comodel: str, rid) -> int | None:
        """Índice de cor da etiqueta (0–11, como no Odoo), quando o cadastro tem o campo ``cor``."""
        if not _id_ok(rid):
            return None
        if _documento_em_revisao(self.env, comodel):
            return None
        f = self.env[comodel]._fields.get("cor") if comodel in self.env else None
        if f is None or not isinstance(f, F.Integer):
            return None
        rec = self.env[comodel].browse([rid])
        return rec.cor if rec else None

    def tag_pairs(self, row: dict | None, name: str, limit: int = 12) -> tuple[list[tuple], int]:
        """(id, rótulo, cor) das etiquetas de um many2many, e quantas ficaram de fora. Cor é None sem campo cor."""
        f = self.cls._fields.get(name)
        ids = (row or {}).get(name)
        if f is None or not isinstance(f, F.Many2many) or not isinstance(ids, list) or not ids:
            return [], 0
        shown = ids[:limit]
        return [(i, self.ref_label(f.comodel, i), self.ref_cor(f.comodel, i)) for i in shown], len(ids) - len(shown)

    def display(self, row: dict, name: str, widget: str | None = None) -> str:
        """Texto para leitura (lista, kanban, campo somente leitura)."""
        f = self.cls._fields.get(name)
        v = (row or {}).get(name)
        if f is None:
            return ""
        if widget == "company_label" or widget == "company_tag":
            return self.company_label(row)
        if widget == "document" and v:
            from ..addons.mooduo_core.models import format_doc

            return format_doc(v)
        if v is None or v == "" or v == []:
            return ""
        if isinstance(f, F.Boolean):
            return "Sim" if v else "Não"
        if isinstance(f, F.Monetary) or (isinstance(f, F.Numeric) and name.startswith("preco")):
            return brl(v)
        if isinstance(f, F.Float):
            return f"{v:.2f}".replace(".", ",")
        if isinstance(f, F.Numeric):
            txt = fmt_input(f, v)
            if name.startswith("margem"):  # margem com 2 casas na leitura (o campo guarda mais)
                txt = f"{Decimal(str(v)):.2f}".replace(".", ",")
            return txt + (" %" if name.endswith("percentual") or "percentual_" in name or name.startswith("margem")
                          or name.endswith("_aliquota") or name.startswith("aliquota") else "")
        if isinstance(f, F.Selection):
            over = getattr(self, "_over", None)
            if over and name in over and over[name].get("opcoes"):
                return dict(aplicar_opcoes(f.selection, over[name].get("opcoes"), v)).get(v, v)
            return dict(f.selection).get(v, v)
        if isinstance(f, F.Many2one):
            return self.ref_label(f.comodel, v)
        if isinstance(f, (F.One2many, F.Many2many)):
            return ", ".join(self.ref_label(f.comodel, x) for x in v[:20])
        if isinstance(f, F.Datetime) and isinstance(v, dt.datetime):
            return fmt_datetime(self.cls._name, name, v)
        if isinstance(f, F.Date) and isinstance(v, dt.date):
            return v.strftime("%d/%m/%Y")
        if isinstance(f, F.Binary):
            return f"arquivo ({len(bytes(v)) // 1024 + 1} KB)"
        return str(v)


class FormHelper(ViewHelper):
    def __init__(self, env, cls, root: ET.Element, *, row: dict | None, submitted: dict | None, names: dict,
                 active_company: str, tab: str | None = None, error: str | None = None):
        super().__init__(env, cls, names=names, active_company=active_company)
        self.root, self.row, self.submitted = root, row or {}, submitted
        self.is_new = not self.row.get("id")
        self.tab, self.error = tab, error
        self.extra: dict = {}  # dados de widgets próprios de um módulo (ex.: a ficha da nota em mooduo_dfe)
        self.values = dict(self.row)
        self.multipart = any(isinstance(cls._fields.get(el.get("name")), F.Binary) for el in root.iter("field"))
        dentro = nested_fields(root)
        self._over = {el.get("name"): el for el in root.iter("field")
                      if el not in dentro and el.get("name") and (el.get("opcoes") or el.get("dica") is not None)}

    # expressões
    def hidden(self, el) -> bool:
        return eval_attr(el, "invisible", self.values)

    def padrao_imagem(self, name: str):
        """Imagem que aparece quando o registro não tem foto (ex.: avatar do pet por espécie). None: não há."""
        fn = getattr(self.cls, "_imagem_padrao", None)
        return fn(name, self.values) if fn else None

    def readonly(self, el) -> bool:
        if el.get("widget") == "share_toggle":
            return eval_attr(el, "readonly", self.values)
        f = self.cls._fields.get(el.get("name"))
        if f is None or f.readonly or el.get("widget") in ("company_label", "cloud_state"):
            return True
        if isinstance(f, F.One2many) and not (f.editable and el.find("list") is not None):
            return True
        if el.get("name") in SYNC_FIELDS:
            return True
        return eval_attr(el, "readonly", self.values)

    def required(self, el) -> bool:
        f = self.cls._fields.get(el.get("name"))
        return bool(f and f.required and not f.readonly) or eval_attr(el, "required", self.values)

    def subgroups(self, el) -> bool:
        return any(c.tag == "group" for c in el)

    def pages(self, nb) -> list:
        return [p for p in nb if p.tag == "page" and not self.hidden(p)]

    def active_page(self, nb) -> str:
        pages = self.pages(nb)
        keys = [p.get("name") or f"p{i}" for i, p in enumerate(pages)]
        return self.tab if self.tab in keys else (keys[0] if keys else "")

    def page_key(self, nb, page) -> str:
        pages = self.pages(nb)
        return page.get("name") or f"p{pages.index(page)}"

    def raw(self, name: str):
        return self.values.get(name)

    def atual(self, name: str):
        """Valor que a tela está mostrando: o que foi enviado, ou o que está gravado."""
        if self.submitted is not None and name in self.submitted:
            v = self.submitted[name]
            if isinstance(v, list):
                v = v[0] if v else None
            if isinstance(v, str):
                v = v.strip()
            return v or None
        return self.values.get(name) or None

    def cidades(self, uf_field: str) -> list[tuple]:
        """Cidades só da UF escolhida no formulário. Sem estado, a lista fica vazia."""
        cache = self.__dict__.setdefault("_cidades", {})
        uf = str(self.atual(uf_field) or "")
        if uf not in cache:
            from mooduo.addons.mooduo_clientes.localidades import cidades_da_uf

            cache[uf] = cidades_da_uf(self.env, uf)
        return cache[uf]

    def rel_ids(self, name: str) -> list:
        """Ids marcados no many2one/many2many: o que foi enviado, ou o que está gravado."""
        if self.submitted is not None and name in self.submitted:
            v = self.submitted[name]
        else:
            v = self.values.get(name)
        seq = v if isinstance(v, list) else ([v] if v else [])
        return [x for x in seq if _id_ok(x)]

    def rel_pairs(self, name: str) -> list[tuple]:
        """(id, rótulo) dos registros já escolhidos. A busca em si vai pelo /api/relacao."""
        cache = self.__dict__.setdefault("_rel_pairs", {})
        if name not in cache:
            f = self.cls._fields[name]
            cache[name] = [(i, self.ref_label(f.comodel, i), self.ref_cor(f.comodel, i)) for i in self.rel_ids(name)]
        return cache[name]

    def rel_meta(self, model: str) -> dict:
        """Se o campo pode criar na hora e qual é o endereço do cadastro novo."""
        cache = self.__dict__.setdefault("_rel_meta", {})
        if model not in cache:
            from mooduo.web.records import meta_relacao

            cache[model] = meta_relacao(model)
        return cache[model]

    def input(self, name: str) -> str:
        """Valor para o atributo value do campo editável."""
        if self.submitted is not None and name in self.submitted:
            v = self.submitted[name]
            return v if isinstance(v, str) else ""
        return fmt_input(self.cls._fields.get(name), self.values.get(name))

    def checked(self, name: str) -> bool:
        if self.submitted is not None:
            return bool(self.submitted.get(name))
        return bool(self.values.get(name))

    def selected(self, name: str, value) -> bool:
        if self.submitted is not None and name in self.submitted:
            s = self.submitted[name]
            return str(value) in (s if isinstance(s, list) else [s])
        v = self.values.get(name)
        if isinstance(v, list):
            return value in v
        return v is not None and str(v) == str(value)

    # grades (one2many editável)
    def grid(self, el) -> "GridHelper":
        name = el.get("name")
        cache = self.__dict__.setdefault("_grids", {})
        if name not in cache:
            cache[name] = GridHelper(self, el)
        return cache[name]

    def is_grid(self, el) -> bool:
        f = self.cls._fields.get(el.get("name"))
        return isinstance(f, F.One2many) and el.find("list") is not None

    def collapsed(self, el) -> bool:
        """Bloco recolhível: abre sozinho quando já tem algum valor preenchido ou houve erro."""
        if el.get("collapsed") not in ("1", "True"):
            return False
        for fe in el.iter("field"):
            n = fe.get("name")
            if self.submitted is not None and self.error:
                return False
            v = self.values.get(n)
            f = self.cls._fields.get(n)
            if v not in (None, "", [], False) and not (isinstance(f, F.Numeric) and not v):
                return False
        return True

    # POST
    def editable_fields(self) -> list[ET.Element]:
        out, seen = [], set()

        def walk(el, hidden=False):
            for c in el:
                h = hidden or self.hidden(c)
                if c.tag == "field" and not h and not self.readonly(c) and c.get("name") not in seen:
                    seen.add(c.get("name"))
                    out.append(c)
                if c.tag != "field":
                    walk(c, h)
        walk(self.root)
        return out

    def atributos_defs(self) -> list:
        """Atributos do tipo escolhido (campo com widget svc_atributos); o modelo diz como achá-los."""
        fn = getattr(self.cls, "atributos_defs", None)
        return fn(self.env, self.values) if fn else []

    def atributo_valor(self, chave: str):
        if self.submitted is not None and ("attr__" + chave) in self.submitted:
            return self.submitted["attr__" + chave]
        return (self.values.get("atributos") or {}).get(chave)

    def parse(self, form, files: dict | None = None) -> dict:
        vals: dict[str, Any] = {}
        for el in self.editable_fields():
            name = el.get("name")
            f = self.cls._fields[name]
            widget = el.get("widget")
            if widget == "svc_atributos":
                vals[name] = {k[6:]: v for k, v in form.items() if k.startswith("attr__") and v not in ("", None)}
                continue
            if widget == "share_toggle":
                vals["shared"] = bool(form.get("shared"))
                continue
            if isinstance(f, F.One2many):
                cmds = self.grid(el).commands(form)
                if cmds:
                    vals[name] = cmds
                continue
            if isinstance(f, F.Boolean):
                vals[name] = bool(form.get(name))
            elif isinstance(f, F.Many2many):
                vals[name] = [uuid.UUID(x) for x in form.getlist(name) if x]
            elif isinstance(f, F.Binary):
                up = (files or {}).get(name)
                if widget == "assinatura_rubrica":
                    # rubrica: desenho do canvas (data URI PNG) ganha do arquivo importado;
                    # sem desenho nem arquivo, a caixa "remover" apaga a rubrica atual
                    desenho = (form.get(name + "_desenho") or "").strip()
                    if desenho:
                        vals[name] = _rubrica_do_canvas(f.string, desenho)
                    elif up:
                        if image_type(up) not in ("image/png", "image/jpeg", "image/webp"):
                            raise ValueError(f"{f.string}: importe uma imagem PNG, JPG ou WEBP.")
                        if len(up) > 2 * 1024 * 1024:
                            raise ValueError(f"{f.string}: imagem grande demais (máximo 2 MB).")
                        vals[name] = up
                    elif form.get(name + "_remover"):
                        vals[name] = None
                elif up:
                    if widget == "image":
                        if not image_type(up):
                            raise ValueError(f"{f.string}: envie uma imagem PNG, JPG, WEBP ou GIF.")
                        if len(up) > 2 * 1024 * 1024:
                            raise ValueError(f"{f.string}: imagem grande demais (máximo 2 MB).")
                    vals[name] = up
            else:
                raw = form.get(name)
                raw = raw.strip() if isinstance(raw, str) else raw
                if raw in (None, ""):
                    padrao = getattr(f, "default", None)
                    # select com valor padrão (ex.: farmaco = nenhum, atividade na EFD = 1) nunca fica vazio: a coluna é
                    # NOT NULL e o formulário parcial (ou o select que a tela não mostrou) gravaria NULL
                    vals[name] = padrao if isinstance(f, F.Selection) and padrao not in (None, "") and not callable(padrao) else None
                elif isinstance(f, F.Monetary) or (isinstance(f, F.Numeric) and name.startswith("preco")):
                    vals[name] = parse_money(raw)
                elif isinstance(f, F.Many2one):
                    try:
                        vals[name] = uuid.UUID(raw)
                    except ValueError:
                        raise ValueError(f"{f.string}: escolha uma opção da lista.") from None
                elif isinstance(f, (F.Integer, F.Float, F.Numeric, F.Date, F.Datetime, F.Selection)):
                    vals[name] = parse_input(f, raw)
                else:
                    vals[name] = raw
        return vals


class GridHelper:
    """Grade editável de um campo one2many: linhas, colunas e leitura do POST.

    Nomes dos inputs: ``{campo}.{n}.{coluna}``, ``{campo}.{n}.id`` (linha existente)
    e ``{campo}.{n}.__del`` (marcar para remover). Linhas novas vêm de um <template>.
    """

    def __init__(self, R: FormHelper, el: ET.Element):
        self.R, self.el = R, el
        self.name = el.get("name")
        self.field = R.cls._fields[self.name]
        self.child = registry_get(self.field.comodel)
        lst = el.find("list")
        self.columns = [c for c in lst if c.tag == "field" and c.get("name") in self.child._fields
                        and c.get("name") != self.field.inverse]
        self.readonly = R.readonly(el)
        self._lines = None
        self._opts: dict[str, list] = {}

    @property
    def editable_columns(self):
        """Colunas que o usuário edita: as marcadas readonly="1" na visão só mostram o valor."""
        return [c for c in self.columns if c.get("readonly") not in ("1", "True")]

    def label(self, c) -> str:
        return c.get("string") or self.child._fields[c.get("name")].string

    def col_label(self, name: str) -> str:
        for c in self.columns:
            if c.get("name") == name:
                return self.label(c)
        return name

    def meta(self, c) -> FieldMeta:
        return meta_da_visao(field_meta(self.child, c.get("name")), c)

    def options(self, c) -> list[tuple]:
        n = c.get("name")
        if _documento_em_revisao(self.R.env, self.child._fields[n].comodel):
            return []
        if n not in self._opts:
            f = self.child._fields[n]
            co = self.R.env[f.comodel]
            emp = filtro_empresa(f, type(co), (getattr(self.R, "values", None) or {}).get("company_id"), self.R.env)
            self._opts[n] = [(r.id, r.display_name) for r in co.search(emp, limit=300)]
        return self._opts[n]

    def db_options(self, c) -> list[tuple]:
        """Opções de um campo de texto que escolhe numa tabela: options_from="modelo" option_value="campo"
        option_filter="campo:1,2" (ex.: CFOP, pelo código). Sem o modelo instalado, a lista vem vazia."""
        if _documento_em_revisao(self.R.env, c.get("options_from")):
            return []
        key = "db:" + c.get("name")
        if key not in self._opts:
            campo = c.get("option_value") or "codigo"
            out: list[tuple] = []
            try:
                cond = Filter.TRUE
                filtro = c.get("option_filter")
                if filtro and ":" in filtro:
                    f, vs = filtro.split(":", 1)
                    cond = Filter.in_(f, vs.split(","))
                for r in self.R.env[c.get("options_from")].search(cond, order=campo, limit=3000):
                    row = r._records[0]
                    desc = (row.get("descricao") or "").strip()
                    out.append((row[campo], f"{row[campo]} — {desc[:90]}" if desc else str(row[campo])))
            except Exception:  # noqa: BLE001 — módulo da tabela não instalado: o campo fica sem lista
                out = []
            self._opts[key] = out
        return self._opts[key]

    def rel_pairs(self, c, row) -> list[tuple]:
        """(id, rótulo) do many2many desta célula: o que foi enviado ou o que está gravado."""
        if not row:
            return []
        f = self.child._fields[c.get("name")]
        ids = (row.get("values") or {}).get(c.get("name"))
        if not isinstance(ids, list):
            raw = (row.get("raw") or {}).get(c.get("name"))
            ids = raw if isinstance(raw, list) else ([ids] if ids else [])
        return [(i, self.R.ref_label(f.comodel, i), self.R.ref_cor(f.comodel, i)) for i in ids if _id_ok(i)]

    def lines(self) -> list[dict]:
        if _documento_em_revisao(self.R.env, self.field.comodel):
            return []
        if self._lines is None:
            ids = self.R.values.get(self.name) or []
            recs = self.R.env[self.field.comodel].browse(ids) if ids else []
            self._lines = [dict(r._records[0]) for r in recs] if recs else []
            where = self.el.get("where")
            if where and "=" in where:
                campo, valor = where.split("=", 1)
                self._lines = [ln for ln in self._lines if str(ln.get(campo) or "") == valor]
        return self._lines

    def rows(self) -> list[dict]:
        """Linhas para desenhar: as enviadas (se o POST falhou) ou as gravadas."""
        sub = self.R.submitted
        if sub is not None:
            out = []
            for i in self._indexes(sub):
                p = f"{self.name}.{i}."
                vals = {}
                for c in self.columns:
                    cn = c.get("name")
                    if isinstance(self.child._fields[cn], F.Many2many):
                        vals[cn] = [str(x) for x in _form_list(sub, p + cn)]
                    else:
                        vals[cn] = sub.get(p + cn, "")
                out.append({"idx": i, "id": sub.get(p + "id") or "", "deleted": bool(sub.get(p + "__del")),
                            "values": vals})
            return out
        out = []
        for i, ln in enumerate(self.lines()):
            vals = {}
            for c in self.columns:
                f = self.child._fields[c.get("name")]
                v = ln.get(c.get("name"))
                if isinstance(f, F.Many2many):
                    vals[c.get("name")] = [str(x) for x in (v or [])]
                elif isinstance(f, F.Boolean):
                    vals[c.get("name")] = v
                else:
                    vals[c.get("name")] = str(v) if isinstance(f, F.Many2one) and v else fmt_input(f, v)
            out.append({"idx": i, "id": str(ln["id"]), "deleted": False, "values": vals, "raw": ln})
        return out

    def display(self, c, row) -> str:
        f = self.child._fields[c.get("name")]
        v = row["values"].get(c.get("name"))
        if isinstance(f, F.Boolean):
            return "Sim" if v else "Não"
        if isinstance(f, F.Selection):
            if c.get("opcoes"):
                return dict(aplicar_opcoes(f.selection, c.get("opcoes"), v)).get(v, v or "")
            return dict(f.selection).get(v, v or "")
        if isinstance(f, F.Many2one):
            return self.R.ref_label(f.comodel, v) if v else ""
        if isinstance(f, F.Many2many):
            ids = v if isinstance(v, list) else []
            return ", ".join(self.R.ref_label(f.comodel, x) for x in ids[:20])
        if isinstance(f, F.Monetary) and v not in (None, ""):
            return "R$ " + str(v)
        if c.get("widget") == "percent" and v not in (None, ""):          # 2 → "2,00 %"
            try:
                return f"{float(str(v).replace(',', '.')):.2f}".replace(".", ",") + " %"
            except ValueError:
                return str(v)
        if isinstance(f, F.Date) and v:
            try:
                return dt.date.fromisoformat(str(v)).strftime("%d/%m/%Y")
            except ValueError:
                return str(v)
        if isinstance(f, F.Datetime) and v:                    # linha do tempo, mensagens, anexos: no fuso da empresa
            bruto = (row.get("raw") or {}).get(c.get("name"))
            if isinstance(bruto, dt.datetime):
                return fmt_datetime(self.child._name, c.get("name"), bruto)
        return v or ""

    def next_index(self) -> int:
        rows = self.rows()
        return (max(r["idx"] for r in rows) + 1) if rows else 0

    def _indexes(self, form) -> list[int]:
        pre = self.name + "."
        idx = set()
        for k in form.keys():
            if k.startswith(pre):
                part = k[len(pre):].split(".", 1)[0]
                if part.isdigit():
                    idx.add(int(part))
        return sorted(idx)

    def commands(self, form) -> list:
        """Só o que mudou: ("create", vals), ("update", id, vals), ("delete", id)."""
        current = {str(ln["id"]): ln for ln in self.lines()}
        cmds: list = []
        n = 0
        for i in self._indexes(form):
            p = f"{self.name}.{i}."
            rid = (form.get(p + "id") or "").strip()
            if form.get(p + "__del"):
                if rid:
                    if rid not in current:
                        raise ValueError(f"{self.field.string}: linha não encontrada. Recarregue a página.")
                    cmds.append(("delete", rid))
                continue
            vals = {}
            for c in self.editable_columns:
                cn = c.get("name")
                f = self.child._fields[cn]
                if isinstance(f, F.Many2many):
                    ids = []
                    for raw in _form_list(form, p + cn):
                        if not _id_ok(raw):
                            raise ValueError(f"{self.label(c)}: escolha uma opção da lista.")
                        ids.append(uuid.UUID(str(raw)))
                    vals[cn] = ids
                else:
                    vals[cn] = parse_input(f, form.get(p + cn))
            if rid and form.get(p + "__link") and rid not in current:      # escolheu um registro que já existe
                cmds.append(("link", rid, {k: v for k, v in vals.items() if v is not None}))
                continue
            if not rid and all(v in (None, False, "", []) for v in vals.values()):
                continue  # linha nova deixada em branco
            n += 1
            for c in self.editable_columns:
                f = self.child._fields[c.get("name")]
                if f.required and vals.get(c.get("name")) in (None, "", []):
                    raise ValueError(f"{self.field.string}, linha {n}: preencha {self.label(c)}.")
            if not rid:
                cmds.append(("create", {k: v for k, v in vals.items() if v is not None}))
                continue
            if rid not in current:
                raise ValueError(f"{self.field.string}: linha não encontrada. Recarregue a página.")
            old = current[rid]
            diff = {k: v for k, v in vals.items() if not _same_value(old.get(k), v)}
            if diff:
                cmds.append(("update", rid, diff))
        return cmds


def _same_value(old, new) -> bool:
    if isinstance(old, list) or isinstance(new, list):
        def norm(v):
            return sorted(str(x) for x in v) if isinstance(v, list) else []
        return norm(old) == norm(new)
    if isinstance(old, Decimal) or isinstance(new, Decimal):
        try:
            return Decimal(str(old if old is not None else 0)) == Decimal(str(new if new is not None else 0)) \
                and (old is None) == (new is None)
        except InvalidOperation:
            return False
    return (old if old not in ("", None) else None) == (new if new not in ("", None) else None)


def registry_get(model: str):
    from ..orm import registry

    return registry.get(model)


class ListHelper(ViewHelper):
    parents: set = set()
    depth: dict = {}  # nível de cada registro na árvore (empresas: matriz › filiais)
    ocultar: set = set()  # colunas escondidas nesta abertura (ex.: "tipo" na lista já filtrada por um tipo só)

    def uma_empresa(self) -> bool:
        """A pessoa só tem acesso a uma empresa e o modelo não é compartilhável entre empresas: "Empresa" na lista
        e no cartão não diz nada a ela. Em produto e parceiro (compartilháveis) a coluna fica."""
        return len(self.names or {}) <= 1 and not getattr(self.cls, "_company_shareable", False)

    def columns(self, root: ET.Element) -> list[ET.Element]:
        mono = self.uma_empresa()
        return [c for c in root if c.tag == "field" and c.get("invisible") not in ("1", "True")
                and c.get("name") not in self.ocultar
                and not (mono and c.get("widget") in WIDGETS_EMPRESA)]

    def soma(self, el, recs) -> str:
        """Rodapé da lista: soma da coluna marcada com sum="1" sobre as linhas mostradas."""
        nome = el.get("name")
        total = sum((Decimal(str(r._records[0].get(nome) or 0)) for r in recs), Decimal("0"))
        f = self.cls._fields.get(nome)
        return brl(total) if isinstance(f, F.Monetary) else fmt_input(f, total)

    def label(self, el) -> str:
        return el.get("string") or self.f(el.get("name")).string

    def is_num(self, el) -> bool:
        f = self.cls._fields.get(el.get("name"))
        return isinstance(f, (F.Integer, F.Float, F.Numeric)) or el.get("widget") == "price_uom"

    def card(self, root: ET.Element) -> list[ET.Element]:
        t = root.find("./templates/t")
        base = t if t is not None else root
        if self.uma_empresa():
            for foot in base.iter("footer"):
                for c in list(foot):
                    if c.get("widget") in WIDGETS_EMPRESA:
                        foot.remove(c)
            return [c for c in base if c.get("widget") not in WIDGETS_EMPRESA]
        return [c for c in base]

    def has_avatar(self, root) -> bool:
        return any(c.get("widget") == "avatar" for c in self.card(root))

    def rel_base(self, comodel: str) -> str:
        """Endereço do cadastro do many2one (vazio se o modelo não tem tela própria)."""
        from mooduo.web.records import meta_relacao

        novo = meta_relacao(comodel).get("novo") or ""
        return novo.replace("/novo", "") if novo else ""


# --------------------------------------------------------------------------- busca
class SearchSpec:
    """Filtros e agrupamentos declarados na visão <search>."""

    def __init__(self, root: ET.Element, cls):
        self.cls = cls
        self.placeholder = root.get("string") or "Buscar…"
        self.text_fields: list[tuple[str, bool]] = []
        self.campos: list[tuple[str, str, bool]] = []       # (campo, rótulo, só dígitos): as opções "Buscar <campo> para: x"
        self.filters: dict[str, tuple[str, str, Any]] = {}
        self.groups: dict[str, str] = {}
        self.padroes: list[str] = []                         # filtros marcados default="1": ligados ao abrir a lista
        gi = 0
        for el in root:
            if el.tag == "field" and el.get("name") in cls._fields and cls._fields[el.get("name")].column:
                self.text_fields.append((el.get("name"), el.get("digits") == "1"))
                self.campos.append((el.get("name"), el.get("string") or cls._fields[el.get("name")].string or el.get("name"),
                                    el.get("digits") == "1"))
            elif el.tag == "separator":
                gi += 1
            elif el.tag == "filter" and el.get("name"):
                if el.get("group_by"):
                    self.groups[el.get("group_by")] = el.get("string") or el.get("name")
                else:
                    self.filters[el.get("name")] = (f"g{gi}", el.get("string") or el.get("name"),
                                                    json.loads(el.get("domain") or "[]"))
                    if el.get("default") in ("1", "true"):
                        self.padroes.append(el.get("name"))
            elif el.tag == "group":
                for g in el:
                    if g.tag == "filter" and g.get("group_by"):
                        self.groups[g.get("group_by")] = g.get("string") or g.get("group_by")

    def sem_empresa(self) -> None:
        """Com uma empresa só, agrupar por empresa não separa nada. "Desta empresa"/"Compartilhados" ficam:
        registros sem empresa (compartilhados) continuam aparecendo para quem tem uma empresa só."""
        self.groups.pop("empresa", None)

    def text_domain(self, q: str):
        if not q or not self.text_fields:
            return None
        digits = "".join(ch for ch in q if ch.isdigit())
        conds = [Filter.ilike(n, (digits or q) if dig else q) for n, dig in self.text_fields]
        return Filter.or_(*conds) if len(conds) > 1 else conds[0]

    def filter_domain(self, env, selected: list[str]):
        groups: dict[str, list] = {}
        for key in selected:
            if key in self.filters:
                g, _label, dom = self.filters[key]
                groups.setdefault(g, []).append(parse_domain(dom, env, self.cls))
        nodes = [Filter.or_(*items) if len(items) > 1 else items[0] for items in groups.values()]
        return Filter.and_(*nodes) if nodes else Filter.TRUE
