"""Recorte conservador do código Studio durante a auditoria de custos.

Scripts podem persistir resultados, registrar mensagens e disparar outras
ações sem conservar a origem ou a classificação do dado. Não oferecer a
leitura econômica nesse canal, nem para o grupo de leitura direta, até
existir um contrato de propagação/auditoria de resultados. Somente lab.
"""
from . import custo_compras_lab, custo_entrada_lab, custo_estoque_lab, fields as F
from .custo_consulta_lab import _campos_dominio
from .env import AccessError
from .operacoes import modo_lab
from .politica_custo import Classe, classe_produto
from .safe_eval import SandboxError


MODELOS_RESTRITOS = frozenset({"core.produto", custo_estoque_lab.MODELO}) | custo_compras_lab.MODELOS | custo_entrada_lab.MODELOS


def ativo(model):
    return model._name in MODELOS_RESTRITOS and modo_lab(model.env.conn)


def _negar():
    raise SandboxError("Campo econômico, relacionado ou não revisado indisponível no Studio.")


def campo_comum(cls, nome, *, leitura=False):
    if cls._name in MODELOS_RESTRITOS - {"core.produto"}:
        # Até revisar o uso de dados derivados, somente a identidade do movimento.
        return nome == "id" or (leitura and nome == "display_name")
    if leitura and nome == "display_name":
        return True
    fld = cls._fields.get(nome)
    return bool(fld and not isinstance(fld, (F.Many2one, F.Many2many, F.One2many))
                and classe_produto(nome, customizado=fld.custom) is Classe.COMUM)


def validar_campos(model, campos, *, leitura=False):
    if ativo(model) and any(not campo_comum(type(model), campo, leitura=leitura) for campo in campos):
        _negar()


def validar_consulta(model, dom, order=None):
    if not ativo(model):
        return
    try:
        campos = list(_campos_dominio(dom))
    except AccessError:
        _negar()
    if order:
        campos.extend(p.strip().split()[0] for p in order.split(",") if p.strip())
    validar_campos(model, campos)


def negar_mutacao_entrada(model):
    if model._name in custo_entrada_lab.MODELOS and modo_lab(model.env.conn):
        raise SandboxError(custo_entrada_lab.MENSAGEM_DFE if model._name in custo_entrada_lab.MODELOS_DFE
                           else custo_entrada_lab.MENSAGEM)


def negar_reenvio(model):
    if ativo(model):
        raise SandboxError("Reenvio indisponível até a revisão da sincronização.")


def validar_caminho_declarado(conn, model, path):
    """Valida dependências relacionadas antes de criar DDL de campo no lab."""
    if not modo_lab(conn):
        return
    from . import registry

    cls = registry.get(model)
    for parte in path.split("."):
        if cls._name in MODELOS_RESTRITOS and not campo_comum(cls, parte, leitura=True):
            _negar()
        fld = cls._fields.get(parte)
        if not isinstance(fld, F.Many2one):
            break
        cls = registry.get(fld.comodel)
