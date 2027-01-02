"""Telas genéricas de cadastro (lista/kanban/formulário) desenhadas pelas visões.

Produtos, Clientes e os modelos criados no Studio usam o mesmo caminho:
``views.resolve`` (base + herança) → ``renderer`` → templates ``record_*.html``.
Cada modelo pode ter uma limpeza própria (``CLEAN``) com as regras do negócio.
"""

from __future__ import annotations

import json
import uuid
from decimal import Decimal

from fastapi import APIRouter, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from markupsafe import Markup

from .. import views as V
from ..orm import AccessError, Filter, fields as F, registry
from ..orm.domain import Raw
from ..orm.operacoes import modo_lab
from ..orm.safe_api import parse_domain
from . import custo_seletor_lab as CUSTO
from . import custo_lista_lab as CUSTO_LISTA
from . import custo_form_lab as CUSTO_FORM
from . import custo_compras_lista_lab as COMPRAS_LISTA
from . import custo_compras_form_lab as COMPRAS_FORM
from .app import (PAGE_SIZE, company_label, company_setting, eh_celular, env_of, friendly_error, load_context,
                  neighbours, only_digits, pick_view, plural, record_log, render, templates, toast, url_with)
from .renderer import FormHelper, ListHelper, SearchSpec, image_type, nested_fields, nome_empresa_curto, perfil_do_env, podar_grupos
from . import busca_avancada as BUSCA
from . import regras_venda as REGRAS_VENDA

router = APIRouter()


# --------------------------------------------------------------------------- regras por modelo
def _clean_produto(env, vals: dict, rec=None) -> dict:
    nome = (vals.get("nome") if "nome" in vals else (rec.nome if rec else "")) or ""
    sku = (vals.get("sku") if "sku" in vals else (rec.sku if rec else "")) or ""
    if not nome.strip() or not sku.strip():
        raise ValueError("Preencha o nome e o código do produto.")
    if "sku" in vals:
        vals["sku"] = sku.strip().upper()
    for k in ("gtin", "cfop_saida", "cfop_entrada", "natureza_receita", "imposto_seletivo_cst",
              "imposto_seletivo_classe_tributaria", "codigo_barras_abatimento"):
        if k in vals:
            vals[k] = only_digits(vals[k])
    if "uom" in vals:
        vals["uom"] = (vals["uom"] or "un").strip().lower()
    if "preco_base" in vals and vals["preco_base"] is None:
        vals["preco_base"] = Decimal("0.00")
    field = "ncm_id" if "ncm_id" in registry.get("core.produto")._fields else "ncm"
    ncm = vals[field] if field in vals else (getattr(rec, field) if rec else None)
    if not ncm:
        from ..addons.mooduo_settings.models import get_value

        if get_value(env, "catalogo.exigir_ncm"):
            raise ValueError("Preencha o NCM (aba Cadastro): esta empresa exige NCM nos produtos.")
    return vals


def _clean_codigo(n: int, label: str):
    def clean(env, vals: dict, rec=None) -> dict:
        if "codigo" in vals:
            vals["codigo"] = only_digits(vals["codigo"])
            if not vals["codigo"] or len(vals["codigo"]) != n:
                raise ValueError(f"{label} precisa ter {n} números, sem pontos.")
        return vals
    return clean


def _clean_parceiro(env, vals: dict, rec=None) -> dict:
    from ..addons.mooduo_clientes.models import preparar_pessoa

    return preparar_pessoa(env, vals, rec)


def _clean_usuario(env, vals: dict, rec=None) -> dict:
    """Login é o e-mail da pessoa; só o admin (e login antigo inalterado) fica sem e-mail."""
    import re

    if "login" not in vals:
        return vals
    login = (vals.get("login") or "").strip().lower()
    if login == "admin" or (rec and login == (rec.login or "")):
        return vals
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", login):
        raise ValueError("Usuário: use um e-mail válido para entrar (ex.: viviane@loja.com.br). "
                         "Só o admin fica sem e-mail.")
    vals["login"] = login
    return vals


def _clean_usuario_integrado(env, vals, rec=None):
    vals = _clean_usuario(env, vals, rec)
    # Um cadastro novo pode receber o parceiro pelo hook de criação; o vínculo
    # resolvido é validado antes do commit. Um vínculo manual nunca pula a validação.
    if rec is not None or vals.get("parceiro_id"):
        return REGRAS_VENDA.limpar_usuario_interno(env, vals, rec)
    return vals


CONFIG = {
    "core.produto": {
        "base": "/produtos", "title": "Produtos", "one": "produto", "plural": "produtos", "app": "catalogo",
        "new_title": "Novo produto", "new_label": "Cadastrar produto",
        "empty_title": "Nenhum produto ainda nesta empresa.", "empty_text": "Cadastre o primeiro produto para começar a vender.",
        "archive_one": "some das listas e do caixa, mas o histórico continua salvo.",
        "archive_many": "Os produtos selecionados somem das listas e do caixa, mas o histórico continua salvo.",
        "default_view": "list", "view_key": "produtos", "clean": _clean_produto,
        "share_setting": "catalogo.compartilhar_padrao",
    },
    "core.parceiro": {
        "base": "/clientes", "title": "Clientes", "one": "cliente", "plural": "clientes", "app": "contatos",
        "new_title": "Novo cliente", "new_label": "Cadastrar cliente",
        "empty_title": "Nenhum cliente ainda nesta empresa.", "empty_text": "Cadastre o primeiro cliente.",
        "archive_one": "some das listas, mas o histórico continua salvo.",
        "archive_many": "Os clientes selecionados somem das listas, mas o histórico continua salvo.",
        "default_view": "list", "view_key": "clientes", "clean": _clean_parceiro,
        "share_setting": "contatos.compartilhar_padrao",
    },
}


def _aux(base, title, one, plural, new_label, clean=None, empty_text="", female=False):
    art = "a" if female else "o"
    return {"base": base, "title": title, "one": one, "plural": plural, "app": "catalogo",
            "new_title": f"Nov{art} {one}", "new_label": new_label,
            "empty_title": f"Nenhum{'a' if female else ''} {one} cadastrad{art} ainda.",
            "empty_text": empty_text or f"Cadastre {'a' if female else 'o'} primeir{art} {one}.", "female": female,
            "archive_one": "some das buscas do cadastro de produto; os produtos que já usam continuam iguais.",
            "archive_many": "Os registros selecionados somem das buscas; os produtos que já usam continuam iguais.",
            "default_view": "list", "view_key": base.strip("/").replace("/", "_"), "clean": clean, "share_setting": None}


def _cli(base, title, one, plural, new_label, *, female=False, empty_text=""):
    cfg = _aux(base, title, one, plural, new_label, empty_text=empty_text, female=female)
    cfg["app"] = "contatos"
    cfg["archive_one"] = "some das listas, mas o histórico continua salvo."
    cfg["archive_many"] = "Os registros selecionados somem das listas, mas o histórico continua salvo."
    return cfg


def _fin(base, title, one, plural, new_label, *, female=False, empty_text="", **extra):
    cfg = _aux(base, title, one, plural, new_label, empty_text=empty_text, female=female)
    cfg["app"] = "financeiro"
    cfg["archive_one"] = "some das listas. O histórico que já usou este cadastro continua salvo."
    cfg["archive_many"] = "Os registros selecionados somem das listas. O histórico continua salvo."
    cfg.update(extra)
    return cfg


CONFIG.update({
    "fiscal.ncm": _aux("/catalogo/ncm", "NCM", "NCM", "NCMs", "Cadastrar NCM", _clean_codigo(8, "O NCM"),
                       "Os produtos só escolhem NCMs cadastrados aqui."),
    "fiscal.cest": _aux("/catalogo/cest", "CEST", "CEST", "CESTs", "Cadastrar CEST", _clean_codigo(7, "O CEST")),
    "fiscal.grupo_tributacao": _aux("/catalogo/grupos-tributacao", "Grupos de tributação", "grupo de tributação",
                                    "grupos de tributação", "Cadastrar grupo",
                                    empty_text="O grupo leva a tributação da reforma (IBS/CBS) para os produtos."),
    "catalogo.fabricante": _aux("/catalogo/fabricantes", "Fabricantes", "fabricante", "fabricantes",
                                "Cadastrar fabricante"),
    "catalogo.categoria": {**_aux("/catalogo/categorias", "Categorias", "categoria", "categorias", "Cadastrar categoria", female=True,
                                  empty_text="A categoria agrupa os produtos no catálogo e no cardápio do restaurante, e pode ter foto."),
                           "default_view": "kanban"},
    "catalogo.marca": _aux("/catalogo/marcas", "Marcas", "marca", "marcas", "Cadastrar marca", female=True),
    "etiqueta.gerencial": _aux("/cadastros/etiquetas", "Etiquetas gerenciais", "etiqueta", "etiquetas",
                               "Cadastrar etiqueta", female=True),
    "catalogo.linha": _aux("/catalogo/linhas", "Linhas", "linha", "linhas", "Cadastrar linha", female=True),
    "catalogo.sublinha": _aux("/catalogo/sublinhas", "Sublinhas", "sublinha", "sublinhas", "Cadastrar sublinha",
                              female=True),
    "entrada.cfop": dict(_aux("/entrada/tabelas/cfops", "CFOP", "CFOP", "CFOP", "Cadastrar CFOP",
                             empty_text="Tabela vigente de CFOP, com 4 números como na NF-e. A ação automática lê o de-para em CFOP de entrada."),
                        app="entrada"),
    "entrada.cfop_regra": dict(_aux("/entrada/tabelas/cfop", "Padronização de CFOP", "regra de CFOP",
                                  "regras de CFOP", "Cadastrar regra", female=True,
                                  empty_text="Uma tabela só: CFOP do fornecedor → CFOP de entrada e CFOP de devolução (venda e compra). Ex.: 5102 entra como 1102 e a devolução de venda usa 1202. Sem regra, vale o de-para usual (5→1, 6→2; 5102→1202)."),
                              app="entrada"),
    "catalogo.tipo_produto": _aux("/catalogo/tipos-produto", "Tipos de produto", "tipo de produto",
                                 "tipos de produto", "Cadastrar tipo",
                                 empty_text="Cada tipo leva a conta de despesa, de receita, de CMV e de estoque. O produto escolhe um deles."),
    "clientes.classe": _cli("/clientes/classes", "Classes de cliente", "classe de cliente", "classes de cliente",
                            "Cadastrar classe", female=True,
                            empty_text="A classe define a negociação por produto e lista os clientes dela."),
    "clientes.grupo": _cli("/clientes/grupos", "Grupos de clientes", "grupo de clientes", "grupos de clientes",
                           "Cadastrar grupo"),
    "clientes.classe_fiscal": _cli("/clientes/classes-fiscais", "Classes fiscais", "classe fiscal", "classes fiscais",
                                   "Cadastrar classe fiscal", female=True),
    "clientes.pais": _cli("/clientes/paises", "Países", "país", "países", "Cadastrar país",
                          empty_text="O país reúne os estados. O Brasil já vem cadastrado."),
    "clientes.estado": _cli("/clientes/estados", "Estados", "estado", "estados", "Cadastrar estado",
                            empty_text="Cada estado pertence a um país. As UFs do Brasil já vêm cadastradas."),
    "clientes.cidade": _cli("/clientes/cidades", "Cidades", "cidade", "cidades", "Cadastrar cidade", female=True,
                            empty_text="Municípios do IBGE, cada um no seu estado e país."),
    "clientes.avulso": _cli("/clientes/avulsos", "Clientes avulsos", "cliente avulso", "clientes avulsos",
                            "Cadastrar avulso",
                            empty_text="No cupom: nome, endereço, documento e e-mail. No posto, também inscrição, placa e km."),
    "fin.grupo_conta": _fin("/financeiro/grupos", "Grupo de Contas", "grupo de contas", "grupos de contas",
                            "Cadastrar grupo",
                            empty_text="O grupo cobre um intervalo de códigos. A conta entra sozinha, pelo prefixo."),
    "fin.conta": _fin("/financeiro/contas", "Plano de Contas", "conta", "contas", "Cadastrar conta", female=True,
                      empty_text="Código, nome e tipo. O grupo é calculado pelo prefixo do código."),
    "fin.regra_contabil": _fin("/financeiro/regras-contabeis", "Regras contábeis", "regra contábil", "regras contábeis",
                               "Nova regra", female=True, no_archive=True,
                               empty_text="A conta de débito e a de crédito de cada movimentação do sistema, por regime."),
    "venda.pedido": _fin("/vendas", "Pedidos de venda", "pedido de venda", "pedidos de venda",
                         "Novo pedido", empty_text="Confirme o pedido e depois gere a fatura de cliente.",
                         clean=REGRAS_VENDA.limpar_pedido_venda,
                         no_archive=True, select=True, app="vendas", lista_no_celular=True,
                         stages=[("rascunho", "Rascunho"), ("confirmado", "Confirmado"), ("faturado", "Faturado")]),
    "compra.pedido": _fin("/compras", "Pedidos de compra", "pedido de compra", "pedidos de compra",
                          "Novo pedido", empty_text="Ao confirmar, nasce a fatura de fornecedor ligada a este pedido.",
                          no_archive=True, select=True, app="compras",
                          stages=[("rascunho", "Rascunho"), ("confirmado", "Confirmado"), ("faturado", "Faturado")]),
    "fin.movimento": _fin("/financeiro/movimentos", "Faturas e lançamentos", "lançamento", "lançamentos",
                          "Novo lançamento",
                          empty_text="Fatura de cliente, fatura de fornecedor ou lançamento de débito e crédito.",
                          no_archive=True, select=True, clean=REGRAS_VENDA.limpar_fatura_cliente,
                          stages=[("rascunho", "Rascunho"), ("lancado", "Lançado")]),
    "ped.carrinho": _fin("/carrinhos", "Carrinhos", "carrinho", "carrinhos", "Novo carrinho", no_archive=True, app="vendas",
                         empty_text="O carrinho nasce quando um pedido de venda ou de compra é confirmado.",
                         stages=[("pendente", "Pendente"), ("parcial", "Parcial"), ("concluido", "Concluído")]),
    "fin.banco": _fin("/financeiro/bancos", "Bancos", "banco", "bancos", "Novo banco",
                      empty_text="Os principais bancos do Brasil já vêm cadastrados.", no_archive=True),
    "fin.conta_bancaria": _fin("/financeiro/contas-bancarias", "Contas bancárias", "conta bancária", "contas bancárias",
                               "Nova conta bancária", female=True, no_archive=True,
                               empty_text="Cadastre a conta do banco e escolha ela no diário (ex.: Banco Sicoob)."),
    "fin.diario": _fin("/financeiro/diarios", "Diários", "diário", "diários", "Novo diário",
                       empty_text="Banco Sicoob, Caixa, Vendas, Compras… O pagamento escolhe o diário e usa a conta padrão dele.",
                       no_archive=True),
    "fin.movimento_linha": _fin("/financeiro/lancamentos", "Itens de diário", "lançamento contábil", "lançamentos contábeis",
                                "Novo lançamento", no_archive=True, select=True,
                                bulk_buttons=[("Gerar fatura de comissão", "/financeiro/lancamentos/gerar-comissao")],
                                empty_text="Os lançamentos nascem das faturas e dos lançamentos manuais."),
    "fin.parcela": _fin("/financeiro/parcelas", "Parcelas", "parcela", "parcelas", "Nova parcela", female=True, no_archive=True,
                        empty_text="As parcelas nascem da condição de pagamento da fatura."),
    "svc.ordem": _fin(
        "/servicos", "Ordens de serviço", "ordem de serviço", "ordens de serviço", "Nova OS", female=True,
        empty_text="Abra a OS, monte o orçamento de peças e mão de obra e receba pela fatura de cliente.",
        no_archive=True, select=True, app="servicos", periodo=True,
        list_links=[("Lista simples", "/servicos/listas/simples"),
                    ("Lista agrupada", "/servicos/listas/cliente"),
                    ("Lista por funcionário", "/servicos/listas/funcionario")],
        stages=[("aberta", "Aberta"), ("fechada", "Fechada"), ("cancelada", "Cancelada")]),
    "svc.papel": _fin(
        "/servicos/acessos", "Acesso aos serviços", "acesso", "acessos", "Cadastrar acesso", app="servicos",
        active_field="ativo",
        empty_text="Escolha o papel de cada usuário: atendente, técnico (só as OS dele) ou gerente."),
    "svc.apontamento": _fin(
        "/servicos/apontamentos", "Apontamentos de horas", "apontamento", "apontamentos", "Novo apontamento",
        app="servicos", no_archive=True,
        empty_text="O técnico inicia e para o tempo na OS; aqui ficam todas as horas, por técnico."),
    "svc.recurso": _fin(
        "/servicos/recursos", "Recursos da agenda", "recurso", "recursos", "Cadastrar recurso",
        app="servicos", active_field="ativo",
        empty_text="Box, bancada, sala… cada recurso vira uma coluna da agenda."),
    "svc.agendamento": _fin(
        "/servicos/agendamentos", "Agendamentos", "agendamento", "agendamentos", "Novo agendamento",
        app="servicos", no_archive=True,
        empty_text="Reserve o horário do cliente; no dia, gere a OS pelo botão do agendamento.",
        stages=[("agendado", "Agendado"), ("chegou", "Chegou"), ("concluido", "Concluído")]),
    "svc.tipo": _fin(
        "/servicos/tipos", "Tipos de atendimento", "tipo de atendimento", "tipos de atendimento", "Cadastrar tipo",
        app="servicos", active_field="ativo",
        empty_text="Cada tipo (oficina, assistência técnica, banho e tosa…) liga ou desliga o que a OS exige."),
    "svc.ativo_tipo": _fin(
        "/servicos/tipos-ativo", "Tipos de ativo", "tipo de ativo", "tipos de ativo", "Cadastrar tipo de ativo",
        app="servicos", active_field="ativo",
        empty_text="Veículo, aparelho, pet… cada tipo tem o seu identificador e os seus atributos."),
    "svc.ativo": _fin(
        "/servicos/ativos", "Ativos dos clientes", "ativo do cliente", "ativos dos clientes", "Cadastrar ativo",
        app="servicos", active_field="ativo",
        empty_text="O que o cliente traz para atendimento: veículo, aparelho, pet…"),
    "svc.situacao": _fin(
        "/servicos/situacoes", "Situações", "situação", "situações", "Cadastrar situação", female=True,
        app="servicos", active_field="ativo",
        empty_text="A cor e a fase de cada situação da consulta. Aberta, em execução, fechada e cancelada já vêm prontas."),
    "svc.veiculo": _fin(
        "/servicos/veiculos", "Veículos", "veículo", "veículos", "Cadastrar veículo",
        app="oficina", active_field="ativo",
        empty_text="Cliente, modelo, placa, Renavam, marca e ano. A quilometragem fica no histórico de cada visita."),
    "svc.veiculo_modelo": _fin(
        "/servicos/veiculos/modelos", "Modelos de veículo", "modelo de veículo", "modelos de veículo", "Cadastrar modelo",
        app="oficina", active_field="ativo",
        empty_text="O modelo sabe a marca e o fabricante: ao escolher o modelo no veículo, os dois vêm junto."),
    "svc.veiculo_marca": _fin(
        "/servicos/veiculos/marcas", "Marcas de veículo", "marca de veículo", "marcas de veículo", "Cadastrar marca",
        app="oficina", active_field="ativo", female=True,
        empty_text="A marca sabe o fabricante."),
    "svc.veiculo_fabricante": _fin(
        "/servicos/veiculos/fabricantes", "Fabricantes de veículo", "fabricante de veículo", "fabricantes de veículo",
        "Cadastrar fabricante", app="oficina", active_field="ativo"),
    "svc.equipamento": _fin(
        "/servicos/equipamentos", "Equipamentos", "equipamento", "equipamentos", "Cadastrar equipamento",
        app="servicos", active_field="ativo",
        empty_text="Cliente, modelo, série ou placa, Renavam, marca, fabricante e ano. A OS sugere estes dados."),
    "svc.checklist": _fin(
        "/servicos/checklist", "Checklist", "item de checklist", "itens de checklist", "Cadastrar item",
        app="servicos", active_field="ativo",
        empty_text="Descrição e grupo. Item inativo não entra numa OS nova."),
})


