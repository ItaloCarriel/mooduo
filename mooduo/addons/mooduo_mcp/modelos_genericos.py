"""Metadados e isolamento para ferramentas MCP registradas por modelo."""
from hashlib import sha256
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import re
from threading import RLock
from uuid import UUID

from ...orm import Filter, operacoes as O
from ...orm import caixa_registro_lab, rest_pagamento_lab, custo_compras_lab, custo_entrada_lab, custo_estoque_lab
from ...orm.domain import Raw, compile_domain
from ...orm.env import AccessError
from ...orm.registry import registry
from ...segredos import _NOME_SECRETO

# Linhas sem empresa própria herdam o acesso do registro pai.
PAIS = {
    **{f"catalogo.{nome}": ("produto_id", "core.produto") for nome in (
        "produto_especie_pagamento", "produto_origem_combustivel", "produto_preco_filial",
        "produto_reducao_uf", "produto_referencia_fornecedor", "produto_semelhante")},
    **{f"clientes.{nome}": ("pessoa_id", "core.parceiro") for nome in (
        "avalista_referencia", "conta_bancaria", "email_envio", "observacao_livre", "pessoa_autorizada",
        "pessoa_senha", "prescricao", "propriedade_rural", "referencia_colaborador",
        "referencia_comercial", "referencia_pessoal", "tanque_leite")},
    "clientes.classe_item": ("classe_id", "clientes.classe"),
    "catalogo.grupo_reducao_uf": ("grupo_id", "fiscal.grupo_tributacao"),
    "catalogo.grupo_vinculo": ("grupo_id", "fiscal.grupo_tributacao"),
}
# Cadastros efetivamente compartilhados não são gravados através de uma conexão de uma empresa.
GLOBAIS = {"acesso.grupo", "acesso.permissao", "acesso.regra", "fiscal.tributacao", "pos.regra_grupo"}
VINCULOS_EXTRAS = {
    "catalogo.produto_preco_filial": ("filial_id", "core.company"),
    "catalogo.produto_referencia_fornecedor": ("fornecedor_id", "core.parceiro"),
    "clientes.referencia_colaborador": ("colaborador_id", "core.parceiro"),
}
TIPOS = {"char": "texto", "text": "texto", "html": "texto", "selection": "opcao",
         "boolean": "booleano", "integer": "inteiro", "float": "decimal", "numeric": "decimal",
         "monetary": "decimal", "date": "data", "datetime": "datahora", "uuid": "uuid", "many2one": "uuid"}
_IDENT = re.compile(r"^[a-z_][a-z0-9_]*$")
_LOCK = RLock()
_EXTRA_SEGREDOS = re.compile(r"credential|credencial|private.?key|digest|hash|jwt|authorization|bearer|cipher|cifra", re.I)
_ESTADOS_FLUXO = {"estado", "status", "situacao", "status_meta", "state"}
_PROJECOES_LAB = ({"core.produto", custo_estoque_lab.MODELO}
                 | custo_compras_lab.MODELOS | custo_entrada_lab.MODELOS)
_ESCRITAS_PENDENTES_LAB = (custo_entrada_lab.MODELOS | custo_compras_lab.MODELOS
                          | caixa_registro_lab.MODELOS | {rest_pagamento_lab.MODELO})
_RELACOES_REVISADAS_LAB = (custo_compras_lab.MODELOS | {custo_estoque_lab.MODELO}
                           | custo_entrada_lab.MODELOS_ENTRADA)
# Referências UUID de destino fixo comprovado nos serviços de compra e estorno.
# Não inferir relações de outros UUIDs (por exemplo, origem_id é polimórfico).
_UUID_RELACOES_LAB = {
    ("compra.pedido", "nota_entrada_id"): "entrada.nota",
    ("compra.item", "entrada_item_id"): "entrada.item",
    ("estoque.movimento", "estornado_de"): "estoque.movimento",
}


def mensagem_escrita_lab(modelo):
    if modelo in caixa_registro_lab.MODELOS:
        return "Criação/edição MCP de registros de caixa indisponível durante a revisão de permissões."
    if modelo == rest_pagamento_lab.MODELO:
        return "Criação/edição MCP de pagamentos da comanda indisponível durante a revisão de permissões."
    if modelo in custo_compras_lab.MODELOS:
        return "Criação/edição MCP de compras indisponível durante a revisão de permissões."
    return custo_entrada_lab.mensagem(modelo)


