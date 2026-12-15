"""Serviço do caixa de varejo: venda, pagamento, estoque, crediário, cancelamento, sangria, suprimento e fechamento.

Cada função roda na transação do pedido: ou grava tudo (venda, pagamentos, movimento de caixa, baixa de estoque e
título de crediário) ou não grava nada. Venda paga não se altera; só se cancela.
"""

from __future__ import annotations

import datetime as dt
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP

from mooduo import clock
from mooduo.addons.mooduo_core.desconto import checar_limite_desconto, desconto_efetivo
from mooduo.addons.mooduo_core.documentos import CPF_CONSUMIDOR, cnpj_valido, cpf_valido, so_digitos
from mooduo.addons.mooduo_pos_base import caixa as _C
from mooduo.addons.mooduo_pos_base.models import PESO, _desconto_da_linha
from mooduo.addons.mooduo_settings import sequencia as _seq
from mooduo.addons.mooduo_settings.models import get_value
from mooduo.orm import Filter

from . import models as _varejo  # noqa: F401  (ponto de estoque do caixa)

CENT = Decimal("0.01")
DIAS_CREDIARIO = 30
ORIGEM_VENDA = "pos.venda"

_seq.registrar_padrao("pos.venda", "Venda do caixa", "VND/{ano}/", modelo="pos.venda", campo="numero")


def _reais(valor) -> str:
    """R$ 1.234,50: valor em reais para as mensagens ao operador do caixa."""
    return "R$ " + f"{Decimal(str(valor)):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _dinheiro(valor) -> Decimal:
    return Decimal(str(valor if valor not in (None, "") else 0)).quantize(CENT, ROUND_HALF_UP)


class CpfNaoDecidido(ValueError):
    """O caixa ainda não perguntou "CPF/CNPJ na nota?": informe o documento ou toque em "Sem CPF" para seguir."""


def _pedir_cpf(env) -> bool:
    """Configuração ``pdv.pedir_cpf`` (padrão ligada): o caixa pergunta o CPF/CNPJ antes de cobrar."""
    valor = get_value(env, "pdv.pedir_cpf")
    return True if valor is None else bool(valor)


def _documento_valido(doc: str) -> bool:
    return (len(doc) == 11 and cpf_valido(doc)) or (len(doc) == 14 and cnpj_valido(doc))


def formatar_documento(doc: str) -> str:
    """000.000.000-00 ou 00.000.000/0000-00 (só para a tela do caixa); outro tamanho volta como veio."""
    d = so_digitos(doc)
    if len(d) == 11:
        return f"{d[:3]}.{d[3:6]}.{d[6:9]}-{d[9:]}"
    if len(d) == 14:
        return f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}"
    return doc or ""


def documento_da_venda(env, venda) -> str:
    """CPF/CNPJ que vai na nota: o digitado no caixa ou o do cliente escolhido. Só conta o que tem dígito verificador
    certo; o consumidor final padrão (000.000.000-00) não conta. Vazio = a nota sai sem identificação."""
    digitado = so_digitos(venda.cliente_documento)
    if digitado and digitado != CPF_CONSUMIDOR and _documento_valido(digitado):
        return digitado
    if venda.cliente_id:
        cadastro = so_digitos(env["core.parceiro"].browse([venda.cliente_id]).cpf_cnpj)
        if cadastro != CPF_CONSUMIDOR and _documento_valido(cadastro):
            return cadastro
    return ""


def _limite_fiscal(env, chave: str, company_id):
    """Valor vigente do parâmetro fiscal (mooduo_fiscal_br/parametros.py); sem módulo fiscal ou sem linha: None."""
    try:
        from mooduo.addons.mooduo_fiscal_br import parametros
    except ImportError:
        return None
    return parametros.valor(env, chave, company_id=company_id)


def cadastro_com_documento_invalido(env, venda) -> bool:
    """O cliente escolhido tem CPF/CNPJ preenchido, mas inválido: a nota sai sem ele e o caixa avisa para corrigir."""
    if not venda.cliente_id:
        return False
    cadastro = so_digitos(env["core.parceiro"].browse([venda.cliente_id]).cpf_cnpj)
    return bool(cadastro) and cadastro != CPF_CONSUMIDOR and bool(cadastro.strip("0")) and not _documento_valido(cadastro)


def estado_cpf(env, venda) -> dict:
    """O que a tela do caixa mostra sobre o CPF/CNPJ na nota desta venda.

    ``exige``: o total chegou ao limite de identificação (fiscal_parametro, >=). Aí o campo aparece mesmo com
    ``pdv.pedir_cpf`` desligado (pergunta forçada), sem "Sem CPF" e sem o texto de que não é obrigatório."""
    pedir = _pedir_cpf(env)
    doc = documento_da_venda(env, venda)
    situacao = getattr(venda, "cpf_situacao", None) if "cpf_situacao" in venda._fields else None
    limite = _limite_fiscal(env, "nfce_identificacao_valor", venda.company_id)
    total = totais(env, venda.id)["total_liquido"] if limite is not None else Decimal("0")
    exige = limite is not None and total > 0 and total >= limite
    mostrar = pedir or exige
    return {"pedir": mostrar, "exige": exige, "limite_formatado": _reais(limite) if exige else "",
            "documento": doc, "documento_formatado": formatar_documento(doc) if doc else "",
            "sem_cpf": (not doc) and situacao == "sem_cpf" and not exige,
            "decidir": mostrar and not doc and (exige or situacao != "sem_cpf"),
            "cadastro_invalido": cadastro_com_documento_invalido(env, venda)}


def _conferir_cpf(env, venda, total: Decimal, *, perguntar: bool, sem_cpf: bool, nfce: bool, offline: bool) -> str | None:
    """Regras do CPF/CNPJ na nota ao finalizar. Devolve a situação a gravar na venda (ou None) ou recusa com mensagem.

    Os valores de corte vêm de fiscal_parametro (com vigência); sem eles, nada é exigido por valor.
    Venda offline nunca é recusada (já aconteceu): sem documento fica "pendente"."""
    doc = documento_da_venda(env, venda)
    identificacao = _limite_fiscal(env, "nfce_identificacao_valor", venda.company_id)
    vedada = _limite_fiscal(env, "nfce_vedada_valor", venda.company_id)
    if nfce and not offline and vedada is not None and total >= vedada:
        raise ValueError(f"A NFC-e não pode ser usada em venda de {_reais(vedada)} ou mais. "
                         "Esta venda precisa de NF-e (modelo 55).")
    if doc:
        return "informado"
    exige = identificacao is not None and total >= identificacao
    if offline:
        return "sem_cpf" if sem_cpf and not exige else "pendente"
    if exige:
        raise ValueError(f"Venda de {_reais(identificacao)} ou mais precisa do CPF ou CNPJ na nota. "
                         "Informe o documento do cliente.")
    if sem_cpf or (getattr(venda, "cpf_situacao", None) == "sem_cpf"):
        return "sem_cpf"
    if perguntar and _pedir_cpf(env):
        raise CpfNaoDecidido("Pergunte ao cliente: CPF/CNPJ na nota? Informe o documento ou toque em Sem CPF.")
    return None


