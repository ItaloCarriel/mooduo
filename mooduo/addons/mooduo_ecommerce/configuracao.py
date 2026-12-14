"""Configuração comercial por empresa. Não armazena meios de pagamento nem dados de cartão."""
from __future__ import annotations

import re
import uuid
from decimal import Decimal

from psycopg import sql
from psycopg.rows import dict_row


class ConfiguracaoErro(ValueError):
    """Erro de validação destinado à interface."""


def _empresa(env):
    if not env.company_id:
        raise ConfiguracaoErro("Selecione a empresa da loja.")
    return env.company_id


def _linhas(env, consulta, params):
    with env.conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(consulta, params).fetchall()


def entregas_disponiveis(env, cep: str) -> list[dict]:
    """Retirada é sempre oferecida quando habilitada; entregas exigem CEP brasileiro válido."""
    cep = (cep or "").strip()
    cep = cep.replace("-", "") if re.fullmatch(r"[0-9]{5}-?[0-9]{3}", cep) else ""
    return _linhas(env, """
        SELECT e.id,e.nome,e.valor,e.tipo FROM ecommerce_metodo_entrega e
        WHERE e.company_id=%(empresa)s AND e.ativo
          AND (e.tipo='retirada' OR (%(cep)s <> ''
            AND (NOT EXISTS (
                SELECT 1 FROM ecommerce_prefixo_cep p
                WHERE p.company_id=e.company_id AND p.metodo_id=e.id)
              OR EXISTS (
                SELECT 1 FROM ecommerce_prefixo_cep p
                WHERE p.company_id=e.company_id AND p.metodo_id=e.id
                  AND p.ativo AND %(cep)s LIKE p.prefixo || '%%'))))
        ORDER BY e.nome, e.id
    """, {"empresa": _empresa(env), "cep": cep})


def pagamentos_disponiveis(env) -> list[dict]:
    """Somente meios manuais; nunca assume pagamento confirmado."""
    return _linhas(env, """SELECT id,nome,tipo FROM ecommerce_forma_pagamento
                           WHERE company_id=%s AND ativo ORDER BY nome,id""", (_empresa(env),))


def precos_por_produto(env, produtos: dict[uuid.UUID, Decimal], lista_id: uuid.UUID | None = None) -> dict:
    """Aplica a lista ativa padrão, ou uma lista ativa explicitamente selecionada na retaguarda."""
    if not produtos:
        return {}
    empresa = _empresa(env)
    regra = "id=%s" if lista_id is not None else "padrao"
    params = (empresa, lista_id) if lista_id is not None else (empresa,)
    lista = env.conn.execute(
        "SELECT id FROM ecommerce_lista_preco WHERE company_id=%s AND ativo AND " + regra, params
    ).fetchone()
    if not lista:
        if lista_id is not None:
            raise ConfiguracaoErro("Lista de preços não disponível nesta empresa.")
        return dict(produtos)
    valores = env.conn.execute("""
        SELECT produto_id,valor FROM ecommerce_preco_produto
        WHERE company_id=%s AND lista_id=%s AND ativo AND produto_id=ANY(%s::uuid[])
    """, (empresa, lista[0], list(produtos))).fetchall()
    return {**produtos, **dict(valores)}


def atributos_publicos(env, produto_ids) -> dict:
    ids = list(produto_ids)
    if not ids:
        return {}
    linhas = _linhas(env, """
        SELECT v.produto_id,a.nome,v.valor FROM ecommerce_atributo_valor v
        JOIN ecommerce_atributo a ON a.company_id=v.company_id AND a.id=v.atributo_id
        WHERE v.company_id=%s AND v.ativo AND a.ativo AND v.produto_id=ANY(%s::uuid[])
        ORDER BY a.nome
    """, (_empresa(env), ids))
    saida: dict = {}
    for linha in linhas:
        saida.setdefault(linha.pop("produto_id"), []).append(linha)
    return saida