def escrita_bloqueada_lab(env, modelo, op):
    # Metadados MCP não autorizam substituir ações de negócio nativas
    # por CRUD de documentos cuja escrita ainda não foi revisada no lab.
    return (op in ("create", "write") and modelo in _ESCRITAS_PENDENTES_LAB
            and O.modo_lab(env.conn))


def exigir_escrita_revisada_lab(env, modelo, op):
    if escrita_bloqueada_lab(env, modelo, op):
        raise AccessError(mensagem_escrita_lab(modelo))


def _campo_seguro(modelo, nome, campo):
    if nome in {"id", "company_id"} or _NOME_SECRETO.search(nome) or _EXTRA_SEGREDOS.search(nome) or nome in getattr(modelo, "_sync_segredos", ()):
        return False
    # O valor pode conter credenciais dependendo da chave, que varia por registro.
    if modelo._name == "settings.value" and nome == "value":
        return False
    return bool(_IDENT.fullmatch(nome) and campo.column and campo.ttype in TIPOS)


def preencher(env, contratos, nomes, Campo, Contrato, prefixos, instalados):
    with _LOCK:
        _preencher(env, contratos, nomes, Campo, Contrato, prefixos, instalados)


def _preencher(env, contratos, nomes, Campo, Contrato, prefixos, instalados):
    novos, novos_nomes = {}, {}
    for modelo, cls in list(registry.items()):
        if (modelo in contratos and not contratos[modelo].generico) or modelo not in env:
            continue
        parts = cls.__module__.split(".")
        if len(parts) < 4 or parts[:2] != ["mooduo", "addons"] or parts[2] not in instalados:
            continue
        # Falha fechada para um novo modelo sem regra conhecida de empresa.
        if "company_id" not in cls._fields and modelo not in PAIS and modelo not in GLOBAIS and modelo != "core.company":
            continue
        campos = {}
        for nome, f in cls._fields.items():
            if not _campo_seguro(cls, nome, f):
                continue
            tipo = TIPOS[f.ttype]
            limite = (4096,) if tipo == "texto" else ((-2147483648, 2147483647) if tipo == "inteiro" else ())
            if tipo == "opcao":
                limite = tuple(x[0] for x in f.selection)
            campos[nome] = Campo(f.string or nome, tipo, limite, multilinha=f.ttype in ("text", "html"),
                                 padrao=False, vazio=not f.required,
                                 somente_leitura=f.readonly or f.ttype == "uuid" or nome in _ESTADOS_FLUXO)
        slug = re.sub(r"[^a-z0-9_]+", "_", modelo.lower()).strip("_")[:26]
        slug = "modelo_" + slug + "_" + sha256(modelo.encode()).hexdigest()[:8]
        busca = next((n for n in (cls._rec_name, "nome") if n in campos and campos[n].tipo == "texto"), None)
        ops = ("search", "read") if modelo in GLOBAIS else ("search", "read", "create", "write")
        novos[modelo] = Contrato(parts[2], f"{cls._description or modelo} ({modelo})", slug, busca, campos,
                                 operacoes=ops, generico=True)
        for op in ops:
            novos_nomes[f"mooduo_{prefixos[op]}_{slug}"] = (modelo, op)
    contratos.update(novos)
    nomes.update(novos_nomes)


def filtro(env, modelo):
    cls = registry[modelo]
    if modelo == "core.company":
        return Filter.eq("id", env.company_id)
    if "company_id" in cls._fields:
        return Filter.eq("company_id", env.company_id)
    if modelo == "acesso.grupo":
        return Raw("t.id IN (SELECT grupo_id FROM acesso_usuario_grupo WHERE user_id=%s)", (env.user_id,))
    if modelo in {"acesso.permissao", "acesso.regra", "pos.regra_grupo"}:
        return Raw("t.grupo_id IN (SELECT grupo_id FROM acesso_usuario_grupo WHERE user_id=%s)", (env.user_id,))
    if modelo in GLOBAIS:
        return Filter.TRUE
    if modelo not in PAIS:
        raise ValueError("Modelo sem regra de empresa.")
    campo, pai = PAIS[modelo]
    p = env[pai]
    if "company_id" not in p._fields or not _IDENT.fullmatch(p._table) or not _IDENT.fullmatch(campo):
        raise ValueError("Vínculo de empresa indisponível.")
    dominio = Filter.and_(p._regra_final("read"), p._base_domain(), Filter.eq("company_id", env.company_id))
    where, params = compile_domain(dominio, p._column_types())
    dominio_filho = Raw(f't."{campo}" IN (SELECT t.id FROM "{p._table}" t WHERE {where})', params)
    extra = VINCULOS_EXTRAS.get(modelo)
    if extra:
        coluna, alvo = extra
        if alvo == "core.company":
            permitido = Filter.eq(coluna, env.company_id)
        else:
            ref = env[alvo]
            restricao = Filter.and_(ref._regra_final("read"), ref._base_domain(), Filter.eq("company_id", env.company_id))
            sql_ref, params_ref = compile_domain(restricao, ref._column_types())
            permitido = Raw(f't."{coluna}" IN (SELECT t.id FROM "{ref._table}" t WHERE {sql_ref})', params_ref)
        dominio_filho = Filter.and_(dominio_filho, Filter.or_(Filter.is_null(coluna), permitido))
    return dominio_filho