def _tem(env, modelo: str) -> bool:
    return modelo in env


# ---------------------------------------------------------------- permissões e configuração
def _pode(env, permissao: str) -> bool:
    """Quem está num grupo com a permissão no PDV (pos.regra_grupo). Administrador pode tudo."""
    acesso = env.acesso
    if acesso.e_super():
        return True
    acesso._carregar()
    grupos = {str(g) for g in acesso.grupos}
    regras = env["pos.regra_grupo"].search(Filter.eq(permissao, True), limit=500)
    return any(str(r.grupo_id) in grupos for r in regras)


def e_gerente_da_loja(env) -> bool:
    """Gerente (ou administrador) da loja: quem aprova a venda recuperada (plano do PDV rev 2.8, D22b, decisão do
    Italo). Administrador do sistema ou usuário num grupo "Gerente"/"Administrador" de qualquer área."""
    acesso = env.acesso
    if acesso.e_super():
        return True
    try:
        linha = env.conn.execute("SELECT is_admin FROM core_user WHERE id = %s", (env.user_id,)).fetchone()
        if linha and linha[0]:
            return True
        acesso._carregar()
        grupos = [str(g) for g in acesso.grupos]
        if not grupos:
            return False
        return bool(env.conn.execute(
            "SELECT 1 FROM acesso_grupo WHERE ativo AND nome IN ('Gerente', 'Administrador') AND id = ANY(%s::uuid[]) "
            "LIMIT 1", (grupos,)).fetchone())
    except Exception:  # noqa: BLE001 — sem como conferir: não aprova
        return False


def pode_cancelar_venda(env, venda) -> bool:
    """Quem cancela (plano do PDV rev 2.8, E21/D22, decisão do Italo: "o cancelamento pode ser pelo usuario, ou
    gerente"): o gerente (grupo com ``pode_cancelar`` no PDV) cancela qualquer venda da loja; o operador cancela a
    **própria** venda da sessão ainda aberta. O prazo legal da NFC-e continua valendo para os dois."""
    if _pode(env, "pode_cancelar"):
        return True
    if not venda or not venda.usuario_id or str(venda.usuario_id) != str(env.user_id):
        return False
    sessao = env["fin.sessao_caixa"].browse([venda.sessao_id]) if venda.sessao_id else None
    return bool(sessao) and sessao.estado == "aberta"


def _limite_desconto(env) -> int:
    return int(get_value(env, "pdv.limite_desconto") or 0)


def _checar_desconto(env, percentual: Decimal, anterior: Decimal | None = None,
                     componente: Decimal | None = None) -> None:
    # Limite pessoal do usuário (cadastro do usuário): trava dura sobre o desconto
    # efetivo (item + total), mesmo para quem autoriza desconto. O limite da empresa
    # continua valendo sobre o componente, como antes.
    checar_limite_desconto(env, percentual, anterior=anterior)
    percentual = percentual if componente is None else componente
    if percentual > _limite_desconto(env) and not _pode(env, "pode_autorizar_desconto"):
        raise ValueError(
            f"Desconto acima de {_limite_desconto(env)}% precisa de autorização de quem pode autorizar desconto.")


def _pct_do_desconto(tipo, percentual, valor, base: Decimal) -> Decimal:
    """Desconto (% ou R$) convertido para % da base, para comparar com os limites."""
    if tipo == "percentual":
        return Decimal(str(percentual or 0))
    if tipo == "valor" and base > 0:
        return _dinheiro(valor) * 100 / base
    return Decimal("0")


def _pct_total_da_venda(env, venda, base_extra: Decimal = Decimal("0")) -> Decimal:
    """Desconto no total da venda em % (para somar ao desconto do item)."""
    if (venda.desconto_tipo or "nenhum") == "percentual":
        return Decimal(str(venda.desconto_percentual or 0))
    if (venda.desconto_tipo or "nenhum") == "valor":
        itens = env["pos.venda_item"].search(Filter.eq("venda_id", venda.id), limit=5000)
        sub = sum((Decimal(str(i.subtotal)) for i in itens), Decimal("0")) + base_extra
        return _pct_do_desconto("valor", 0, venda.desconto_valor, sub)
    return Decimal("0")


def _pct_do_item(item) -> Decimal:
    bruto = (Decimal(str(item.quantidade or 0)) * Decimal(str(item.preco_unitario or 0))).quantize(
        CENT, ROUND_HALF_UP)
    return _pct_do_desconto(item.desconto_tipo, item.desconto_percentual, item.desconto_valor, bruto)


ESTOQUE_NEGATIVO = ("permitir", "avisar", "bloquear")


def modo_estoque_negativo(env) -> str:
    """O que o caixa faz com item maior que o saldo: ``permitir`` (padrão), ``avisar`` ou ``bloquear``."""
    valor = get_value(env, "pdv.estoque_negativo")
    return valor if valor in ESTOQUE_NEGATIVO else "permitir"


def _bloqueia_sem_estoque(env) -> bool:
    return modo_estoque_negativo(env) == "bloquear"


def _avisar_estoque(env, texto: str) -> None:
    """Guarda o aviso de saldo para a tela mostrar ao operador (a venda não é recusada)."""
    if not hasattr(env, "avisos_estoque"):
        env.avisos_estoque = []
    env.avisos_estoque.append(texto)


# ---------------------------------------------------------------- estoque
def _ponto_do_caixa(env, caixa):
    if caixa.ponto_estoque_id:
        return env["estoque.ponto"].browse([caixa.ponto_estoque_id])
    if not _tem(env, "estoque.ponto"):
        return None
    return (env["estoque.ponto"].search(Filter.and_(Filter.eq("padrao", True), Filter.eq("ativo", True)), limit=1)
            or env["estoque.ponto"].search(Filter.eq("ativo", True), limit=1))


def _saldo(env, produto_id, ponto_id) -> Decimal:
    movs = env["estoque.movimento"].search(
        Filter.and_(Filter.eq("produto_id", produto_id), Filter.eq("ponto_id", ponto_id)), limit=100000)
    return sum((Decimal(str(m.quantidade)) for m in movs), Decimal("0"))


def _trava_produtos(env, produto_ids) -> None:
    """Trava a linha de cada produto até o fim da transação: duas vendas do mesmo item não leem o mesmo saldo."""
    ids = sorted({str(p) for p in produto_ids if p})
    if ids:
        env.conn.execute("SELECT id FROM core_produto WHERE id = ANY(%s::uuid[]) ORDER BY id FOR UPDATE", (ids,))


