"""Registro de visões (``ir.ui.view``) com arquitetura em XML no estilo do Odoo 19.

* Visões base ficam em arquivos ``<módulo>/views/*.xml`` (``<mooduo><view id=…>``);
  as do Studio ficam em ``studio_view``. Só valem as de módulos instalados.
* Herança: uma visão com ``inherit`` aplica trechos ``<xpath expr=… position=…>`` (ou o
  atalho ``<field name="x" position="after">``) sobre a visão herdada, nas posições
  ``inside``, ``after``, ``before``, ``replace`` e ``attributes``.
* ``validate_view`` confere estrutura, campos e expressões antes de salvar.
"""

from __future__ import annotations

import copy
import dataclasses
import json
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from .orm import fields as F
from .orm import registry
from .orm.safe_eval import SandboxError, validate as validate_code

VIEW_TYPES = {"form": "Formulário", "list": "Lista", "kanban": "Kanban", "search": "Busca"}
POSITIONS = ("inside", "after", "before", "replace", "attributes")
MAX_ARCH = 100_000

ALLOWED_TAGS = {
    "form": {"form", "header", "sheet", "group", "field", "notebook", "page", "separator", "div", "p", "span",
             "b", "small", "h1", "h2", "button", "label"},
    "list": {"list", "field"},
    "kanban": {"kanban", "templates", "t", "field", "footer", "div", "span", "b", "small"},
    "search": {"search", "field", "filter", "separator", "group"},
}
EXPR_ATTRS = ("invisible", "readonly", "required")


class ViewError(ValueError):
    """Problema na arquitetura da visão (mensagem para o usuário)."""


@dataclass
class ViewDef:
    xml_id: str
    model: str
    vtype: str
    arch: str
    module: str
    priority: int = 16
    inherit: str | None = None
    name: str = ""
    source: str = "arquivo"  # arquivo | studio
    id: object = None
    active: bool = True
    modified: bool = False  # visão de arquivo com edição direta guardada no Studio


# --------------------------------------------------------------------------- leitura
def parse_arch(arch: str) -> ET.Element:
    if not isinstance(arch, str) or not arch.strip():
        raise ViewError("A arquitetura está vazia.")
    if len(arch) > MAX_ARCH:
        raise ViewError("A arquitetura é grande demais.")
    if re.search(r"<!DOCTYPE|<!ENTITY", arch, re.I):
        raise ViewError("DOCTYPE e ENTITY não são permitidos na arquitetura.")
    try:
        return ET.fromstring(arch.strip())
    except ET.ParseError as e:
        line = getattr(e, "position", (None,))[0]
        raise ViewError(f"XML inválido{f' na linha {line}' if line else ''}: confira as tags abertas e fechadas.") from None


def to_string(el: ET.Element) -> str:
    el = copy.deepcopy(el)
    ET.indent(el, space="  ")
    return ET.tostring(el, encoding="unicode")


_file_cache: dict[str, list[ViewDef]] = {}


def file_views(addons_path: Path) -> list[ViewDef]:
    key = str(addons_path)
    if key in _file_cache:
        return _file_cache[key]
    out = []
    for f in sorted(Path(addons_path).glob("*/views/*.xml")):
        module = f.parent.parent.name
        root = ET.fromstring(f.read_text(encoding="utf-8"))
        for v in root.findall("view"):
            arch_el = list(v)[0]
            out.append(ViewDef(xml_id=v.get("id"), model=v.get("model"), vtype=v.get("type"),
                               arch=ET.tostring(arch_el, encoding="unicode"), module=module,
                               priority=int(v.get("priority", 16)), inherit=v.get("inherit"),
                               name=v.get("id")))
    _file_cache[key] = out
    return out