def _company_extra(env, rec) -> dict:
    """Fuso e moeda da empresa (configurações dela, com herança da matriz) para a tela."""
    try:
        from ..addons.mooduo_settings.models import company_form_values

        vals = company_form_values(env, rec.id if rec else None)
    except Exception:  # noqa: BLE001 — módulo de configurações ausente
        return {}
    vals.pop("__herdado__", None)
    return vals


def _bancos_integracao(env, recs) -> dict[str, dict[str, str]]:
    """Mostra separadamente adapter desenvolvido e conexão da empresa."""
    from ..orm.operacoes import modo_lab

    if modo_lab(env.conn):
        # O catálogo de bancos não autoriza ler configurações bancárias.
        # Não derivar aqui dados da linha íntegra enquanto estão em revisão.
        return {}
    from ..addons.mooduo_fatura.bancario import PROVEDORES

    por_codigo = {"001": "bb", "033": "santander", "077": "inter", "104": "caixa",
                  "237": "bradesco", "260": "nubank", "341": "itau", "748": "sicredi",
                  "756": "sicoob"}
    try:
        contas = {str(r.id): r._records[0].get("banco_id")
                  for r in env["fin.conta_bancaria"].search(Filter.TRUE, limit=5000)
                  if r._records[0].get("banco_id")}
        por_banco: dict[str, list] = {}
        for conexao in env["fin.conexao_bancaria"].search(Filter.TRUE, limit=5000):
            row = conexao._records[0]
            banco_id = contas.get(str(row.get("conta_bancaria_id") or ""))
            if banco_id:
                por_banco.setdefault(str(banco_id), []).append(row)
        out = {}
        for banco in recs:
            conexoes = por_banco.get(str(banco.id), [])
            codigo = str(banco._records[0].get("codigo") or "").zfill(3)
            provedor_codigo = por_codigo.get(codigo)
            if provedor_codigo in PROVEDORES and PROVEDORES[provedor_codigo].caminhos_pix:
                sistema, sistema_tone = "Desenvolvida", "ok"
            elif provedor_codigo in PROVEDORES:
                sistema, sistema_tone = "Catalogada", "wait"
            else:
                sistema, sistema_tone = "Não implementada", "muted"
            if any(c.get("status") == "habilitada" and c.get("ativo", True) for c in conexoes):
                status, tone = "Conectada", "ok"
            elif any(c.get("status") == "bloqueada" for c in conexoes):
                status, tone = "Bloqueada", "wait"
            elif conexoes:
                status, tone = "Pendente", "wait"
            else:
                status, tone = "Não configurada", "muted"
            provedores = sorted({str(c.get("provedor") or "").upper() for c in conexoes if c.get("provedor")})
            out[str(banco.id)] = {"sistema": sistema, "sistema_tone": sistema_tone,
                                  "status": status, "tone": tone, "provedores": ", ".join(provedores)}
        return out
    except Exception:  # noqa: BLE001 — a conexão opcional não pode derrubar o cadastro
        return {str(b.id): {"sistema": "Não implementada", "sistema_tone": "muted",
                            "status": "Não configurada", "tone": "muted", "provedores": ""} for b in recs}


def _admin_cfg(base, title, one, plural_, new_label, female=False, **kw):
    art = "a" if female else "o"
    return {"base": base, "title": title, "one": one, "plural": plural_, "app": "configuracoes",
            "new_title": f"Nov{art} {one}", "new_label": new_label,
            "empty_title": f"Nenhum{'a' if female else ''} {one} ainda.", "empty_text": "",
            "default_view": "list", "view_key": base.strip("/").replace("/", "_"), "clean": None,
            "share_setting": None, "admin_only": True, "active_field": "ativo", "female": female,
            "breadcrumb_root": ("Configurações Gerais", "/configuracoes"), **kw}


def _garantir_pagamentos(env):
    from ..addons.mooduo_settings import pagamento

    pagamento.garantir_padroes(env)


def _garantir_sequencias(env):
    from ..addons.mooduo_settings import sequencia

    sequencia.garantir_padroes(env)


CONFIG.update({
    "pgto.forma": _admin_cfg(
        "/configuracoes/formas-pagamento", "Formas de pagamento", "forma de pagamento", "formas de pagamento",
        "Cadastrar forma", female=True, antes_lista=_garantir_pagamentos,
        archive_one="deixa de aparecer nas escolhas; os documentos antigos continuam iguais.",
        archive_many="As formas selecionadas deixam de aparecer nas escolhas."),
    "pgto.condicao": _admin_cfg(
        "/configuracoes/condicoes-pagamento", "Condições de pagamento", "condição de pagamento", "condições de pagamento",
        "Cadastrar condição", female=True, antes_lista=_garantir_pagamentos,
        archive_one="deixa de aparecer nas escolhas; os documentos antigos continuam iguais.",
        archive_many="As condições selecionadas deixam de aparecer nas escolhas."),
    "settings.sequencia": _admin_cfg(
        "/configuracoes/sequencias", "Sequências", "sequência", "sequências", "Cadastrar sequência", female=True,
        antes_lista=_garantir_sequencias, empty_text="Os documentos criam a sequência deles no primeiro número.",
        archive_one="deixa de aparecer; o documento volta a usar o padrão do módulo.",
        archive_many="As sequências selecionadas deixam de aparecer."),
    "settings.balanca": _admin_cfg(
        "/configuracoes/balancas", "Balanças", "balança", "balanças", "Cadastrar balança", female=True,
        empty_text="Cadastre a balança com o IP e a porta TCP do equipamento, depois use Testar conexão.",
        archive_one="deixa de aparecer; o log de testes dela continua guardado.",
        archive_many="As balanças selecionadas deixam de aparecer; os logs continuam guardados."),
    "settings.balanca_log": _admin_cfg(
        "/configuracoes/balancas/log", "Log de balanças", "registro do log", "registros do log", "", no_new=True,
        no_archive=True, somente_leitura=True, active_field=None, empty_text="Nenhum teste ou envio de balança ainda."),
    "core.company": _admin_cfg(
        "/configuracoes/empresas", "Empresas", "empresa", "empresas", "Cadastrar empresa", female=True,
        tree="parent_id", row_extra=_company_extra,
        archive_one="sai do seletor de empresas e das listas; os dados dela continuam guardados.",
        archive_many="As empresas selecionadas saem do seletor e das listas; os dados continuam guardados."),
    "core.user": _admin_cfg(
        "/configuracoes/usuarios", "Usuários", "usuário", "usuários", "Cadastrar usuário", clean=_clean_usuario_integrado,
        archive_one="não consegue mais entrar; o histórico do que ele fez continua salvo.",
        archive_many="Os usuários selecionados não conseguem mais entrar; o histórico continua salvo."),
})


# Ajustes de texto da tela por ramo de serviços da empresa (servicos.tipo_padrao): ramo → modelo → o que troca na
# configuração da tela (título, botão Novo, textos de lista vazia). Os módulos registram o deles (ex.: o pet shop).
RAMO_CFG: dict[str, dict[str, dict]] = {}


def cfg_do_ramo(env, cfg: dict, model: str | None = None) -> dict:
    """A configuração da tela com os textos do ramo da empresa por cima (pet shop: "atendimento", não "ordem de serviço")."""
    ramo = V.ramo_do_env(env)
    over = RAMO_CFG.get(ramo, {}).get(model) if ramo and model else None
    return {**cfg, **over} if over else cfg


def _admin_block(request: Request, ctx: dict, cfg: dict):
    """Telas de Configurações Gerais: só administradores."""
    fora = cfg.get("ramos_fora")                  # cadastro que o ramo da empresa não usa (ex.: veículos no pet shop)
    if fora and (company_setting(ctx, "servicos.tipo_padrao") or "") in fora:
        toast(request, "error", f"{cfg['title']} não é usado no ramo desta empresa.")
        return RedirectResponse("/", status_code=303)
    if cfg.get("admin_only") and not ctx["user"]["is_admin"]:
        toast(request, "error", f"Só administradores podem gerenciar {cfg['plural']}. Peça a um deles.")
        return RedirectResponse("/configuracoes", status_code=303)
    if cfg.get("bloqueio"):                      # regra própria do módulo (ex.: papéis do serviço)
        return cfg["bloqueio"](request, ctx)
    return None


def _tree_order(env, recs, field: str) -> tuple[list, dict]:
    """Registros em ordem de árvore (matriz e logo abaixo as filiais) e o nível de cada um."""
    by = {r.id: r for r in recs}
    kids: dict = {}
    for r in recs:
        p = r._records[0].get(field)
        kids.setdefault(p if p in by else None, []).append(r)
    out, depth = [], {}

    def walk(pid, d, seen):
        for r in sorted(kids.get(pid, []), key=lambda x: (x.display_name or "").lower()):
            if r.id in seen:
                continue
            out.append(r)
            depth[r.id] = d
            walk(r.id, d + 1, seen | {r.id})
    walk(None, 0, set())
    return out, depth


def config_for(model: str) -> dict:
    if model in CONFIG:
        return CONFIG[model]
    cls = registry.get(model)
    label = cls._description or model
    return {"base": f"/x/{model}", "title": label, "one": "registro", "plural": "registros", "app": None,
            "new_title": f"Novo: {label}", "new_label": "Cadastrar", "empty_title": f"Nada em {label} ainda.",
            "empty_text": "Cadastre o primeiro registro.", "archive_one": "some das listas, mas o histórico continua salvo.",
            "archive_many": "Os registros selecionados somem das listas, mas o histórico continua salvo.",
            "default_view": "list", "view_key": model, "clean": None, "share_setting": None}