def _conferir_estoque(env, caixa, produto, quantidade: Decimal) -> None:
    """Item maior que o saldo: ``bloquear`` recusa; ``avisar`` deixa passar e guarda o aviso; ``permitir`` não faz nada."""
    if not _tem(env, "estoque.movimento"):
        return
    bloqueia = _bloqueia_sem_estoque(env)
    if not bloqueia and modo_estoque_negativo(env) != "avisar":
        return
    ponto = _ponto_do_caixa(env, caixa)
    if not ponto:
        if bloqueia:
            raise ValueError("Este caixa não tem ponto de estoque. Escolha o ponto do terminal.")
        return
    saldo = _saldo(env, produto.id, ponto.id)
    if quantidade > saldo:
        if bloqueia:
            raise ValueError(f"Sem estoque de {produto.nome}: saldo {saldo} {produto.uom or 'un'}.")
        _avisar_estoque(env, f"Atenção: {produto.nome} está com saldo {saldo.normalize():f} {produto.uom or 'un'}. "
                             "A venda segue e o estoque fica negativo.")


# ---------------------------------------------------------------- venda em andamento
def _travar(env, tabela: str, registro_id) -> None:
    """Trava a linha (SELECT ... FOR UPDATE) até o fim da transação.

    Serializa a mesma ação repetida sobre um registro (clique duplo, duas abas, reenvio): a segunda
    chamada espera a primeira terminar e então lê o estado já gravado, em vez de repetir o trabalho."""
    import uuid as _uuid
    try:
        chave = _uuid.UUID(str(registro_id))
    except (ValueError, TypeError, AttributeError):
        return                                   # id inválido: a busca logo adiante responde "não existe"
    env.conn.execute(f"SELECT 1 FROM {tabela} WHERE id = %s FOR UPDATE", (chave,))


def sessao_aberta_do_caixa(env, caixa_id):
    sessao = env["fin.sessao_caixa"].search(
        Filter.and_(Filter.eq("caixa_id", caixa_id), Filter.eq("estado", "aberta")), limit=1)
    if not sessao:
        raise ValueError("Este caixa está fechado. Abra o caixa antes de vender.")
    return sessao


def venda_do_caixa(env, caixa_id, usuario_id=None):
    """A venda em andamento do terminal. Uma por terminal; cria se não houver."""
    caixa = env["fin.caixa"].browse([caixa_id])
    if caixa and not _C.capacidades(caixa)["vende"]:
        raise ValueError(f"O {caixa.nome} é um caixa de {_C.tipo_do_caixa(caixa)} e não faz venda no PDV. "
                         "Use um caixa de PDV ou de balcão.")
    sessao = sessao_aberta_do_caixa(env, caixa.id)
    venda = env["pos.venda"].search(
        Filter.and_(Filter.eq("caixa_id", caixa.id), Filter.eq("estado", "rascunho")), limit=1)
    if venda:
        if venda.sessao_id != sessao.id:       # rascunho que ficou da sessão anterior: segue na sessão aberta
            venda.write({"sessao_id": sessao.id})
        return venda
    return env["pos.venda"].create({"caixa_id": caixa.id, "sessao_id": sessao.id, "estado": "rascunho",
                                    "usuario_id": usuario_id})


def _venda_editavel(env, venda_id):
    venda = env["pos.venda"].browse([venda_id])
    if not venda:
        raise ValueError("Esta venda não existe nesta loja.")
    if venda.estado != "rascunho":
        raise ValueError("Esta venda não está em andamento. Retome a venda suspensa para alterar.")
    return venda


def incluir_item(env, venda_id, produto_id, quantidade, *, origem="digitada", leitura=None, estavel=False,
                 desconto_tipo="nenhum", desconto_percentual=0, desconto_valor=0, ignorar_bloqueio=False,
                 em_sincronizacao=False, preco_unitario=None):
    if em_sincronizacao:
        venda = env["pos.venda"].browse([venda_id])
    else:
        venda = _venda_editavel(env, venda_id)
    produto = env["core.produto"].browse([produto_id])
    if not produto:
        raise ValueError("Escolha o produto.")
    uom = produto.uom or "un"
    qtd = Decimal(str(quantidade or 0))
    if uom in PESO:
        qtd = qtd.quantize(Decimal("0.001"), ROUND_HALF_UP)
    if qtd <= 0:
        raise ValueError("A quantidade precisa ser maior que zero.")
    if not ignorar_bloqueio:
        _conferir_estoque(env, env["fin.caixa"].browse([venda.caixa_id]), produto, qtd)
    # Venda offline: vale o preço que o cliente pagou no navegador (o cadastro pode ter mudado depois).
    preco = _dinheiro(produto.preco_base if preco_unitario is None else preco_unitario)
    bruto = (qtd * preco).quantize(CENT, ROUND_HALF_UP)
    if desconto_tipo in ("percentual", "valor"):
        total_pct = _pct_total_da_venda(env, venda, bruto)
        item_pct = _pct_do_desconto(desconto_tipo, desconto_percentual, desconto_valor, bruto)
        _checar_desconto(env, desconto_efetivo(item_pct, total_pct),
                         anterior=desconto_efetivo(0, total_pct), componente=item_pct)
    sequencia = max([i.sequencia for i in env["pos.venda_item"].search(Filter.eq("venda_id", venda.id), limit=5000)]
                    or [0]) + 10
    return env["pos.venda_item"].create({
        "venda_id": venda.id, "sequencia": sequencia, "produto_id": produto.id,
        "descricao": produto.nome, "codigo": produto.sku, "gtin": getattr(produto, "gtin", None), "uom": uom,
        "quantidade": qtd, "origem_quantidade": origem, "leitura_balanca": leitura, "balanca_estavel": bool(estavel),
        "preco_unitario": preco, "desconto_tipo": desconto_tipo, "desconto_percentual": desconto_percentual or 0,
        "desconto_valor": desconto_valor or 0})


def _item_da_venda(env, item_id):
    item = env["pos.venda_item"].browse([item_id])
    if not item:
        raise ValueError("Este item não está na venda.")
    _venda_editavel(env, item.venda_id)
    return item


def alterar_quantidade(env, item_id, quantidade):
    item = _item_da_venda(env, item_id)
    qtd = Decimal(str(quantidade or 0))
    if item.pesado:
        qtd = qtd.quantize(Decimal("0.001"), ROUND_HALF_UP)
    if qtd <= 0:
        raise ValueError("A quantidade precisa ser maior que zero.")
    venda = env["pos.venda"].browse([item.venda_id])
    _conferir_estoque(env, env["fin.caixa"].browse([venda.caixa_id]), env["core.produto"].browse([item.produto_id]), qtd)
    item.write({"quantidade": qtd})
    return env["pos.venda_item"].browse([item.id])


def tirar_item(env, item_id) -> None:
    item = _item_da_venda(env, item_id)
    item.unlink()


def desconto_item(env, item_id, tipo: str, percentual=0, valor=0):
    item = _item_da_venda(env, item_id)
    if tipo in ("percentual", "valor"):
        bruto = (Decimal(str(item.quantidade or 0)) * Decimal(str(item.preco_unitario or 0))).quantize(
            CENT, ROUND_HALF_UP)
        venda = env["pos.venda"].browse([item.venda_id])
        total_pct = _pct_total_da_venda(env, venda)
        item_pct = _pct_do_desconto(tipo, percentual, valor, bruto)
        _checar_desconto(env, desconto_efetivo(item_pct, total_pct),
                         anterior=desconto_efetivo(_pct_do_item(item), total_pct), componente=item_pct)
    item.write({"desconto_tipo": tipo, "desconto_percentual": percentual or 0, "desconto_valor": valor or 0})
    return env["pos.venda_item"].browse([item.id])