def faixas_publicas(env, produto_ids) -> dict:
    """Uma faixa visual por SKU explicitamente publicado, nunca CSS cadastrado pelo usuário."""
    ids = list(produto_ids)
    if not ids:
        return {}
    return {r.pop("produto_id"): r for r in _linhas(env, """
        SELECT v.produto_id,f.rotulo,f.cor
        FROM ecommerce_faixa_vinculo v
        JOIN ecommerce_faixa_produto f ON f.company_id=v.company_id AND f.id=v.faixa_id
        WHERE v.company_id=%s AND v.ativo AND f.ativo AND v.produto_id=ANY(%s::uuid[])
    """, (_empresa(env), ids))}


def opcoes_publicas(env, produto_ids) -> dict:
    ids = list(produto_ids)
    if not ids:
        return {}
    return {r.pop("produto_id"): r for r in _linhas(env, """
        SELECT produto_id,minimo,maximo FROM ecommerce_opcao_faixa
        WHERE company_id=%s AND ativo AND produto_id=ANY(%s::uuid[])
    """, (_empresa(env), ids))}


def validar_quantidades(env, quantidades: dict) -> None:
    limites = opcoes_publicas(env, quantidades)
    for pid, q in quantidades.items():
        faixa = limites.get(pid, {"minimo": 1, "maximo": 999})
        if type(q) is not int or not faixa["minimo"] <= q <= faixa["maximo"]:
            raise ConfiguracaoErro(f"Quantidade fora da faixa de {faixa['minimo']} a {faixa['maximo']} unidades.")


PALETA_FAIXAS = {
    "verde": "Verde", "azul": "Azul", "amarelo": "Amarelo",
    "vermelho": "Vermelho", "roxo": "Roxo", "cinza": "Cinza",
}


# Metadados estáticos das telas. Não se aceita nome de tabela ou coluna vindo da requisição.
SECOES = {
    "entregas": ("ecommerce_metodo_entrega", "Métodos de entrega", (
        ("nome", "Nome", "texto"), ("tipo", "Tipo", "entrega"), ("valor", "Valor (R$)", "moeda"))),
    "cep": ("ecommerce_prefixo_cep", "Prefixos de CEP", (
        ("metodo_id", "Método de entrega", "metodo"), ("prefixo", "Prefixo (1 a 8 dígitos)", "cep"))),
    "pagamentos": ("ecommerce_forma_pagamento", "Formas de pagamento", (("nome", "Nome", "texto"),)),
    "atributos": ("ecommerce_atributo", "Atributos", (("nome", "Nome", "texto"),)),
    "valores": ("ecommerce_atributo_valor", "Valores de atributos por produto", (
        ("atributo_id", "Atributo", "atributo"), ("produto_id", "SKU do produto", "sku"),
        ("valor", "Valor do atributo", "texto"))),
    "faixas-produtos": ("ecommerce_faixa_produto", "Faixas de produtos", (
        ("nome", "Nome interno", "texto"), ("rotulo", "Texto na vitrine", "faixa-texto"),
        ("cor", "Cor", "faixa-cor"))),
    "faixas-vinculos": ("ecommerce_faixa_vinculo", "Faixas por produto", (
        ("faixa_id", "Faixa", "faixa"), ("produto_id", "SKU do produto", "sku"))),
    "opcoes": ("ecommerce_opcao_faixa", "Limites de quantidade", (
        ("produto_id", "SKU do produto", "sku"), ("minimo", "Quantidade mínima", "inteiro"),
        ("maximo", "Quantidade máxima", "inteiro"))),
    "listas": ("ecommerce_lista_preco", "Listas de preços", (
        ("nome", "Nome", "texto"), ("padrao", "Padrão para o site", "check"))),
    "precos": ("ecommerce_preco_produto", "Preços por produto", (
        ("lista_id", "Lista", "lista"), ("produto_id", "SKU do produto", "sku"),
        ("valor", "Preço (R$)", "moeda"))),
}
OPCOES_REL = {
    "metodo": "ecommerce_metodo_entrega", "atributo": "ecommerce_atributo",
    "lista": "ecommerce_lista_preco", "faixa": "ecommerce_faixa_produto",
}


