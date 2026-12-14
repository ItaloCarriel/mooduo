"""Contratos de escrita do MCP, declarados no manifesto de cada módulo (seção ``mcp:``) e revisados em PR.

Formato::

    mcp:
      contrato:
        venda.pedido:
          operacoes: [criar, alterar]      # arquivar só vale para cadastro com ativo/deleted_at e sem situação
          campos: [parceiro_id, data, ref]
          linhas: {item_ids: venda.item}   # one2many por comando (criar/alterar/excluir)
        venda.item:
          grade: true                      # só entra pela grade do pai
          campos: [produto_id, quantidade]

Módulo novo nasce só com leitura: sem contrato não há _criar/_alterar/_arquivar.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml

from ...config import settings
from ...orm.registry import registry
from . import denylist as D

OPERACOES = ("criar", "alterar", "arquivar")


@lru_cache(maxsize=1)
def manifestos_brutos() -> dict:
    out = {}
    for mf in sorted(Path(settings.addons_path).glob("*/mooduo_module.yaml")):
        data = yaml.safe_load(mf.read_text(encoding="utf-8")) or {}
        if isinstance(data, dict) and data.get("name"):
            out[data["name"]] = data
    return out


def modelos_do_modulo(modulo: str) -> list[str]:
    """Modelos declarados no manifesto + os definidos no código do módulo + os do contrato dele."""
    dados = manifestos_brutos().get(modulo) or {}
    nomes = set(x for x in (dados.get("models") or []) if isinstance(x, str))
    pacote = f"mooduo.addons.{modulo}."
    for nome in registry:
        cls = registry[nome]
        if getattr(cls, "__module__", "").startswith(pacote):
            nomes.add(nome)
    nomes |= {m for m, c in contratos().items() if c["modulo"] == modulo}
    return sorted(n for n in nomes if n in registry)


def _campos_validos(cls, campos) -> tuple[str, ...]:
    return tuple(c for c in campos if isinstance(c, str) and D.campo_gravavel(cls, c))


@lru_cache(maxsize=1)
def contratos() -> dict:
    """{modelo: {modulo, operacoes, campos, linhas, grade, invalidos}} só com o que passa pela denylist."""
    out = {}
    for modulo, dados in manifestos_brutos().items():
        secao = (dados.get("mcp") or {}).get("contrato") or {}
        for modelo, c in secao.items():
            if modelo not in registry or not isinstance(c, dict):
                continue
            cls = registry[modelo]
            pedidos = [x for x in (c.get("campos") or [])]
            campos = _campos_validos(cls, pedidos)
            linhas = {k: v for k, v in (c.get("linhas") or {}).items()
                      if isinstance(cls._fields.get(k), D.F.One2many) and cls._fields[k].editable
                      and cls._fields[k].comodel == v}
            ops = tuple(o for o in (c.get("operacoes") or ()) if o in OPERACOES)
            if "arquivar" in ops and (D.tem_situacao(cls) or not (
                    "deleted_at" in cls._fields or isinstance(cls._fields.get("ativo"), D.F.Boolean))):
                ops = tuple(o for o in ops if o != "arquivar")
            out[modelo] = {"modulo": modulo, "operacoes": () if c.get("grade") else ops, "campos": campos,
                           "linhas": linhas, "grade": bool(c.get("grade")),
                           "invalidos": tuple(sorted(set(pedidos) - set(campos)))}
    return out


def contrato(modelo: str) -> dict | None:
    c = contratos().get(modelo)
    return c if c and D.modelo_gravavel(modelo) else None