def desconto_venda(env, venda_id, tipo: str, percentual=0, valor=0):
    venda = _venda_editavel(env, venda_id)
    if tipo in ("percentual", "valor"):
        # Desconto em R$ no total respeita o mesmo limite do grupo que o desconto em %,
        # já somado ao maior desconto de item (efetivo da linha).
        itens = env["pos.venda_item"].search(Filter.eq("venda_id", venda.id), limit=5000)
        sub = sum((Decimal(str(i.subtotal)) for i in itens), Decimal("0"))
        maior_item = max([_pct_do_item(i) for i in itens] or [Decimal("0")])
        novo_total = _pct_do_desconto(tipo, percentual, valor, sub)
        _checar_desconto(
            env, desconto_efetivo(maior_item, novo_total),
            anterior=desconto_efetivo(maior_item, _pct_total_da_venda(env, venda)), componente=novo_total)
    venda.write({"desconto_tipo": tipo, "desconto_percentual": percentual or 0, "desconto_valor": valor or 0})
    return env["pos.venda"].browse([venda.id])


def definir_cliente(env, venda_id, cliente_id=None, documento: str | None = None):
    venda = _venda_editavel(env, venda_id)
    vals = {"cliente_id": cliente_id or None, "cliente_documento": documento or None}
    if cliente_id:
        vals["cliente_nome"] = env["core.parceiro"].browse([cliente_id]).nome
    if "cpf_situacao" in venda._fields:
        vals["cpf_situacao"] = "informado" if documento else None
    venda.write(vals)
    return env["pos.venda"].browse([venda.id])


def informar_documento(env, venda_id, documento: str):
    """CPF/CNPJ na nota digitado no caixa. Recusa o que não tem 11 ou 14 dígitos ou dígito verificador certo
    (a regra está em mooduo_pos_base). O cliente escolhido, se houver, é mantido; o documento digitado vai na nota."""
    venda = _venda_editavel(env, venda_id)
    digitos = so_digitos(documento)
    if not digitos:
        raise ValueError("Digite o CPF ou o CNPJ, ou toque em Sem CPF.")
    if len(digitos) == 14 and digitos == _cnpj_da_loja(env):      # rejeição 220 da SEFAZ
        raise ValueError("Este CNPJ é o da própria loja. Na nota vai o documento de quem compra.")
    vals = {"cliente_documento": documento}
    if "cpf_situacao" in venda._fields:
        vals["cpf_situacao"] = "informado"
    venda.write(vals)
    return env["pos.venda"].browse([venda.id])


def _cnpj_da_loja(env) -> str:
    try:
        return so_digitos(getattr(env.company, "cnpj", "") or "")
    except Exception:  # noqa: BLE001 — sem empresa ativa: sem como comparar
        return ""


def mascarar_documento(doc: str) -> str:
    """CPF/CNPJ com só os últimos dígitos à mostra (***.***.**9-10): para nome de cadastro automático e listas."""
    d = so_digitos(doc)
    if len(d) == 11:
        return f"***.***.**{d[8]}-{d[9:]}"
    if len(d) == 14:
        return f"**.***.***/****-{d[12:]}"
    return "***"


def vendas_cpf_pendente(env, sessao_id) -> list[dict]:
    """Vendas da sessão com o CPF/CNPJ pendente (feitas offline sem documento): a tela de fechamento mostra."""
    if "cpf_situacao" not in env["pos.venda"]._fields:
        return []
    vendas = env["pos.venda"].search(Filter.and_(Filter.eq("sessao_id", sessao_id), Filter.eq("cpf_situacao", "pendente")),
                                     order="numero", limit=200)
    return [{"id": str(v.id), "numero": v.numero or "", "total": v.total_liquido} for v in vendas]


def marcar_sem_cpf(env, venda_id):
    """O consumidor não quis CPF/CNPJ na nota ("Sem CPF", um toque). Não vale acima do limite de identificação:
    o limite é conferido ao finalizar."""
    venda = _venda_editavel(env, venda_id)
    if venda.cliente_id and documento_da_venda(env, venda):
        raise ValueError("O cliente escolhido tem CPF/CNPJ no cadastro e ele vai na nota. Tire o cliente para vender sem CPF.")
    vals = {"cliente_documento": None}
    if "cpf_situacao" in venda._fields:
        vals["cpf_situacao"] = "sem_cpf"
    venda.write(vals)
    return env["pos.venda"].browse([venda.id])


def totais(env, venda_id) -> dict:
    """Bruto, descontos (itens e total) e líquido. Calculado sempre a partir dos itens."""
    venda = env["pos.venda"].browse([venda_id])
    itens = env["pos.venda_item"].search(Filter.eq("venda_id", venda.id), limit=5000)
    bruto = sum((Decimal(str(i.subtotal)) + Decimal(str(i.desconto)) for i in itens), Decimal("0"))
    desc_itens = sum((Decimal(str(i.desconto)) for i in itens), Decimal("0"))
    sub = bruto - desc_itens
    desc_venda = _desconto_da_linha(sub, venda.desconto_tipo or "nenhum", venda.desconto_percentual, venda.desconto_valor)
    if desc_venda > sub:
        raise ValueError("O desconto da venda não pode ser maior que o total dos itens.")
    desconto = desc_itens + desc_venda
    return {"total_bruto": bruto.quantize(CENT, ROUND_HALF_UP), "desconto": desconto.quantize(CENT, ROUND_HALF_UP),
            "total_liquido": (bruto - desconto).quantize(CENT, ROUND_HALF_UP), "itens": len(itens)}


def suspender(env, venda_id):
    venda = _venda_editavel(env, venda_id)
    venda.write({"estado": "suspensa"})
    return env["pos.venda"].browse([venda.id])


def retomar(env, venda_id):
    venda = env["pos.venda"].browse([venda_id])
    if not venda or venda.estado != "suspensa":
        raise ValueError("Só dá para retomar uma venda suspensa.")
    ja = env["pos.venda"].search(
        Filter.and_(Filter.eq("caixa_id", venda.caixa_id), Filter.eq("estado", "rascunho")), limit=1)
    if ja:
        # a tela do caixa abre um rascunho vazio sozinha: ele não pode bloquear a retomada
        if env["pos.venda_item"].search_count(Filter.eq("venda_id", ja.id)):
            raise ValueError("Este terminal já tem uma venda em andamento. Suspenda ou descarte antes de retomar.")
        ja.write({"estado": "descartada"})
    venda.write({"estado": "rascunho"})
    return env["pos.venda"].browse([venda.id])


def descartar(env, venda_id):
    venda = env["pos.venda"].browse([venda_id])
    if not venda or venda.estado not in ("rascunho", "suspensa"):
        raise ValueError("Só dá para descartar venda em andamento ou suspensa. Venda paga se cancela.")
    venda.write({"estado": "descartada"})
    return env["pos.venda"].browse([venda.id])