def all_views(conn, installed: set[str] | None = None) -> list[ViewDef]:
    from .config import settings

    if installed is None:
        installed = {r[0] for r in conn.execute("SELECT name FROM mooduo_module_state WHERE state='installed'")}
    out = [v for v in file_views(settings.addons_path) if v.module in installed]
    try:
        over = dict(conn.execute("SELECT xml_id, arch FROM studio_view_override").fetchall())
    except Exception:  # noqa: BLE001 — Studio não instalado
        over = {}
    if over:
        out = [dataclasses.replace(v, arch=over[v.xml_id], modified=True) if v.xml_id in over else v for v in out]
    try:
        rows = conn.execute(
            "SELECT id, module, xml_id, name, model, vtype, inherit_xml_id, priority, arch, active FROM studio_view"
        ).fetchall()
    except Exception:  # noqa: BLE001 — Studio não instalado
        rows = []
    for r in rows:
        if r[1] in installed and r[9]:
            out.append(ViewDef(id=r[0], module=r[1], xml_id=r[2], name=r[3], model=r[4], vtype=r[5], inherit=r[6],
                               priority=r[7], arch=r[8], source="studio", active=r[9]))
    return out


def find_view(views: list[ViewDef], xml_id: str) -> ViewDef | None:
    return next((v for v in views if v.xml_id == xml_id), None)


def primary_view(views: list[ViewDef], model: str, vtype: str) -> ViewDef | None:
    cands = [v for v in views if v.model == model and v.vtype == vtype and not v.inherit]
    return sorted(cands, key=lambda v: (v.priority, v.xml_id))[0] if cands else None


def extensions_of(views: list[ViewDef], xml_id: str) -> list[ViewDef]:
    """Extensões em cascata, na ordem de aplicação (prioridade, depois id)."""
    out, frontier = [], [xml_id]
    while frontier:
        cur = frontier.pop(0)
        kids = sorted([v for v in views if v.inherit == cur], key=lambda v: (v.priority, v.xml_id))
        out += kids
        frontier += [k.xml_id for k in kids]
    return out


# --------------------------------------------------------------------------- herança
def _xpath(expr: str, root: ET.Element) -> str:
    expr = expr.strip()
    if expr.startswith("//"):
        return "." + expr
    if expr.startswith("/"):
        head, _, rest = expr[1:].partition("/")
        if head.split("[")[0] != root.tag:
            raise ViewError(f"O caminho {expr} não começa em <{root.tag}>.")
        return "./" + rest if rest else "."
    return expr if expr.startswith(".") else ".//" + expr


def _locate(root: ET.Element, spec: ET.Element) -> ET.Element:
    if spec.tag == "xpath":
        expr = spec.get("expr") or ""
        try:
            path = _xpath(expr, root)
            found = root if path == "." else root.find(path)
        except SyntaxError:
            raise ViewError(f"Caminho inválido: {expr}") from None
        where = expr
    else:
        attrs = {k: v for k, v in spec.attrib.items() if k != "position"}
        if not attrs:
            raise ViewError(f"<{spec.tag}> precisa de name=… para achar o elemento (ou use xpath).")
        found = None
        for el in root.iter(spec.tag):
            if all(el.get(k) == v for k, v in attrs.items()):
                found = el
                break
        where = f"<{spec.tag} " + " ".join(f'{k}="{v}"' for k, v in attrs.items()) + ">"
    if found is None:
        raise ViewError(f"Não achei {where} na visão herdada.")
    return found


def apply_inheritance(base: ET.Element, ext: ET.Element) -> ET.Element:
    root = copy.deepcopy(base)
    specs = list(ext) if ext.tag == "data" else [ext]
    for spec in specs:
        if spec.tag is ET.Comment:
            continue
        pos = spec.get("position", "inside")
        if pos not in POSITIONS:
            raise ViewError(f"Posição inválida: {pos}. Use inside, after, before, replace ou attributes.")
        target = _locate(root, spec)
        parents = {c: p for p in root.iter() for c in p}
        content = [copy.deepcopy(c) for c in spec]
        if pos == "inside":
            target.extend(content)
        elif pos == "attributes":
            for a in spec:
                if a.tag != "attribute" or not a.get("name"):
                    raise ViewError('Em position="attributes" use <attribute name="…">valor</attribute>.')
                val = (a.text or "").strip()
                if val:
                    target.set(a.get("name"), val)
                else:
                    target.attrib.pop(a.get("name"), None)
        else:
            parent = parents.get(target)
            if parent is None:
                if pos == "replace" and len(content) == 1:
                    root = content[0]
                    continue
                raise ViewError("Não dá para colocar elementos antes/depois da raiz da visão.")
            idx = list(parent).index(target)
            if pos == "replace":
                parent.remove(target)
                for i, c in enumerate(content):
                    parent.insert(idx + i, c)
            elif pos == "before":
                for i, c in enumerate(content):
                    parent.insert(idx + i, c)
            else:  # after
                for i, c in enumerate(content):
                    parent.insert(idx + 1 + i, c)
    return root


