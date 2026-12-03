"""Oficina mecânica: veículo do cliente, quilometragem de cada visita, selo e Inmetro, sobre a OS do Serviços.

Este arquivo é carregado quando o módulo está instalado (o instalador importa ``models`` de cada módulo). As tabelas
continuam as mesmas de antes (``svc_veiculo``, ``svc_veiculo_km``, ``svc_veiculo_fabricante``/``_marca``/``_modelo`` e as
colunas da OS): a oficina só passou a ser dona delas, então nenhum dado foi movido nem apagado.
Sem o módulo, a OS do Serviços não tem veículo, quilometragem, selo nem Inmetro.
"""

from __future__ import annotations

import datetime as dt
import re

from mooduo.orm import Filter, computed, fields, post_write_hooks, registry

from ..mooduo_service import models as SM
from ..mooduo_service import servico as SV
from ..mooduo_service.models import _Empresa
from . import servicos as S

class VeiculoFabricante(_Empresa):
    """Quem fabrica o veículo (ex.: Volkswagen, Fiat, Toyota)."""

    _name = "svc.veiculo_fabricante"
    _description = "Fabricante de veículo"
    _order = "nome"
    _rec_name = "nome"

    nome = fields.Char("Fabricante", required=True)
    ativo = fields.Boolean("Ativo", default=True)


class VeiculoMarca(_Empresa):
    """Marca do veículo; sabe o fabricante, e o veículo preenche o fabricante sozinho."""

    _name = "svc.veiculo_marca"
    _description = "Marca de veículo"
    _order = "nome"
    _rec_name = "nome"

    nome = fields.Char("Marca", required=True)
    fabricante_id = fields.Many2one("svc.veiculo_fabricante", "Fabricante", check_company=True)
    ativo = fields.Boolean("Ativo", default=True)


class VeiculoModelo(_Empresa):
    """Modelo do veículo; sabe a marca (e o fabricante)."""

    _name = "svc.veiculo_modelo"
    _description = "Modelo de veículo"
    _order = "nome"
    _rec_name = "nome"

    nome = fields.Char("Modelo", required=True)
    marca_id = fields.Many2one("svc.veiculo_marca", "Marca", check_company=True)
    fabricante_id = fields.Many2one("svc.veiculo_fabricante", "Fabricante", check_company=True)
    ativo = fields.Boolean("Ativo", default=True)


def _modelo_hook(model, vals, rec):
    """Escolheu a marca e não o fabricante: o fabricante da marca entra sozinho."""
    cur = dict(rec._records[0]) if rec else {}
    m = {**cur, **vals}
    if m.get("marca_id") and not m.get("fabricante_id"):
        marca = model.env["svc.veiculo_marca"].browse([m["marca_id"]])
        if marca and marca.fabricante_id:
            vals["fabricante_id"] = marca.fabricante_id
    return vals


VeiculoModelo._vals_hooks.append(_modelo_hook)


# Placa antiga (AAA-9999) e Mercosul (AAA9A99). Guardada em maiúsculas e sem hífen.
PLACA_ANTIGA = re.compile(r"^[A-Z]{3}[0-9]{4}$")
PLACA_MERCOSUL = re.compile(r"^[A-Z]{3}[0-9][A-Z][0-9]{2}$")


def normalizar_placa(valor) -> str | None:
    """Placa em maiúsculas, sem hífen nem espaço. Devolve None se vazia; levanta ValueError se não for placa."""
    bruta = "".join(ch for ch in str(valor or "") if ch.isalnum()).upper()
    if not bruta:
        return None
    if not (PLACA_ANTIGA.match(bruta) or PLACA_MERCOSUL.match(bruta)):
        raise ValueError("Placa inválida. Use o formato antigo (ABC-1234) ou o Mercosul (ABC1D23).")
    return bruta


def formatar_placa(placa: str | None) -> str:
    """Mostra a placa antiga com hífen (ABC-1234); a Mercosul fica como está (ABC1D23)."""
    p = placa or ""
    return f"{p[:3]}-{p[3:]}" if PLACA_ANTIGA.match(p) else p