# ---------------------------------------------------------------- finalizar
def _pagamento_valido(env, p: dict):
    forma = env["pgto.forma"].browse([p["forma_id"]]) if p.get("forma_id") else None
    if not forma:
        raise ValueError("Escolha a forma de pagamento.")
    return forma


CONSUMIDOR_NOME = "Consumidor final"
CONSUMIDOR_CPF = "00000000000"          # 000.000.000-00, sem máscara, como o cadastro guarda


def consumidor_padrao(env, venda):
    """Cadastro "Consumidor final" (CPF 000.000.000-00) da empresa da venda, com o endereço da própria empresa.

    Reaproveita o que já existe: o cadastro com esse CPF, depois o "Consumidor final" da empresa (o do
    restaurante, sem CPF, ganha o CPF). Só cria um se nenhum dos dois existir.
    """
    from ..mooduo_clientes.cadastro_automatico import vals_da_empresa

    P = env["core.parceiro"]
    empresa_id = venda.company_id
    achou = P.search(Filter.and_(Filter.eq("cpf_cnpj", CONSUMIDOR_CPF), Filter.eq("company_id", empresa_id)), limit=1)
    if achou:
        return achou
    achou = P.search(Filter.and_(Filter.eq("nome", CONSUMIDOR_NOME), Filter.eq("company_id", empresa_id)), limit=1)
    if achou:
        achou.write({"cpf_cnpj": CONSUMIDOR_CPF})
        return achou
    vals = vals_da_empresa(env["core.company"].browse([empresa_id]))
    for chave in ("razao_social", "nome_fantasia", "cnpj", "inscricao_estadual", "telefone", "email",
                  "eh_fornecedor", "observacao"):
        vals.pop(chave, None)                # só o endereço da empresa; o nome e o documento são do consumidor
    vals.update({"nome": CONSUMIDOR_NOME, "tipo_pessoa": "fisica", "cpf_cnpj": CONSUMIDOR_CPF,
                 "eh_cliente": True, "company_id": empresa_id})
    return P.create(vals)


def finalizar(env, venda_id, pagamentos: list[dict], vencimento=None, ignorar_bloqueio: bool = False,
              em_sincronizacao: bool = False, recuperada: bool = False, paga_em=None, perguntar_cpf: bool = False,
              sem_cpf: bool = False, nfce_automatica: bool = False) -> dict:
    """Fecha a venda: pagamentos somam o total; troco só em dinheiro; baixa o estoque; crediário vira título aberto.

    ``pagamentos``: [{"forma_id", "valor", "valor_recebido" (opcional, para troco)}].
    ``recuperada`` (só no envio offline): a venda fica na sessão em que aconteceu, mesmo já fechada, para a
    conciliação do gerente. ``paga_em``: a hora real da venda feita sem conexão.

    CPF/CNPJ na nota (CPF-1): ``perguntar_cpf`` (a tela do caixa) faz a venda sem documento e sem "Sem CPF" voltar como
    :class:`CpfNaoDecidido`; ``sem_cpf`` é o "Sem CPF" do operador; ``nfce_automatica`` liga o bloqueio da NFC-e
    acima do limite de vedação. O limite de identificação vale sempre. Quem chama sem esses argumentos (rotinas, testes)
    não é perguntado. Venda do envio offline fica "pendente" sem documento."""
    _travar(env, "pos_venda", venda_id)          # dois "Finalizar" na mesma venda: o segundo vê a venda já paga
    venda = env["pos.venda"].browse([venda_id])
    if not venda:
        raise ValueError("Esta venda não existe nesta loja.")
    esperado = "suspensa" if em_sincronizacao else "rascunho"       # venda do envio offline entra suspensa
    if venda.estado != esperado:
        raise ValueError("Esta venda não está em andamento. Só dá para finalizar venda em andamento.")
    t = totais(env, venda.id)
    if not t["itens"]:
        raise ValueError("A venda está sem itens. Inclua pelo menos um produto.")
    total = t["total_liquido"]
    situacao_cpf = _conferir_cpf(env, venda, total, perguntar=perguntar_cpf, sem_cpf=sem_cpf, nfce=nfce_automatica,
                                 offline=em_sincronizacao)
    if not pagamentos:
        raise ValueError("Informe o pagamento.")
    soma = Decimal("0")
    for p in pagamentos:
        forma = _pagamento_valido(env, p)
        valor = _dinheiro(p.get("valor"))
        if valor <= 0:
            raise ValueError("O valor do pagamento precisa ser maior que zero.")
        soma += valor
        if forma.tipo == "crediario" and not venda.cliente_id:
            raise ValueError("Crediário precisa de um cliente cadastrado na venda.")
    if soma != total:
        diferenca = total - soma
        if diferenca > 0:
            raise ValueError(f"Faltam {_reais(diferenca)} para fechar a venda.")
        raise ValueError(f"Os pagamentos passaram {_reais(-diferenca)} do total da venda.")

    if not venda.cliente_id and not venda.cliente_documento:   # sem cliente nem CPF: consumidor final da empresa
        venda.write({"cliente_id": consumidor_padrao(env, venda).id, "cliente_nome": CONSUMIDOR_NOME})

    caixa = env["fin.caixa"].browse([venda.caixa_id])
    sessao = env["fin.sessao_caixa"].browse([venda.sessao_id]) if venda.sessao_id else sessao_aberta_do_caixa(env, caixa.id)
    if sessao.estado != "aberta" and not (recuperada and em_sincronizacao):
        # Venda em andamento (ou retomada) que ficou da sessão já fechada: ainda não tem pagamento, então passa
        # para a sessão aberta agora no caixa e é paga nela. Sem sessão aberta, o caixa precisa ser aberto.
        atual = env["fin.sessao_caixa"].search(
            Filter.and_(Filter.eq("caixa_id", caixa.id), Filter.eq("estado", "aberta")), limit=1)
        if not atual:
            raise ValueError("O caixa desta venda já foi fechado. Abra o caixa para finalizar.")
        venda.write({"sessao_id": atual.id})
        sessao = atual
    itens = env["pos.venda_item"].search(Filter.eq("venda_id", venda.id), limit=5000)
    _trava_produtos(env, [i.produto_id for i in itens])
    ponto = _ponto_do_caixa(env, caixa) if _tem(env, "estoque.movimento") else None
    if ponto is None and _tem(env, "estoque.movimento") and itens:
        raise ValueError("Este caixa não tem ponto de estoque. Escolha o ponto do terminal.")
    if _bloqueia_sem_estoque(env) and ponto is not None and not ignorar_bloqueio:
        for i in itens:
            if _saldo(env, i.produto_id, ponto.id) < Decimal(str(i.quantidade)):
                raise ValueError(f"Sem estoque de {i.descricao}: a venda foi recusada.")

    numero = _seq.proximo(env, "pos.venda")
    agora = clock.now()
    pagamentos_criados = []
    for p in pagamentos:
        forma = env["pgto.forma"].browse([p["forma_id"]])
        valor = _dinheiro(p.get("valor"))
        recebido = _dinheiro(p.get("valor_recebido", valor))
        pag = env["pos.pagamento"].create({
            "venda_id": venda.id, "forma_id": forma.id, "valor": valor, "valor_recebido": recebido,
            "criado_em": agora})
        env["fin.movimento_caixa"].create({
            "sessao_id": sessao.id, "tipo": "venda", "forma_id": forma.id, "valor": valor,
            "usuario_id": venda.usuario_id, "origem_modelo": ORIGEM_VENDA, "origem_id": venda.id})
        pagamentos_criados.append(pag)

    for item in itens:
        if ponto is None or not _tem(env, "estoque.movimento"):
            break
        mov = env["estoque.movimento"].create({
            "ponto_id": ponto.id, "produto_id": item.produto_id, "tipo": "saida",
            "quantidade": -Decimal(str(item.quantidade)), "origem": ORIGEM_VENDA, "origem_id": venda.id,
            "criado_em": agora})
        item.write({"movimento_estoque_id": mov.id})

    fechamento = {"estado": "paga", "numero": numero, "sessao_id": sessao.id, "total_bruto": t["total_bruto"],
                  "desconto": t["desconto"], "total_liquido": t["total_liquido"], "usuario_id": venda.usuario_id}
    if situacao_cpf and "cpf_situacao" in venda._fields:
        fechamento["cpf_situacao"] = situacao_cpf
    if paga_em is not None and em_sincronizacao:
        fechamento["paga_em"] = paga_em
    venda.write(fechamento)
    venda = env["pos.venda"].browse([venda.id])
    _registrar_fatura(env, venda, pagamentos_criados, vencimento)
    troco = sum((Decimal(str(p.troco)) for p in pagamentos_criados), Decimal("0"))
    return {"numero": numero, "total": total, "troco": troco, "venda_id": venda.id}