def _nome_campo(cls) -> str | None:
    """Campo de texto que dá nome ao registro, quando ele pode ser preenchido sozinho."""
    nome = getattr(cls, "_rec_name", None) or "nome"
    f = cls._fields.get(nome)
    if isinstance(f, F.Char) and f.ttype in ("char", "text") and f.column and not f.readonly:
        return nome
    return None


def _pode_criar(cls) -> bool:
    """Criar na hora só quando o nome basta: o resto obrigatório já tem valor padrão."""
    nome = _nome_campo(cls)
    if not nome:
        return False
    for n, f in cls._fields.items():
        if n == nome or not f.required or not f.column or f.readonly:
            continue
        if f.default is None or callable(f.default):
            return False
    return True


def _novo_de(model: str) -> str:
    """Endereço do formulário novo. Modelo sem tela própria fica sem o atalho."""
    if model not in registry or not (model.startswith("x_") or model in CONFIG):
        return ""
    return config_for(model)["base"] + "/novo"


def recorte_do_relatorio(request: Request) -> dict | None:
    """Itens de diário abertos a partir de um valor de relatório: conta ou grupo (prefixo), datas, diário e rascunho."""
    import datetime as dt

    qp = request.query_params

    def uid(v):
        try:
            return uuid.UUID((v or "").strip())
        except ValueError:
            return None

    def data(v):
        try:
            return dt.date.fromisoformat((v or "").strip()[:10])
        except ValueError:
            return None

    contas = [c for c in (uid(x) for x in qp.getlist("conta")) if c]
    de, ate = data(qp.get("de")), data(qp.get("ate"))
    if not (contas or de or ate):
        return None
    return {"contas": contas, "de": de, "ate": ate, "rascunho": qp.get("rascunho") == "1",
            "diarios": [d for d in (uid(x) for x in qp.getlist("diario")) if d]}


def _dominio_do_recorte(r: dict):
    """Só lançamento confirmado (com rascunho, se pedido) e a mesma data do relatório: o valor clicado fecha com a lista."""
    sql = "m.id = t.movimento_id AND m.estado = ANY(%s)"
    params: list = [["lancado", "rascunho"] if r["rascunho"] else ["lancado"]]
    if r["diarios"]:
        sql += " AND m.diario_id = ANY(%s)"
        params.append(r["diarios"])
    if r["de"]:
        sql += " AND COALESCE(t.data, m.data) >= %s"
        params.append(r["de"])
    if r["ate"]:
        sql += " AND COALESCE(t.data, m.data) <= %s"
        params.append(r["ate"])
    dom = Filter.and_(Raw(f"EXISTS (SELECT 1 FROM fin_movimento m WHERE {sql})", tuple(params)))
    if r["contas"]:
        dom = Filter.and_(dom, Filter.in_("conta_id", r["contas"]))
    return dom


def _extra_linhas(env, recs, groups) -> dict:
    """Itens de diário: só a linha a pagar/a receber tem parceiro, residual e botão Pagar/Receber (None nas demais)."""
    from ..addons.mooduo_fatura.servico import _hoje, acao_da_linha, boleto_da_parcela, residual_da_linha
    from .app import brl

    hoje = _hoje(env)

    todos = list(recs or [])
    for _rot, rs in (groups.items() if isinstance(groups, dict) else (groups or [])):
        todos.extend(rs)
    movs, out = {}, {}
    for ln in todos:
        if ln.tipo_linha != "contrapartida":
            out[str(ln.id)] = None
            continue
        mov = movs.get(ln.movimento_id)
        if mov is None:
            mov = movs[ln.movimento_id] = env["fin.movimento"].browse([ln.movimento_id])
        res = residual_da_linha(env, ln, mov)
        bol = boleto_da_parcela(env, ln.parcela_id) if ln.parcela_id else None
        parcela = env["fin.parcela"].browse([ln.parcela_id]) if ln.parcela_id else None
        venc = (parcela.vencimento if parcela else None) or ln.vencimento
        if venc and not ln._records[0].get("vencimento"):
            ln._records[0]["vencimento"] = venc          # a coluna Vencimento mostra o da parcela do título
        situacao = ""
        if res > 0 and venc:
            if venc < hoje:
                situacao = f"vencido há {(hoje - venc).days} dia(s)"
            elif venc == hoje:
                situacao = "vence hoje"
            elif parcela and (parcela.pago or 0) > 0:
                situacao = "parcial"
        out[str(ln.id)] = {"acao": "Receber" if acao_da_linha(mov.tipo, ln) == "receber" else "Pagar",
                           "residual": brl(res), "situacao": situacao,
                           "aberto": res > 0 and mov.estado == "lancado",
                           "pagamento_id": ln.pagamento_id, "parcela": bool(ln.parcela_id),
                           "boleto": bool(bol and (bol["codigo"] or bol["tem_pdf"]))}
    return out


def meta_relacao(model: str) -> dict:
    if model not in registry:
        return {"criar": False, "novo": ""}
    return {"criar": _pode_criar(registry.get(model)), "novo": _novo_de(model)}


COLUNAS_BUSCA_PRODUTO = ["Produto", "Un.", "Cód. barras", "Preço de venda", "Disponível"]
BUSCA_RELACAO_CAMPOS = ("nome", "razao_social", "name", "codigo", "sku", "gtin", "codigo_ibge", "descricao", "codigo_empresa",
                        "codigo_original", "codigo_fornecedor", "placa", "numero_serie")


def campos_busca_relacao(cls, *, lab_produto=False, extras=()) -> list[dict]:
    """Campos de texto em que a janela de busca pode procurar (as opções "Buscar <campo> para: x")."""
    return [{"n": n, "l": cls._fields[n].string or n} for n in (*BUSCA_RELACAO_CAMPOS, *extras)
            if (f := cls._fields.get(n)) and f.column and isinstance(f, F.Char)
            and (not lab_produto or (n in CUSTO.BUSCA_PRODUTO and CUSTO.nativo(cls, n)))]


def dominio_busca_relacao(cls, q: str, gerais, pares, *, lab_produto=False, extras=()):
    """Texto digitado e facetas da janela de busca: cada texto geral procura em todos os campos (OU entre campos);
    cada ``campo:texto`` restringe aquele campo. Tudo se soma (E), como as facetas de uma lista."""
    if lab_produto:
        CUSTO.validar_facetas(cls, pares)
    nomes = [c["n"] for c in campos_busca_relacao(cls, lab_produto=lab_produto, extras=extras)]
    nos = []
    for texto in [q] + list(gerais or []):
        texto = (texto or "").strip()
        if texto and nomes:
            nos.append(Filter.or_(*[Filter.ilike(n, texto) for n in nomes]))
    for par in pares or []:
        campo, _, texto = (par or "").partition(":")
        if campo in nomes and texto.strip():
            nos.append(Filter.ilike(campo, texto.strip()))
    return Filter.and_(*nos) if nos else Filter.TRUE


def _produto_e_servico(env, row: dict) -> bool:
    """Produto de serviço: marcado como mão de obra ou do tipo 09 (Serviço). A grade da OS põe a linha como Serviço."""
    if row.get("mao_de_obra"):
        return True
    tid = row.get("tipo_produto")
    if tid and "catalogo.tipo_produto" in env:
        t = env["catalogo.tipo_produto"].browse([tid])
        return bool(t) and t.codigo == "09"
    return False


def extras_busca_produto(row: dict) -> list[str]:
    """Unidade, código de barras, preço de venda (com a promoção, se valendo) e estoque do produto, já formatados."""
    from ..addons.mooduo_catalogo.models import preco_venda_atual
    from .renderer import brl

    try:
        preco = brl(preco_venda_atual(row))
    except Exception:  # noqa: BLE001 — produto sem preço legível
        preco = ""
    estoque = row.get("estoque_atual")
    if estoque is None:
        qtd = "—"
    else:
        txt = f"{Decimal(str(estoque)):,.3f}".rstrip("0").rstrip(".")
        qtd = txt.replace(",", "X").replace(".", ",").replace("X", ".")
    return [(row.get("uom") or "").upper(), row.get("gtin") or "", preco, qtd]


# --------------------------------------------------------------------------- busca de produto: estoque e colunas
# Colunas que a janela de produto pode mostrar: chave -> (rótulo, aparece por padrão). A escolha fica no navegador.
OPCOES_BUSCA_PRODUTO = {
    "un": ("Un.", True),
    "cod_barras": ("Cód. barras", True),
    "preco": ("Preço de venda", True),
    "estoque": ("Disponível", True),
    "estoque_minimo": ("Estoque mínimo", False),
    "localizacao": ("Localização", False),
    "marca": ("Marca", False),
    "fornecedor": ("Fornecedor", False),
    "linha": ("Linha", False),
    "sublinha": ("Sublinha", False),
    "categoria": ("Categoria", False),
}
FILTROS_ESTOQUE_PRODUTO = ("com", "sem", "baixo")


def _chaves_produto(cols: str | None) -> list[str]:
    """Colunas escolhidas, na ordem da escolha; sem escolha válida, as de sempre."""
    escolhidas = [c for c in (cols or "").split(",") if c in OPCOES_BUSCA_PRODUTO]
    if escolhidas:
        return escolhidas
    return [k for k, (_rotulo, padrao) in OPCOES_BUSCA_PRODUTO.items() if padrao]


def _colunas_produto(chaves) -> list[str]:
    return ["Produto"] + [OPCOES_BUSCA_PRODUTO[k][0] for k in chaves]


def _opcoes_produto() -> list[dict]:
    return [{"k": k, "l": rotulo, "padrao": padrao} for k, (rotulo, padrao) in OPCOES_BUSCA_PRODUTO.items()]


def _qtd_txt(v) -> str:
    txt = f"{Decimal(str(v or 0)):,.3f}".rstrip("0").rstrip(".")
    return txt.replace(",", "X").replace(".", ",").replace("X", ".")


def _saldos(env, ids) -> dict:
    """Saldo do estoque (soma dos movimentos da empresa) de cada produto da lista, numa consulta só."""
    ids = [str(i) for i in ids if i]
    if not ids:
        return {}
    rows = env.conn.execute(
        "SELECT produto_id, coalesce(sum(quantidade), 0) FROM estoque_movimento "
        "WHERE company_id = %s AND produto_id = ANY(%s::uuid[]) GROUP BY produto_id", (env.company_id, ids)).fetchall()
    return {str(r[0]): Decimal(str(r[1])) for r in rows}


def _dom_estoque(env, filtro: str):
    """Filtro padrão de estoque: com saldo, sem saldo ou abaixo do mínimo cadastrado."""
    from uuid import UUID

    if filtro not in FILTROS_ESTOQUE_PRODUTO:
        return None
    nulo = UUID(int=0)  # lista vazia não pode virar IN () no SQL
    if filtro in ("com", "sem"):
        com = [r[0] for r in env.conn.execute(
            "SELECT produto_id FROM estoque_movimento WHERE company_id = %s GROUP BY produto_id HAVING sum(quantidade) > 0",
            (env.company_id,)).fetchall()]
        if filtro == "com":
            return Filter.in_("id", com or [nulo])
        return Filter.not_in("id", com or [nulo])
    baixo = [r[0] for r in env.conn.execute(
        "SELECT p.id FROM core_produto p LEFT JOIN (SELECT produto_id, sum(quantidade) AS s FROM estoque_movimento "
        "WHERE company_id = %s GROUP BY produto_id) m ON m.produto_id = p.id "
        "WHERE coalesce(p.estoque_minimo, 0) > 0 AND coalesce(m.s, 0) <= p.estoque_minimo", (env.company_id,)).fetchall()]
    return Filter.in_("id", baixo or [nulo])


def _nome_relacionado(env, row: dict, campo: str) -> str:
    """Nome do registro ligado por um many2one do produto (marca, linha, sublinha, categoria)."""
    cid = row.get(campo)
    f = registry.get("core.produto")._fields.get(campo)
    if not cid or f is None:
        return ""
    return env[f.comodel].browse([cid]).display_name


def _fornecedor_do_produto(env, row: dict) -> str:
    """Fornecedor principal: o primeiro das referências de fornecedor do produto."""
    ids = row.get("referencias_fornecedor_ids") or []
    if not ids:
        return ""
    ref = env["catalogo.produto_referencia_fornecedor"].browse([ids[0]])
    return ref.fornecedor_id and env["core.parceiro"].browse([ref.fornecedor_id]).display_name or ""


def extras_produto(env, row: dict, chaves, saldos: dict) -> list[str]:
    """Os valores das colunas escolhidas, na mesma ordem delas."""
    from ..addons.mooduo_catalogo.models import preco_venda_atual
    from .renderer import brl

    out = []
    for k in chaves:
        if k == "un":
            out.append((row.get("uom") or "").upper())
        elif k == "cod_barras":
            out.append(row.get("gtin") or "")
        elif k == "preco":
            try:
                out.append(brl(preco_venda_atual(row)))
            except Exception:  # noqa: BLE001 — produto sem preço legível
                out.append("")
        elif k == "estoque":
            out.append(_qtd_txt(saldos.get(str(row.get("id")), Decimal("0"))))
        elif k == "estoque_minimo":
            out.append(_qtd_txt(row.get("estoque_minimo")))
        elif k == "localizacao":
            out.append(row.get("localizacao") or "")
        elif k == "marca":
            out.append(_nome_relacionado(env, row, "marca_id"))
        elif k == "linha":
            out.append(_nome_relacionado(env, row, "linha_id"))
        elif k == "sublinha":
            out.append(_nome_relacionado(env, row, "sublinha_id"))
        elif k == "categoria":
            out.append(_nome_relacionado(env, row, "categoria_id"))
        elif k == "fornecedor":
            out.append(_fornecedor_do_produto(env, row))
    return out


