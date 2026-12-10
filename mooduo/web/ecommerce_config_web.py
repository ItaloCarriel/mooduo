"""Retaguarda da loja: usa lista e ficha nativas do Mooduo."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from psycopg.errors import UniqueViolation

from ..addons.mooduo_ecommerce import configuracao as config
from ..addons.mooduo_ecommerce.servico import instalada

router = APIRouter()
BASE = "/site/ecommerce/config"
TELAS = ("entregas", "cep", "pagamentos", "tokens", "atributos", "faixas-produtos", "opcoes", "listas")
AJUDAS = {
    "entregas": "Retirada é sempre gratuita. Para entrega, informe o valor e, se necessário, cadastre prefixos de CEP.",
    "cep": "Na entrega, o CEP precisa começar com um prefixo ativo quando o método tem regras. "
           "Método sem nenhuma regra atende qualquer CEP válido. Desativar todas as regras bloqueia a entrega.",
    "pagamentos": "Meios manuais: a loja recebe o pedido, mas não processa nem confirma pagamentos.",
    "tokens": "O e-commerce não tem provedor de tokenização conectado. Não é possível guardar cartão pelo Mooduo.",
    "atributos": "Crie atributos como Cor e Tamanho e vincule os valores a produtos do catálogo.",
    "valores": "Vincule um valor a um SKU. Para vender variantes, publique cada SKU separadamente.",
    "faixas-produtos": "Crie faixas como Novidade ou Oferta para destacar produtos na vitrine.",
    "faixas-vinculos": "Vincule uma faixa por SKU. Somente faixas e vínculos ativos aparecem na vitrine.",
    "opcoes": "Defina a quantidade mínima e máxima permitida por produto no carrinho.",
    "listas": "A lista ativa marcada como padrão define os preços da loja. Sem regra para um SKU, vale seu preço de varejo.",
    "precos": "Defina o preço de um SKU para uma lista de preços.",
}
RELACIONADOS = {
    "entregas": ("Prefixos de CEP", "cep"), "atributos": ("Valores por produto", "valores"),
    "listas": ("Preços por produto", "precos"), "faixas-produtos": ("Faixas por SKU", "faixas-vinculos"),
}


def menus_config():
    return [(config.SECOES[s][1] if s != "tokens" else "Tokens de pagamentos", f"{BASE}/{s}") for s in TELAS]


def _web():
    from .app import env_of, load_context, render, toast

    return env_of, load_context, render, toast


def _guard(env, ctx):
    if not env.company_id:
        raise HTTPException(403, "Selecione a empresa ativa da loja.")
    if not instalada(env):
        raise HTTPException(404, "E-commerce não instalado.")
    if not ctx["user"]["is_admin"]:
        raise HTTPException(403, "Apenas administradores configuram a loja.")


def _section(secao, *, tokens=False):
    if secao not in config.SECOES and not (tokens and secao == "tokens"):
        raise HTTPException(404)
    return config.SECOES.get(secao, (None, "Tokens de pagamentos", ()))


@router.get(BASE)
def configuracoes(request: Request):
    env_of, load_context, _render, _toast = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        _guard(env, ctx)
    return RedirectResponse(BASE + "/entregas", status_code=303)


@router.get(BASE + "/{secao}", response_class=HTMLResponse)
def lista(request: Request, secao: str, q: str = Query("", max_length=120),
          pagina: int = Query(1, ge=1, le=10000)):
    _, titulo, campos = _section(secao, tokens=True)
    env_of, load_context, render, _toast = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        _guard(env, ctx)
        linhas = [] if secao == "tokens" else config.listar_configuracoes(env, secao, q.strip(), pagina)
    return render(request, "ecommerce_config_lista.html", ctx, titulo=titulo, campos=campos, linhas=linhas[:50],
                  mais=len(linhas) > 50, q=q, pagina=pagina, root=BASE, secao=secao, ajuda=AJUDAS[secao],
                  relacionados=RELACIONADOS.get(secao), secoes=menus_config(), cores=config.PALETA_FAIXAS)


def _ficha(request, secao, rid=None):
    _, titulo, campos = _section(secao)
    env_of, load_context, render, _toast = _web()
    ctx = load_context(request)
    with env_of(ctx) as env:
        _guard(env, ctx)
        lista = config.listar_configuracoes(env, secao, rid=rid) if rid is not None else []
        if rid is not None and not lista:
            raise HTTPException(404, "Registro não encontrado nesta empresa.")
        registro = lista[0] if lista else {"ativo": True, "valor": "", "minimo": 1, "maximo": 99}
        escolhas = {nome: config.escolhas_relacionadas(env, tipo)
                    for nome, _rotulo, tipo in campos if tipo in config.OPCOES_REL}
    return render(request, "ecommerce_config_ficha.html", ctx, titulo=titulo, campos=campos, registro=registro,
                  escolhas=escolhas, rid=rid, root=BASE, secao=secao, ajuda=AJUDAS[secao], cores=config.PALETA_FAIXAS)


@router.get(BASE + "/{secao}/novo", response_class=HTMLResponse)
def novo(request: Request, secao: str):
    return _ficha(request, secao)


@router.get(BASE + "/{secao}/{rid:uuid}", response_class=HTMLResponse)
def ficha(request: Request, secao: str, rid: uuid.UUID):
    return _ficha(request, secao, rid)


async def _salvar(request, secao, rid=None):
    _section(secao)
    env_of, load_context, _render, toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            _guard(env, ctx)
            form = await request.form(max_files=0, max_fields=24)
            rid = config.salvar_configuracao(env, secao, form, rid)
    except config.ConfiguracaoErro as exc:
        toast(request, "error", str(exc))
    except UniqueViolation:
        toast(request, "error", "Já existe um registro igual nesta empresa. Edite o registro existente.")
    else:
        toast(request, "success", "Configuração salva.")
    suffix = str(rid) if rid else "novo"
    return RedirectResponse(f"{BASE}/{secao}/{suffix}", status_code=303)


@router.post(BASE + "/{secao}")
async def criar(request: Request, secao: str):
    return await _salvar(request, secao)


@router.post(BASE + "/{secao}/{rid:uuid}")
async def salvar(request: Request, secao: str, rid: uuid.UUID):
    return await _salvar(request, secao, rid)
