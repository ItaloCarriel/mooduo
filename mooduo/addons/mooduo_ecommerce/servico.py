"""Vitrine publicada e pedido visitante: nenhuma baixa ou pagamento implícito."""

from __future__ import annotations

import hashlib
import re
import uuid
from decimal import ROUND_HALF_UP, Decimal
from datetime import date

from psycopg.errors import LockNotAvailable
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

MODULE = "mooduo_ecommerce"
LOJA = "/loja-online"
MAX_ITENS = 30
MAX_QUANTIDADE = 999


class LojaErro(ValueError):
    pass


def _rows(env, sql, params=()):
    with env.conn.cursor(row_factory=dict_row) as cursor:
        cursor.execute(sql, params)
        return cursor.fetchall()


def instalada(env):
    from ..mooduo_core.segmentos import desligados

    if env.company_id is None or "mooduo_website" in desligados(env.conn, env.company_id):
        return False
    return env.conn.execute(
        "SELECT count(*)=2 FROM mooduo_module_state WHERE name IN (%s,'mooduo_website') AND state='installed'",
        (MODULE,),
    ).fetchone()[0]


def categorias(env, site):
    return _rows(env, "SELECT id,nome FROM ecommerce_categoria WHERE company_id=%s AND site_id=%s ORDER BY nome",
                 (env.company_id, site.id))


def criar_categoria(env, site, nome):
    nome = nome.strip()
    if not 1 <= len(nome) <= 100:
        raise LojaErro("Informe um nome de categoria de até 100 caracteres.")
    row = env.conn.execute(
        """INSERT INTO ecommerce_categoria (id,company_id,site_id,nome) VALUES (%s,%s,%s,%s)
           ON CONFLICT DO NOTHING RETURNING id""", (uuid.uuid4(), env.company_id, site.id, nome)).fetchone()
    if row is None:
        raise LojaErro("Essa categoria já existe neste site.")


def catalogo(env, site, *, publicar=False, q="", categoria=None, produtos=None, offset=0, limite=31):
    sql = """
      SELECT p.id,p.nome,p.sku,p.preco_base,p.ativo,l.imagem_id,
             coalesce(l.publicado,false) publicado,coalesce(l.descricao,'') descricao,
             l.categoria_id,c.nome categoria,l.id IS NOT NULL AS tem_publicacao,
             coalesce(l.video_url,'') video_url,coalesce(l.garantia,'') garantia,
             coalesce(l.grupo_variante,'') grupo_variante,coalesce(l.rotulo_variante,'') rotulo_variante
      FROM core_produto p
      LEFT JOIN ecommerce_publicacao l ON l.produto_id=p.id AND l.company_id=p.company_id AND l.site_id=%s
      LEFT JOIN ecommerce_categoria c ON c.id=l.categoria_id AND c.company_id=l.company_id AND c.site_id=l.site_id
      WHERE p.company_id=%s AND p.deleted_at IS NULL
    """
    args = [site.id, env.company_id]
    if publicar:
        sql += " AND l.publicado AND p.ativo AND p.preco_base>0"
    if q:
        # strpos usa texto literal, não permite que a busca introduza curingas.
        sql += " AND strpos(lower(p.nome || ' ' || coalesce(p.sku,'')),lower(%s))>0"
        args.append(q[:120])
    if categoria is not None:
        sql += " AND l.categoria_id=%s"
        args.append(categoria)
    if produtos is not None:
        sql += " AND p.id=ANY(%s::uuid[])"
        args.append(list(produtos))
    linhas = _rows(env, sql + " ORDER BY p.nome,p.id LIMIT %s OFFSET %s", (*args, limite, offset))
    if publicar:
        from .configuracao import precos_por_produto
        valores = precos_por_produto(env, {i["id"]: i["preco_base"] for i in linhas})
        for linha in linhas:
            linha["preco_base"] = moeda(valores.get(linha["id"], linha["preco_base"]))
        linhas = [linha for linha in linhas if linha["preco_base"] > 0]
    return linhas