def buscar_relacao(env, model: str, q: str = "", offset: int = 0, limit: int = 8,
                   source: str = "", field: str = "", uf: str = "", s=None, g=None, cols: str = "", f: str = "") -> dict:
    """Página da busca de um many2one, many2many ou da janela Pesquisar mais.

    Cidade só entra se a UF foi escolhida. O domínio do campo de origem também vale.
    """
    from ..orm.custo_entrada_lab import exigir_web

    exigir_web(env, model, source)
    cls = registry.get(model)
    lab_produto = model == "core.produto" and modo_lab(env.conn)
    filtro_estoque_lab = f
    empresa_usuario = model == "core.company" and source == "core.user" and field in ("company_ids", "company_id")
    busca_extra = ("nome_fantasia",) if empresa_usuario else ()
    nome = _nome_campo(cls) or getattr(cls, "_rec_name", "nome")
    extras = []
    for n in ("codigo", "sku", "codigo_ibge", "sigla"):
        f = cls._fields.get(n)
        if f and f.column and n != nome and isinstance(f, F.Char) and f.ttype == "char":
            extras.append(n)
    colunas = ["Nome"] + [cls._fields[n].string or n for n in extras]
    chaves = _chaves_produto(cols) if model == "core.produto" else []
    if model == "core.produto":
        colunas = _colunas_produto(chaves)
    base = {"total": 0, "itens": [], "colunas": colunas, "criar": _pode_criar(cls), "novo": _novo_de(model),
            "campos": campos_busca_relacao(cls, lab_produto=lab_produto, extras=busca_extra)}
    dom = Filter.TRUE
    if (model == "fin.conta" and source == "fin.regra_contabil"
            and field in {"conta_debito_id", "conta_credito_id"} and modo_lab(env.conn)):
        from ..orm.regra_contabil_lab import dominio_contas

        env.acesso.exigir(source, "read")
        dom = Filter.and_(dom, dominio_contas(env))
    if model == "clientes.cidade":
        sigla = "".join(ch for ch in (uf or "") if ch.isalpha()).upper()
        if len(sigla) != 2:
            return base
        estados = env["clientes.estado"].search(Filter.eq("codigo", sigla), limit=5)
        if not estados:
            return base
        dom = Filter.in_("estado_id", list(estados.ids))
    if source and field and source in registry:
        fld = registry.get(source)._fields.get(field)
        if fld is not None and getattr(fld, "comodel", None) == model and getattr(fld, "domain", None):
            origem = parse_domain(fld.domain, env, cls)
            if lab_produto:
                env.acesso.exigir(source, "read")
                CUSTO.validar_dominio(cls, origem)
            dom = Filter.and_(dom, origem)
    act = cls._active_field
    if "deleted_at" not in cls._fields and isinstance(cls._fields.get(act), F.Boolean):
        dom = Filter.and_(dom, Filter.eq(act, True))
    texto = (q or "").strip()
    if texto and not lab_produto:
        partes = [Filter.ilike(n, texto) for n in
                  ("nome", "razao_social", "name", "codigo", "sku", "codigo_ibge", "login", "descricao",
                   "gtin", "codigo_empresa", "codigo_original", "codigo_fornecedor", "placa", "numero_serie",
                   *busca_extra)
                  if (f := cls._fields.get(n)) and f.column and isinstance(f, F.Char)]
        digitos = "".join(ch for ch in texto if ch.isdigit())
        if digitos and digitos != texto and (f := cls._fields.get("codigo")) and f.column and isinstance(f, F.Char):
            partes.append(Filter.ilike("codigo", digitos))
        if partes:
            dom = Filter.and_(dom, Filter.or_(*partes))
    dom = Filter.and_(dom, dominio_busca_relacao(cls, texto if lab_produto else "", g, s,
                                               lab_produto=lab_produto, extras=busca_extra))
    if lab_produto:
        f = filtro_estoque_lab
    if model == "core.produto" and _dom_estoque(env, f) is not None:
        dom = Filter.and_(dom, _dom_estoque(env, f))
    co = env[model]
    limite = max(1, min(int(limit or 8), 80))
    recs = co.search(dom, order=cls._order, limit=limite, offset=max(int(offset or 0), 0))
    saldos = _saldos(env, [r.id for r in recs]) if model == "core.produto" else {}
    itens = []
    for r in recs:
        row = r._records[0]
        item = {"id": str(r.id), "label": nome_empresa_curto(r) if empresa_usuario else r.display_name}
        if "codigo_ibge" in cls._fields:
            item["ibge"] = row.get("codigo_ibge") or ""
        if isinstance(cls._fields.get("cor"), F.Integer):   # etiqueta: o chip sai com a cor do cadastro
            item["cor"] = row.get("cor")
        if model == "core.produto":
            item["extra"] = extras_produto(env, row, chaves, saldos)
        elif extras:
            item["extra"] = ["" if row.get(n) is None else str(row.get(n)) for n in extras]
        itens.append(item)
    base["total"] = co.search_count(dom)
    base["itens"] = itens
    if model == "core.produto":
        base["opcoes"] = _opcoes_produto()
    return base


def criar_relacao(env, model: str, name: str) -> dict:
    """Cria o registro só com o nome. Quem precisa de mais campos abre o formulário."""
    if model not in registry:
        raise ValueError("Esse cadastro não existe.")
    from ..orm.custo_entrada_lab import exigir_web

    exigir_web(env, model)
    cls = registry.get(model)
    campo = _nome_campo(cls)
    if not campo or not _pode_criar(cls):
        raise ValueError("Abra o cadastro para preencher os outros campos.")
    nome = (name or "").strip()
    if not nome:
        raise ValueError("Preencha o nome.")
    rec = env[model].create({campo: nome[:200]})
    return {"id": str(rec.id), "label": rec.display_name}


def _custom_model_or_404(model: str):
    if not model.startswith("x_") or model not in registry:
        raise LookupError("Este cadastro não existe ou o módulo dele não está instalado.")
    return model


def _bound(env, model: str) -> list[dict]:
    try:
        from ..addons.mooduo_studio.actions import bound_actions

        return bound_actions(env.conn, model)
    except Exception:  # noqa: BLE001
        return []


def _app_icon(cfg: dict, model: str) -> Markup:
    ui = templates.env.get_template("_ui.html").module
    if cfg.get("custom_icon"):
        return ui.custom_icon(*cfg["custom_icon"], 64)
    return ui.app_icon(cfg["app"] or "apps", 64)


# --------------------------------------------------------------------------- lista
# app -> modelo -> ajustes da lista padrão (título, botão Novo e domínio). O pet shop usa a lista padrão com ?app=petshop.

def _visao(env, model: str, vtype: str, *, ctx=None, **kw):
    """``views.resolve`` já sem o que a pessoa não deve ver (``groups=``: administrador, modo desenvolvedor)."""
    root, prim, exts = V.resolve(env.conn, model, vtype, ramo=V.ramo_do_env(env), **kw)
    root = podar_grupos(root, perfil_do_env(env))
    if model == "core.produto" and vtype == "form":
        from .visibilidade_produto import adequar

        adequar(env, root, ctx)
    return root, prim, exts

LISTAS_POR_APP: dict = {}


def _dominio_da_lista(request, env, ctx, model, cfg, cls, q, f, ajuste):
    """Domínio da lista: busca, filtros, s/c, extras e recortes. Usado pela lista e pela exportação (mesmo recorte)."""
    search_root, _p, _e = _visao(env, model, "search")
    spec = SearchSpec(search_root, cls)
    if len(ctx["companies"]) <= 1 and not getattr(cls, "_company_shareable", False):
        spec.sem_empresa()
    BUSCA.completar_campos(env, spec, model)
    if model == "core.produto" and modo_lab(env.conn):
        CUSTO_LISTA.limitar_busca(env, spec)
        CUSTO_LISTA.validar_busca(env, spec, f, request.query_params.getlist("s"),
                                 request.query_params.getlist("c"), request.query_params.get("g", ""))
    if model == "compra.pedido" and modo_lab(env.conn):
        COMPRAS_LISTA.limitar_busca(env, spec)
        COMPRAS_LISTA.validar_busca(spec, f, request.query_params.getlist("s"),
                                   request.query_params.getlist("c"), request.query_params.get("g", ""))
        if request.query_params.get("dp") == "1":
            raise AccessError("Recorte de painel de compras ainda não revisado.")
    dom = spec.filter_domain(env, f)
    if cfg.get("active_field") and "arquivados" not in f:
        dom = Filter.and_(dom, Filter.eq(cfg["active_field"], True))
    text = spec.text_domain(q)
    if text is not None:
        dom = Filter.and_(dom, text)
    pares_s = BUSCA.parse_s(request.query_params.getlist("s"), spec)
    if pares_s:
        dom = Filter.and_(dom, BUSCA.dominio_campos(spec, pares_s))
    conds_c = BUSCA.parse_c(request.query_params.getlist("c"), cls)
    if conds_c:
        dom = Filter.and_(dom, BUSCA.dominio_condicoes(cls, conds_c))
    if cfg.get("extra_domain"):
        dom = Filter.and_(dom, cfg["extra_domain"](request, env))
    if ajuste and ajuste.get("dominio"):
        dom = Filter.and_(dom, ajuste["dominio"](request, env))
    if model == "fin.movimento_linha" and ({"contas_pagar", "contas_receber"} & set(f)):
        from ..addons.mooduo_fatura.servico import linhas_em_aberto

        # mesmo critério de lado do card e da baixa (partida da contrapartida), linha a linha
        papeis = [p for p, k in (("pagar", "contas_pagar"), ("receber", "contas_receber")) if k in f]
        ids = set()
        for papel in papeis:
            ids.update(linhas_em_aberto(env, papel))
        dom = Filter.and_(dom, Filter.in_("id", [uuid.UUID(i) for i in ids]) if ids else Filter.in_("id", []))
    if model == "fin.movimento_linha":
        recorte = recorte_do_relatorio(request)
        if recorte:
            dom = Filter.and_(dom, _dominio_do_recorte(recorte))
    from .painel_modulos import filtro_lista

    return Filter.and_(dom, filtro_lista(env, model, request.query_params)), spec


def consulta_da_lista(request: Request, env, model: str, q: str, f: list[str]):
    """Recorte da lista do modelo para a requisição atual: a exportação respeita busca, filtros e s/c da tela."""
    ctx = load_context(request)
    cfg = cfg_do_ramo(env, config_for(model), model)
    ajuste = LISTAS_POR_APP.get(request.query_params.get("app") or "", {}).get(model)
    if ajuste:
        cfg = {**cfg, **ajuste["cfg"]}
    dom, _spec = _dominio_da_lista(request, env, ctx, model, cfg, registry.get(model), (q or "").strip(),
                                   list(f), ajuste)
    return dom, _spec


def _negar_financeiro_generico(ctx, model):
    import os

    from ..orm.custo_entrada_lab import MODELOS_FINANCEIROS_RESTRITOS, exigir_web

    if model in MODELOS_FINANCEIROS_RESTRITOS and os.getenv("MOODUO_ACESSO_OPERACIONAL_LAB") == "1":
        with env_of(ctx) as env:
            exigir_web(env, model)