def _cliente_da_venda(env, venda):
    """Cliente da venda ou o consumidor final (um cadastro por CPF/CNPJ, quando informado no caixa)."""
    import re

    if venda.cliente_id:
        return env["core.parceiro"].browse([venda.cliente_id])
    doc = re.sub(r"\D", "", venda.cliente_documento or "")
    P = env["core.parceiro"]
    if len(doc) in (11, 14):
        achou = P.search(Filter.eq("cpf_cnpj", doc), limit=1)
        if achou:
            return achou
        try:
            # LGPD: o número fica só em cpf_cnpj; o nome (visto em listas e no MCP) leva no máximo a máscara.
            return P.create({"nome": venda.cliente_nome or f"Consumidor {mascarar_documento(doc)}", "eh_cliente": True,
                             "cpf_cnpj": doc,
                             "tipo_pessoa": "fisica" if len(doc) == 11 else "juridica"})
        except ValueError:
            pass
    achou = P.search(Filter.and_(Filter.eq("nome", "Consumidor final"), Filter.eq("eh_cliente", True)), limit=1)
    return achou or P.create({"nome": "Consumidor final", "tipo_pessoa": "fisica", "eh_cliente": True})


def _linhas_para_fatura(venda, itens) -> list[dict]:
    """Itens da venda com o desconto do total rateado, no preço líquido, para a fatura fechar com o que foi pago."""
    desc_itens = sum((_dinheiro(i.desconto) for i in itens), Decimal("0"))
    desc_total = max(Decimal("0"), _dinheiro(venda.desconto) - desc_itens)
    liquidos = [_dinheiro(i.subtotal) for i in itens]
    base = sum(liquidos, Decimal("0"))
    restante, linhas = desc_total, []
    for n, i in enumerate(itens):
        rateio = restante if n == len(itens) - 1 else (
            (desc_total * liquidos[n] / base).quantize(CENT, ROUND_HALF_UP) if base else Decimal("0"))
        rateio = min(rateio, liquidos[n], restante)
        restante -= rateio
        qtd = Decimal(str(i.quantidade or 0))
        liquido = liquidos[n] - rateio
        preco = (liquido / qtd).quantize(Decimal("0.000001"), ROUND_HALF_UP) if qtd else liquido
        linhas.append({"sequencia": (n + 1) * 10, "produto_id": i.produto_id, "descricao": i.descricao,
                       "quantidade": qtd, "preco_unitario": preco, "desconto": 0})
    return linhas


def _registrar_fatura(env, venda, pagamentos, vencimento):
    """Pedido confirmado e fatura lançada da venda paga. O crediário fica na parcela em aberto dessa fatura."""
    if venda.movimento_id or "venda.pedido" not in env or "fin.movimento" not in env:
        return None
    from ..mooduo_fatura.servico import FaturaErro, _hoje, confirmar_venda, faturar_venda, lancar

    try:
        cliente = _cliente_da_venda(env, venda)
        itens = list(env["pos.venda_item"].search(Filter.eq("venda_id", venda.id), order="sequencia", limit=5000))
        pedido = env["venda.pedido"].create({
            "parceiro_id": cliente.id, "data": _hoje(env), "ref": venda.numero or None,
            "item_ids": [("create", ln) for ln in _linhas_para_fatura(venda, itens)],
        })
        pedido = confirmar_venda(env, pedido)
        mov = faturar_venda(env, pedido)
        crediario = [p for p in pagamentos if env["pgto.forma"].browse([p.forma_id]).tipo == "crediario"]
        if crediario:
            mov.write({"data_vencimento": vencimento or clock.hoje(env) + timedelta(days=DIAS_CREDIARIO)})
        mov.write({"narracao": f"Venda {venda.numero or ''} - PDV".strip(), "origem": f"PDV {venda.numero or ''}".strip(),
                   "ref": venda.numero or None})
        mov = lancar(env, mov)
        if crediario:
            parcela = env["fin.parcela"].search(Filter.eq("movimento_id", mov.id), limit=1)
            for pag in crediario:
                pag.write({"movimento_id": mov.id, "parcela_id": parcela.id if parcela else None})
        venda.write({"movimento_id": mov.id})
    except FaturaErro as exc:
        raise ValueError(str(exc)) from None
    return env["fin.movimento"].browse([mov.id])


def _estornar_fatura_da_venda(env, movimento_id, texto: str) -> None:
    from ..mooduo_fatura.servico import FaturaErro, cancelar as cancelar_fatura, estornar_movimento

    mov = env["fin.movimento"].browse([movimento_id])
    if not mov or mov.estado == "cancelado" or mov.estornado:
        return
    try:
        if mov.estado == "lancado":
            estornar_movimento(env, mov, texto)
        elif mov.estado == "rascunho":
            cancelar_fatura(env, mov, texto)
    except FaturaErro as exc:
        raise ValueError(str(exc)) from None


