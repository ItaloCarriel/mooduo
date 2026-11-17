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

import uuid
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import yaml
from psycopg.types.json import Jsonb

from mooduo.modules.manifest import ManifestError, load_manifests
from mooduo.orm import AccessError, Filter, Model, computed, fields

SETTINGS_FILE = "settings.yaml"
TYPES = {"bool", "int", "str", "select", "money"}
SCOPES = {"global", "company"}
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
                v = Decimal(s2 or "0").quantize(Decimal("0.01"))
            except InvalidOperation:
                raise ValueError(f"{self.label}: use um valor como 200,00.") from None
            if v < 0:
                raise ValueError(f"{self.label}: o valor não pode ser negativo.")
            return str(v)
        if t == "select":
            if s not in {o[0] for o in self.options}:
                raise ValueError(f"{self.label}: escolha uma das opções da lista.")
            return s
        if self.max_length and len(s) > self.max_length:
            raise ValueError(f"{self.label}: use no máximo {self.max_length} caracteres.")
        return s or None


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


def is_admin(env) -> bool:
    """Usuário de sistema (sem user_id: seed, testes, relay) é tratado como administrador."""
    if env.user_id is None:
        return True
    row = env.conn.execute("SELECT is_admin FROM core_user WHERE id=%s AND ativo", (env.user_id,)).fetchone()
    return bool(row and row[0])


def _scope_filter(env, d: SettingDef):
    if d.scope == "global":
        return Filter.is_null("company_id")
    if env.company_id is None:
        raise AccessError("configuração por empresa precisa de uma empresa ativa")
    return Filter.eq("company_id", env.company_id)


def get_values(env, keys: list[str]) -> dict[str, Any]:
    """Valor efetivo de cada chave: o gravado (da empresa ativa ou global) ou o padrão."""
    out: dict[str, Any] = {}
    defs = {k: definition(k) for k in keys}
    if not keys:
        return out
    rows = env["settings.value"].search(Filter.and_(
        Filter.in_("key", keys),
        Filter.or_(Filter.is_null("company_id"),
                   Filter.eq("company_id", env.company_id) if env.company_id else Filter.is_null("company_id")),
    ))
    stored: dict[str, Any] = {}
    for r in rows:
        d = defs[r.key]
        if (d.scope == "global") == (r.company_id is None):
            stored[r.key] = r.value
    for k, d in defs.items():
        out[k] = stored[k] if stored.get(k) is not None else d.default_value()
    return out


def get_value(env, key: str) -> Any:
    return get_values(env, [key])[key]


def set_values(env, values: dict[str, Any]) -> list[str]:
    """Grava (já convertidos por ``SettingDef.parse``) só o que mudou. Devolve as chaves alteradas."""
    if not is_admin(env):
        raise AccessError("Só administradores podem alterar as configurações.")
    current = get_values(env, list(values))
    changed = []
    Model_ = env["settings.value"]
    for key, val in values.items():
        d = definition(key)
        if current[key] == val:
            continue
        rec = Model_.search(Filter.and_(Filter.eq("key", key), _scope_filter(env, d)))
        if rec:
            rec.write({"value": Jsonb(val)})
        else:
            row = {"key": key, "value": val}
            if d.scope == "global":
                row["shared"] = True
            else:
                row["company_id"] = env.company_id
            Model_.create(row)
        changed.append(key)
    return changed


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