def list_page(request: Request, model: str, q: str, f: list[str], g: str, view: str | None, offset: int, *,
              base_lista: str | None = None, cfg_extra: dict | None = None):
    """Lista do modelo. ``base_lista`` é o endereço da própria tela quando ela não é a do modelo (ex.: Contas a pagar
    mostra os itens de diário): a busca, a troca lista/kanban e as voltas ficam nela. Linha, Boleto e Pagar seguem o
    cadastro do modelo (o Financeiro)."""
    ctx = load_context(request)
    _negar_financeiro_generico(ctx, model)
    cfg = config_for(model)
    app_lista = request.query_params.get("app") or ""
    ajuste = LISTAS_POR_APP.get(app_lista, {}).get(model)
    if ajuste:
        cfg = {**cfg, **ajuste["cfg"]}
    blocked = _admin_block(request, ctx, cfg)
    if blocked:
        return blocked
    q = q.strip()
    with env_of(ctx) as env:
        cfg = cfg_do_ramo(env, config_for(model), model)
        if ajuste:
            cfg = {**cfg, **ajuste["cfg"]}
        if cfg_extra:
            cfg = {**cfg, **cfg_extra}
        if cfg.get("antes_lista"):
            cfg["antes_lista"](env)
        destino = base_lista or cfg["base"]
        custo_lab = model == "core.produto" and modo_lab(env.conn)
        compras_lab = model == "compra.pedido" and modo_lab(env.conn)
        if not request.query_params and request.method == "GET":     # sem parâmetro algum: abre na busca favorita padrão
            padrao = BUSCA.favorito_padrao(env, ctx["user"]["id"], model)
            if padrao:
                return RedirectResponse(f"{destino}?{padrao}&pd=1", status_code=303)
        cls = registry.get(model)
        if request.method == "GET" and not any(k in request.query_params for k in ("f", "q", "s", "c", "g", "pd", "dp")):
            raiz_busca, _bp, _be = _visao(env, model, "search")
            spec_padrao = SearchSpec(raiz_busca, cls)
            if custo_lab:
                CUSTO_LISTA.limitar_busca(env, spec_padrao)
            if compras_lab:
                COMPRAS_LISTA.limitar_busca(env, spec_padrao)
            padroes = spec_padrao.padroes
            if padroes:                                            # filtro padrão da visão de busca (default="1")
                return RedirectResponse(f"{destino}?" + "&".join(f"f={k}" for k in padroes) + "&pd=1", status_code=303)
        dom, spec = _dominio_da_lista(request, env, ctx, model, cfg, cls, q, f, ajuste)
        M = env[model]
        total = M.search_count(dom)
        names = {c["id"]: c["nome"] for c in ctx["companies"]}
        L = ListHelper(env, cls, names=names, active_company=ctx["active_company"])
        L.base = cfg["base"]
        groups = None
        kanban_root, _p, _e = _visao(env, model, "kanban")
        from .painel_modulos import PARAMS, ROTA_POR_MODELO, facet_lista

        painel_url = cfg.get("painel_url") or ROTA_POR_MODELO.get(model)
        if model == "venda.pedido" and modo_lab(env.conn):
            painel_url = None
        if cfg.get("lista_no_celular"):
            # Vendas abre sempre em tabela (desktop e celular): a visão lembrada da sessão não manda aqui;
            # kanban só quando pedido explicitamente (?view=kanban, botão de troca de visão).
            vista = view if view in ("list", "kanban") and kanban_root is not None else "list"
        else:
            vista = pick_view(request, view, cfg["view_key"], cfg["default_view"], kanban_ok=kanban_root is not None)
        # O seletor do painel também aparece no celular: permita a Lista quando pedida
        # explicitamente, sem alterar a preferência do desktop nem o Kanban padrão móvel.
        if view == "list" and eh_celular(request) and not cfg.get("kanban_no_celular") and (
                painel_url or facet_lista(env, model, request.query_params)):
            vista = "list"
            cfg = {**cfg, "lista_no_celular": True}
        if model == "fin.movimento":
            # Lista já filtrada por um tipo só: o título é o do menu e a coluna "tipo" não repete o filtro.
            titulos = {"vendas": "Faturas de cliente", "compras": "Faturas de fornecedor"}
            escolhidos = [k for k in titulos if k in f]
            if len(escolhidos) == 1:
                cfg = {**cfg, "title": titulos[escolhidos[0]]}
                L.ocultar = {"tipo"}
        # Kanban com default_group_by (ex.: estado) abre agrupado no computador; o celular segue com cartões paginados.
        ga = g
        if not ga and vista == "kanban" and kanban_root is not None and not eh_celular(request):
            padrao_g = kanban_root.get("default_group_by") or ""
            if padrao_g in spec.groups or BUSCA.grupo_valido(spec, padrao_g):
                ga = padrao_g
        if custo_lab and ga and not CUSTO_LISTA.grupo_permitido(cls, ga):
            ga = ""
        if compras_lab and ga and not COMPRAS_LISTA.grupo_permitido(cls, ga):
            ga = ""
        if ga in spec.groups or BUSCA.grupo_valido(spec, ga):
            recs = M.search(dom, limit=1000)
            if compras_lab:
                recs = COMPRAS_LISTA.projetar(recs)
            groups = {}
            for r in recs:
                row = r._records[0]
                if ga == "empresa":
                    key = company_label(r, names) if "shared" in cls._fields else names.get(row.get("company_id"), "—")
                elif ga == "nuvem":
                    key = "Na nuvem" if row.get("sync_status") == "synced" else "Aguardando envio"
                else:
                    key = L.display(row, ga) or "Sem valor"
                groups.setdefault(key, []).append(r)
            campo_g = cls._fields.get(ga)
            ordem = ({rot: i for i, (_v, rot) in enumerate(campo_g.selection)}
                     if isinstance(campo_g, F.Selection) and ga != g else None)
            # agrupamento padrão do kanban segue a ordem do fluxo (rascunho → confirmado → …), não a alfabética
            groups = sorted(groups.items(), key=(lambda kv: (ordem.get(kv[0], len(ordem)), kv[0])) if ordem else None)
            offset = 0
        elif cfg.get("tree"):
            offset = max(0, min(offset, max(total - 1, 0)))
            recs, L.depth = _tree_order(env, M.search(dom, limit=1000), cfg["tree"])
            L.parents = {r._records[0].get(cfg["tree"]) for r in recs} - {None}
            recs = recs[offset:offset + PAGE_SIZE]
        else:
            offset = max(0, min(offset, max(total - 1, 0)))
            recs = M.search(dom, limit=PAGE_SIZE, offset=offset)
        saldos = {}
        if model == "core.produto" and recs and "estoque.movimento" in env:
            saldos = _saldos(env, [r.id for r in recs])           # "Disponível" da lista e do kanban: o saldo real
            if not custo_lab:
                for r in recs._records:
                    r["estoque_atual"] = saldos.get(str(r.get("id")), Decimal("0"))
            else:
                saldos = {str(r.id): saldos.get(str(r.id), Decimal("0")) for r in recs}
        list_root, _lp, _le = _visao(env, model, "list")
        if custo_lab:
            CUSTO_LISTA.podar_arq(env, cls, list_root)
            CUSTO_LISTA.podar_arq(env, cls, kanban_root)
            recs = CUSTO_LISTA.projetar_registros(recs, saldos)
            if groups:
                por_id = {r.id: r for r in recs}
                groups = [(rotulo, [por_id[r.id] for r in itens]) for rotulo, itens in groups]
        if compras_lab:
            COMPRAS_LISTA.podar_arq(cls, list_root)
            COMPRAS_LISTA.podar_arq(cls, kanban_root)
            if groups is None:
                recs = COMPRAS_LISTA.projetar(recs)
        from . import devtools

        dev = devtools.contexto(model, view=_lp, vtype="list", exts=_le, conn=env.conn)
        bound = _bound(env, model)
        facets = [{"label": spec.filters[k][1], "kind": "filter", "remove": url_with(request, f=[x for x in f if x != k])}
                  for k in f if k in spec.filters]
        if g in spec.groups or BUSCA.grupo_valido(spec, g):
            facets.append({"label": spec.groups.get(g) or BUSCA.rotulo_campo(spec, g), "kind": "group",
                           "remove": url_with(request, g=None)})
        if q:
            facets.insert(0, {"label": q, "kind": "text", "remove": url_with(request, q=None)})
        de = ate = ""
        qual = "entrada"
        search_hidden = {"f": f, "g": g}
        # Facetas de listas nativas derivadas, fora dos filtros XML do modelo.
        facets.extend(cfg.get("extra_list_facets", ()))
        search_hidden.update(cfg.get("extra_list_hidden", {}))
        painel_facet = facet_lista(env, model, request.query_params)
        if painel_facet:
            facets.append({"label": painel_facet, "kind": "filter",
                           "remove": url_with(request, **dict.fromkeys(PARAMS))})
            search_hidden.update({k: request.query_params[k] for k in PARAMS if k in request.query_params})
            search_hidden["view"] = vista
            if app_lista:
                search_hidden["app"] = app_lista
        if ajuste:
            search_hidden["app"] = app_lista
        pares_s = BUSCA.parse_s(request.query_params.getlist("s"), spec)
        conds_c = BUSCA.parse_c(request.query_params.getlist("c"), cls)
        for campo, texto in pares_s:                                  # "Nome: azeite" (cada uma sai com um clique)
            facets.append({"label": f"{BUSCA.rotulo_campo(spec, campo)}: {texto}", "kind": "text",
                           "remove": url_with(request, s=[x for x in request.query_params.getlist("s") if x != f"{campo}:{texto}"])})
        for c in conds_c:                                             # condições do filtro personalizado
            facets.append({"label": BUSCA.rotulo_condicao(c), "kind": "filter",
                           "remove": url_with(request, c=[x for x in request.query_params.getlist("c") if x != c["bruto"]])})
        search_hidden["s"] = [f"{c}:{t}" for c, t in pares_s]
        search_hidden["c"] = [c["bruto"] for c in conds_c]
        if cfg.get("periodo"):
            de = request.query_params.get("de") or ""
            ate = request.query_params.get("ate") or ""
            qual = request.query_params.get("qual") or "entrada"
            if de:
                search_hidden["de"] = de
            if ate:
                search_hidden["ate"] = ate
            if de or ate:
                search_hidden["qual"] = qual
                facets.append({"label": f"Período {de or '…'} – {ate or '…'}", "kind": "filter",
                               "remove": url_with(request, de=None, ate=None, qual=None)})
        if model == "fin.movimento_linha":
            recorte = recorte_do_relatorio(request)
            if recorte:
                partes = []
                if len(recorte["contas"]) == 1:
                    achou = env["fin.conta"].browse(recorte["contas"])
                    partes.append(f"Conta {achou.codigo} {achou.nome}" if achou else "Conta")
                elif recorte["contas"]:
                    partes.append(f"{len(recorte['contas'])} contas")
                if recorte["de"] or recorte["ate"]:
                    partes.append("Período " + (f"{recorte['de']:%d/%m/%Y} a " if recorte["de"] else "até ")
                                  + (f"{recorte['ate']:%d/%m/%Y}" if recorte["ate"] else "…"))
                if recorte["rascunho"]:
                    partes.append("com rascunhos")
                facets.append({"label": " · ".join(partes), "kind": "filter",
                               "remove": url_with(request, conta=None, de=None, ate=None,
                                                  rascunho=None, diario=None)})
                for chave in ("de", "ate", "rascunho"):
                    if request.query_params.get(chave):
                        search_hidden[chave] = request.query_params.get(chave)
                for chave in ("conta", "diario"):
                    if request.query_params.getlist(chave):
                        search_hidden[chave] = request.query_params.getlist(chave)
        ocultos = BUSCA.campos_fora_do_ramo(model, V.ramo_do_env(env))
        if custo_lab:
            ocultos = ocultos | CUSTO_LISTA.campos_ocultos(env, cls)
        if compras_lab:
            ocultos = ocultos | {n for n in cls._fields if not COMPRAS_LISTA.permitido(cls, n)}
        busca_ctx = {"busca_campos": [{"n": n, "l": rot} for n, rot, _d in spec.campos], "filtro_dados": BUSCA.dados_filtro(cls, ocultos),
                     "favoritos": BUSCA.listar_favoritos(env, ctx["user"]["id"], model), "busca_modelo": model,
                     "grupo_campos": [{"n": n, "l": rot} for n, rot, _d in spec.campos if n not in spec.groups
                                      and (not custo_lab or CUSTO_LISTA.grupo_permitido(cls, n))
                                      and (not compras_lab or COMPRAS_LISTA.grupo_permitido(cls, n))]}
        extra = _extra_linhas(env, recs, groups) if model == "fin.movimento_linha" else None
        integracoes_bancos = _bancos_integracao(env, recs) if model == "fin.banco" else {}
        try:                                                       # importar/exportar: o menu da lista (io_dados)
            from .io_dados import pacote_lista as _pacote_io

            iod = _pacote_io(env, model, list_root, ctx["user"]["id"])
        except Exception:  # noqa: BLE001 — sem o módulo de importação, a lista abre do mesmo jeito
            iod = None
        if cfg.get("no_io_relatorio"):
            iod = None
        from .relatorios_listas import opcoes_lista

        if custo_lab:
            # Superfícies ainda não revisadas: não anunciar como protegidas.
            busca_ctx["busca_modelo"] = ""
            bound, dev, painel_url = [], None, None
        if compras_lab:
            cfg = {**cfg, "no_new": True, "no_archive": True}
            busca_ctx["busca_modelo"] = ""
            from ..orm.custo_compras_lab import permitido as permite_painel_compras

            bound, dev, iod = [], None, None
            if not permite_painel_compras(env):
                painel_url = None
        resposta = render(request, "record_list.html", ctx, **busca_ctx, cfg=cfg, model=model, report_options=(cfg["report_options"] if "report_options" in cfg and not custo_lab and not compras_lab else ([] if cfg.get("no_io_relatorio") else opcoes_lista(model, V.ramo_do_env(env), env=env))), records=recs, groups=groups, total=total, offset=offset, iod=iod, lista_base=destino,
                      extra=extra, limit=PAGE_SIZE, names=names, facets=facets, q=q, f=f, g=g, L=L, list_arch=list_root,
                      integracoes_bancos=integracoes_bancos,
                      kanban_arch=kanban_root, bound_actions=bound, search_placeholder=spec.placeholder,
                      filter_options=[(k, v[0], v[1]) for k, v in spec.filters.items()],
                      group_options=list(spec.groups.items()), app_icon_html=_app_icon(cfg, model),
                      view=vista, devtools=dev,
                      search_hidden=search_hidden, de=de, ate=ate, qual=qual,
                      painel_url=painel_url)
        if custo_lab or compras_lab:
            resposta.headers["Cache-Control"] = "private, no-store"
        return resposta


# --------------------------------------------------------------------------- formulário
def _tab_for_error(msg: str | None, root=None, cls=None) -> str | None:
    """Aba que tem o campo citado na mensagem de erro (para abrir direto nela)."""
    if not msg:
        return None
    if root is not None and cls is not None:
        low = msg.lower()
        best, size = None, 0  # o rótulo mais longo citado na mensagem decide a aba
        for page in root.iter("page"):
            for fe in page.iter("field"):
                fld = cls._fields.get(fe.get("name") or "")
                for lb in (fe.get("string"), fld.string if fld is not None else None):
                    if lb and len(lb) > 2 and lb.lower() in low and len(lb) > size:
                        best, size = page.get("name"), len(lb)
        if best:
            return best
    return "fiscal" if ("NCM" in msg or "código de barras" in msg.lower()) else None


def _pessoa_tela(request: Request, model: str, rec=None):
    """Tela, tipo e action. Pessoa jurídica é outra visão; o restante do cadastro tem uma só."""
    if model != "core.parceiro":
        return None, None, None
    cfg = config_for(model)
    if rec is not None:
        tipo = rec._records[0].get("tipo_pessoa") or "fisica"
        action = f"{cfg['base']}/{rec.id}"
    else:
        q = request.query_params.get("tipo")
        tipo = q if q in ("fisica", "juridica") else "fisica"
        action = f"{cfg['base']}?tipo={tipo}"
    xml_id = "mooduo_clientes.pessoa_juridica_form" if tipo == "juridica" else None
    return xml_id, tipo, action


def estoque_do_produto(env, produto_id) -> dict:
    """Disponível, comprado e vendido do produto, do livro de estoque (``estoque.movimento``) da empresa ativa.

    O ``estoque_atual`` da coluna é um número importado e fica desatualizado; o que a tela mostra é o saldo real.
    Sem o livro de estoque (módulo de entrada não instalado), devolve vazio e a tela mantém o que tinha."""
    if "estoque.movimento" not in env:
        return {}
    from ..addons.mooduo_estoque import servico as E

    return {"estoque_atual": E.saldo(env, produto_id), "qtd_comprada": E.comprado(env, produto_id),
            "qtd_vendida": E.vendido(env, produto_id)}


def _portal_cliente_url(env, ctx, model, rec):
    """O portal é uma ação opcional: os modelos Python existem mesmo sem o módulo Website instalado."""
    if (model != "core.parceiro" or not rec or not ctx["user"].get("is_admin")
            or not env.company_id or rec.company_id != env.company_id or "site.site" not in env):
        return None

    from ..addons.mooduo_core import segmentos
    from ..modules.installer import instalados

    if ("mooduo_website" not in instalados(env.conn)
            or "mooduo_website" in segmentos.desligados(env.conn, env.company_id)):
        return None
    # Em instalações incompletas, a ação opcional não pode impedir a abertura de Clientes.
    if not env.conn.execute("SELECT to_regclass('site_site') IS NOT NULL").fetchone()[0]:
        return None
    # Não emprestar o site de outra empresa em uma sessão multiempresa.
    if env["site.site"].search(Filter.eq("company_id", env.company_id), limit=1):
        return f"/site/portal/{rec.id}"
    return None