# ---------------------------------------------------------------- cancelamento
def cancelar(env, venda_id, justificativa: str):
    """Cancela venda paga: confere o grupo, exige justificativa, estorna estoque e pagamentos, grava o log."""
    _travar(env, "pos_venda", venda_id)          # cancelamento repetido não estorna duas vezes
    venda = env["pos.venda"].browse([venda_id])
    if not venda:
        raise ValueError("Esta venda não existe nesta loja.")
    if venda.estado != "paga":
        raise ValueError("Só dá para cancelar venda paga. Venda em andamento se descarta.")
    if not pode_cancelar_venda(env, venda):
        raise ValueError("Seu grupo não pode cancelar venda. Peça a quem tem essa permissão.")
    texto = " ".join(str(justificativa or "").split())
    if len(texto) < 15 or len(texto) > 255:
        raise ValueError("A justificativa do cancelamento precisa ter entre 15 e 255 caracteres. A NFC-e exige esse tamanho.")
    pagamentos = env["pos.pagamento"].search(Filter.eq("venda_id", venda.id), limit=500)
    for pag in pagamentos:
        if pag.parcela_id:
            parcela = env["fin.parcela"].browse([pag.parcela_id])
            if parcela.situacao == "paga" or (parcela.pago or 0) > 0:
                raise ValueError("Já há recebimento no crediário desta venda. Estorne o recebimento antes de cancelar.")
    caixa = env["fin.caixa"].browse([venda.caixa_id])
    sessao = env["fin.sessao_caixa"].search(
        Filter.and_(Filter.eq("caixa_id", caixa.id), Filter.eq("estado", "aberta")), limit=1)
    if not sessao:
        raise ValueError("Abra o caixa do terminal para registrar o estorno do cancelamento.")
    if venda.documento_fiscal_id and "fiscal.emitido" in env:
        from ..mooduo_fiscal_br import servico as fiscal
        from ..mooduo_fiscal_br.emissor.nucleo.erros import ErroFiscal

        try:
            fiscal.cancelar_documento(env, env["fiscal.emitido"].browse([venda.documento_fiscal_id]), texto,
                                      permitir_producao=fiscal.ambiente_configurado(env) == 1)
        except ErroFiscal as exc:
            raise ValueError(str(exc)) from None
    if venda.movimento_id:
        _estornar_fatura_da_venda(env, venda.movimento_id, texto)
    for pag in pagamentos:
        if pag.parcela_id and not venda.movimento_id:
            env["fin.parcela"].browse([pag.parcela_id]).write({"situacao": "cancelada"})
        if pag.movimento_id and pag.movimento_id != venda.movimento_id:
            env["fin.movimento"].browse([pag.movimento_id]).write({"estado": "cancelado"})
        env["fin.movimento_caixa"].create({
            "sessao_id": sessao.id, "tipo": "estorno", "forma_id": pag.forma_id, "valor": pag.valor,
            "usuario_id": venda.usuario_id, "origem_modelo": ORIGEM_VENDA, "origem_id": venda.id, "motivo": texto})
    itens = env["pos.venda_item"].search(Filter.eq("venda_id", venda.id), limit=5000)
    agora = clock.now()
    for item in itens:
        if not item.movimento_estoque_id:
            continue
        original = env["estoque.movimento"].browse([item.movimento_estoque_id])
        env["estoque.movimento"].create({
            "ponto_id": original.ponto_id, "produto_id": original.produto_id, "tipo": "estorno",
            "quantidade": -Decimal(str(original.quantidade)), "origem": "pos.venda.estorno", "origem_id": venda.id,
            "estornado_de": original.id, "criado_em": agora})
    venda.write({"estado": "cancelada", "justificativa": texto})
    env["pos.log"].create({"tipo": "cancelamento", "venda_id": venda.id, "sessao_id": sessao.id,
                           "usuario_id": venda.usuario_id, "justificativa": texto})
    return env["pos.venda"].browse([venda.id])


# ---------------------------------------------------------------- caixa: sangria, suprimento, fechamento
# A lógica do caixa é a mesma para todos os tipos de caixa (PDV, balcão, recebimento, comandas) e mora em
# ``mooduo_pos_base.caixa``. Aqui ficam os nomes que o PDV Varejo já usava.
def _sessao_aberta(env, sessao_id):
    return _C.sessao_travada(env, sessao_id)


def _forma_dinheiro(env):
    return _C.forma_dinheiro(env)


def sangria(env, sessao_id, valor, motivo: str, usuario_id=None):
    return _C.sangria(env, sessao_id, valor, motivo, usuario_id)


def suprimento(env, sessao_id, valor, motivo: str, usuario_id=None):
    return _C.suprimento(env, sessao_id, valor, motivo, usuario_id)


def _sistema_por_forma(env, sessao) -> dict:
    return _C.sistema_por_forma(env, sessao)


def fechar_sessao(env, sessao_id, contagens: dict, usuario_id=None) -> list[dict]:
    """Fecha o caixa conferindo forma a forma. ``contagens``: {forma_id: valor contado}."""
    return _C.fechar_sessao(env, sessao_id, contagens, usuario_id)


def pode(env, permissao: str) -> bool:
    """Permissão do operador no PDV (pode_cancelar, pode_autorizar_desconto), para a tela escolher o que mostra."""
    return _pode(env, permissao)


def previa_fechamento(env, sessao_id) -> list[dict]:
    """O que o sistema espera em cada forma, antes da contagem. Não grava nada."""
    return _C.previa_fechamento(env, sessao_id)


# ---------------------------------------------------------------- venda feita offline (sincronização)
DESVIO_RELOGIO = dt.timedelta(minutes=5)          # Arquitetura_Hibrida.md:1184; MOC B09-10 (rej. 703, dhEmi no futuro)