def validar_relacoes(env, modelo, valores):
    cls = registry[modelo]
    for nome, value in valores.items():
        field = cls._fields.get(nome)
        if not value or not field or field.ttype != "many2one":
            continue
        alvo = field.comodel
        if alvo not in env:
            raise ValueError("Referência indisponível.")
        alvo_model = env[alvo]
        if alvo == "core.company":
            ok = UUID(str(value)) == env.company_id
        elif "company_id" in alvo_model._fields:
            ok = bool(alvo_model.search(Filter.and_(Filter.eq("id", value), Filter.eq("company_id", env.company_id)), limit=1))
        elif alvo in PAIS:
            ok = bool(alvo_model.search(Filter.and_(Filter.eq("id", value), filtro(env, alvo)), limit=1))
        elif alvo in GLOBAIS:
            ok = bool(alvo_model.search(Filter.and_(Filter.eq("id", value), filtro(env, alvo)), limit=1))
        else:
            raise ValueError("Referência sem regra de empresa disponível.")
        if not ok:
            raise ValueError("Referência não disponível nesta empresa.")


def _relacao_visivel_lab(env, modelo, nome, campo, valor):
    """Não revelar identificador relacionado sem ACL e empresa ativa no MCP."""
    if valor is None:
        return True
    if campo.ttype == "many2one":
        alvo = campo.comodel
    elif campo.ttype == "uuid":
        alvo = _UUID_RELACOES_LAB.get((modelo, nome))
        if alvo is None:
            return True
    else:
        return True
    if alvo not in env:
        return False
    try:
        ref = env[alvo].search(
            Filter.and_(Filter.eq("id", UUID(str(valor))), filtro(env, alvo)), limit=1)
    except (AccessError, ValueError):
        return False
    return bool(ref)


def versao(env, f):
    linha = env.conn.execute("""SELECT id::text, extract(epoch from alterado_em)::text FROM mcp_ferramenta
        WHERE company_id=%s AND id=%s""", (env.company_id, f["id"])).fetchone()
    if not linha:
        return None
    assinatura = repr((f["modelo"], f["operacao"], sorted(f["contrato"].campos.items()), sorted(f["campos"].items())))
    return ":".join(linha) + ":" + sha256(assinatura.encode()).hexdigest()


def autorizada(env, f, conexao):
    linha = env.conn.execute("""SELECT ferramentas_oauth,escopos_oauth,chat_versoes FROM mcp_conexao
        WHERE company_id=%s AND id=%s AND user_id=%s AND revogado_em IS NULL AND expira_em>now()""",
        (env.company_id, conexao, env.user_id)).fetchone()
    escopo = "mcp:read" if f["operacao"] in ("search", "read") else "mcp:write"
    return bool(linha and f["nome"] in (linha[0] or ()) and escopo in (linha[1] or ())
                and (linha[2] or {}).get(f["nome"]) == versao(env, f))


def _valor(campo, valor):
    if valor is None:
        if not campo.vazio:
            raise ValueError("Campo obrigatório não pode ficar vazio.")
        return None
    if campo.tipo == "booleano":
        if type(valor) is not bool:
            raise ValueError("Use verdadeiro ou falso.")
        return valor
    if campo.tipo == "inteiro":
        if type(valor) is not int or not campo.limite[0] <= valor <= campo.limite[1]:
            raise ValueError("Número inteiro inválido.")
        return valor
    if not isinstance(valor, str) or len(valor) > 4096 or "\x00" in valor:
        raise ValueError("Valor inválido.")
    if campo.tipo == "texto":
        if not valor.strip() and not campo.vazio:
            raise ValueError("Texto obrigatório.")
        return valor.strip() or None
    if campo.tipo == "opcao":
        if valor not in campo.limite:
            raise ValueError("Opção inválida.")
        return valor
    if campo.tipo == "uuid":
        return UUID(valor)
    if campo.tipo in ("data", "datahora"):
        return date.fromisoformat(valor) if campo.tipo == "data" else datetime.fromisoformat(valor)
    if campo.tipo == "decimal":
        try:
            numero = Decimal(valor)
            if not numero.is_finite() or len(valor) > 40:
                raise ValueError("Número inválido.")
            return numero
        except InvalidOperation as exc:
            raise ValueError("Número inválido.") from exc
    raise ValueError("Tipo de campo indisponível.")