def _tabela(nome):
    return sql.Identifier(nome)


def _texto(v):
    if not isinstance(v, str) or not (1 <= len(v.strip()) <= 120):
        raise ConfiguracaoErro("Preencha um valor de texto com até 120 caracteres.")
    return v.strip()


def _moeda(v):
    v = str(v).strip().replace(",", ".")
    if not re.fullmatch(r"[0-9]{1,8}(?:\.[0-9]{1,2})?", v):
        raise ConfiguracaoErro("Informe um valor válido com até duas casas decimais.")
    return Decimal(v)


def _relacao(env, tipo, valor):
    try:
        uid = uuid.UUID(str(valor))
    except ValueError as exc:
        raise ConfiguracaoErro("Selecione um registro válido.") from exc
    filtro = sql.SQL(" AND tipo='entrega'") if tipo == "metodo" else sql.SQL("")
    q = sql.SQL("SELECT 1 FROM {} WHERE company_id=%s AND id=%s{}").format(
        _tabela(OPCOES_REL[tipo]), filtro)
    if not env.conn.execute(q, (_empresa(env), uid)).fetchone():
        raise ConfiguracaoErro("O registro selecionado não pertence à empresa ativa.")
    return uid


def _produto(env, sku):
    sku = _texto(sku)
    row = env.conn.execute("""SELECT id FROM core_produto
        WHERE company_id=%s AND sku=%s AND ativo AND deleted_at IS NULL""", (_empresa(env), sku)).fetchone()
    if not row:
        raise ConfiguracaoErro("SKU ativo não encontrado na empresa da loja.")
    return row[0]


def _dados(env, secao, form):
    campos = SECOES[secao][2]
    d = {"ativo": form.get("ativo") == "1"}
    for nome, _rotulo, tipo in campos:
        v = form.get(nome)
        if tipo == "texto":
            v = _texto(v)
        elif tipo == "faixa-texto":
            v = _texto(v)
            if len(v) > 40:
                raise ConfiguracaoErro("O texto da faixa deve ter até 40 caracteres.")
        elif tipo == "faixa-cor":
            if v not in PALETA_FAIXAS:
                raise ConfiguracaoErro("Escolha uma cor da paleta de faixas.")
        elif tipo == "moeda":
            v = _moeda(v)
        elif tipo == "cep":
            v = str(v).strip()
            if not re.fullmatch(r"[0-9]{1,8}", v):
                raise ConfiguracaoErro("Informe um prefixo de 1 a 8 dígitos.")
        elif tipo == "inteiro":
            if not re.fullmatch(r"[1-9][0-9]{0,2}", str(v)):
                raise ConfiguracaoErro("Informe uma quantidade inteira entre 1 e 999.")
            v = int(v)
        elif tipo == "check":
            v = v == "1"
        elif tipo == "entrega":
            if v not in {"retirada", "entrega"}:
                raise ConfiguracaoErro("Escolha retirada ou entrega.")
        elif tipo == "sku":
            v = _produto(env, v)
        else:
            v = _relacao(env, tipo, v)
        d[nome] = v
    if secao == "entregas" and d["tipo"] == "retirada":
        if d["valor"]:
            raise ConfiguracaoErro("Retirada tem custo zero.")
    elif secao == "opcoes" and d["minimo"] > d["maximo"]:
        raise ConfiguracaoErro("A quantidade mínima não pode superar a máxima.")
    elif secao == "pagamentos":
        d["tipo"] = "a_combinar"
    elif secao == "precos" and d["valor"] <= 0:
        raise ConfiguracaoErro("O preço deve ser maior que zero.")
    elif secao == "listas":
        d["padrao"] = d["padrao"] and d["ativo"]
    return d