class Veiculo(_Empresa):
    """Veículo da oficina. A quilometragem não fica aqui: cada visita gera uma linha no histórico."""

    _name = "svc.veiculo"
    _description = "Veículo"
    _order = "nome"
    _rec_name = "nome"

    cliente_id = fields.Many2one("core.parceiro", "Cliente", check_company=True)
    nome = fields.Char("Veículo", required=True)
    modelo_id = fields.Many2one("svc.veiculo_modelo", "Modelo", check_company=True)
    marca_id = fields.Many2one("svc.veiculo_marca", "Marca", check_company=True)
    fabricante_id = fields.Many2one("svc.veiculo_fabricante", "Fabricante", check_company=True)
    modelo = fields.Char("Modelo (texto)", help="Nome do modelo, copiado para a OS.")
    marca = fields.Char("Marca (texto)")
    fabricante = fields.Char("Fabricante (texto)")
    numero_serie = fields.Char("Número de série")
    placa = fields.Char("Placa", help="Antiga (ABC-1234) ou Mercosul (ABC1D23).")
    renavam = fields.Char("Renavam")
    ano = fields.Integer("Ano")
    revenda = fields.Char("Revenda")
    selo = fields.Char("Selo")
    inmetro = fields.Char("Inmetro")
    observacao = fields.Text("Dados adicionais")
    ativo = fields.Boolean("Ativo", default=True)
    km_ids = fields.One2many("svc.veiculo_km", "veiculo_id", "Quilometragem", editable=True)

    @computed("nome", "placa")
    def _compute_display_name(self):
        for r in self:
            r.display_name = " · ".join(x for x in (r.nome, formatar_placa(r.placa)) if x) or "Veículo"


def _conferir_ano(valor) -> int:
    """Ano de fabricação plausível: de 1900 até o ano que vem (modelo do ano seguinte)."""
    try:
        ano = int(valor)
    except (TypeError, ValueError):
        raise ValueError("Ano inválido. Informe o ano com 4 dígitos, por exemplo 2018.") from None
    if not 1900 <= ano <= dt.date.today().year + 1:
        raise ValueError(f"Ano inválido ({ano}). Informe um ano entre 1900 e {dt.date.today().year + 1}.")
    return ano


def _veiculo_hook(model, vals, rec):
    """Modelo → marca → fabricante vêm um do outro; o texto acompanha (a OS copia esses nomes); a placa é conferida."""
    env = model.env
    cur = dict(rec._records[0]) if rec else {}
    if "placa" in vals:
        vals["placa"] = normalizar_placa(vals["placa"])
        if vals["placa"]:
            outro = env["svc.veiculo"].search(Filter.and_(Filter.eq("placa", vals["placa"])), limit=3)
            if any(not rec or o.id != rec.id for o in outro):
                raise ValueError(f"Já existe um veículo com a placa {formatar_placa(vals['placa'])}.")
    if vals.get("ano") not in (None, ""):
        vals["ano"] = _conferir_ano(vals["ano"])
    m = {**cur, **vals}
    if vals.get("modelo_id") and str(vals["modelo_id"]) != str(cur.get("modelo_id") or ""):
        mod = env["svc.veiculo_modelo"].browse([vals["modelo_id"]])
        if mod:
            if mod.marca_id and "marca_id" not in vals:
                vals["marca_id"] = mod.marca_id
            if mod.fabricante_id and "fabricante_id" not in vals:
                vals["fabricante_id"] = mod.fabricante_id
    m = {**cur, **vals}
    if vals.get("marca_id") and not m.get("fabricante_id"):
        marca = env["svc.veiculo_marca"].browse([vals["marca_id"]])
        if marca and marca.fabricante_id:
            vals["fabricante_id"] = marca.fabricante_id
    m = {**cur, **vals}
    for campo, modelo_, texto in (("modelo_id", "svc.veiculo_modelo", "modelo"), ("marca_id", "svc.veiculo_marca", "marca"),
                                  ("fabricante_id", "svc.veiculo_fabricante", "fabricante")):
        if m.get(campo):
            ref = env[modelo_].browse([m[campo]])
            if ref:
                vals[texto] = ref.nome
        elif campo in vals:                                    # limpou a escolha: limpa o texto junto
            vals[texto] = None
    # o nome é automático: Marca + Modelo + Placa
    m = {**cur, **vals}
    partes = [m.get("marca"), m.get("modelo"), formatar_placa(m.get("placa"))]
    nome = " ".join(str(p).strip() for p in partes if p and str(p).strip())
    if nome:
        vals["nome"] = nome
    elif not m.get("nome"):
        vals["nome"] = "Veículo"
    return vals


Veiculo._vals_hooks.append(_veiculo_hook)


class VeiculoKm(_Empresa):
    """Uma passagem do veículo. Não é obrigatória, e a próxima visita não apaga a anterior."""

    _name = "svc.veiculo_km"
    _description = "Quilometragem do veículo"
    _order = "data desc, id desc"
    _embedded = True

    veiculo_id = fields.Many2one("svc.veiculo", "Veículo", required=True)
    ordem_id = fields.Many2one("svc.ordem", "Ordem de serviço", check_company=True)
    data = fields.Date("Data")
    quilometragem = fields.Integer("Quilometragem", required=True)


def _km_hook(model, vals, rec):
    if vals.get("quilometragem") not in (None, "") and int(vals["quilometragem"]) < 0:
        raise ValueError("A quilometragem não pode ser negativa.")
    if not vals.get("data") and not (rec and rec.data):
        vals["data"] = dt.date.today()
    return vals


VeiculoKm._vals_hooks.append(_km_hook)


