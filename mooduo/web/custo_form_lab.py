"""Ficha de produto: fronteira de apresentação e entrada explícita no laboratório.

Não oferece edição cega de custo no formulário. O direito independente
de alteração continua testado no ORM/API. Relacionados, imagens, grades,
widgets especiais e histórico ainda não são apresentados até revisão.
"""
import ast
from types import SimpleNamespace

from ..orm import AccessError, fields as F
from ..orm.operacoes import alterar_custo_parcial_no_lab, leitura_economica_parcial_no_lab
from ..orm.politica_custo import ALTERAR_CUSTO, Classe, classe_produto, pode_campo_produto, projetar_produto
from .renderer import FormHelper

_WIDGETS = frozenset(("", "digits", "company_label", "statinfo"))
_CONTROLS = frozenset(("_tab", "_embed", "csrf_token"))
_PRESENTE = "_presente_"


def _possui(env, codigo):
    if codigo == ALTERAR_CUSTO:
        return alterar_custo_parcial_no_lab(env)
    return leitura_economica_parcial_no_lab(env, codigo)


def _pode(env, cls, nome, acao):
    fld = cls._fields.get(nome)
    return bool(fld and pode_campo_produto(nome, acao, lambda c: _possui(env, c), customizado=fld.custom))


def _expressao_visivel(el, nomes):
    # Uma condição dependente de valor omitido não pode liberar edição no
    # lugar da condição original. Não interpretar atributos customizados.
    for k in ("readonly", "required", "invisible", "showif"):
        valor = el.get(k)
        if not valor:
            continue
        try:
            expr = ast.parse(valor, mode="eval")
        except SyntaxError:
            return False
        if any(isinstance(n, ast.Name) and n.id not in nomes for n in ast.walk(expr)):
            return False
    return True


def preparar(env, cls, root, rec=None, defaults=None):
    origem = bool(env.company_id and env.company_id in env.company_ids
                  and (rec is None or rec.company_id == env.company_id))
    pode_gravar = origem and env.acesso.pode(cls._name, "write" if rec else "create")
    if rec:
        row = rec.read()[0]
    else:
        row = projetar_produto(defaults or {}, lambda c: _possui(env, c),
                               customizados=frozenset(n for n, f in cls._fields.items() if f.custom))
    # Até revisão de labels/domínios de outros modelos, apenas a identificação
    # da empresa (nome já autorizado no contexto) permanece como relação.
    nomes = {n for n, f in cls._fields.items()
             if _pode(env, cls, n, "ler") and (origem or classe_produto(n) is Classe.COMUM)
             and (not isinstance(f, (F.Many2one, F.Many2many, F.One2many, F.Binary, F.Json))
                  or n == "company_id")}
    nomes.add("id")
    row = {n: v for n, v in row.items() if n in nomes}

    def podar(pai):
        for el in list(pai):
            if not _expressao_visivel(el, nomes):
                pai.remove(el)
                continue
            if el.tag == "field":
                nome = el.get("name")
                if (nome not in nomes or nome not in cls._fields
                        or (el.get("widget") or "") not in _WIDGETS):
                    pai.remove(el)
                    continue
                if not pode_gravar or nome == "company_id" or not _pode(env, cls, nome, "alterar"):
                    el.set("readonly", "1")
                # Abrir endpoints ainda não revisados a partir dos botões
                # estatísticos não faz parte desta fronteira.
                el.attrib.pop("href", None)
                if el.get("suffix") not in nomes:
                    el.attrib.pop("suffix", None)
            elif el.tag in ("sheet", "group", "notebook", "page", "div", "h1") and not el.get("widget"):
                podar(el)
                if not len(el):
                    pai.remove(el)
            else:
                pai.remove(el)
    podar(root)
    return row, pode_gravar


class FormHelperLab(FormHelper):
    def editable_fields(self):
        fields = super().editable_fields()
        present = getattr(self, "_present", None)
        return fields if present is None else [el for el in fields if el.get("name") in present]

    def parse(self, form, files=None):
        editaveis = {el.get("name") for el in self.editable_fields()}
        present = set()
        for key in form.keys():
            if key in _CONTROLS:
                continue
            nome = key.removeprefix(_PRESENTE)
            if (nome not in editaveis or len(form.getlist(key)) != 1 or not isinstance(form.get(key), str)
                    or (key.startswith(_PRESENTE) and
                        (not isinstance(self.cls._fields[nome], F.Boolean) or form.get(key) != "1"))):
                raise AccessError("Você não tem permissão para alterar esse campo do produto.")
            present.add(nome)
        self._present = present
        try:
            return super().parse(form, files)
        finally:
            self._present = None

    def checked(self, name):
        if self.submitted is not None and name not in self.submitted:
            return bool(self.values.get(name))
        return super().checked(name)

    def limitar_submitted(self, submitted):
        if submitted is None:
            return None
        editaveis = {el.get("name") for el in self.editable_fields()}
        retorno = {n: v for n, v in submitted.items() if n in editaveis}
        for n in editaveis:
            if isinstance(self.cls._fields[n], F.Boolean) and _PRESENTE + n in submitted:
                retorno.setdefault(n, "")
        return retorno


def registro_apresentacao(row):
    return SimpleNamespace(id=row["id"], display_name=row.get("display_name") or row.get("nome"),
                           sync_status=row.get("sync_status")) if row.get("id") else None