def _form_ctx(env, ctx, model: str, rec, *, submitted=None, error=None, tab=None, defaults=None,
              xml_id=None, form_action=None, app_qs: str = "", incluir_foto_ponto: bool = True) -> dict:
    cfg = cfg_do_ramo(env, config_for(model), model)
    cls = registry.get(model)
    names = {c["id"]: c["nome"] for c in ctx["companies"]}
    root, _p, _e = _visao(env, model, "form", xml_id=xml_id, ctx=ctx)
    custo_lab = model == "core.produto" and modo_lab(env.conn)
    compras_form_lab = COMPRAS_FORM.ativo(env, model)
    protegido_lab = custo_lab or compras_form_lab
    foto_vinculo = None
    if incluir_foto_ponto and model == "ponto.vinculo" and rec and ctx["user"].get("is_admin"):
        from .ponto_cadastros_web import foto_na_ficha

        foto_vinculo = foto_na_ficha(env, rec, root)
    configuracao_loja = None
    if model == "core.produto" and not protegido_lab:
        from .visibilidade_produto import adicionar_pagina_loja, loja_do_produto

        configuracao_loja = loja_do_produto(env, ctx, rec)
        if configuracao_loja:
            adicionar_pagina_loja(root)
    if form_action is None:
        form_action = (cfg["base"] if rec is None else f"{cfg['base']}/{rec.id}") + app_qs
    row = {} if protegido_lab else (dict(rec._records[0]) if rec else dict(defaults or {}))
    if cfg.get("row_extra") and not protegido_lab:
        row = {**cfg["row_extra"](env, rec), **row}
    if model == "core.produto" and rec and not protegido_lab:
        row.update(estoque_do_produto(env, rec.id))             # disponível, comprado e vendido de verdade
    if custo_lab:
        row, pode_gravar = CUSTO_FORM.preparar(env, cls, root, rec, defaults)
        if rec and "estoque_atual" in row:
            row["estoque_atual"] = estoque_do_produto(env, rec.id).get("estoque_atual")
        cfg = {**cfg, "somente_leitura": not pode_gravar, "no_archive": True}
    if compras_form_lab:
        row, linhas = COMPRAS_FORM.preparar(env, cls, root, rec)
        cfg = {**cfg, "somente_leitura": True, "no_archive": True}
    helper = (COMPRAS_FORM.FichaConsulta if compras_form_lab else
              CUSTO_FORM.FormHelperLab if custo_lab else FormHelper)
    R = helper(env, cls, root, row=row, submitted=None if protegido_lab else submitted, names=names,
               active_company=ctx["active_company"], tab=tab or _tab_for_error(error, root, cls), error=error)
    if compras_form_lab:
        R.linhas = linhas
        R.extra["custo_form_lab"] = True
    if custo_lab:
        R.extra["custo_form_lab"] = True
        R.submitted = R.limitar_submitted(submitted)
    if configuracao_loja:
        R.extra["produto_ecommerce"] = configuracao_loja
    if foto_vinculo:
        R.extra["ponto_foto_referencia"] = foto_vinculo
    # pré-carrega opções e rótulos (a transação fecha antes de desenhar)
    nested = nested_fields(root)
    for el in root.iter("field"):
        if el in nested:
            continue
        fld = cls._fields.get(el.get("name"))
        if R.is_grid(el):
            G = R.grid(el)
            for linha in G.rows():
                for c in G.columns:
                    if G.meta(c).ttype == "many2one" and linha["values"].get(c.get("name")):
                        G.display(c, linha)
            continue
        if isinstance(fld, F.Many2many) and el.get("widget") == "many2many_checkboxes" and not R.readonly(el):
            R.options(el.get("name"))
        elif isinstance(fld, (F.Many2one, F.Many2many)) and not R.readonly(el):
            R.rel_pairs(el.get("name"))
        if fld is not None:
            R.display(row, el.get("name"), el.get("widget"))
            if isinstance(fld, (F.One2many, F.Many2many)):
                for rid in row.get(el.get("name")) or []:
                    R.ref_label(fld.comodel, rid)
    header = []
    hdr = root.find("./header")
    if hdr is not None:
        acts = {str(a["id"]): a for a in _bound(env, model)}
        for b in hdr.iter("button"):
            if b.get("type", "action") == "action" and b.get("name") in acts:
                header.append({"id": b.get("name"), "string": b.get("string") or acts[b.get("name")]["name"],
                               "primary": "btn-primary" in (b.get("class") or "")})
    from . import devtools

    flow = cfg["flow_buttons"](rec) if rec and not protegido_lab and cfg.get("flow_buttons") else []
    smart = cfg["smart_buttons"](rec) if rec and not protegido_lab and cfg.get("smart_buttons") else []
    smart_links = {link["href"] for b in smart for link in b["links"]}
    if smart_links:
        # A ficha fiscal já é acessada pelo contador do topo. DANFE e ações de emissão ficam na tarja.
        flow = [b for b in flow if b.get("method") != "get" or b.get("url") not in smart_links]
    if rec and not protegido_lab:                                  # Imprimir do registro (ficha e relatórios do modelo)
        from .relatorios_listas import botao_imprimir_registro

        flow = botao_imprimir_registro(model, rec, flow)
    avisos = cfg["flow_avisos"](rec) if rec and not protegido_lab and cfg.get("flow_avisos") else []   # ex.: NFS-e rejeitada
    if protegido_lab:
        flow, smart, avisos, header = [], [], [], []
    if compras_form_lab:
        avisos = [{"titulo": "Somente consulta.", "texto": "Alterações e valores ainda não liberados neste recorte."}]
    data = {"cfg": cfg, "R": R, "form_arch": root, "record": (COMPRAS_FORM.registro_apresentacao(R.values) if compras_form_lab else
                                                CUSTO_FORM.registro_apresentacao(R.values) if custo_lab else rec),
            "error": error, "header_buttons": header,
            "flow_buttons": flow, "smart_buttons": smart, "flow_avisos": avisos, "bound_actions": [] if protegido_lab else _bound(env, model),
            "has_sync": "sync_status" in cls._fields, "log": [],
            "form_action": form_action,
            "app_qs": app_qs,
            "devtools": None if protegido_lab else devtools.contexto(model, rec=rec, view=_p, vtype="form", exts=_e, conn=env.conn)}
    if compras_form_lab:
        data["nav"] = {"index": 0, "total": 0, "prev": None, "next": None}
        return data
    if rec:
        data["nav"] = neighbours(env, model, rec.id)
        if custo_lab:
            return data
        data["log"] = record_log(env, model, rec.id, names)
        portal_url = _portal_cliente_url(env, ctx, model, rec)
        if portal_url:
            data["portal_cliente_url"] = portal_url
        from .conversa_web import aba_do_formulario     # aba "Conversa e atividades" do painel (só com acesso ao registro)
        data.update(aba_do_formulario(env, model, rec.id) or {})
    return data


def _defaults(ctx, env, model: str) -> dict:
    cls = registry.get(model)
    out = {}
    for name, fld in cls._fields.items():
        if fld.default is not None and fld.column and not fld.generated and fld.compute is None:
            valor = fld.get_default(env)
            if valor is not None:
                out[name] = valor
    if model == "core.produto":
        out["uom"] = company_setting(ctx, "catalogo.unidade_padrao") or "un"
    cfg = config_for(model)
    if cfg.get("share_setting") and company_setting(ctx, cfg["share_setting"]):
        out["shared"] = True
    for f in cls._f_company_dep:
        out[f.name] = f.get_default(env)
    return out


def _app_qs(request: Request) -> str:
    """?app=<módulo> que a tela de registro mantém: o da própria URL ou o módulo de origem da sessão (no registro)."""
    import re as _re
    app = request.query_params.get("app") or ""
    if not app and _re.search(r"/[0-9a-f]{8}-[0-9a-f]{4}-", request.url.path):
        app = request.session.get("app_origem") or ""
    return f"?app={app}" if app else ""


def _com_embed(url: str | None, embed: bool) -> str | None:
    if not embed or not url or "embed=1" in url:
        return url
    return url + ("&" if "?" in url else "?") + "embed=1"


def _resposta_embed(rid, label, *, label_fantasia=None) -> HTMLResponse:
    dados = {"id": str(rid), "label": label or ""}
    if label_fantasia is not None:
        dados["label_fantasia"] = label_fantasia
    payload = json.dumps(dados).replace("<", "\\u003c")
    return HTMLResponse(
        "<!doctype html><meta charset='utf-8'><title>Salvo</title><script>"
        f"parent.postMessage({{mooduoRel:{payload}}}, location.origin);</script>")


def _render_form(request, template, ctx, **data):
    resposta = render(request, template, ctx, **data)
    if data["R"].extra.get("custo_form_lab"):
        resposta.headers["Cache-Control"] = "private, no-store"
    return resposta


def form_new(request: Request, model: str):
    ctx = load_context(request)
    _negar_financeiro_generico(ctx, model)
    blocked = _admin_block(request, ctx, config_for(model))
    if blocked:
        return blocked
    xml_id, tipo, action = _pessoa_tela(request, model)
    embed = request.query_params.get("embed") == "1"
    with env_of(ctx) as env:
        COMPRAS_FORM.negar_mutacao(env, model)
        if config_for(model).get("antes_form"):
            config_for(model)["antes_form"](env)
        defaults = _defaults(ctx, env, model)
        if tipo:
            defaults["tipo_pessoa"] = tipo
        if model == "fin.movimento":
            papel = {"vendas": "venda", "compras": "compra", "lancamentos": "lancamento"}.get(
                request.query_params.get("filtro") or "")
            defaults["tipo"] = papel or "lancamento"
        from mooduo.addons.mooduo_core.usuario_padrao import padroes_do_formulario
        padroes_do_formulario(env, registry.get(model), defaults)   # ex.: fatura de cliente já abre com o vendedor logado
        for campo in config_for(model).get("prefill", ()):      # ex.: clicar num horário da agenda
            valor = (request.query_params.get(campo) or "").strip()
            fld = registry.get(model)._fields.get(campo)
            if valor and fld is not None and not (isinstance(fld, F.Selection)
                                                  and valor not in {k for k, _rotulo in fld.selection}):
                try:
                    defaults[campo] = (uuid.UUID(valor) if isinstance(fld, F.Many2one)
                                       else __import__("datetime").datetime.fromisoformat(valor) if isinstance(fld, F.Datetime) else valor)
                except ValueError:
                    pass
        if embed:
            nome_q = (request.query_params.get("nome") or "").strip()
            campo = _nome_campo(registry.get(model)) if nome_q else None
            if campo:
                defaults[campo] = nome_q[:200]
        data = _form_ctx(env, ctx, model, None, defaults=defaults, xml_id=xml_id, form_action=action, app_qs=_app_qs(request))
        if embed:
            data["form_action"] = _com_embed(data["form_action"], True)
            return _render_form(request, "rel_embed.html", ctx, **data)
        return _render_form(request, "record_form.html", ctx, **data)


def form_open(request: Request, model: str, rid: uuid.UUID):
    ctx = load_context(request)
    _negar_financeiro_generico(ctx, model)
    cfg = config_for(model)
    blocked = _admin_block(request, ctx, cfg)
    if blocked:
        return blocked
    with env_of(ctx) as env:
        if COMPRAS_FORM.ativo(env, model) and (model == COMPRAS_FORM.ITEM or request.query_params.get("embed") == "1"):
            raise AccessError("Ficha relacionada de compra indisponível neste recorte.")
        rec = env[model].browse([rid])
        if not rec:
            artigo = "Essa" if cfg.get("female") else "Esse"
            toast(request, "error", f"{artigo} {cfg['one']} não está disponível nesta empresa. Troque a empresa no topo.")
            return RedirectResponse(cfg["base"], status_code=303)
        if cfg.get("antes_form"):
            cfg["antes_form"](env)
        xml_id, _tipo, action = _pessoa_tela(request, model, rec)
        embed = request.query_params.get("embed") == "1"
        data = _form_ctx(env, ctx, model, rec, tab=request.query_params.get("tab"), xml_id=xml_id,
                         form_action=action, app_qs=_app_qs(request), incluir_foto_ponto=not embed)
        if embed:     # aberto pela seta de um campo: só o formulário, numa janela
            data["form_action"] = _com_embed(data["form_action"], True)
            if data["R"].extra.pop("produto_ecommerce", None):
                notebook = data["form_arch"].find(".//notebook")
                aba_loja = notebook.find("./page[@name='ecommerce']") if notebook is not None else None
                if aba_loja is not None:
                    notebook.remove(aba_loja)
            return _render_form(request, "rel_embed.html", ctx, **data)
        foto = data["R"].extra.get("ponto_foto_referencia")
        if foto and request.query_params.get("tab") == "identificacao":
            aviso = request.session.get("ponto_erro_foto")
            if isinstance(aviso, list) and len(aviso) == 3 and aviso[:2] == [str(ctx["company_id"]), str(rid)]:
                foto["erro"] = request.session.pop("ponto_erro_foto")[2]
        imprimir = request.session.get("nfce_imprimir")
        if model == "fin.movimento" and imprimir and imprimir["fatura"] == str(rec.id):
            request.session.pop("nfce_imprimir")
            if rec.company_id == env.company_id:
                data["nfce_danfe_url"] = f"/fiscal/{imprimir['documento']}/danfe"
        resposta = _render_form(request, "record_form.html", ctx, **data)
        if foto:
            resposta.headers["Cache-Control"] = "private, no-store"
        return resposta


def _submitted(form) -> dict:
    out = {}
    for k in form.keys():
        vals = form.getlist(k)
        out[k] = vals if len(vals) > 1 else (vals[0] if isinstance(vals[0], str) else "")
    return out


async def _files(form) -> dict:
    out = {}
    for k in form.keys():
        v = form.get(k)
        if hasattr(v, "read") and getattr(v, "filename", ""):
            data = await v.read()
            if len(data) > 5 * 1024 * 1024:
                raise ValueError("Arquivo grande demais (máximo 5 MB).")
            out[k] = data
    return out


async def form_create(request: Request, model: str):
    ctx = load_context(request)
    _negar_financeiro_generico(ctx, model)
    cfg = config_for(model)
    blocked = _admin_block(request, ctx, cfg)
    if blocked:
        return blocked
    form = await request.form()
    submitted = _submitted(form)
    embed = form.get("_embed") == "1" or request.query_params.get("embed") == "1"
    custo_lab = False
    compras_form_lab = False
    try:
        xml_id, tipo, action = _pessoa_tela(request, model)
        with env_of(ctx) as env:
            compras_form_lab = COMPRAS_FORM.ativo(env, model)
            COMPRAS_FORM.negar_mutacao(env, model)
            custo_lab = model == "core.produto" and modo_lab(env.conn)
            root, _p, _e = _visao(env, model, "form", xml_id=xml_id, ctx=ctx)
            cls = registry.get(model)
            if custo_lab:
                row, _ = CUSTO_FORM.preparar(env, cls, root, defaults=_defaults(ctx, env, model))
                R = CUSTO_FORM.FormHelperLab(env, cls, root, row=row, submitted=None, names={}, active_company="")
            else:
                R = FormHelper(env, cls, root, row={}, submitted=None, names={}, active_company="")
            vals = R.parse(form, {} if custo_lab else await _files(form))
            if tipo:
                vals["tipo_pessoa"] = tipo
            if cfg["clean"]:
                vals = cfg["clean"](env, vals)
            vals = {k: v for k, v in vals.items() if not (v is None and k not in ("shared",))}
            rec = env[model].create(vals)
            if model == "core.user" and "core.parceiro" in env:
                # O hook pode ter atualizado o vínculo no banco após o insert.
                rec = env[model].browse([rec.id])
                REGRAS_VENDA.limpar_usuario_interno(env, {}, rec)
            label, rid = rec.display_name, rec.id
            label_fantasia = nome_empresa_curto(rec) if model == "core.company" else None
            cfg_r = cfg_do_ramo(env, cfg, model)
            one = cfg_r["one"]                                 # no pet shop: "Pet Rex salvo", não "Ativo do cliente"
            fem = bool(cfg_r.get("female", cfg.get("female")))  # "Viagem … salva", "Ficha de frete … salva"
            if model == "core.parceiro":                       # cadastro só de fornecedor não é "Cliente … salvo"
                row = rec._records[0]
                if row.get("eh_fornecedor") and not row.get("eh_cliente"):
                    one, fem = "fornecedor", False
    except Exception as exc:  # noqa: BLE001
        if (custo_lab or compras_form_lab) and isinstance(exc, AccessError):
            raise
        msg = friendly_error(exc)
        if custo_lab:
            msg = "Confira os campos informados. Não foi possível salvar o produto."
        xml_id, _tipo, action = _pessoa_tela(request, model)
        with env_of(ctx) as env:
            data = _form_ctx(env, ctx, model, None, submitted=submitted, error=msg, defaults={},
                             xml_id=xml_id, form_action=action, app_qs=_app_qs(request))
            if embed:
                data["form_action"] = _com_embed(data["form_action"], True)
                return _render_form(request, "rel_embed.html", ctx, **data)
            return _render_form(request, "record_form.html", ctx, **data)
    if embed:
        return _resposta_embed(rid, label, label_fantasia=label_fantasia)
    if model == "core.company" and _aviso_modulos(request, f"{cfg['one'].capitalize()} {label} salvo."):
        return RedirectResponse(f"{cfg['base']}/{rid}{_tab_qs(form)}", status_code=303)
    toast(request, "success", f"{one.capitalize()} {label} {'salva' if fem else 'salvo'}.")
    return RedirectResponse(f"{cfg['base']}/{rid}{_tab_qs(form)}", status_code=303)


