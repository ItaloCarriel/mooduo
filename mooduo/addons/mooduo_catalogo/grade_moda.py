"""Modelos de moda e geração das combinações vendáveis no catálogo de produtos."""

from __future__ import annotations

import re
import unicodedata
from itertools import product

from mooduo.orm import Filter, Model, fields, registry

MAX_COMBINACOES = 200


def _eixo(texto, rotulo):
    valores = [" ".join(v.split()) for v in (texto or "").split(",")]
    if not all(valores):
        raise ValueError(f"Preencha {rotulo} com valores separados por vírgula.")
    if len({v.casefold() for v in valores}) != len(valores):
        raise ValueError(f"Há valores repetidos em {rotulo}.")
    return valores


def _codigo(texto):
    codigo = (texto or "").strip().upper()
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9._-]*", codigo):
        raise ValueError("Use letras sem acento, números, ponto, hífen ou sublinhado no código. Comece com letra ou número.")
    return codigo


def sugerir_sku(referencia, cor, tamanho):
    partes = []
    for valor in (cor, tamanho):
        letras = unicodedata.normalize("NFKD", valor).encode("ascii", "ignore").decode()
        partes.append(re.sub(r"[^A-Z0-9]+", "-", letras.upper()).strip("-"))
    return "-".join([referencia, *partes]) if all(partes) else ""


class ModeloModa(Model):
    _name = "catalogo.modelo_moda"
    _description = "Modelo de moda"
    _order = "nome, referencia"
    _company_scoped = True
    _sync_columns = True
    _sync_publish = True

    company_id = fields.Many2one("core.company", "Empresa", required=True)
    nome = fields.Char("Nome do modelo", required=True)
    referencia = fields.Char("Referência", required=True)
    cores = fields.Char("Cores", required=True)
    tamanhos = fields.Char("Tamanhos", required=True)
    preco_base = fields.Monetary("Preço inicial de venda", default=0)
    ncm_id = fields.Many2one("fiscal.ncm", "NCM", check_company=True)
    ativo = fields.Boolean("Ativo", default=True)
    variacoes_qtd = fields.Integer("Variações", readonly=True,
                                   compute=lambda rec: rec.env["core.produto"].search_count(Filter.eq("modelo_moda_id", rec.id)))
    origin_node_id = fields.UUID(readonly=True)
    version = fields.Integer(readonly=True)
    cloud_version = fields.Integer(readonly=True)
    hlc = fields.Char(readonly=True)
    sync_status = fields.Char(readonly=True)
    local_created_at = fields.Datetime(readonly=True)
    local_updated_at = fields.Datetime(readonly=True)
    cloud_synced_at = fields.Datetime(readonly=True)

    def combinacoes(self):
        return product(self.cores.split(", "), self.tamanhos.split(", "))

    def gerar(self, selecao):
        """Cria um lote de (cor, tamanho, SKU) em uma única transação."""
        from mooduo.addons.mooduo_settings.models import get_value

        if not selecao:
            raise ValueError("Marque pelo menos uma combinação.")
        if self.company_id != self.env.company_id:
            raise ValueError("Selecione a empresa do modelo antes de gerar as variações.")
        # Serializa com a edição dos eixos e relê os valores atuais do modelo.
        self.env.conn.execute("SELECT id FROM catalogo_modelo_moda WHERE id=%s FOR UPDATE", (self.id,))
        modelo = self.browse(self.id)
        if not modelo.ativo:
            raise ValueError("Ative o modelo antes de gerar variações.")
        if not modelo.ncm_id and get_value(self.env, "catalogo.exigir_ncm"):
            raise ValueError("Informe o NCM do modelo. A empresa exige NCM para cadastrar produtos.")
        permitidas = set(modelo.combinacoes())
        escolhidas = set()
        codigos = set()
        linhas = []
        for cor, tamanho, sku in selecao:
            par = (cor, tamanho)
            if par not in permitidas:
                raise ValueError("A combinação não pertence à grade atual. Confira as cores e os tamanhos.")
            if par in escolhidas:
                raise ValueError("A mesma combinação foi selecionada mais de uma vez.")
            escolhidas.add(par)
            sku = _codigo(sku)
            if sku in codigos:
                raise ValueError(f"O código {sku} está repetido. Use um SKU por variação.")
            codigos.add(sku)
            linhas.append({"company_id": modelo.company_id, "modelo_moda_id": modelo.id, "cor": cor,
                           "tamanho_moda": tamanho, "sku": sku, "nome": f"{modelo.nome} - {cor} - {tamanho}",
                           "preco_base": modelo.preco_base, "ncm_id": modelo.ncm_id})
        return self.env["core.produto"].create_batch(linhas)


def _modelo_vals(model, vals, rec):
    if "nome" in vals:
        vals["nome"] = (vals["nome"] or "").strip()
        if not vals["nome"]:
            raise ValueError("Preencha o nome do modelo.")
    if "referencia" in vals:
        vals["referencia"] = _codigo(vals["referencia"])
    if rec and not {"cores", "tamanhos"} & vals.keys():
        return vals
    atuais = (None, None)
    if rec:
        atuais = model.env.conn.execute("SELECT cores, tamanhos FROM catalogo_modelo_moda WHERE id=%s FOR UPDATE",
                                        (rec.id,)).fetchone()
    cores = _eixo(vals.get("cores", atuais[0]), "cores")
    tamanhos = _eixo(vals.get("tamanhos", atuais[1]), "tamanhos")
    if len(cores) * len(tamanhos) > MAX_COMBINACOES:
        raise ValueError(f"A grade comporta até {MAX_COMBINACOES} combinações por modelo.")
    if rec:
        ocupadas = model.env.conn.execute("SELECT cor, tamanho_moda FROM core_produto WHERE modelo_moda_id=%s",
                                          (rec.id,)).fetchall()
        if not set(ocupadas).issubset(product(cores, tamanhos)):
            raise ValueError("Mantenha as cores e tamanhos das variações já cadastradas.")
    vals.update(cores=", ".join(cores), tamanhos=", ".join(tamanhos))
    return vals


def _variacao_vals(model, vals, rec):
    atual = rec._records[0] if rec else {}
    pai = vals.get("modelo_moda_id") or atual.get("modelo_moda_id")
    if not pai:
        return vals
    if rec:
        for campo in ("modelo_moda_id", "company_id", "cor", "tamanho_moda"):
            if campo in vals and vals[campo] != atual[campo]:
                raise ValueError("A empresa, o modelo, a cor e o tamanho identificam a variação e não podem mudar.")
    else:
        # A escrita direta pelo ORM também respeita os atributos definidos no modelo.
        eixo = model.env.conn.execute("SELECT cores, tamanhos, ativo FROM catalogo_modelo_moda WHERE id=%s FOR SHARE",
                                      (pai,)).fetchone()
        if not eixo or not eixo[2] or vals.get("cor") not in eixo[0].split(", ") or vals.get("tamanho_moda") not in eixo[1].split(", "):
            raise ValueError("Escolha uma combinação de cor e tamanho do modelo ativo.")
    if "sku" in vals:
        vals["sku"] = _codigo(vals["sku"])
    return vals


ModeloModa._vals_hooks.append(_modelo_vals)
Produto = registry.get("core.produto")
Produto._add_field("modelo_moda_id", fields.Many2one("catalogo.modelo_moda", "Modelo de moda", check_company=True))
Produto._add_field("tamanho_moda", fields.Char("Tamanho"))
Produto._vals_hooks.append(_variacao_vals)