# --------------------------------------------------------------------------- campos da OS que são da oficina
_COPIA_VEICULO = (
    ("nome", "equipamento"), ("modelo", "modelo"), ("numero_serie", "numero_serie"), ("placa", "placa"),
    ("renavam", "renavam"), ("marca", "marca"), ("fabricante", "fabricante"), ("ano", "ano"),
    ("revenda", "revenda"), ("selo", "selo"), ("inmetro", "inmetro"), ("observacao", "dados_adicionais"),
)


def _campos_da_ordem() -> None:
    """A OS ganha o veículo cadastrado, a quilometragem da visita, o selo e o Inmetro (colunas que já existiam)."""
    ordem = registry.get("svc.ordem")
    novos = {
        "veiculo_id": fields.Many2one("svc.veiculo", "Veículo cadastrado", check_company=True,
                                      domain=[["ativo", "=", True]]),
        "selo": fields.Char("Selo"),
        "inmetro": fields.Char("Inmetro"),
        "quilometragem": fields.Integer("Quilometragem"),
    }
    for nome, fld in novos.items():
        if nome not in ordem._fields:
            ordem._add_field(nome, fld)
    atende = ordem._fields["atende"]
    if "veiculo" not in [k for k, _l in atende.selection]:
        atende.selection.insert(0, ("veiculo", "Veículo"))       # "OS de: Veículo" só existe com a oficina
    if not any(k == "veiculo" for k, _l in SM.ATENDE):
        SM.ATENDE.insert(0, ("veiculo", "Veículo"))


def preparar_ordem_veiculo(env, vals, rec) -> None:
    """Escolheu o veículo: a OS copia os dados dele (placa, modelo, selo…) e o dono vira o cliente, se vazio."""
    if not vals.get("veiculo_id"):
        return
    veiculo = env["svc.veiculo"].browse([vals["veiculo_id"]])
    if not veiculo:
        return
    for origem, destino in _COPIA_VEICULO:
        if not vals.get(destino) and not (rec and getattr(rec, destino, None)):
            valor = getattr(veiculo, origem, None)
            if valor not in (None, ""):
                vals[destino] = valor
    if not vals.get("parceiro_id") and not (rec and rec.parceiro_id) and veiculo.cliente_id:
        vals["parceiro_id"] = veiculo.cliente_id


def conferir_ordem_veiculo(env, vals, rec, atende) -> None:
    """OS do veículo sem veículo não abre."""
    km = vals.get("quilometragem")
    if km not in (None, "") and int(km) < 0:
        raise SV.OsErro("A quilometragem não pode ser negativa.")
    veiculo_id = vals.get("veiculo_id", rec.veiculo_id if rec else None)
    if atende == "veiculo" and not veiculo_id and (not rec or "veiculo_id" in vals or "atende" in vals or not rec.veiculo_id):
        raise SV.OsErro("Na oficina, informe o veículo.")


def registrar_km(env, ordem_id) -> None:
    """Cada visita com quilometragem vira uma linha. Vazio não gera linha e não apaga as anteriores de outra OS."""
    ordem = env["svc.ordem"].browse([ordem_id])
    if not ordem or not ordem.veiculo_id:
        return
    Km = env["svc.veiculo_km"]
    achou = Km.search(Filter.eq("ordem_id", ordem.id), limit=1)
    km = ordem.quilometragem
    if km in (None, ""):
        if achou:
            achou.unlink()
        return
    vals = {"veiculo_id": ordem.veiculo_id, "data": ordem.data_entrada or SV._hoje(env), "quilometragem": int(km)}
    if achou:
        achou.write(vals)
    else:
        Km.create({**vals, "ordem_id": ordem.id})


_registrando = False


def _apos_gravar_km(records, action) -> None:
    """Gravou a OS com veículo ou quilometragem: o histórico de quilometragem do veículo acompanha."""
    global _registrando
    if _registrando or not records or records._name != "svc.ordem":
        return
    if not (action == "criado" or {"quilometragem", "veiculo_id", "data_entrada"} & set(getattr(records, "_touched", ()))):
        return
    _registrando = True
    try:
        for pid in records.ids:
            if pid:
                registrar_km(records.env, pid)
    finally:
        _registrando = False


def _ligar() -> None:
    _campos_da_ordem()
    S.registrar_ramo()
    if preparar_ordem_veiculo not in SV.PREPARADORES_ORDEM:
        SV.PREPARADORES_ORDEM.append(preparar_ordem_veiculo)
    if conferir_ordem_veiculo not in SV.CONFERIDORES_ORDEM:
        SV.CONFERIDORES_ORDEM.append(conferir_ordem_veiculo)
    if _apos_gravar_km not in post_write_hooks:
        post_write_hooks.append(_apos_gravar_km)
    if S.garantir_servicos not in SV.GARANTIDORES_RAMO.setdefault("oficina", []):
        SV.GARANTIDORES_RAMO["oficina"].append(S.garantir_servicos)


_ligar()