def publicar_produto(env, site, pid, *, ativo, categoria, descricao, imagem_id=None):
    produto = catalogo(env, site, produtos=[pid], limite=1)
    if not produto or (ativo and (not produto[0]["ativo"] or not produto[0]["preco_base"] or produto[0]["preco_base"] <= 0)):
        raise LojaErro("Para publicar, use um produto ativo, desta empresa e com preço positivo.")
    if categoria and categoria not in {c["id"] for c in categorias(env, site)}:
        raise LojaErro("Categoria deste site não encontrada.")
    if imagem_id and not env.conn.execute("SELECT 1 FROM site_midia WHERE id=%s AND company_id=%s AND site_id=%s",
                                          (imagem_id,env.company_id,site.id)).fetchone():
        raise LojaErro("A imagem não pertence a este site.")
    env.conn.execute(
        """INSERT INTO ecommerce_publicacao (id,company_id,site_id,produto_id,categoria_id,descricao,publicado,imagem_id)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (site_id,produto_id) DO UPDATE
           SET categoria_id=excluded.categoria_id,descricao=excluded.descricao,publicado=excluded.publicado,imagem_id=excluded.imagem_id""",
        (uuid.uuid4(), env.company_id, site.id, pid, categoria, descricao[:2000], ativo, imagem_id),
    )


def moeda(valor):
    return Decimal(valor or 0).quantize(Decimal("0.01"), ROUND_HALF_UP)


def _carrinho_calculado(env, site, quantidades, cupom="", *, identidade=None):
    """Reconstroi itens com preços reais e apenas produtos publicados no site atual."""
    achou = catalogo(env, site, publicar=True, produtos=quantidades, limite=MAX_ITENS)
    linhas = [{**p, "quantidade": quantidades[p["id"]], "total": moeda(p["preco_base"] * quantidades[p["id"]])}
              for p in achou]
    from . import promocoes
    entrada, resultado = promocoes.calcular(env, linhas, cupom, identidade=identidade)
    return linhas, sum((i["total"] for i in linhas), Decimal("0.00")), entrada, resultado


def carrinho(env, site, quantidades, cupom="", *, cliente_token=None, pagamento_cotado_id=None):
    from .vinculo_comercial import identidade

    from .pagamento_promocao import cotar

    contexto = identidade(env, site, cliente_token)
    opcao, formas = cotar(env, pagamento_cotado_id)
    if formas:
        contexto.update(formas_pagamento=list(formas), pagamento_opcao_id=str(opcao["id"]))
    linhas, subtotal, _, _ = _carrinho_calculado(env, site, quantidades, cupom, identidade=contexto)
    return linhas, subtotal


def cep_valido(valor):
    return re.sub(r"[- ]", "", valor) if re.fullmatch(r"[0-9]{5}[- ]?[0-9]{3}", valor or "") else ""