def _aviso_modulos(request: Request, ok: str) -> bool:
    """Empresa salva: instala o que o ramo pediu e conta no aviso o que mudou nos módulos dela."""
    from .modulos_empresa_web import depois_de_salvar_empresa

    r = depois_de_salvar_empresa(request)
    if not r:
        return False
    toast(request, r[0], f"{ok} {r[1]}")
    return True


def _tab_qs(form) -> str:
    tab = (form.get("_tab") or "").strip()
    return f"?tab={tab}" if tab and tab.replace("_", "").isalnum() else ""


def _same(old, new) -> bool:
    if isinstance(old, Decimal) or isinstance(new, Decimal):
        try:
            return Decimal(str(old or 0)) == Decimal(str(new or 0))
        except Exception:  # noqa: BLE001
            return False
    if isinstance(old, list) or isinstance(new, list):
        return set(old or []) == set(new or [])
    return (old if old not in ("", None) else None) == (new if new not in ("", None) else None)


async def form_save(request: Request, model: str, rid: uuid.UUID):
    ctx = load_context(request)
    _negar_financeiro_generico(ctx, model)
    cfg = config_for(model)
    blocked = _admin_block(request, ctx, cfg)
    if blocked:
        return blocked
    form = await request.form()
    submitted = _submitted(form)
    embed = form.get("_embed") == "1" or request.query_params.get("embed") == "1"   # aberto pela seta, numa janela
    changed = {}
    custo_lab = False
    compras_form_lab = False
    try:
        with env_of(ctx) as env:
            compras_form_lab = COMPRAS_FORM.ativo(env, model)
            COMPRAS_FORM.negar_mutacao(env, model)
            custo_lab = model == "core.produto" and modo_lab(env.conn)
            rec = env[model].browse([rid])
            if not rec:
                raise AccessError(f"{cfg['one']} inacessível")
            xml_id, _tipo, action = _pessoa_tela(request, model, rec)
            root, _p, _e = _visao(env, model, "form", xml_id=xml_id, ctx=ctx)
            cls = registry.get(model)
            if custo_lab:
                row, _ = CUSTO_FORM.preparar(env, cls, root, rec)
                R = CUSTO_FORM.FormHelperLab(env, cls, root, row=row, submitted=None, names={}, active_company="")
            else:
                R = FormHelper(env, cls, root, row=dict(rec._records[0]), submitted=None, names={}, active_company="")
            vals = R.parse(form, {} if custo_lab else await _files(form))
            if cfg["clean"]:
                vals = cfg["clean"](env, vals, rec)
            if "shared" in vals:
                want = vals.pop("shared")
                if bool(want) != bool(rec._records[0].get("shared")):
                    vals["company_id"] = None if want else ctx["company_id"]
            cls = registry.get(model)
            old = R.values if custo_lab else dict(rec._records[0])
            if cfg.get("row_extra") and not custo_lab:
                old = {**cfg["row_extra"](env, rec), **old}
            changed = {k: v for k, v in vals.items()
                       if not (not v and k in cls._fields and not cls._fields[k].store)
                       and ((isinstance(cls._fields.get(k), F.One2many) and v)
                       or (not isinstance(cls._fields.get(k), F.One2many) and not _same(old.get(k), v)))}
            if changed:
                rec.write(changed)
            label = rec.display_name
            label_fantasia = nome_empresa_curto(rec) if model == "core.company" else None
            cfg_r = cfg_do_ramo(env, cfg, model)
            one = cfg_r["one"]
            fem = bool(cfg_r.get("female", cfg.get("female")))
    except Exception as exc:  # noqa: BLE001
        if (custo_lab or compras_form_lab) and isinstance(exc, AccessError):
            raise
        msg = friendly_error(exc)
        if custo_lab:
            msg = "Confira os campos informados. Não foi possível salvar o produto."
        with env_of(ctx) as env:
            rec = env[model].browse([rid])
            if not rec:
                toast(request, "error", msg)
                return RedirectResponse(cfg["base"], status_code=303)
            xml_id, _tipo, action = _pessoa_tela(request, model, rec)
            data = _form_ctx(env, ctx, model, rec, submitted=submitted, error=msg, xml_id=xml_id,
                             form_action=action, app_qs=_app_qs(request), incluir_foto_ponto=not embed)
            if embed:
                data["form_action"] = _com_embed(data["form_action"], True)
                return _render_form(request, "rel_embed.html", ctx, **data)
            return _render_form(request, "record_form.html", ctx, **data)
    if embed:                                           # na janela: avisa a tela de trás e fecha, sem recarregar a página
        return _resposta_embed(rid, label, label_fantasia=label_fantasia)
    if model == "core.company" and changed and _aviso_modulos(request, f"{label} salvo."):
        return RedirectResponse(f"{cfg['base']}/{rid}{_tab_qs(form)}", status_code=303)
    toast(request, "success", f"{label} {'salva' if fem else 'salvo'}." if changed
          else f"Nada mudou: {'a' if fem else 'o'} {one} já estava assim.")
    return RedirectResponse(f"{cfg['base']}/{rid}{_tab_qs(form)}", status_code=303)


def bulk_archive(request: Request, model: str, ids: list[str], back: str):
    ctx = load_context(request)
    _negar_financeiro_generico(ctx, model)
    cfg = config_for(model)
    blocked = _admin_block(request, ctx, cfg)
    if blocked:
        return blocked
    back = back if back.startswith(cfg["base"]) else cfg["base"]
    if model in (COMPRAS_FORM.PEDIDO, COMPRAS_FORM.ITEM):
        with env_of(ctx) as env:
            COMPRAS_FORM.negar_mutacao(env, model)
    try:
        if not ids:
            raise ValueError("Selecione pelo menos um registro na lista.")
        with env_of(ctx) as env:
            recs = env[model].browse(ids)
            if len(recs) != len(set(ids)):
                raise AccessError("registro inacessível")
            n = len(recs)
            recs.archive()
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", friendly_error(exc))
        return RedirectResponse(back, status_code=303)
    a = "a" if cfg.get("female") else "o"
    toast(request, "success", f"{plural(n, cfg['one'] + ' arquivad' + a, cfg['plural'] + ' arquivad' + a + 's')}.")
    return RedirectResponse(back, status_code=303)


# --------------------------------------------------------------------------- rotas: Produtos e Clientes
@router.post("/produtos/{rid:uuid}/publicacao-loja")
def salvar_publicacao_do_produto(
    request: Request, rid: uuid.UUID, publicado: bool = Form(False), categoria: str = Form(""),
    descricao: str = Form(""),
):
    from . import visibilidade_produto

    ctx = load_context(request)
    if not ctx["user"].get("is_admin"):
        raise HTTPException(403)
    destino = f"/produtos/{rid}?tab=ecommerce"
    with env_of(ctx) as env:
        loja, site = visibilidade_produto._modulo_loja(env, ctx)
        if loja is None or site is None:
            raise HTTPException(404)
        from ..addons.mooduo_ecommerce.midias_produto import bloquear

        bloquear(env, site, rid)
        itens = loja.catalogo(env, site, produtos=[rid], limite=1)
        if not itens:
            raise HTTPException(404)
        try:
            categoria_id = uuid.UUID(categoria) if categoria else None
        except ValueError:
            toast(request, "error", "Categoria inválida para esta loja.")
            return RedirectResponse(destino, status_code=303)
        try:
            loja.publicar_produto(env, site, rid, ativo=publicado, categoria=categoria_id,
                                  descricao=descricao, imagem_id=itens[0]["imagem_id"])
        except loja.LojaErro as exc:
            toast(request, "error", str(exc))
        else:
            toast(request, "success", "Publicação atualizada.")
    return RedirectResponse(destino, status_code=303)


def _routes(model: str, base: str, *, destino: APIRouter = router):
    async def lista(request: Request, q: str = "", f: list[str] = Query(default=[]), g: str = "",
                    view: str | None = None, offset: int = 0):
        return list_page(request, model, q, f, g, view, offset)

    async def novo(request: Request):
        return form_new(request, model)

    async def criar(request: Request):
        return await form_create(request, model)

    async def arquivar_lote(request: Request):
        form = await request.form()
        return bulk_archive(request, model, form.getlist("ids"), form.get("back") or base)

    async def abrir(request: Request, rid: uuid.UUID):
        return form_open(request, model, rid)

    async def salvar(request: Request, rid: uuid.UUID):
        return await form_save(request, model, rid)

    async def arquivar(request: Request, rid: uuid.UUID):
        return bulk_archive(request, model, [str(rid)], base)

    destino.add_api_route(base, lista, methods=["GET"], response_class=HTMLResponse)
    destino.add_api_route(base + "/novo", novo, methods=["GET"], response_class=HTMLResponse)
    destino.add_api_route(base, criar, methods=["POST"])
    destino.add_api_route(base + "/arquivar", arquivar_lote, methods=["POST"])
    destino.add_api_route(base + "/{rid:uuid}", abrir, methods=["GET"], response_class=HTMLResponse)
    destino.add_api_route(base + "/{rid:uuid}", salvar, methods=["POST"])
    destino.add_api_route(base + "/{rid:uuid}/arquivar", arquivar, methods=["POST"])


@router.get("/api/relacao")
def api_relacao(request: Request, model: str = "", q: str = "", offset: int = 0, limit: int = 8,
                source: str = "", field: str = "", uf: str = "", s: list[str] = Query(default=[]),
                g: list[str] = Query(default=[]), cols: str = "", f: str = ""):
    """Busca ao digitar e janela Pesquisar mais de many2one, many2many e one2many."""
    ctx = load_context(request)
    if model not in registry:
        return JSONResponse({"total": 0, "itens": [], "colunas": ["Nome"], "criar": False, "novo": ""}, status_code=404)
    with env_of(ctx) as env:
        return JSONResponse(buscar_relacao(env, model, q=q, offset=offset, limit=limit,
                                            source=source, field=field, uf=uf, s=s, g=g, cols=cols, f=f))


@router.post("/api/relacao")
async def api_relacao_criar(request: Request):
    """Cria o registro com o texto digitado, quando o nome sozinho basta."""
    ctx = load_context(request)
    body = await request.json()
    try:
        with env_of(ctx) as env:
            feito = criar_relacao(env, str(body.get("model") or ""), str(body.get("name") or ""))
    except Exception as exc:  # noqa: BLE001
        return JSONResponse({"ok": False, "mensagem": friendly_error(exc)}, status_code=422)
    return JSONResponse({"ok": True, **feito})


@router.get("/selecionar/{model}")
def selecionar_registros(request: Request, model: str, q: str = "", offset: int = 0, sub: str = "", preco: str = "",
                         s: list[str] = Query(default=[]), g: list[str] = Query(default=[]), cols: str = "", f: str = ""):
    """Busca da janela "Adicionar linha" das grades: filtra por texto e devolve de 40 em 40."""
    ctx = load_context(request)
    try:
        cls = registry.get(model)
    except KeyError:
        return JSONResponse({"total": 0, "itens": [], "colunas": ["Nome"], "novo": ""}, status_code=404)
    with env_of(ctx) as env:
        from ..orm.custo_entrada_lab import exigir_web, modelo_relacionado

        exigir_web(env, model, modelo_relacionado(cls, sub))
        lab = modo_lab(env.conn)
        lab_produto = lab and model == "core.produto"
        if lab:
            CUSTO.validar_preco(env, cls, preco)
        if lab_produto:
            CUSTO.validar_sub(cls, sub)
        co = env[model]
        dom = dominio_busca_relacao(cls, q, g, s, lab_produto=lab_produto)
        if model == "core.produto" and _dom_estoque(env, f) is not None:
            dom = Filter.and_(dom, _dom_estoque(env, f))
        total = co.search_count(dom)
        recs = co.search(dom, order=cls._order if getattr(cls, "_order", None) else None, limit=40, offset=max(offset, 0))
        chaves = _chaves_produto(cols) if model == "core.produto" else []
        saldos = _saldos(env, [r.id for r in recs]) if model == "core.produto" else {}
        itens = []
        for r in recs:
            extra = ""
            if sub and sub in cls._fields and isinstance(cls._fields[sub], F.Many2one) and r._records[0].get(sub):
                extra = env[cls._fields[sub].comodel].browse([r._records[0][sub]]).display_name
            item = {"id": str(r.id), "label": r.display_name, "sub": extra}
            if model == "core.produto":
                item["extra"] = extras_produto(env, r._records[0], chaves, saldos)
                item["servico"] = _produto_e_servico(env, r._records[0])
            if lab_produto and preco == "valor_compra" and not CUSTO.custo_da_origem_ativa(env, r._records[0]):
                item["preco_indisponivel"] = "Custo disponível somente na empresa de origem."
            elif preco and preco in cls._fields and r._records[0].get(preco) is not None:
                from .renderer import brl
                item["preco"] = brl(r._records[0][preco])[3:]
                item["nome"] = r._records[0].get("nome") or ""
            itens.append(item)
        colunas = ["Nome"] + ([cls._fields[sub].string or sub] if sub and sub in cls._fields else [])
        if model == "core.produto":
            colunas = _colunas_produto(chaves)
    return JSONResponse({"total": total, "itens": itens, "colunas": colunas, "novo": _novo_de(model),
                         "opcoes": _opcoes_produto() if model == "core.produto" else [],
                         "campos": campos_busca_relacao(cls, lab_produto=lab_produto)})


@router.get("/catalogo/api/icms-uf")
def api_icms_uf(request: Request, uf: str = "", cest: int = 0):
    """Padrão do ICMS de um estado para a empresa ativa: alíquota interna, CST (00; 102 no Simples), origem e CFOP."""
    from ..addons.mooduo_catalogo.models import contexto_fiscal

    ctx = load_context(request)
    sigla = "".join(ch for ch in uf if ch.isalpha()).upper()
    with env_of(ctx) as env:
        est = env["clientes.estado"].search(Filter.eq("codigo", sigla), limit=1) if sigla and "clientes.estado" in env else None
        aliq = est.aliquota_interna if est else None
        _uf, regime = contexto_fiscal(env)
    from ..addons.mooduo_catalogo.cst_csosn import alinhar_cst_csosn

    if cest:
        cst, texto, ce, cs = alinhar_cst_csosn("60", regime) or "60", "FF", "1403", "5405"
    else:
        cst = alinhar_cst_csosn("00", regime) or ("102" if regime == "simples" else "00")
        texto = "" if aliq is None else f"{aliq.normalize():f}".replace(".", ",")
        ce, cs = "1102", "5102"
    return JSONResponse({"aliquota": texto, "cst": cst, "origem": "0", "cfop_entrada": ce, "cfop_saida": cs})