def salvar_configuracao(env, secao, form, rid=None):
    empresa = _empresa(env)
    tab = SECOES[secao][0]
    d = _dados(env, secao, form)
    if secao == "listas":
        env.conn.execute("SELECT id FROM core_company WHERE id=%s FOR UPDATE", (empresa,)).fetchone()
        if d["padrao"]:
            env.conn.execute("UPDATE ecommerce_lista_preco SET padrao=false WHERE company_id=%s AND padrao",
                             (empresa,))
    if rid is None:
        rid = uuid.uuid4()
        d.update({"id": rid, "company_id": empresa})
        q = sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
            _tabela(tab), sql.SQL(",").join(map(sql.Identifier, d)),
            sql.SQL(",").join(sql.Placeholder() for _ in d))
        env.conn.execute(q, tuple(d.values()))
    else:
        q = sql.SQL("UPDATE {} SET {} WHERE company_id=%s AND id=%s").format(
            _tabela(tab), sql.SQL(",").join(sql.SQL("{}=%s").format(sql.Identifier(col)) for col in d))
        if not env.conn.execute(q, (*d.values(), empresa, rid)).rowcount:
            raise ConfiguracaoErro("Registro não encontrado nesta empresa.")
    return rid


def listar_configuracoes(env, secao, busca="", pagina=1, *, rid=None, ativo=None, contar=False):
    tab, _titulo, campos = SECOES[secao]
    exp = []
    joins = []
    for nome, _rotulo, tipo in campos:
        if tipo in OPCOES_REL:
            alias = "r_" + nome
            joins.append(sql.SQL(" LEFT JOIN {} {} ON {}.company_id=t.company_id AND {}.id=t.{}").format(
                _tabela(OPCOES_REL[tipo]), _tabela(alias), _tabela(alias), _tabela(alias), _tabela(nome)))
            exp.append(sql.SQL("{}.nome AS {}").format(_tabela(alias), _tabela(nome + "_label")))
        if tipo == "sku":
            joins.append(sql.SQL(" LEFT JOIN core_produto p ON p.id=t.produto_id AND p.company_id=t.company_id"))
            exp.append(sql.SQL("p.sku AS produto_id_label"))
    busca_cols = ["t." + c[0] for c in campos if c[2] in {"texto", "cep", "faixa-texto"}]
    busca_cols += ["r_" + c[0] + ".nome" for c in campos if c[2] in OPCOES_REL]
    if any(c[2] == "sku" for c in campos):
        busca_cols += ["p.sku", "p.nome"]
    exp_busca = sql.SQL("concat_ws(' ', {})").format(sql.SQL(",").join(sql.Identifier(*k.split(".")) for k in busca_cols))
    campos_sql = sql.SQL("count(*)") if contar else sql.SQL("t.*")
    if exp and not contar:
        campos_sql += sql.SQL(", ") + sql.SQL(", ").join(exp)
    q = sql.SQL("SELECT {} FROM {} t{} WHERE t.company_id=%s").format(
        campos_sql,
        _tabela(tab), sql.SQL("").join(joins))
    params = [_empresa(env)]
    if rid is not None:
        q += sql.SQL(" AND t.id=%s")
        params.append(rid)
    else:
        if ativo is not None:
            q += sql.SQL(" AND t.ativo=%s")
            params.append(ativo)
        if busca:
            q += sql.SQL(" AND strpos(lower({}), lower(%s))>0").format(exp_busca)
            params.append(busca)
        if not contar:
            q += sql.SQL(" ORDER BY t.ativo DESC, {} NULLS LAST, t.id LIMIT 51 OFFSET %s").format(exp_busca)
            params.append((pagina - 1) * 50)
    if contar:
        return env.conn.execute(q, params).fetchone()[0]
    return _linhas(env, q, params)


def escolhas_relacionadas(env, tipo):
    filtro = sql.SQL(" AND tipo='entrega'") if tipo == "metodo" else sql.SQL("")
    q = sql.SQL("SELECT id,nome,ativo FROM {} WHERE company_id=%s{} ORDER BY ativo DESC,nome LIMIT 500").format(
        _tabela(OPCOES_REL[tipo]), filtro)
    return _linhas(env, q, (_empresa(env),))