def fechar(env, site, *, chave, quantidades, dados, entrega_id, pagamento_id, total_exibido,
           entrega_cotada=None, cliente_token=None, codigo_visitante=None, cupom="", pagamento_cotado_id=None):
    from .conta import cliente_atual
    from .configuracao import entregas_disponiveis, validar_quantidades
    from .pagamentos import opcoes, reservar

    cliente = cliente_atual(env, site, cliente_token)
    digest = _rastreio_digest(codigo_visitante) if not cliente and not cliente_token else None
    if not cliente and (not digest or not compra_visitante_habilitada(env, site)):
        raise LojaErro("Entre na sua conta ou escolha a compra como visitante.")
    cliente_id = cliente["id"] if cliente else None
    # Serializa o mesmo clique/chave sem gravar um segundo pedido.
    env.conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (str(site.id) + str(chave),))
    anterior = env.conn.execute("SELECT numero FROM ecommerce_pedido WHERE site_id=%s AND company_id=%s "
                                "AND chave=%s AND cliente_loja_id IS NOT DISTINCT FROM %s "
                                "AND rastreio_hash IS NOT DISTINCT FROM %s",
                                (site.id, env.company_id, chave, cliente_id, digest)).fetchone()
    if anterior:
        return anterior[0]
    from .vinculo_comercial import identidade

    vinculo = identidade(env, site, cliente_token, bloquear=True)
    if cliente and vinculo.get("cliente_loja_id") != str(cliente_id):
        raise LojaErro("Sua sessão mudou. Entre na conta novamente.")
    from .pagamento_promocao import cotar

    opcao, formas = cotar(env, pagamento_id, bloquear=True)
    if formas:
        if pagamento_cotado_id != pagamento_id:
            raise LojaErro("Confira os valores com a forma de pagamento escolhida antes de enviar o pedido.")
        vinculo.update(formas_pagamento=list(formas), pagamento_opcao_id=str(opcao["id"]))
    elif pagamento_cotado_id and pagamento_cotado_id != pagamento_id:
        raise LojaErro("A forma de pagamento mudou. Confira os valores antes de enviar o pedido.")
    linhas, subtotal, entrada_promocao, resultado_promocao = _carrinho_calculado(
        env, site, quantidades, cupom, identidade=vinculo)
    if not linhas or len(linhas) != len(quantidades):
        raise LojaErro("O carrinho mudou. Confira os produtos disponíveis antes de enviar.")
    validar_quantidades(env, quantidades)
    nome = cliente["nome"] if cliente and cliente["email"] else " ".join(dados["nome"].split())
    # Contas SMS podem indicar somente um e-mail de contato do pedido, sem vincular identidades.
    email = (cliente["email"] if cliente else None) or dados["email"].strip().lower()
    telefone = dados["telefone"].strip()
    if not 2 <= len(nome) <= 120 or len(email) > 254 or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        raise LojaErro("Informe nome e e-mail válidos.")
    if len(telefone) > 25:
        raise LojaErro("Telefone inválido.")
    cep = cep_valido(dados["cep"].strip())
    entrega = (entrega_cotada if entrega_cotada and entrega_cotada["id"] == entrega_id else
               next((x for x in entregas_disponiveis(env, cep) if x["id"] == entrega_id), None))
    if not entrega or (digest and entrega["tipo"] != "retirada"):
        raise LojaErro("Selecione uma entrega disponível.")
    endereco = dados["endereco"].strip()
    if entrega["tipo"] != "retirada" and (not cep or not 5 <= len(endereco) <= 240):
        raise LojaErro("Informe o CEP e o endereço completo para a entrega.")
    if entrega["tipo"] == "retirada":
        cep = endereco = ""
    frete = moeda(entrega["valor"])
    total = moeda(subtotal + frete)
    pagamento = next((x for x in opcoes(env,total) if x["id"] == pagamento_id),None)
    if not pagamento or (digest and pagamento["tipo"] != "a_combinar"):
        raise LojaErro("Selecione uma forma de pagamento disponível.")
    if total != total_exibido:
        raise LojaErro("O total mudou. Atualize o carrinho e confira os valores.")
    # Não dispare e-mail a um endereço não verificado. Limite pedidos duplicados no mesmo endereço por curto prazo.
    env.conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (str(site.id) + "|email|" + email,))
    recentes = env.conn.execute("""SELECT count(*) FROM ecommerce_pedido
        WHERE company_id=%s AND site_id=%s AND email=%s AND criado_em>now()-interval '10 minutes'""",
        (env.company_id,site.id,email)).fetchone()[0]
    if recentes >= 5:
        raise LojaErro("Há vários pedidos recentes para este e-mail. Aguarde alguns minutos ou fale com a loja.")
    pedido = uuid.uuid4()
    numero = "WEB-" + pedido.hex[:12].upper()
    itens = [{"id":str(p["id"]), "nome":p["nome"], "sku":p["sku"], "quantidade":p["quantidade"],
              "preco":str(p.get("preco_final", p["preco_base"])), "total":str(p["total"]),
              **({"preco_original":str(p["preco_base"]), "desconto_promocao":str(p["desconto_promocao"])}
                 if p.get("desconto_promocao") else {})} for p in linhas]
    from . import promocoes
    # O chamador HTTP converte ValueError em tela de erro; o savepoint garante
    # que uma falha jamais deixe reserva ou pedido parcialmente gravados.
    with env.conn.transaction():
        promocoes.reservar(env, pedido, linhas, entrada_promocao, resultado_promocao, cupom, identidade=vinculo)
        env.conn.execute(
            """INSERT INTO ecommerce_pedido
               (id,company_id,site_id,chave,numero,nome,email,telefone,cep,endereco,itens,subtotal,frete,entrega,pagamento,online_provedor,frete_provedor,frete_referencia,cliente_loja_id,
                rastreio_hash,rastreio_expira_em)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,
                       CASE WHEN %s THEN now() + interval '90 days' ELSE NULL END)""",
            (pedido, env.company_id, site.id, chave, numero, nome, email, telefone, cep, endereco, Jsonb(itens),
             subtotal, frete, entrega["nome"], pagamento["nome"],
             pagamento["tipo"] if pagamento["tipo"] in {"infinitepay","mercado_pago"} else None,
             entrega.get("provedor"), entrega.get("ref"), cliente_id, digest, bool(digest)),
        )
        reservar(env,pedido,total,pagamento)
        if formas and pagamento["tipo"] == "infinitepay":
            pix = env.conn.execute("SELECT pix FROM ecommerce_infinitepay_checkout WHERE company_id=%s AND pedido_id=%s",
                                   (env.company_id, pedido)).fetchone()
            if not pix or bool(pix[0]) != ("pix" in opcao["componentes"]):
                raise LojaErro("Os meios de pagamento mudaram. Confira os valores antes de enviar o pedido.")
    return numero


