"""Configurações do Mooduo — padrão ``res.config.settings`` do Odoo 19, recriado.

* **Definições** ficam com cada módulo, em ``settings.yaml`` (seções → grupos →
  configurações). O registro junta todas, inclusive de módulos ainda não
  instalados (aparecem como "Em breve", só leitura).
* **Valores** ficam em ``settings_value`` (modelo ``settings.value``):
  ``company_id`` preenchido = vale para aquela empresa; ``NULL`` = global.
  RLS igual à dos cadastros; toda alteração passa pelo ORM e gera evento na
  outbox (configuração é cadastro: depois a nuvem vence, com auditoria).
* Só usuário administrador (``core_user.is_admin``) altera; ler é livre.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass, field
import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import yaml

from mooduo.addons.mooduo_core.models import Company, ancestors, is_admin  # noqa: F401  (is_admin reexportado)
from mooduo.modules.manifest import ManifestError, load_manifests
from mooduo.orm import AccessError, Filter, Model, computed, fields

from . import pagamento as _pg
from . import sequencia as _seq

SETTINGS_FILE = "settings.yaml"
TYPES = {"bool", "int", "str", "select", "money", "conta", "secret"}
# Campo "secret" (token, senha, chave de API): a tela nunca recebe o valor de volta. Vazio ao salvar mantém o que está
# gravado (``MANTER``); a opção "limpar" manda ``LIMPAR`` e apaga.
LIMPAR = "__limpar__"


class _Manter:
    """Marca de "não mexer no valor gravado" (campo secreto deixado em branco)."""

    def __repr__(self) -> str:
        return "MANTER"

    def __bool__(self) -> bool:
        return False


MANTER = _Manter()
SCOPES = {"global", "company"}
_CHAVES_URL = {"geral.url_publica", "email.url_publica", "restaurante.url_publica", "servicos.url_publica", "sync.cloud_url", "servicos.wa_url"}
_CHAVES_EMAIL = {"restaurante.pix_email", "restaurante.dmuch_usuario"}
MAX_PER_GROUP = 5  # regra de usabilidade: no máximo 5 campos por bloco visível


# ---------------------------------------------------------------------------
# Registro de definições
# ---------------------------------------------------------------------------
@dataclass
class SettingDef:
    key: str
    label: str
    type: str
    scope: str
    help: str = ""
    default: Any = None
    default_from: str | None = None   # atributo de mooduo.config.settings usado como padrão
    options: list[tuple[str, str]] = field(default_factory=list)
    tipos: list[str] = field(default_factory=list)   # tipo "conta": tipos de conta contábil que a lista mostra
    min: int | None = None
    max: int | None = None
    max_length: int | None = None
    placeholder: str = ""
    module: str = ""
    section: str = ""

    def default_value(self):
        if self.default_from:
            from mooduo.config import settings as cfg

            v = getattr(cfg, self.default_from)
            if self.type == "int" and v is not None:  # nunca mostrar um padrão que a própria tela recusaria
                v = max(self.min, v) if self.min is not None else v
                v = min(self.max, v) if self.max is not None else v
            return v
        if self.type == "money" and self.default is not None:
            return str(Decimal(str(self.default)).quantize(Decimal("0.01")))
        return self.default

    def parse(self, raw: Any) -> Any:
        """Converte o valor vindo da tela; erro com mensagem que diz o que fazer."""
        t = self.type
        if t == "bool":
            return raw not in (None, "", "0", "false", False, "off")
        s = "" if raw is None else str(raw).strip()
        if t == "secret":
            if raw is MANTER or s == "":
                return MANTER
            if s == LIMPAR:
                return None
            if self.max_length and len(s) > self.max_length:
                raise ValueError(f"{self.label}: use no máximo {self.max_length} caracteres.")
            return s
        if t == "int":
            try:
                v = int(s)
            except ValueError:
                raise ValueError(f"{self.label}: use um número inteiro, por exemplo {self.default_value() or 1}.") from None
            if self.min is not None and v < self.min or self.max is not None and v > self.max:
                raise ValueError(f"{self.label}: use um número entre {self.min} e {self.max}.")
            return v
        if t == "money":
            s2 = s.replace("R$", "").replace(" ", "")
            if "," in s2:
                s2 = s2.replace(".", "").replace(",", ".")
            try:
                v = Decimal(s2 or "0").quantize(Decimal("0.01"), ROUND_HALF_UP)
            except InvalidOperation:
                raise ValueError(f"{self.label}: use um valor como 200,00.") from None
            if v < 0:
                raise ValueError(f"{self.label}: o valor não pode ser negativo.")
            return str(v)
        if t == "conta":
            if not s:
                return None
            try:
                import uuid as _uuid

                return str(_uuid.UUID(s))
            except ValueError:
                raise ValueError(f"{self.label}: escolha uma conta da lista.") from None
        if t == "select":
            if s not in {o[0] for o in self.options}:
                raise ValueError(f"{self.label}: escolha uma das opções da lista.")
            return s
        if self.max_length and len(s) > self.max_length:
            raise ValueError(f"{self.label}: use no máximo {self.max_length} caracteres.")
        if s:
            self._conferir_formato(s)
        return s or None

    def _conferir_formato(self, s: str) -> None:
        """Texto com formato conhecido (endereço da internet, e-mail, alíquota, código): recusa o que claramente não é."""
        k = self.key
        if k in _CHAVES_URL and not re.fullmatch(r"https?://[^\s/]+(/\S*)?", s):
            raise ValueError(f"{self.label}: informe o endereço completo, começando com https:// (ex.: https://erp.minhaloja.com.br).")
        if k in _CHAVES_EMAIL and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", s):
            raise ValueError(f"{self.label}: use um e-mail no formato nome@empresa.com.br.")
        if k == "fiscal.nfse_ctribnac" and not re.fullmatch(r"\d{6}", re.sub(r"\D", "", s)):
            raise ValueError(f"{self.label}: o código tem 6 números (ex.: 010101).")
        if k == "fiscal.nfse_aliquota_iss":
            try:
                v = Decimal(s.replace("%", "").replace(" ", "").replace(",", "."))
            except InvalidOperation:
                raise ValueError(f"{self.label}: use um percentual como 2,5.") from None
            if not 0 <= v <= 100:
                raise ValueError(f"{self.label}: use um percentual entre 0 e 100.")
        if k == "acesso.google_empresa_id" and not re.fullmatch(
                r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", s):
            raise ValueError(f"{self.label}: informe o UUID da empresa (ex.: 123e4567-e89b-12d3-a456-426614174000) "
                             "ou deixe em branco.")
        if k == "acesso.google_dominios":
            dominios = [d.strip().lower().lstrip("@") for d in s.split(",") if d.strip()]
            if not dominios or any(not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", d) for d in dominios):
                raise ValueError(f"{self.label}: use domínios separados por vírgula, como empresa.com.br.")


@dataclass
class GroupDef:
    key: str
    label: str
    settings: list[SettingDef]


@dataclass
class SectionDef:
    key: str
    label: str
    icon: str
    order: int
    module: str
    groups: list[GroupDef]
    installed: bool = False


def _parse_file(path: Path, module: str) -> list[SectionDef]:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    out = []
    for s in data.get("sections") or []:
        groups = []
        for g in s.get("groups") or []:
            sets = []
            for d in g.get("settings") or []:
                missing = [k for k in ("key", "label", "type", "scope") if k not in d]
                if missing:
                    raise ManifestError(f"{path}: configuração sem {', '.join(missing)}")
                if d["type"] not in TYPES:
                    raise ManifestError(f"{path}: tipo inválido {d['type']!r} em {d['key']}")
                if d["scope"] not in SCOPES:
                    raise ManifestError(f"{path}: escopo inválido {d['scope']!r} em {d['key']}")
                if d["type"] == "select" and not d.get("options"):
                    raise ManifestError(f"{path}: {d['key']} é uma lista sem opções")
                opts = [(str(o[0]), str(o[1])) for o in d.get("options") or []]
                known = {k: v for k, v in d.items() if k in SettingDef.__dataclass_fields__ and k != "options"}
                sets.append(SettingDef(**known, options=opts, module=module, section=s["key"]))
            if len(sets) > MAX_PER_GROUP:
                raise ManifestError(f"{path}: o grupo {g['key']!r} tem {len(sets)} configurações; "
                                    f"o máximo é {MAX_PER_GROUP} por bloco")
            groups.append(GroupDef(key=g["key"], label=g["label"], settings=sets))
        out.append(SectionDef(key=s["key"], label=s["label"], icon=s.get("icon", s["key"]),
                              order=int(s.get("order", 100)), module=module, groups=groups))
    return out


def load_registry(addons_path: Path, installed: set[str] | None = None) -> list[SectionDef]:
    """Junta as seções de todos os módulos (ordenadas) e valida chaves únicas."""
    sections: list[SectionDef] = []
    seen: dict[str, str] = {}
    for name, m in sorted(load_manifests(addons_path).items()):
        f = (m.path or Path(".")) / SETTINGS_FILE
        if not f.is_file():
            continue
        for sec in _parse_file(f, name):
            sec.installed = installed is None or name in installed
            for g in sec.groups:
                for d in g.settings:
                    if d.key in seen:
                        raise ManifestError(f"configuração {d.key!r} declarada em {seen[d.key]} e {name}")
                    seen[d.key] = name
            sections.append(sec)
    return sorted(sections, key=lambda s: (s.order, s.key))


def definitions(sections: list[SectionDef]) -> dict[str, SettingDef]:
    return {d.key: d for s in sections for g in s.groups for d in g.settings}


_cache: dict[str, dict[str, SettingDef]] = {}


def definition(key: str) -> SettingDef:
    from mooduo.config import settings as cfg

    defs = _cache.get("defs")
    if defs is None:
        defs = _cache["defs"] = definitions(load_registry(cfg.addons_path))
    if key not in defs:
        raise KeyError(f"configuração desconhecida: {key}")
    return defs[key]


# ---------------------------------------------------------------------------
# Valores
# ---------------------------------------------------------------------------
class SettingValue(Model):
    _name = "settings.value"
    _table = "settings_value"
    _description = "Valor de configuração"
    _order = "key"
    _rec_name = "key"
    _company_shareable = True
    _sync_columns = True
    _sync_publish = True

    company_id = fields.Many2one("core.company", "Empresa")
    shared = fields.Boolean("Global", generated=True)
    key = fields.Char("Chave", required=True)
    value = fields.Json("Valor")
    origin_node_id = fields.UUID(readonly=True)
    version = fields.Integer(readonly=True)
    cloud_version = fields.Integer(readonly=True)
    hlc = fields.Char(readonly=True)
    sync_status = fields.Char(readonly=True)
    local_created_at = fields.Datetime(readonly=True)
    local_updated_at = fields.Datetime(readonly=True)
    cloud_synced_at = fields.Datetime(readonly=True)
    deleted_at = fields.Datetime(readonly=True)

    @computed("key", "company_id")
    def _compute_display_name(self):
        for r in self:
            r.display_name = f"{r.key} ({'global' if r.company_id is None else 'empresa'})"




def _scope_filter(env, d: SettingDef):
    if d.scope == "global":
        return Filter.is_null("company_id")
    if env.company_id is None:
        raise AccessError("configuração por empresa precisa de uma empresa ativa")
    return Filter.eq("company_id", env.company_id)


@contextmanager
def for_company(env, company_id):
    """Ambiente na empresa ``company_id`` (e matrizes dela), para ler/gravar as configurações dela.

    Usado pela herança (a filial lê o valor da matriz) e pela tela da empresa (administrador).
    O contexto do banco volta ao do ambiente original no final.
    """
    from mooduo.orm import Environment

    ids = list(dict.fromkeys([*env.company_ids, company_id, *[a for a, _n in ancestors(env.conn, company_id)]]))
    e2 = Environment(env.conn, user_id=env.user_id, company_id=company_id, company_ids=ids,
                     node_id=env.node_id, node_tag=env.node_tag)
    e2.apply_db_context()
    try:
        yield e2
    finally:
        env.apply_db_context()


# Chaves cujo valor a INSTALAÇÃO impõe por variável de ambiente (valem mais que o banco e a empresa; a tela mostra
# "travado" e não grava). Só há a do ambiente fiscal (MOODUO_AMBIENTE_FISCAL=homologacao).
def travada_pela_instalacao(key: str) -> bool:
    from mooduo.config import ambiente_fiscal_travado

    return key in ("fiscal.ambiente", "dfe.ambiente") and ambiente_fiscal_travado()


def _valor_travado(key: str):
    return "homologacao" if key == "fiscal.ambiente" else "2"


# ---------------------------------------------------------------------------
# Ponto de extensão: segredos guardados fora de settings_value
# ---------------------------------------------------------------------------
# settings_value é publicado na sincronização. Um módulo que guarda um segredo em tabela própria (cifrado, fora da
# sincronização) registra aqui quem grava e quem diz se há valor. A tela não muda: ``set_values`` entrega o valor ao
# gravador (em vez de settings_value) e ``get_values_info`` devolve só o marcador "definido", nunca o conteúdo.
@dataclass(frozen=True)
class GuardaSegredo:
    # gravar(env, valor): valor em claro, ou None para limpar. Devolve False quando não pôde guardar (ex.: a tabela do
    # módulo ainda não existe); aí o valor segue o caminho normal de settings_value.
    gravar: Callable[[Any, Any], bool]
    # definido(env): há valor guardado para a empresa ativa?
    definido: Callable[[Any], bool]


_GUARDAS_SEGREDO: dict[str, GuardaSegredo] = {}


def registrar_guarda_segredo(key: str, *, gravar: Callable[[Any, Any], bool], definido: Callable[[Any], bool]) -> None:
    """Registra (ou troca) o guarda de uma chave do tipo ``secret``. O módulo dono chama ao carregar."""
    _GUARDAS_SEGREDO[key] = GuardaSegredo(gravar=gravar, definido=definido)


def guarda_segredo(key: str) -> GuardaSegredo | None:
    return _GUARDAS_SEGREDO.get(key)


def get_values_info(env, keys: list[str]) -> dict[str, dict]:
    """Valor efetivo de cada chave e de onde ele vem.

    ``source``: ``empresa`` (gravado nesta empresa), ``herdado`` (da matriz; ``from`` = nome),
    ``global`` (vale para todas) ou ``padrao`` (ninguém mudou).
    """
    out: dict[str, dict] = {}
    if not keys:
        return out
    defs = {k: definition(k) for k in keys}
    rows = env["settings.value"].search(Filter.and_(
        Filter.in_("key", keys),
        Filter.or_(Filter.is_null("company_id"),
                   Filter.eq("company_id", env.company_id) if env.company_id else Filter.is_null("company_id")),
    ))
    stored: dict[str, Any] = {}
    for r in rows:
        d = defs[r.key]
        if (d.scope == "global") == (r.company_id is None) and r.value is not None:
            stored[r.key] = r.value
    inherited: dict[str, tuple] = {}
    missing = [k for k, d in defs.items() if d.scope == "company" and k not in stored]
    if missing and env.company_id:
        chain = ancestors(env.conn, env.company_id)
        if chain:
            # a filial sem valor próprio usa o da matriz mais próxima que tiver (herança)
            with for_company(env, env.company_id) as e2:
                found = e2.conn.execute(
                    "SELECT company_id, key, value FROM settings_value WHERE deleted_at IS NULL"
                    " AND key = ANY(%s) AND company_id = ANY(%s) AND value IS NOT NULL",
                    (missing, [a for a, _n in chain])).fetchall()
            by = {(c, k): v for c, k, v in found}
            for k in missing:
                for cid, nome in chain:
                    if (cid, k) in by:
                        inherited[k] = (by[(cid, k)], nome)
                        break
    for k, d in defs.items():
        if k in stored:
            out[k] = {"value": stored[k], "source": "global" if d.scope == "global" else "empresa", "from": None}
        elif k in inherited:
            out[k] = {"value": inherited[k][0], "source": "herdado", "from": inherited[k][1]}
        else:
            out[k] = {"value": d.default_value(), "source": "padrao", "from": None}
        if travada_pela_instalacao(k):
            out[k] = {"value": _valor_travado(k), "source": "instalacao", "from": None}
        g = _GUARDAS_SEGREDO.get(k)
        if g is not None:
            # só o marcador; um valor antigo que ainda esteja em settings_value também conta como definido
            definido = bool(g.definido(env)) or out[k]["value"] not in (None, "")
            out[k] = {"value": "definido" if definido else None, "source": "empresa" if definido else "padrao",
                      "from": None}
    return out


def get_values(env, keys: list[str]) -> dict[str, Any]:
    """Valor efetivo de cada chave: o da empresa ativa, o herdado da matriz, o global ou o padrão."""
    return {k: v["value"] for k, v in get_values_info(env, keys).items()}


def get_value(env, key: str) -> Any:
    return get_values(env, [key])[key]


def endereco_publico(env, *chaves: str, base: str = "") -> tuple[str, bool]:
    """Endereço base dos links que vão para fora (cliente, tutor, mesa, e-mail): ``(endereço, é_o_configurado)``.

    Ordem: as chaves específicas do módulo (ex.: ``servicos.url_publica``), depois **Configurações › Geral › Endereço
    público do sistema** (``geral.url_publica``), depois a variável de ambiente ``MOODUO_URL_PUBLICA`` e, por último,
    ``base`` (o endereço em que a tela foi aberta, ex.: ``request.base_url``). Só os três primeiros servem para quem
    está fora da loja: o último pode ser ``localhost`` quando a recepção usa o sistema no próprio PC.
    Sem ``https://`` na frente, entra ``https://``. Nunca termina em ``/``.
    """
    import os

    candidatos = [*chaves, "geral.url_publica"]
    for chave in candidatos:
        try:
            v = get_value(env, chave)
        except Exception:  # noqa: BLE001 — chave de módulo que não está instalado
            v = None
        if v and str(v).strip():
            return _com_esquema(str(v)), True
    v = os.getenv("MOODUO_URL_PUBLICA")
    if v and v.strip():
        return _com_esquema(v), True
    return (base or "").strip().rstrip("/"), False


def _com_esquema(valor: str) -> str:
    v = valor.strip()
    if "://" not in v:
        v = "https://" + v
    return v.rstrip("/")


def set_values(env, values: dict[str, Any]) -> list[str]:
    """Grava (já convertidos por ``SettingDef.parse``) só o que mudou. Devolve as chaves alteradas."""
    if not is_admin(env):
        raise AccessError("Só administradores podem alterar as configurações.")
    current = get_values(env, list(values))
    changed = []
    Model_ = env["settings.value"]
    for key, val in values.items():
        d = definition(key)
        if val is MANTER:
            continue         # campo secreto em branco: o valor gravado fica como está
        if travada_pela_instalacao(key):
            continue         # a instalação manda (MOODUO_AMBIENTE_FISCAL): nada é gravado
        g = _GUARDAS_SEGREDO.get(key)
        if g is not None and g.gravar(env, val if val != "" else None):
            changed.append(key)
            continue         # segredo guardado pelo módulo dono, fora de settings_value (e da sincronização)
        if current[key] == val or (current[key] in (None, "") and val in (None, "")):
            continue         # texto vazio e "sem valor" são a mesma coisa: salvar sem mexer em nada não conta como alteração
        rec = Model_.search(Filter.and_(Filter.eq("key", key), _scope_filter(env, d)))
        if rec:
            rec.write({"value": val})
        else:
            row = {"key": key, "value": val}
            if d.scope == "global":
                row["shared"] = True
            else:
                row["company_id"] = env.company_id
            Model_.create(row)
        changed.append(key)
    return changed


def set_company_values(env, company_id, values: dict[str, Any]) -> list[str]:
    """Grava configurações de uma empresa (tela da empresa), mesmo que não seja a ativa."""
    parsed = {k: definition(k).parse(v) for k, v in values.items() if v not in (None, "")}
    parsed = {k: v for k, v in parsed.items() if v is not MANTER}
    if not parsed:
        return []
    with for_company(env, company_id) as e2:
        return set_values(e2, parsed)


# Campos de configuração que aparecem no cadastro da empresa (Configurações Gerais › Empresas)
COMPANY_SETTINGS = {"fuso": "geral.fuso", "moeda": "geral.moeda"}


def _company_settings_fields() -> None:
    try:
        for name, key in COMPANY_SETTINGS.items():
            if name in Company._fields:
                continue
            d = definition(key)
            Company._add_field(name, fields.Selection(d.options, d.label, store=False, help=d.help))
    except Exception:  # noqa: BLE001 — definições indisponíveis (instalação parcial)
        return
    Company._virtual_settings = dict(COMPANY_SETTINGS)
    Company._virtual_apply = staticmethod(set_company_values)


def company_form_values(env, company_id) -> dict:
    """Valores de fuso/moeda de uma empresa para a tela (com herança da matriz)."""
    keys = list(COMPANY_SETTINGS.values())
    if company_id is None:
        info = get_values_info(env, keys)
    else:
        with for_company(env, company_id) as e2:
            info = get_values_info(e2, keys)
    return {name: info[key]["value"] for name, key in COMPANY_SETTINGS.items()} | {
        "__herdado__": {name: info[key]["from"] for name, key in COMPANY_SETTINGS.items()
                        if info[key]["source"] == "herdado"}}


_company_settings_fields()

from . import relatorio as _relatorio  # noqa: E402

_relatorio.registrar(Company)


# ---------------------------------------------------------------------------
# Leitura sem ambiente (relay em segundo plano): só configurações globais
# ---------------------------------------------------------------------------
def read_global(conn, key: str) -> Any:
    d = definition(key)
    try:
        row = conn.execute(
            "SELECT value FROM settings_value WHERE company_id IS NULL AND key=%s AND deleted_at IS NULL", (key,)
        ).fetchone()
    except Exception:  # noqa: BLE001 — módulo ainda não instalado neste banco
        return d.default_value()
    return row[0] if row and row[0] is not None else d.default_value()


def sync_config(conn) -> dict:
    url = read_global(conn, "sync.cloud_url") or definition("sync.cloud_url").default_value()
    return {"cloud_url": url, "intervalo": int(read_global(conn, "sync.intervalo") or 0),
            "lote": int(read_global(conn, "sync.lote") or 500)}



# ---------------------------------------------------------------------------
# Sequências de numeração (Configurações › Sequências)
# ---------------------------------------------------------------------------
class Sequencia(Model):
    """Como o número de cada documento nasce: prefixo, dígitos, próximo número e quando recomeça."""

    _name = "settings.sequencia"
    _table = "settings_sequencia"
    _description = "Sequência de numeração"
    _order = "codigo"
    _rec_name = "nome"
    _company_scoped = True

    company_id = fields.Many2one("core.company", "Empresa", required=True)
    codigo = fields.Char("Documento", required=True,
                         help="Identifica o documento que usa esta sequência. Ex.: venda.pedido.")
    nome = fields.Char("Nome", required=True)
    prefixo = fields.Char("Prefixo", help="Aceita {ano}, {ano2}, {mes}, {dia} e {no} (código deste computador). "
                                          "Ex.: PED/{ano}/. Lançamentos levam {no}: LCT/{no}/{ano}/")
    sufixo = fields.Char("Sufixo", help="Aceita as mesmas variáveis do prefixo.")
    digitos = fields.Integer("Dígitos", default=5, help="Quantos dígitos tem o número, com zeros à esquerda.")
    proximo = fields.Integer("Próximo número", default=1)
    incremento = fields.Integer("Incremento", default=1)
    reiniciar = fields.Selection(_seq.REINICIAR, "Recomeçar", default="ano", required=True)
    periodo_atual = fields.Char("Período em uso")
    ativo = fields.Boolean("Ativo", default=True)
    exemplo = fields.Char("Próximo número gerado", readonly=True, compute=lambda rec: _seq.previa(rec),
                          depends=("prefixo", "sufixo", "digitos", "proximo"))


def _sequencia_hook(model, vals, rec):
    for k, minimo, rotulo in (("digitos", 1, "Dígitos"), ("proximo", 1, "Próximo número"), ("incremento", 1, "Incremento")):
        if k in vals and vals[k] not in (None, ""):
            try:
                n = int(vals[k])
            except (TypeError, ValueError):
                raise ValueError(f"{rotulo}: use um número inteiro.") from None
            if n < minimo:
                raise ValueError(f"{rotulo}: o mínimo é {minimo}.")
            if k == "digitos" and n > 12:
                raise ValueError("Dígitos: o máximo é 12.")
            vals[k] = n
    for k, rotulo in (("prefixo", "Prefixo"), ("sufixo", "Sufixo")):
        texto = vals.get(k)
        if isinstance(texto, str):
            sobra = re.sub(r"\{(ano|ano2|mes|dia|no)\}", "", texto)
            if "{" in sobra or "}" in sobra:
                raise ValueError(f"{rotulo}: só aceita {{ano}}, {{ano2}}, {{mes}}, {{dia}} e {{no}} entre chaves.")
    if vals.get("codigo"):
        vals["codigo"] = str(vals["codigo"]).strip().lower()
    codigo = vals.get("codigo") or (rec.codigo if rec else "")
    if _seq.exige_no(codigo) and ({"prefixo", "sufixo", "codigo"} & set(vals)):
        prefixo = vals["prefixo"] if "prefixo" in vals else (rec.prefixo if rec else "")
        sufixo = vals["sufixo"] if "sufixo" in vals else (rec.sufixo if rec else "")
        if "{no}" not in (prefixo or "") + (sufixo or ""):
            raise ValueError("Lançamentos precisam de {no} no prefixo ou no sufixo (ex.: LCT/{no}/{ano}/): "
                             "assim o número não se repete entre os computadores que lançam offline.")
    return vals


Sequencia._vals_hooks.append(_sequencia_hook)


# ---------------------------------------------------------------------------
# Pagamentos (Configurações › Operação): formas e condições (parcelas)
# ---------------------------------------------------------------------------
class FormaPagamento(Model):
    _name = "pgto.forma"
    _table = "pgto_forma"
    _description = "Forma de pagamento"
    _order = "nome"
    _rec_name = "nome"
    _company_scoped = True

    company_id = fields.Many2one("core.company", "Empresa", required=True)
    nome = fields.Char("Nome", required=True)
    tipo = fields.Selection(_pg.TIPOS_FORMA, "Tipo", required=True, default="outros",
                            help="Decide o código da forma de pagamento na NF-e.")
    ativo = fields.Boolean("Ativo", default=True)


class CondicaoPagamento(Model):
    _name = "pgto.condicao"
    _table = "pgto_condicao"
    _description = "Condição de pagamento"
    _order = "nome"
    _rec_name = "nome"
    _company_scoped = True

    company_id = fields.Many2one("core.company", "Empresa", required=True)
    nome = fields.Char("Nome", required=True)
    ativo = fields.Boolean("Ativo", default=True)
    linha_ids = fields.One2many("pgto.condicao_linha", "condicao_id", "Parcelas", editable=True)
    resumo = fields.Char("Resumo", readonly=True, compute=lambda rec: _resumo_condicao(rec), depends=("linha_ids",))

    def _conferir(self):
        for r in self:
            ls = list(self.env["pgto.condicao_linha"].search(Filter.eq("condicao_id", r.id)))
            if not ls:
                raise ValueError(f"{r.nome}: inclua ao menos uma parcela.")
            soma = sum((Decimal(str(ln.percentual or 0)) for ln in ls), Decimal("0"))
            if soma != Decimal("100"):
                raise ValueError(f"{r.nome}: as parcelas somam {format(soma.normalize(), 'f')}%. Elas precisam somar 100%.")

    def create(self, vals):
        rs = super().create(vals)
        rs._conferir()
        return rs

    def write(self, vals):
        res = super().write(vals)
        if "linha_ids" in vals:
            self._conferir()
        return res


def _resumo_condicao(rec):
    ls = [dict(ln._records[0]) for ln in rec.env["pgto.condicao_linha"].search(Filter.eq("condicao_id", rec.id))]
    return _pg.resumo(ls)


class CondicaoLinha(Model):
    _name = "pgto.condicao_linha"
    _table = "pgto_condicao_linha"
    _description = "Parcela da condição de pagamento"
    _order = "ordem, dias"
    _rec_name = "dias"
    _embedded = True
    _company_scoped = True

    company_id = fields.Many2one("core.company", "Empresa", required=True)
    condicao_id = fields.Many2one("pgto.condicao", "Condição", required=True)
    ordem = fields.Integer("Parcela", default=1)
    dias = fields.Integer("Dias", default=0, help="Dias depois da data do documento. 0 = no ato.")
    percentual = fields.Numeric("% do total", digits=(8, 4), default=0)


def _linha_hook(model, vals, rec):
    for k, rot, lim in (("dias", "Dias", None), ("percentual", "% do total", 100)):
        if k in vals and vals[k] not in (None, ""):
            try:
                n = Decimal(str(vals[k]).replace(",", "."))
            except Exception:  # noqa: BLE001
                raise ValueError(f"{rot}: use um número.") from None
            if n < 0 or (lim and n > lim):
                raise ValueError(f"{rot}: informe um valor entre 0 e {lim}." if lim else f"{rot}: informe um valor de 0 ou mais (0 = no ato).")
            vals[k] = int(n) if k == "dias" else n
    return vals


CondicaoLinha._vals_hooks.append(_linha_hook)


class Justificativa(Model):
    """Texto informado ao cancelar ou estornar, quando o módulo exige."""

    _name = "settings.justificativa"
    _table = "settings_justificativa"
    _description = "Justificativa de cancelamento ou estorno"
    _order = "criado_em desc"
    _rec_name = "texto"
    _company_scoped = True

    company_id = fields.Many2one("core.company", "Empresa", required=True)
    modelo = fields.Char("Modelo", required=True)
    registro_id = fields.UUID("Registro", required=True)
    acao = fields.Selection([("cancelar", "Cancelamento"), ("estornar", "Estorno")], "Ação", required=True)
    texto = fields.Text("Justificativa", required=True)
    usuario_id = fields.UUID("Usuário")
    criado_em = fields.Datetime("Quando", required=True)


from . import acesso_models  # noqa: E402,F401  (grupos, permissões e regras de acesso)
from . import balanca_models  # noqa: E402,F401  (balanças e log de testes)