def _instante(valor):
    """Data/hora ISO vinda do navegador (``toISOString``, em UTC). Sem fuso, vale UTC. Inválida ou vazia: ``None``."""
    if not valor:
        return None
    try:
        quando = dt.datetime.fromisoformat(str(valor).strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return quando if quando.tzinfo is not None else quando.replace(tzinfo=dt.timezone.utc)


def conferir_relogio(vendida_em, relogio_caixa, sessao, agora) -> str | None:
    """Por que a hora da venda offline informada pelo caixa não é confiável (``None`` quando é).

    Relógio do caixa mais de 5 min fora do servidor no envio, venda "no futuro" ou antes da abertura da sessão: a
    hora não vira ``paga_em`` e vai para o ``infCpl`` com a ressalva; a venda fica com o aviso para a conciliação."""
    if vendida_em is None:
        return "A venda chegou sem a hora em que foi feita no caixa."
    if relogio_caixa is not None and abs(agora - relogio_caixa) > DESVIO_RELOGIO:
        minutos = int(abs(agora - relogio_caixa).total_seconds() // 60)
        lado = "adiantado" if relogio_caixa > agora else "atrasado"
        return f"O relógio do caixa está {lado} {minutos} min em relação ao servidor."
    if vendida_em > agora + DESVIO_RELOGIO:
        return "A hora da venda está no futuro: o relógio do caixa está adiantado."
    aberta_em = getattr(sessao, "aberta_em", None)
    if aberta_em is not None and vendida_em < aberta_em - DESVIO_RELOGIO:
        return "A hora da venda é anterior à abertura do caixa: o relógio do caixa está errado."
    return None


def sincronizar_venda(env, dados: dict) -> dict:
    """Recebe uma venda que o navegador fez sem conexão e grava como venda paga.

    Idempotente: o uuid do navegador identifica a venda; se já existe, devolve o número dela e não grava de novo.
    O preço é o do servidor. O estoque é baixado mesmo que o saldo tenha ficado negativo: a venda já aconteceu.
    Não depende da venda em andamento do terminal: entra como suspensa e segue para paga.

    A hora real da venda (``criado_em`` do navegador) fica em ``vendida_em`` e em ``paga_em`` (se o relógio do caixa
    confere, :func:`conferir_relogio`). Ela NÃO vira dhEmi: a NFC-e da venda recuperada sai com a hora atual e a data
    original no ``infCpl`` (orientação do Fiscal: dhEmi retroativo dá rejeição 704).

    Sessão já fechada: a venda **é aceita** como "recuperada", fica na sessão em que aconteceu (sem reabrir nem
    mudar o fechamento gravado), marcada com a sessão de origem, a hora do envio e conciliação pendente.
    """
    import uuid as _uuid

    try:
        uuid_local = _uuid.UUID(str(dados.get("uuid")))
        caixa_id = _uuid.UUID(str(dados.get("caixa_id")))
        sessao_id = _uuid.UUID(str(dados.get("sessao_id")))
    except (ValueError, TypeError, AttributeError):
        raise ValueError("Venda offline sem identificação válida.") from None
    # Dois envios do mesmo uuid ao mesmo tempo (duas abas, reenvio após timeout): o segundo espera o primeiro
    # e responde "duplicada" em vez de bater no índice único e marcar a venda do caixa como erro.
    env.conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", ("pos.venda.offline:" + str(uuid_local),))
    existe = env["pos.venda"].search(Filter.eq("uuid_local", uuid_local), limit=1)
    if existe:
        return {"uuid": str(uuid_local), "numero": existe.numero, "duplicada": True}
    sessao = env["fin.sessao_caixa"].browse([sessao_id])
    if not sessao or sessao.caixa_id != caixa_id:
        raise ValueError("A venda offline é de um caixa ou de uma sessão que não existe nesta loja.")
    agora = clock.now()
    vendida_em = _instante(dados.get("criado_em"))
    aviso_relogio = conferir_relogio(vendida_em, _instante(dados.get("relogio_caixa")), sessao, agora)
    recuperada = sessao.estado != "aberta"
    vals = {"caixa_id": caixa_id, "sessao_id": sessao.id, "estado": "suspensa",
            "usuario_id": dados.get("usuario_id") or None, "uuid_local": uuid_local}
    # CPF/CNPJ na nota: o caixa offline de hoje não pergunta; se algum dia mandar ``documento``, só vale o que tem dígito
    # verificador certo (a venda já aconteceu: documento ruim não derruba a venda, só fica sem ele e pendente).
    doc_offline = so_digitos(dados.get("documento"))
    doc_offline_ruim = bool(doc_offline) and not _documento_valido(doc_offline)
    if doc_offline and not doc_offline_ruim:
        vals["cliente_documento"] = doc_offline
    if "vendida_em" in env["pos.venda"]._fields:
        vals["vendida_em"] = vendida_em
        if recuperada:
            vals.update({"recuperada_de_sessao_id": sessao.id, "recuperada_em": agora, "conciliacao": "pendente"})
    elif recuperada:
        raise ValueError("O caixa desta venda já foi fechado. A venda offline precisa ser revista no escritório.")
    # Entra como suspensa: não disputa a vaga do rascunho do terminal (a tela do caixa pode estar com uma venda aberta).
    venda = env["pos.venda"].create(vals)
    avisos = []
    for it in dados.get("itens") or []:
        produto_id = _uuid.UUID(str(it["produto_id"]))
        preco_pago = it.get("preco_unitario")
        incluir_item(env, venda.id, produto_id, Decimal(str(it["quantidade"])),
                     origem="digitada", ignorar_bloqueio=True, em_sincronizacao=True,
                     preco_unitario=preco_pago)
        atual = _dinheiro(env["core.produto"].browse([produto_id]).preco_base)
        if preco_pago is not None and _dinheiro(preco_pago) != atual:
            avisos.append(f"{env['core.produto'].browse([produto_id]).nome}: pago {_dinheiro(preco_pago)}, "
                          f"cadastro agora {atual}")
    partes = []
    if doc_offline_ruim:                       # a pendência em si fica em cpf_situacao; aqui só o aviso do documento ruim
        partes.append("CPF/CNPJ na nota pendente: o documento digitado no caixa era inválido e não foi usado.")
    if recuperada:
        quando = f" ({clock.local(sessao.fechada_em, env):%d/%m/%Y %H:%M})" if sessao.fechada_em else ""
        partes.append(f"Venda offline recebida depois do fechamento do caixa{quando}: conferir na conciliação.")
    if avisos:
        partes.append("Preço mudou durante a venda offline. " + " | ".join(avisos))
    if aviso_relogio and vendida_em is not None:
        partes.append("Hora da venda não confirmada: " + aviso_relogio)
    if partes:
        venda.write({"aviso_sincronizacao": " ".join(partes)})
    pagamentos = [{"forma_id": _uuid.UUID(str(p["forma_id"])), "valor": p["valor"],
                   "valor_recebido": p.get("valor_recebido", p["valor"])} for p in dados.get("pagamentos") or []]
    paga_em = vendida_em if (vendida_em is not None and not aviso_relogio) else None
    r = finalizar(env, venda.id, pagamentos, ignorar_bloqueio=True, em_sincronizacao=True, recuperada=recuperada,
                  paga_em=paga_em, sem_cpf=bool(dados.get("sem_cpf")))
    return {"uuid": str(uuid_local), "numero": r["numero"], "duplicada": False, "venda_id": str(r["venda_id"]),
            "vendida_em": paga_em, "vendida_em_caixa": vendida_em, "recuperada": recuperada,
            "aviso_relogio": aviso_relogio}


def conciliar_venda_recuperada(env, venda_id, nota: str, usuario_id=None):
    """O gerente da loja aprova a venda offline que chegou depois do fechamento do caixa (quem, quando e o que viu).

    Plano do PDV rev 2.8 (D22b, decisão do Italo): a aprovação é do **gerente**, não de quem só pode cancelar."""
    if not e_gerente_da_loja(env):
        raise ValueError("Só o gerente da loja aprova venda recuperada.")
    venda = env["pos.venda"].browse([venda_id])
    if not venda or venda.conciliacao != "pendente":
        raise ValueError("Esta venda não está esperando conciliação.")
    texto = " ".join(str(nota or "").split())
    if len(texto) < 10:
        raise ValueError("Escreva o que foi conferido (pelo menos 10 caracteres).")
    venda.write({"conciliacao": "conciliada", "conciliada_por": usuario_id or env.user_id, "conciliada_em": clock.now(),
                 "conciliacao_nota": texto[:1000]})
    return env["pos.venda"].browse([venda.id])