def compra_visitante_habilitada(env, site):
    row = env.conn.execute("""SELECT checkout_visitante_habilitado FROM site_site
        WHERE company_id=%s AND id=%s""", (env.company_id, site.id)).fetchone()
    return bool(row and row[0])


def configurar_compra_visitante(env, site, ativo):
    from .configuracao import entregas_disponiveis, pagamentos_disponiveis

    if ativo and (not entregas_disponiveis(env, "") or not pagamentos_disponiveis(env)):
        raise LojaErro("Habilite retirada e um pagamento a combinar antes de ativar a compra como visitante.")
    env.conn.execute("""UPDATE site_site SET checkout_visitante_habilitado=%s
        WHERE company_id=%s AND id=%s""", (bool(ativo), env.company_id, site.id))


def _rastreio_digest(codigo):
    if not isinstance(codigo, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", codigo):
        return None
    return hashlib.sha256(codigo.encode("ascii")).hexdigest()


def acompanhar_visitante(env, site, codigo):
    """Capacidade privada e expirada no banco; não devolve dados pessoais nem meios de pagamento."""
    digest = _rastreio_digest(codigo)
    if not digest:
        return None
    rows = _rows(env, """SELECT numero, estado FROM ecommerce_pedido
        WHERE company_id=%s AND site_id=%s AND cliente_loja_id IS NULL AND rastreio_hash=%s
          AND rastreio_expira_em > now()""", (env.company_id, site.id, digest))
    return rows[0] if rows else None


def _filtro_pedidos(env, site, *, q="", nao_pagos=False, estados=()):
    where = "WHERE company_id=%s AND site_id=%s AND (NOT %s OR estado IN ('pendente','recebido'))"
    args = [env.company_id, site.id, nao_pagos]
    if q:
        where += " AND strpos(lower(numero || ' ' || nome || ' ' || email),lower(%s))>0"
        args.append(q[:120])
    if estados:
        where += " AND estado=ANY(%s::text[])"
        args.append(list(estados))
    return where, args


def contar_pedidos(env, site, **filtros):
    where, args = _filtro_pedidos(env, site, **filtros)
    return env.conn.execute("SELECT count(*) FROM ecommerce_pedido " + where, args).fetchone()[0]


def pedidos(env, site, *, offset=0, **filtros):
    where, args = _filtro_pedidos(env, site, **filtros)
    return _rows(env, "SELECT id,numero,nome,email,criado_em,subtotal+frete total,estado,venda_id FROM ecommerce_pedido "
                 + where + " ORDER BY criado_em DESC,id LIMIT 31 OFFSET %s", (*args, offset))


def ficha(env, site, pid, *, bloquear=False):
    rows = _rows(env, """SELECT * FROM ecommerce_pedido WHERE company_id=%s AND site_id=%s AND id=%s"""
                 + (" FOR UPDATE" if bloquear else ""), (env.company_id, site.id, pid))
    return rows[0] if rows else None


def encaminhar(env, site, pedido):
    """Só um operador, após leitura do pedido; não confirma, baixa ou fatura."""
    base = ficha(env, site, pedido, bloquear=True)
    if not base or base["estado"] == "cancelado":
        raise LojaErro("Pedido não disponível.")
    if base["venda_id"]:
        return base["venda_id"]
    if env.conn.execute("SELECT 1 FROM ecommerce_mp_checkout WHERE company_id=%s "
                        "AND pedido_id=%s AND reembolsado_centavos>0", (env.company_id, pedido)).fetchone():
        raise LojaErro("O pagamento foi reembolsado. Confira a situação antes de encaminhar.")
    for item in base["itens"]:
        if not catalogo(env, site, produtos=[uuid.UUID(item["id"])], limite=1):
            raise LojaErro("Um produto foi excluído; confira o pedido antes de encaminhar.")
    # Não associa automaticamente o e-mail fornecido pelo visitante a um cadastro preexistente.
    cliente = env["core.parceiro"].create({"company_id":env.company_id, "nome":base["nome"],
        "email":base["email"], "telefone":base["telefone"]})
    venda = env["venda.pedido"].create({"company_id":env.company_id, "parceiro_id":cliente.id,
        "data":date.today(), "ref":base["numero"],
        "observacao":f'Pedido da loja. Entrega: {base["entrega"]} - {base["cep"]} {base["endereco"]}. '
                    f'Frete cotado: R$ {base["frete"]:.2f}. Pagamento: {base["pagamento"]}.'})
    for item in base["itens"]:
        env["venda.item"].create({"company_id":env.company_id, "pedido_id":venda.id,
            "produto_id":uuid.UUID(item["id"]), "descricao":item["nome"], "quantidade":item["quantidade"],
            "preco_unitario":Decimal(item["preco"])})
    if base["frete"] > 0:
        env["venda.item"].create({"company_id":env.company_id,"pedido_id":venda.id,
            "descricao":"Entrega: " + base["entrega"],"quantidade":1,"preco_unitario":base["frete"],"sequencia":990})
    env.conn.execute("""UPDATE ecommerce_pedido SET venda_id=%s,
        estado=CASE WHEN estado='pendente' THEN 'recebido' ELSE estado END
        WHERE company_id=%s AND site_id=%s AND id=%s""", (venda.id,env.company_id,site.id,pedido))
    return venda.id


def situacao(env, site, pedido, estado):
    from . import pagamentos, promocoes
    from ..mooduo_fatura import promocoes as vendas

    try:
        with env.conn.transaction():
            p = ficha(env, site, pedido, bloquear=True)
            if not p or estado not in {"pago", "cancelado"}:
                raise LojaErro("Não é possível alterar a situação deste pedido.")
            if p.get("online_provedor") or pagamentos.situacao(env, pedido):
                raise LojaErro("A situação do pagamento online é confirmada pelo provedor.")
            hist = vendas._historico(env, "ecommerce", pedido)
            if p["estado"] == estado == "cancelado" and hist and hist[0] == "liberado":
                return
            if p["estado"] not in {"pendente", "recebido"}:
                raise LojaErro("Não é possível alterar a situação deste pedido.")
            if estado == "cancelado" and hist:
                if hist[0] != "reservado":
                    raise LojaErro("A promoção já foi utilizada. Confira o pagamento antes de cancelar.")
                # A origem e a venda são encerradas no mesmo savepoint, antes de
                # liberar a cota. Qualquer erro reverte também o estado da loja.
                env.conn.execute("UPDATE ecommerce_pedido SET estado='cancelado' "
                                 "WHERE id=%s AND company_id=%s AND site_id=%s",
                                 (pedido, env.company_id, site.id))
                if p["venda_id"]:
                    vendas.cancelar_venda_da_loja(env, p["venda_id"], origem_id=pedido)
                promocoes.finalizar(env, pedido, "liberado")
            else:
                promocoes.finalizar(env, pedido, "confirmado" if estado == "pago" else "liberado")
                env.conn.execute("UPDATE ecommerce_pedido SET estado=%s WHERE id=%s AND company_id=%s AND site_id=%s",
                                 (estado, pedido, env.company_id, site.id))
    except LockNotAvailable:
        raise LojaErro("O pedido está em processamento. Aguarde e tente novamente.") from None
    except ValueError as exc:
        raise LojaErro(str(exc)) from None


def conciliar_reembolso(env, site, pedido):
    """Nova conferência local de evidência MP já persistida; não solicita refund."""
    from . import promocoes
    if not env.user_id or not env.conn.execute(
            "SELECT 1 FROM core_user WHERE id=%s AND ativo AND is_admin AND NOT portal",
            (env.user_id,)).fetchone():
        raise LojaErro("Apenas um administrador pode conciliar o reembolso.")
    ch = env.conn.execute("SELECT c.id FROM ecommerce_mp_checkout c JOIN ecommerce_pedido p "
                          "ON p.company_id=c.company_id AND p.id=c.pedido_id "
                          "WHERE c.company_id=%s AND p.site_id=%s AND p.id=%s",
                          (env.company_id, site.id, pedido)).fetchone()
    if not ch:
        raise LojaErro("Não há checkout Mercado Pago deste pedido na loja ativa.")
    try:
        if not promocoes.estornar_reembolsado(env, pedido, ch[0]):
            raise LojaErro("Não há reembolso integral de promoção sem baixa financeira para conciliar.")
    except LockNotAvailable:
        raise LojaErro("O pedido está em processamento. Aguarde e tente novamente.") from None
    except ValueError as exc:
        raise LojaErro(str(exc)) from None


def relatorio(env, site):
    return _rows(env, """SELECT estado,count(*) quantidade,sum(subtotal+frete) total FROM ecommerce_pedido
                       WHERE company_id=%s AND site_id=%s GROUP BY estado ORDER BY estado""",
                 (env.company_id, site.id))