@router.get("/catalogo/api/cests")
def api_cests(request: Request):
    """Lista de CESTs para escolher pela descrição (código e segmento vêm junto)."""
    from ..addons.mooduo_catalogo.models import fmt_cest

    ctx = load_context(request)
    with env_of(ctx) as env:
        itens = [{"id": str(r.id), "codigo": r.codigo, "codigo_fmt": fmt_cest(r.codigo), "descricao": r.descricao or "",
                  "segmento": r.segmento or ""} for r in env["fiscal.cest"].search(Filter.TRUE, order="descricao", limit=5000)]
    return JSONResponse(itens)


@router.get("/catalogo/grupos-tributacao/{rid:uuid}/produtos")
def grupo_produtos_afetados(request: Request, rid: uuid.UUID):
    """Produtos que mudam quando o grupo é gravado (a janela de confirmação do formulário do grupo)."""
    ctx = load_context(request)
    with env_of(ctx) as env:
        ps = env["core.produto"].search(Filter.eq("grupo_tributacao_id", rid), order="nome", limit=300)
        total = env["core.produto"].search_count(Filter.eq("grupo_tributacao_id", rid))
        itens = [{"codigo": p.sku, "nome": p.nome} for p in ps]
    return JSONResponse({"total": total, "itens": itens})


# --------------------------------------------------------------------------- rotas: modelos do Studio (/x/<modelo>)
def _guard(request: Request, model: str):
    try:
        _custom_model_or_404(model)
    except LookupError as e:
        toast(request, "error", str(e))
        return RedirectResponse("/", status_code=303)
    return None


@router.get("/x/{model}", response_class=HTMLResponse)
def x_lista(request: Request, model: str, q: str = "", f: list[str] = Query(default=[]), g: str = "",
            view: str | None = None, offset: int = 0):
    load_context(request)
    return _guard(request, model) or list_page(request, model, q, f, g, view, offset)


@router.get("/x/{model}/novo", response_class=HTMLResponse)
def x_novo(request: Request, model: str):
    load_context(request)
    return _guard(request, model) or form_new(request, model)


@router.post("/x/{model}")
async def x_criar(request: Request, model: str):
    load_context(request)
    return _guard(request, model) or await form_create(request, model)


@router.post("/x/{model}/arquivar")
async def x_arquivar_lote(request: Request, model: str):
    load_context(request)
    if (r := _guard(request, model)) is not None:
        return r
    form = await request.form()
    return bulk_archive(request, model, form.getlist("ids"), form.get("back") or f"/x/{model}")


@router.get("/x/{model}/{rid:uuid}", response_class=HTMLResponse)
def x_abrir(request: Request, model: str, rid: uuid.UUID):
    load_context(request)
    return _guard(request, model) or form_open(request, model, rid)


@router.post("/x/{model}/{rid:uuid}")
async def x_salvar(request: Request, model: str, rid: uuid.UUID):
    load_context(request)
    return _guard(request, model) or await form_save(request, model, rid)


@router.post("/x/{model}/{rid:uuid}/arquivar")
def x_arquivar(request: Request, model: str, rid: uuid.UUID):
    load_context(request)
    return _guard(request, model) or bulk_archive(request, model, [str(rid)], f"/x/{model}")


# --------------------------------------------------------------------------- executar ação do servidor
@router.post("/acoes/{aid:uuid}/executar")
async def acao_executar(request: Request, aid: uuid.UUID):
    ctx = load_context(request)
    form = await request.form()
    ids = [i for i in form.getlist("ids") if i]
    back = form.get("back") or "/"
    back = back if back.startswith("/") and not back.startswith("//") else "/"
    try:
        from ..addons.mooduo_studio.actions import actions, run_action

        if not ids:
            raise ValueError("Selecione pelo menos um registro.")
        with env_of(ctx) as env:
            a = next((x for x in actions(env.conn) if x["id"] == aid and x["binding"]), None)
            if a is None:
                raise ValueError("Esta ação não existe mais ou o módulo dela foi desinstalado.")
            recs = env[a["model"]].browse(ids)
            if len(recs) != len(set(ids)):
                raise AccessError("registro inacessível")
            res = run_action(env, a, recs, manual=True)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", friendly_error(exc))
        return RedirectResponse(back, status_code=303)
    msg = f"{a['name']}: {plural(res['n'], 'registro', 'registros')}."
    if res["log"]:
        msg += " " + " · ".join(res["log"][:3])
    if res["n"] == 0:
        msg = f"{a['name']}: nenhum registro selecionado atende ao filtro da ação."
    toast(request, "success", msg)
    return RedirectResponse(back, status_code=303)


_routes("core.produto", "/produtos")
_routes("core.parceiro", "/clientes")
_routes("core.company", "/configuracoes/empresas")
_routes("core.user", "/configuracoes/usuarios")
_routes("settings.sequencia", "/configuracoes/sequencias")
_routes("pgto.forma", "/configuracoes/formas-pagamento")
_routes("pgto.condicao", "/configuracoes/condicoes-pagamento")
_routes("settings.balanca", "/configuracoes/balancas")
def _grupos_da_empresa(request, env):
    """A lista de grupos mostra só os do estado e do regime da empresa ativa."""
    return parse_domain([{"ou": [["uf", "vazio", None], ["uf", "=", "$uf_empresa"]]},
         {"ou": [["regime", "vazio", None], ["regime", "=", "$regime_grupo"]]}], env)


CONFIG["fiscal.grupo_tributacao"]["extra_domain"] = _grupos_da_empresa

for _model in ("fiscal.ncm", "fiscal.cest", "fiscal.grupo_tributacao", "catalogo.fabricante", "catalogo.marca", "catalogo.categoria",
               "catalogo.linha", "catalogo.sublinha", "catalogo.tipo_produto", "etiqueta.gerencial", "entrada.cfop",
               "entrada.cfop_regra",
               "clientes.classe", "clientes.grupo",
               "clientes.classe_fiscal", "clientes.avulso", "clientes.pais", "clientes.estado",
               "clientes.cidade", "fin.grupo_conta", "fin.conta", "fin.regra_contabil", "venda.pedido", "compra.pedido",
               "fin.movimento", "ped.carrinho", "fin.banco", "fin.conta_bancaria", "fin.diario", "fin.movimento_linha", "fin.parcela", "svc.ordem", "svc.papel", "svc.apontamento", "svc.recurso", "svc.agendamento", "svc.tipo", "svc.ativo_tipo", "svc.ativo", "svc.situacao", "svc.veiculo", "svc.veiculo_modelo", "svc.veiculo_marca", "svc.veiculo_fabricante", "svc.equipamento", "svc.checklist"):
    _routes(_model, CONFIG[_model]["base"])


def _rest(base, title, one, plural, new_label, **extra):
    return _fin(base, title, one, plural, new_label, app="restaurante", **extra)


CONFIG.update({
    "rest.comanda": _rest("/restaurante", "Comandas", "comanda", "comandas", "Nova comanda", female=True, no_archive=True,
                          prefill=("tipo",),
                          empty_text="A comanda nasce na mesa, na retirada ou no delivery; o preço fica gravado no pedido.",
                          stages=[("aberta", "Aberta"), ("fechada", "Fechada"), ("cancelada", "Cancelada")]),
    "rest.item": _rest("/restaurante/itens", "Itens do cardápio", "item do cardápio", "itens do cardápio", "Novo item",
                       active_field="ativo", empty_text="Cadastre os pratos com preço, estação de preparo e modificadores."),
    "rest.promocao": _rest("/restaurante/promocoes", "Promoções da tela de descanso", "promoção", "promoções", "Nova promoção",
                           female=True, active_field="ativo",
                           empty_text="Promoções que passam na tela de descanso do cardápio do cliente. Sem nenhuma, aparece a logo da empresa."),
    "rest.categoria": _rest("/restaurante/categorias", "Categorias", "categoria", "categorias", "Nova categoria", female=True,
                            active_field="ativo", empty_text="Entradas, pratos, bebidas, sobremesas…"),
    "rest.grupo_mod": _rest("/restaurante/modificadores", "Grupos de modificadores", "grupo de modificadores",
                            "grupos de modificadores", "Novo grupo", active_field="ativo",
                            empty_text="Ponto da carne, adicionais, retirar ingrediente… com mínimo e máximo de escolhas."),
    "petshop.pacote": _fin("/petshop/pacotes", "Pacotes de banho e tosa", "pacote", "pacotes", "Novo pacote", app="petshop",
                           active_field="ativo", empty_text="Ex.: 10 banhos com validade de 90 dias. Cada banho pago desconta uma sessão do pet."),
    "petshop.pacote_venda": _fin("/petshop/vendas", "Pacotes vendidos", "pacote vendido", "pacotes vendidos", "Vender pacote",
                                 app="petshop", empty_text="Os pacotes vendidos aos pets, com o saldo de sessões e a validade."),
    "acesso.grupo": _fin("/configuracoes/grupos", "Grupos de acesso", "grupo de acesso", "grupos de acesso", "Novo grupo",
                         app="configuracoes", active_field="ativo", admin_only=True,
                         empty_text="Grupos por aplicativo: o que cada pessoa vê e faz."),
    "rest.area": _rest("/restaurante/areas", "Áreas do salão", "área do salão", "áreas do salão", "Nova área", female=True,
                       active_field="ativo", empty_text="Salão, varanda, área externa… O mapa mostra as mesas de cada área separadas."),
    "rest.mesa": _rest("/restaurante/mesas", "Mesas", "mesa", "mesas", "Nova mesa", female=True, active_field="ativo",
                       empty_text="Cadastre as mesas do salão. Cada mesa aberta tem uma comanda."),
})
for _m in ("rest.comanda", "rest.item", "rest.promocao", "rest.categoria", "rest.grupo_mod", "rest.area", "rest.mesa",
           "acesso.grupo",
           "petshop.pacote", "petshop.pacote_venda"):
    _routes(_m, CONFIG[_m]["base"])


# Cadastro padrão de veículo (fabricantes, marcas e modelos, do mooduo_oficina): nasce na primeira vez que uma tela de veículo abre
def _garantir_veiculos(env):
    from ..addons.mooduo_oficina import veiculo_dados

    veiculo_dados.garantir_padroes(env)


for _m in ("svc.veiculo", "svc.veiculo_modelo", "svc.veiculo_marca", "svc.veiculo_fabricante"):
    if _m in CONFIG:
        CONFIG[_m]["antes_form"] = _garantir_veiculos
        CONFIG[_m]["antes_lista"] = _garantir_veiculos


def _garantir_bancos(env):
    from ..addons.mooduo_fatura import bancos_dados

    bancos_dados.garantir_padroes(env)


for _m in ("fin.banco", "fin.conta_bancaria", "fin.diario"):
    if _m in CONFIG:
        CONFIG[_m]["antes_form"] = _garantir_bancos
        CONFIG[_m]["antes_lista"] = _garantir_bancos


def _garantir_checklist(env):
    from ..addons.mooduo_service import checklist_dados

    checklist_dados.garantir_padroes(env)


def _garantir_servicos(env):
    from ..addons.mooduo_service.servico import garantir_servico_padrao, garantir_tipos

    garantir_servico_padrao(env)
    garantir_tipos(env)


for _m in ("svc.tipo", "svc.ativo_tipo", "svc.ativo"):
    if _m in CONFIG:
        CONFIG[_m]["antes_form"] = _garantir_servicos
        CONFIG[_m]["antes_lista"] = _garantir_servicos


if "svc.ordem" in CONFIG:
    CONFIG["svc.ordem"]["antes_form"] = _garantir_servicos
    CONFIG["svc.ordem"]["antes_lista"] = _garantir_servicos

if "svc.checklist" in CONFIG:
    CONFIG["svc.checklist"]["antes_form"] = _garantir_checklist
    CONFIG["svc.checklist"]["antes_lista"] = _garantir_checklist


# --------------------------------------------------------------------------- imagem do registro
IMAGE_FIELDS = {("core.produto", "imagem"), ("core.parceiro", "foto"), ("catalogo.categoria", "imagem"),
                ("core.user", "foto"), ("core.user", "assinatura_imagem")}


@router.get("/imagem/{model}/{rid}/{field}")
def imagem(request: Request, model: str, rid: str, field: str):
    from fastapi.responses import Response

    if (model, field) not in IMAGE_FIELDS:
        return Response(status_code=404)
    ctx = load_context(request)
    if (model, field) == ("core.user", "assinatura_imagem") and not (
            ctx["user"]["is_admin"] or str(ctx["user"]["id"]) == rid):
        return Response(status_code=404)   # rubrica: só o próprio usuário ou um administrador
    try:
        rid_u = uuid.UUID(rid)
    except ValueError:
        return Response(status_code=404)
    with env_of(ctx) as env:  # RLS: só a empresa que o usuário enxerga
        if model == "core.produto" and modo_lab(env.conn):
            return Response(status_code=404, headers={"Cache-Control": "private, no-store"})
        rec = env[model].browse([rid_u])
        data = rec._records[0].get(field) if rec else None
    data = bytes(data) if data else b""
    ctype = image_type(data)
    if not ctype:
        return Response(status_code=404)
    return Response(data, media_type=ctype, headers={"Cache-Control": "private, max-age=86400",
                                                      "X-Content-Type-Options": "nosniff"})


# --------------------------------------------------------------------------- importar/exportar genérico (io_dados)
# Toda lista de cadastro ganha /importar, /exportar e /modelo (o menu "Exportar/importar" e os modelos salvos).
def _rotas_io(model: str, base: str):
    from .io_dados import baixar_exportacao, gravar_modelo, pagina_importar

    async def importar(request: Request):
        from ..orm.custo_entrada_lab import MODELOS_FINANCEIROS_RESTRITOS

        if model in MODELOS_FINANCEIROS_RESTRITOS:
            _negar_financeiro_generico(load_context(request), model)
        return await pagina_importar(request, model)

    async def exportar(request: Request):
        from ..orm.custo_entrada_lab import MODELOS_FINANCEIROS_RESTRITOS

        if model in MODELOS_FINANCEIROS_RESTRITOS:
            _negar_financeiro_generico(load_context(request), model)
        return await baixar_exportacao(request, model)

    async def modelo(request: Request):
        from ..orm.custo_entrada_lab import MODELOS_FINANCEIROS_RESTRITOS

        if model in MODELOS_FINANCEIROS_RESTRITOS:
            _negar_financeiro_generico(load_context(request), model)
        return await gravar_modelo(request, model)

    router.add_api_route(base + "/importar", importar, methods=["GET", "POST"], response_class=HTMLResponse)
    router.add_api_route(base + "/exportar", exportar, methods=["POST"])
    router.add_api_route(base + "/modelo", modelo, methods=["POST"])


for _base in sorted({cfg["base"] for cfg in CONFIG.values() if cfg.get("base")}):
    _rotas_io(next(m for m, cfg in CONFIG.items() if cfg.get("base") == _base), _base)