def _normal(valor):
    if valor is None or type(valor) in (bool, int, float):
        return valor
    if isinstance(valor, (UUID, Decimal, date, datetime)):
        return str(valor)
    if isinstance(valor, str):
        return valor[:4096]
    raise ValueError("Tipo de campo indisponível.")


def _uuid(valor):
    if not isinstance(valor, str) or len(valor) != 36:
        raise ValueError("Identificador inválido.")
    try:
        return UUID(valor)
    except ValueError as exc:
        raise ValueError("Identificador inválido.") from exc


def executar(env, f, args, habilitados):
    modelo, op, contrato = f["modelo"], f["operacao"], f["contrato"]
    exigir_escrita_revisada_lab(env, modelo, op)
    registros = env[modelo]
    dominio = filtro(env, modelo)
    if op == "search":
        if set(args) - {"busca", "limite"}:
            raise ValueError("Parâmetros inválidos.")
        limite = args.get("limite", min(20, f["limite_max"]))
        if type(limite) is not int or not 1 <= limite <= f["limite_max"]:
            raise ValueError("Limite inválido.")
        if "busca" in args:
            termo = args["busca"]
            if (not contrato.busca or contrato.busca not in habilitados or not isinstance(termo, str)
                    or not 2 <= len(termo.strip()) <= 120 or any(ch in termo for ch in "%_\\")):
                raise ValueError("Busca inválida.")
            dominio = Filter.and_(dominio, Filter.ilike(contrato.busca, termo.strip()))
        linhas = registros.search(dominio, order="id", limit=limite)
    elif op == "read":
        if set(args) != {"id"}:
            raise ValueError("Parâmetros inválidos.")
        linhas = registros.search(Filter.and_(dominio, Filter.eq("id", _uuid(args["id"]))), limit=1)
    else:
        permitidos = {n for n in habilitados if not contrato.campos[n].somente_leitura}
        if set(args) - (permitidos | ({"id"} if op == "write" else set())):
            raise ValueError("Campo não autorizado.")
        valores = {n: _valor(contrato.campos[n], args[n]) for n in permitidos if n in args}
        if not valores or any(obrig and n not in valores for n, (hab, obrig) in f["campos"].items() if hab and op == "create"):
            raise ValueError("Informe os campos obrigatórios.")
        if op == "create" and modelo in PAIS and PAIS[modelo][0] not in valores:
            raise ValueError("Informe o vínculo com o cadastro desta empresa.")
        validar_relacoes(env, modelo, valores)
        if op == "create":
            if "company_id" in registros._fields:
                valores["company_id"] = env.company_id
            novo = registros.create(valores)
            return {"id": str(novo.id), "estado": "criado"}
        if op != "write" or "id" not in args:
            raise ValueError("Parâmetros inválidos.")
        registro = registros.search(Filter.and_(dominio, Filter.eq("id", _uuid(args["id"]))), limit=1)
        if not registro:
            raise ValueError("Registro não encontrado nesta empresa.")
        registro.write(valores)
        return {"id": str(registro.id), "estado": "atualizado"}
    if modelo in _PROJECOES_LAB and O.modo_lab(env.conn):
        # O acesso a atributos mantém a linha privada para cálculos internos.
        # A resposta MCP deve respeitar a projeção econômica atual do ORM,
        # inclusive revogação de grupos, sem preencher campos ocultos.
        dados = []
        for item in linhas:
            # A projeção de documentos reconsulta ACL/RLS: registros que
            # deixaram de ser visíveis não devem sequer revelar o ID.
            projecao = item.read()
            if len(projecao) != 1 or str(projecao[0].get("id")) != str(item.id):
                continue
            linha = projecao[0]
            campos = {n: _normal(linha[n]) for n in habilitados if n in linha
                      and (modelo not in _RELACOES_REVISADAS_LAB
                           or _relacao_visivel_lab(env, modelo, n, registros._fields[n], linha[n]))}
            dados.append({"id": str(item.id), **campos})
    else:
        dados = [{"id": str(item.id), **{n: _normal(getattr(item, n)) for n in habilitados}} for item in linhas]
    return {"registros": dados, "quantidade": len(dados)}