def resolve(conn, model: str, vtype: str, *, views: list[ViewDef] | None = None,
            override: ViewDef | None = None, xml_id: str | None = None) -> tuple[ET.Element, ViewDef | None, list[ViewDef]]:
    """Arquitetura final (base + extensões). ``override`` troca/insere uma visão (prévia).

    ``xml_id`` escolhe outra visão primária do mesmo modelo (a pessoa jurídica
    não herda a tela da pessoa física).
    """
    views = list(views if views is not None else all_views(conn))
    if override is not None:
        views = [v for v in views if v.xml_id != override.xml_id] + [override]
    prim = None
    if xml_id:
        chosen = find_view(views, xml_id)
        if chosen is not None and chosen.model == model and chosen.vtype == vtype and not chosen.inherit:
            prim = chosen
    if prim is None:
        prim = primary_view(views, model, vtype)
    if prim is None:
        return parse_arch(default_arch(model, vtype)), None, []
    root = parse_arch(prim.arch)
    exts = extensions_of(views, prim.xml_id)
    for e in exts:
        try:
            root = apply_inheritance(root, parse_arch(e.arch))
        except ViewError as err:
            if override is not None and e.xml_id == override.xml_id:
                raise
            # Extensão quebrada (ex.: campo removido) não derruba a tela: fica de fora.
            continue
    return root, prim, exts


# --------------------------------------------------------------------------- padrão
def default_arch(model: str, vtype: str) -> str:
    cls = registry.get(model)
    skip = {"id", "company_id", "shared", "origin_node_id", "version", "cloud_version", "hlc", "sync_status",
            "local_created_at", "local_updated_at", "cloud_synced_at", "deleted_at", "password_hash"}
    names = [n for n in cls._fields if n not in skip and n != cls._rec_name]
    rec = cls._rec_name if cls._rec_name in cls._fields else None
    if vtype == "form":
        blocks = [names[i:i + 5] for i in range(0, len(names), 5)] or [[]]
        groups = "".join(
            f'<group name="g{i}">' + "".join(f'<field name="{n}"/>' for n in blk) + "</group>" for i, blk in enumerate(blocks))
        title = f'<div class="oe_title"><h1><field name="{rec}" required="1"/></h1></div>' if rec else ""
        share = ('<group name="empresa" string="Empresa"><field name="company_id" widget="company_label" string="Pertence a"/>'
                 + ('<field name="shared" widget="share_toggle" string="Compartilhar com todas as empresas do grupo"/>'
                    if "shared" in cls._fields else "") + "</group>") if "company_id" in cls._fields else ""
        return f'<form string="{cls._description}"><sheet>{title}<group name="main">{groups}{share}</group></sheet></form>'
    if vtype == "list":
        cols = ([f'<field name="{rec}" widget="link"/>'] if rec else []) + [f'<field name="{n}"/>' for n in names[:4]]
        if "sync_status" in cls._fields:
            cols.append('<field name="sync_status" string="Nuvem" widget="cloud_state"/>')
        return f'<list string="{cls._description}">{"".join(cols)}</list>'
    if vtype == "kanban":
        inner = (f'<field name="{rec}" class="o-k-title"/>' if rec else "") + "".join(
            f'<field name="{n}" class="o-k-sub"/>' for n in names[:2])
        foot = '<footer><field name="company_id" widget="company_tag"/><field name="sync_status" widget="cloud_dot"/></footer>' \
            if "sync_status" in cls._fields else ""
        return f'<kanban><templates><t t-name="card">{inner}{foot}</t></templates></kanban>'
    flds = f'<field name="{rec}"/>' if rec else ""
    company = ""
    if "company_id" in cls._fields:
        company = '<filter name="minha" string="Desta empresa" domain=\'[["company_id", "=", "$empresa"]]\'/>'
    return f'<search>{flds}{company}</search>'


