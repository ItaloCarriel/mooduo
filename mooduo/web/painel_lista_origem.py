"""Recortes das listagens nativas para indicadores de Restaurante e Loja de roupas."""

from __future__ import annotations

from datetime import date
from urllib.parse import urlencode
from uuid import UUID

from fastapi import HTTPException

from ..orm import Filter

PARAMS = ("dp_comanda", "dp_comanda_dias", "dp_comanda_chave",
          "dp_moda", "dp_moda_inicio", "dp_moda_fim", "dp_moda_modelo", "dp_moda_classe")
COMANDAS = {
    "vendas": "Comandas fechadas", "ticket": "Comandas do ticket médio",
    "taxa": "Comandas com fechamento no período", "abertas": "Comandas abertas agora",
    "canceladas": "Comandas canceladas", "tipo": "Comandas por tipo", "pico": "Comandas por hora",
}
TIPOS = {"salao": "Salão", "retirada": "Retirada", "delivery": "Delivery"}
DESTINOS_MODA = {"loja.variacao": "variacoes", "fin.movimento": "vendas"}


def url_comandas(dias, recorte, chave=""):
    if recorte not in COMANDAS:
        return None
    return "/restaurante?" + urlencode({"view": "list", "pd": "1", "dp_comanda": recorte,
                                       "dp_comanda_dias": dias, "dp_comanda_chave": chave})


def url_moda(destino, inicio, fim, modelo, classe=""):
    base = "/loja-roupas/variacoes" if destino == "variacoes" else "/financeiro/movimentos"
    return base + "?" + urlencode({"view": "list", "pd": "1", "dp_moda": destino, "dp_moda_inicio": inicio,
                                   "dp_moda_fim": fim, "dp_moda_modelo": modelo or "", "dp_moda_classe": classe})


def origem(model, p):
    if model == "rest.comanda" and p.get("dp_comanda"):
        return "restaurante"
    if (alvo := DESTINOS_MODA.get(model)) is not None and p.get("dp_moda") == alvo:
        return "moda"
    return ""


def _dados_comanda(p):
    recorte = p.get("dp_comanda", "")
    dias = p.get("dp_comanda_dias", "")
    chave = p.get("dp_comanda_chave", "")
    if recorte not in COMANDAS or dias not in ("1", "7", "30"):
        raise HTTPException(404)
    if recorte == "tipo" and chave not in TIPOS:
        raise HTTPException(404)
    if recorte == "pico" and chave not in {str(hora) for hora in range(24)}:
        raise HTTPException(404)
    return recorte, int(dias), chave


def _dados_moda(p):
    destino = p.get("dp_moda")
    classe = p.get("dp_moda_classe", "")
    if (classe and classe not in ("A", "B", "C")) or (destino == "vendas" and classe):
        raise HTTPException(404)
    try:
        inicio = date.fromisoformat(p.get("dp_moda_inicio", ""))
        fim = date.fromisoformat(p.get("dp_moda_fim", ""))
        modelo = UUID(p["dp_moda_modelo"]) if p.get("dp_moda_modelo") else None
    except ValueError as exc:
        raise HTTPException(404) from exc
    if fim < inicio:
        raise HTTPException(404)
    return destino, inicio, fim, modelo, classe


def filtro_lista(env, model, p):
    fonte = origem(model, p)
    if fonte == "restaurante":
        from ..addons.mooduo_pos_restaurant import painel as rest
        from .restaurante_nav import CATEGORIA, papeis_do_usuario

        recorte, dias, chave = _dados_comanda(p)
        if recorte in ("taxa", "pico", "tipo", "canceladas"):
            if not (env.acesso.e_super() or env.acesso.tem_grupo(CATEGORIA, "Gerente")):
                raise HTTPException(403)
        elif (papeis := papeis_do_usuario(env)) is not None and not ({"Caixa", "Gerente"} & papeis):
            raise HTTPException(403)
        return Filter.in_("id", rest.ids_comandas_do_indicador(env, dias, recorte, chave))
    if fonte == "moda":
        from ..addons.mooduo_core import segmentos
        from ..addons.mooduo_loja_roupas import relatorios as rel
        from ..addons.mooduo_loja_roupas.acesso import exigir_vendas

        if (not env.company_id or "loja.variacao" not in env
                or "mooduo_loja_roupas" in segmentos.desligados(env.conn, env.company_id)):
            raise HTTPException(404)
        exigir_vendas(env)
        destino, inicio, fim, modelo, classe = _dados_moda(p)
        if destino == "vendas":
            ids = (row[0] for row in rel._documentos_vendidos(env, inicio, fim, modelo))
        else:
            linhas = rel.classificar_abc(rel.vendas_por_variacao(env, inicio, fim, modelo))
            ids = (r["variacao_id"] for r in linhas if not classe or r["classe"] == classe)
        return Filter.in_("id", ids)
    return Filter.TRUE


def facet_lista(model, p):
    fonte = origem(model, p)
    if fonte == "restaurante":
        recorte, dias, chave = _dados_comanda(p)
        sufixo = (f" · {TIPOS[chave]}" if recorte == "tipo" else
                  f" · {int(chave):02d}h" if recorte == "pico" else "")
        periodo = "" if recorte == "abertas" else f" · {'hoje' if dias == 1 else f'{dias} dias'}"
        return COMANDAS[recorte] + sufixo + periodo
    if fonte == "moda":
        destino, inicio, fim, modelo, classe = _dados_moda(p)
        titulo = "Vendas da Loja de roupas" if destino == "vendas" else "Variações vendidas"
        return (titulo + (f" · Classe {classe}" if classe else "") + (" · Modelo selecionado" if modelo else "")
                + f" · {inicio:%d/%m/%Y} a {fim:%d/%m/%Y}")
    return None