# --------------------------------------------------------------------------- validação
def _check_expr(el: ET.Element, attr: str) -> None:
    v = el.get(attr)
    if v is None or v in ("0", "1", "True", "False"):
        return
    try:
        validate_code(v, "eval")
    except SandboxError as e:
        raise ViewError(f'{attr}="{v}" em <{el.tag}>: {e}.') from None


def validate_tree(model: str, vtype: str, root: ET.Element) -> list[str]:
    """Erros de estrutura/campos da arquitetura final. Lista vazia = ok."""
    errors: list[str] = []
    if model not in registry:
        return [f"Modelo {model} não encontrado."]
    cls = registry.get(model)
    if root.tag != vtype:
        errors.append(f"A raiz deve ser <{vtype}>, não <{root.tag}>.")
    allowed = ALLOWED_TAGS.get(vtype, set())
    # grades: <field name="linhas_ids"><list>…</list></field> valida as colunas no modelo da linha
    nested: dict = {}
    if vtype == "form":
        for fel in root.iter("field"):
            fld = cls._fields.get(fel.get("name") or "")
            for sub in fel:
                if sub.tag == "list" and fld is not None and getattr(fld, "comodel", None) in registry:
                    for x in sub.iter():
                        nested[x] = (registry.get(fld.comodel), x is sub)
                elif sub.tag == "list":
                    errors.append(f"<list> só cabe dentro de um campo de linhas (one2many): {fel.get('name')}.")
    for el in root.iter():
        if el.tag is ET.Comment:
            continue
        if el in nested:
            ncls, _top = nested[el]
            if el.tag not in ("list", "field"):
                errors.append(f"<{el.tag}> não é permitido dentro de uma grade.")
            elif el.tag == "field" and el.get("name") not in ncls._fields:
                errors.append(f"O campo {el.get('name')} não existe em {ncls._description or ncls._name}.")
            continue
        if el.tag not in allowed:
            errors.append(f"<{el.tag}> não é permitido numa visão de {VIEW_TYPES.get(vtype, vtype).lower()}.")
            continue
        if el.tag == "field":
            name = el.get("name")
            if not name:
                errors.append("Há um <field> sem name.")
            elif name not in cls._fields:
                errors.append(f"O campo {name} não existe em {cls._description or model}.")
        for attr in EXPR_ATTRS:
            try:
                _check_expr(el, attr)
            except ViewError as e:
                errors.append(str(e))
        if el.tag == "filter" and el.get("domain"):
            try:
                json.loads(el.get("domain"))
            except ValueError:
                errors.append(f'O filtro {el.get("name")} tem domain inválido (use JSON: [["campo", "=", valor]]).')
        for k in el.attrib:
            if k.lower().startswith("on") or k.lower() in ("style", "href", "src"):
                errors.append(f"O atributo {k} não é permitido.")
    return errors


def validate_view(conn, *, model: str, vtype: str, arch: str, inherit: str | None = None,
                  xml_id: str = "__previa__", module: str = "", priority: int | None = None) -> ET.Element:
    """Valida e devolve a arquitetura FINAL do modelo com esta visão aplicada."""
    if vtype not in VIEW_TYPES:
        raise ViewError("Tipo de visão inválido.")
    el = parse_arch(arch)
    views = all_views(conn)
    if inherit:
        parent = find_view(views, inherit)
        if parent is None:
            raise ViewError(f"A visão herdada {inherit} não existe (ou o módulo dela não está instalado).")
        if parent.model != model or parent.vtype != vtype:
            raise ViewError("A visão herdada é de outro modelo ou tipo.")
        if el.tag != "data" and not el.get("position") and el.tag != "xpath":
            raise ViewError("Uma visão herdada usa <data> com <xpath … position=…> (ou position no elemento).")
    elif el.tag != vtype:
        raise ViewError(f"A raiz deve ser <{vtype}>.")
    override = ViewDef(xml_id=xml_id, model=model, vtype=vtype, arch=arch, module=module, inherit=inherit,
                       priority=priority if priority is not None else (99 if inherit else 1), source="studio")
    root, _p, _e = resolve(conn, model, vtype, views=views, override=override)
    errors = validate_tree(model, vtype, root)
    if errors:
        raise ViewError(" ".join(dict.fromkeys(errors)))
    return root
