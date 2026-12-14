"""Regras da fatura, do pedido e do lançamento.

Confirmar a compra gera a fatura de fornecedor. Faturar a venda gera a fatura
de cliente. Lançar posta as partidas: débito e crédito fecham, como no Odoo.
A nota de entrada confirmada vira um pedido de compra e, se a fatura não foi
adiada, a fatura ligada a esse pedido.
"""

from __future__ import annotations

from mooduo import clock
import contextlib
import contextvars
import datetime as dt
import uuid
from decimal import ROUND_HALF_UP, Decimal

from mooduo.orm import Filter, Model

from ..mooduo_core.desconto import checar_limite_desconto
from ..mooduo_financeiro import regras_contabeis as regras
from ..mooduo_financeiro.custo import custo_medio
from .models import CarrinhoItem, ItemCompra, ItemVenda, Linha, Movimento, Parcela, PedidoCompra, PedidoVenda

ZERO = Decimal("0")
CENT = Decimal("0.01")
PRECO = Decimal("0.000001")

# Código, nome e tipo de cada papel. É só o último recurso: a conta de cada papel vem da regra contábil da empresa
# (Financeiro › Configurações › Regras contábeis, ver regras_contabeis.PAPEL_REGRA). Os códigos são os do plano padrão.
CONTAS = {
    "receber": ("1.1.02.001.001", "CLIENTES", "asset_receivable"),
    "pagar": ("2.1.01.002.003", "DUPLICATA A PAGAR", "liability_payable"),
    "receita": ("3.1.01.001.001", "RECEITA COM VENDAS DE MERCADORIAS", "income"),
    "estoque": ("1.1.02.008.001", "ESTOQUE DE MERCADORIA PARA REVENDA", "asset_current"),
    "cmv": ("4.1.01.001.001", "(-) CMV - VENDA DE MERCADORIA", "expense_direct_cost"),
    "provisao_comissao_venda": ("2.1.04.001.001", "PROVISAO COMISSAO DE VENDAS", "liability_current"),
    "provisao_comissao_compra": ("2.1.04.001.002", "PROVISAO COMISSAO DE COMPRAS", "liability_current"),
    "despesa_comissao": ("4.2.01.001.001", "DESPESA COMISSAO", "expense"),
    "banco": ("1.1.01.002.001", "BANCO", "asset_cash"),
    "icms_recuperar": ("1.1.02.007.001", "ICMS A RECUPERAR", "asset_current"),
    "pis_recuperar": ("1.1.02.007.014", "PIS A RECUPERAR", "asset_current"),
    "cofins_recuperar": ("1.1.02.007.015", "COFINS A RECUPERAR", "asset_current"),
    "prov_icms_st": ("2.4.01.003.001", "PROVISÃO DE ICMS SUBSTITUIÇÃO TRIBUTÁRIA - MVA", "liability_current"),
    "prov_icms_at": ("2.4.01.003.002", "PROVISÃO DE ICMS ANTECIPADO", "liability_current"),
    "prov_icms_difal": ("2.4.01.003.003", "PROVISÃO DE ICMS DIFERENCIAL DE ALÍQUOTA - DIFAL", "liability_current"),
}

DIARIOS = {"venda": ("VEN", "Vendas"), "compra": ("COM", "Compras"), "geral": ("DIV", "Diversos")}
PREFIXO = {
    "venda.pedido": "PED",
    "compra.pedido": "COM",
    "venda": "FAT",
    "compra": "FAC",
    "lancamento": "LCT",
    "devolucao_venda": "DEV",
    "devolucao_compra": "DEC",
}
try:  # o padrão de cada número; o administrador ajusta em Configurações › Sequências
    from ..mooduo_settings import sequencia as _seq

    _seq.registrar_padrao("venda.pedido", "Pedido de venda", "PED/{ano}/", modelo="venda.pedido")
    _seq.registrar_padrao("fin.analitica", "Conta analítica", "ET", digitos=6, reiniciar="nunca",
                          modelo="fin.analitica", campo="nome")
    _seq.registrar_padrao("compra.pedido", "Pedido de compra", "COM/{ano}/", modelo="compra.pedido")
    _seq.registrar_padrao("ped.carrinho", "Carrinho", "CAR/{ano}/", modelo="ped.carrinho")
    for _tipo, _nome in (("venda", "Fatura de cliente"), ("compra", "Fatura de fornecedor"), ("lancamento", "Lançamento"),
                         ("devolucao_venda", "Devolução de venda"), ("devolucao_compra", "Devolução de compra")):
        # {no}: o código do computador (nó). Cada nó numera offline na própria série (Etapa 11a, risco 20).
        _seq.registrar_padrao(f"fin.movimento.{_tipo}", _nome, f"{PREFIXO[_tipo]}/{{no}}/{{ano}}/", modelo="fin.movimento")
except Exception:  # noqa: BLE001 — sem o módulo de configurações a numeração usa o formato fixo
    pass

ESTORNO = {"venda": "devolucao_venda", "compra": "devolucao_compra", "devolucao_venda": "venda",
           "devolucao_compra": "compra", "lancamento": "lancamento"}


class FaturaErro(ValueError):
    pass


def _d(v) -> Decimal:
    if v in (None, ""):
        return ZERO
    return Decimal(str(v))


def _dinheiro(v) -> Decimal:
    return _d(v).quantize(CENT, ROUND_HALF_UP)


def _data(v):
    if v in (None, ""):
        return None
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    try:
        return dt.date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def _hoje(env) -> dt.date:
    """Data de hoje no fuso da empresa (o do processo, ex.: Manaus). Em UTC, depois das 20h o lançamento caía no dia
    seguinte e sumia dos relatórios "até hoje"."""
    return clock.hoje(env)


def _um(rs):
    for r in rs:
        return r
    return None


def _conta_do_tipo(env, produto_id, papel: str):
    """Conta gravada no tipo de produto (despesa, receita, cmv, estoque). Nada se o tipo não definir."""
    if not produto_id or "catalogo.tipo_produto" not in env:
        return None
    prod = env["core.produto"].browse([produto_id])
    if not prod or not prod.tipo_produto:
        return None
    tipo = env["catalogo.tipo_produto"].browse([prod.tipo_produto])
    if not tipo:
        return None
    cid = tipo._records[0].get(f"conta_{papel}_id")
    if not cid:
        return None
    return env["fin.conta"].browse([cid]) or None


def conta_do_item(env, tipo_mov: str, produto_id):
    """Conta da linha: a do tipo de produto; se faltar, a regra contábil da empresa (ver ``regras_contabeis``).

    Venda: receita do tipo. Devolução de venda: conta de devolução do tipo (dedução da receita), senão a regra
    ``devolucao_venda``. Compra: estoque do tipo, senão despesa do tipo (sem estoque). Devolução de compra: conta de
    devolução do tipo, senão a mesma da compra."""
    if tipo_mov == "devolucao_venda":
        return (_conta_do_tipo(env, produto_id, "devolucao_venda")
                or regras.conta_da_regra(env, "devolucao_venda", "debito")
                or _conta_do_tipo(env, produto_id, "receita") or conta(env, "receita"))
    if tipo_mov == "devolucao_compra":
        return (_conta_do_tipo(env, produto_id, "devolucao_compra")
                or _conta_do_tipo(env, produto_id, "estoque")
                or _conta_do_tipo(env, produto_id, "despesa")
                or conta(env, "estoque"))
    if tipo_mov == "compra":
        return (_conta_do_tipo(env, produto_id, "estoque")
                or _conta_do_tipo(env, produto_id, "despesa")
                or conta(env, "estoque"))
    return _conta_do_tipo(env, produto_id, "receita") or conta(env, "receita")


def conta(env, papel: str):
    """Conta do papel (clientes, fornecedores, receita, estoque, CMV): a da regra contábil da empresa; se não houver,
    a do plano padrão (``CONTAS``). Cria no plano se faltar."""
    da_regra = regras.conta_do_papel(env, papel)
    if da_regra:
        return da_regra
    codigo, nome, tipo = CONTAS[papel]
    achou = env["fin.conta"].search(Filter.eq("codigo", codigo), limit=10)
    propria = None
    for r in achou:
        if r.company_id == env.company_id:
            return r
        if r.company_id is None and propria is None:
            propria = r
    if propria:
        return propria
    return env["fin.conta"].create({"codigo": codigo, "nome": nome, "tipo": tipo, "company_id": None})


def _empresa(env):
    if env.company_id is None:
        raise FaturaErro("Escolha a empresa antes de lançar.")
    return env.company_id


def diario(env, tipo_mov: str):
    tipo = "venda" if tipo_mov in ("venda", "devolucao_venda") else (
        "compra" if tipo_mov in ("compra", "devolucao_compra") else "geral")
    achou = _um(env["fin.diario"].search(Filter.and_(
        Filter.eq("tipo", tipo), Filter.eq("company_id", _empresa(env))), order="codigo", limit=1))
    if achou:
        return achou
    codigo, nome = DIARIOS[tipo]
    return env["fin.diario"].create({"tipo": tipo, "codigo": codigo, "nome": nome})


def _maior_numero(env, modelo: str, prefixo: str, data) -> int:
    """Maior número já gravado com ``PREFIXO/ANO/`` (ponto de partida da sequência criada agora)."""
    base = f"{prefixo}/{data.year}/"
    maior = 0
    for r in env[modelo].search(Filter.and_(
            Filter.eq("company_id", _empresa(env)), Filter.ilike("nome", base)), limit=5000):
        nome = r.nome or ""
        if nome.startswith(base):
            try:
                maior = max(maior, int(nome.rsplit("/", 1)[-1]))
            except ValueError:
                pass
    return maior


def _na_empresa(env, company_id):
    """O documento segue a própria empresa, não a ativa: número, carrinho e fatura nascem na empresa dele."""
    if not company_id or company_id == env.company_id:
        return env
    return env.with_company(company_id)


def _proximo(env, modelo: str, prefixo: str, data=None, codigo: str | None = None, empresa=None) -> str:
    """Número do documento pela sequência configurada (Configurações › Sequências), na empresa do documento."""
    env = _na_empresa(env, empresa)
    data = data or _hoje(env)
    if modelo == "fin.movimento":
        prefixo = f"{prefixo}/{_codigo_no(env)}"     # LCT/K7QM/2026/00001: único entre nós (Etapa 11a)
    if "settings.sequencia" in env:
        from ..mooduo_settings import sequencia as seq

        return seq.proximo(env, codigo or modelo, data, inicio=lambda: _maior_numero(env, modelo, prefixo, data) + 1)
    return f"{prefixo}/{data.year}/{_maior_numero(env, modelo, prefixo, data) + 1:05d}"


def _codigo_no(env) -> str:
    """Código de numeração deste nó; sem ele o lançamento não é confirmado (o número poderia repetir entre nós)."""
    from mooduo.db import codigo_numeracao

    no = codigo_numeracao(env.conn)
    if not no:
        raise FaturaErro("Este computador não tem código de numeração, e o número do lançamento precisa dele para "
                         "não repetir entre computadores. Peça ao administrador: python -m mooduo no codigo --definir XXXX.")
    return no


def _subtotal(quantidade, preco, desconto) -> Decimal:
    desc = _d(desconto)
    if desc < 0 or desc > 100:
        raise FaturaErro("O desconto fica entre 0 e 100%.")
    bruto = _d(quantidade) * _d(preco) * (Decimal("1") - desc / Decimal("100"))
    return bruto.quantize(CENT, ROUND_HALF_UP)


def _desconto_efetivo(desc_item, desc_pedido) -> Decimal:
    """Desconto do item e do pedido juntos, em % da linha."""
    um = Decimal("1")
    d = um - (um - _d(desc_item) / Decimal("100")) * (um - _d(desc_pedido) / Decimal("100"))
    return (d * Decimal("100")).quantize(Decimal("0.0001"), ROUND_HALF_UP)


def _gerar_parcelas(env, mov, pedido) -> None:
    """Parcelas da fatura pela condição de pagamento do pedido; a primeira vencimento vira o vencimento da fatura."""
    if not pedido.condicao_id or "pgto.condicao" not in env:
        return
    from ..mooduo_settings import pagamento

    data = mov.data or _hoje(env)
    ps = pagamento.gerar_parcelas(env, pedido.condicao_id, mov.valor_total, data)
    env["fin.parcela"].create_batch([
        {"movimento_id": mov.id, "numero": p["numero"], "vencimento": p["vencimento"], "valor": p["valor"],
         "forma_id": pedido.forma_pagamento_id} for p in ps])
    mov.write({"condicao_id": pedido.condicao_id, "forma_pagamento_id": pedido.forma_pagamento_id,
               "data_vencimento": ps[0]["vencimento"]})


# Parcela de fatura lançada não muda de valor pela tela (seção 9.3, D2, do parecer do Contador): editar o valor deixa a
# situação e o ``pago`` incoerentes e tira a parcela do card sem baixa. Só a correção com rastro (``contabil titulos``,
# que grava antes e depois em ``fin_mig_0034_bkp``) muda o valor, dentro de ``permitir_valor_de_parcela_lancada()``.
_VALOR_LANCADO_LIVRE = contextvars.ContextVar("mooduo_valor_parcela_lancada", default=False)


@contextlib.contextmanager
def permitir_valor_de_parcela_lancada():
    """Libera a troca do valor de parcela de fatura lançada só dentro do bloco (correção com rastro e a reversão dela)."""
    token = _VALOR_LANCADO_LIVRE.set(True)
    try:
        yield
    finally:
        _VALOR_LANCADO_LIVRE.reset(token)


def _conferir_parcela(mov, vals, rec, situacao, valor, pago) -> None:
    """Recusa a gravação que deixa a parcela incoerente: ``paga`` com ``valor − pago > 0`` ou ``aberta`` já quitada, e
    a troca do valor de parcela de fatura lançada. Só confere quando a gravação mexe em valor, pago ou situação: a
    parcela antiga já incoerente não trava outras edições e não é corrigida sem o rito do Contador."""
    if rec is not None and not any(k in vals for k in ("valor", "pago", "situacao")):
        return
    if (rec is not None and "valor" in vals and _d(vals["valor"]) != _d(rec.valor) and mov and mov.estado == "lancado"
            and not _VALOR_LANCADO_LIVRE.get()):
        raise FaturaErro(f"A parcela {rec.numero or ''} é de fatura lançada: o valor não pode ser alterado. Para corrigir, "
                         "estorne a fatura e lance de novo, ou peça a correção com rastro ao Contador.")
    if situacao == "cancelada":
        return
    resta = valor - pago
    if situacao == "paga" and resta > 0:
        raise FaturaErro(f"Parcela marcada como paga com R$ {resta:,.2f} ainda em aberto (valor − pago). Registre o "
                         "pagamento pela baixa, que grava o pago e o rastro.".replace(",", "X").replace(".", ",").replace("X", "."))
    if situacao == "aberta" and valor > 0 and resta <= 0:
        raise FaturaErro("Parcela aberta já quitada (pago igual ou maior que o valor): a situação deve ser paga.")


def _parcela_hook(model, vals, rec):
    """A parcela guarda a conta do parceiro (a receber ou a pagar) e o saldo: o valor enquanto está aberta, zero depois."""
    env = model.env
    mid = vals.get("movimento_id") or (rec.movimento_id if rec else None)
    mov = env["fin.movimento"].browse([mid]) if mid else None
    if mov and not vals.get("conta_id"):
        papel = "pagar" if mov.tipo in ("compra", "devolucao_compra") else "receber"
        vals["conta_id"] = conta_do_parceiro(env, mov.parceiro_id, papel).id
    if mov:
        vals["parceiro_id"] = mov.parceiro_id
    situacao = vals.get("situacao") or (rec.situacao if rec else None) or "aberta"
    valor = vals["valor"] if "valor" in vals else (rec.valor if rec else 0)
    pago = _d(vals["pago"]) if "pago" in vals else (_d(rec.pago) if rec else ZERO)
    vals["saldo"] = max(_d(valor) - pago, ZERO) if situacao == "aberta" else ZERO     # valor menos o já pago
    _conferir_parcela(mov, vals, rec, situacao, _d(valor), pago)
    return vals


def _conferir_parcelas(env, mov, total) -> None:
    ps = list(env["fin.parcela"].search(Filter.eq("movimento_id", mov.id)))
    if not ps:
        return
    soma = sum((_d(p.valor) for p in ps if p.situacao != "cancelada"), ZERO)
    if soma != _dinheiro(total):
        raise FaturaErro(f"As parcelas somam R$ {soma:,.2f}, mas a fatura é de R$ {_dinheiro(total):,.2f}. "
                         "Ajuste os valores das parcelas.".replace(",", "X").replace(".", ",").replace("X", "."))


def conta_do_parceiro(env, parceiro_id, papel: str):
    """Contrapartida da fatura: a conta de pagamento (compra) ou de recebimento (venda) do próprio parceiro.

    Se o cadastro dele ainda não tem a conta, cai na conta padrão do plano (a abertura automática das contas
    do cliente costuma preencher as duas)."""
    campo = "conta_pagamento_id" if papel == "pagar" else "conta_recebimento_id"
    if parceiro_id:
        p = env["core.parceiro"].browse([parceiro_id])
        cid = getattr(p, campo, None) if p else None
        if cid:
            achada = env["fin.conta"].browse([cid])
            if achada:
                return achada
    return conta(env, papel)


def _fatura_aberta(env, campo: str, pedido_id):
    return _um(env["fin.movimento"].search(Filter.and_(
        Filter.eq(campo, pedido_id), Filter.is_null("estorno_de"), Filter.not_in("estado", ["cancelado"])), limit=1))


def _tem_fatura(env, pedido) -> bool:
    campo = "venda_id" if pedido._name == "venda.pedido" else "compra_id"
    return _fatura_aberta(env, campo, pedido.id) is not None


# --------------------------------------------------------------------------- lançar
def _linhas(env, mov) -> list:
    return list(env["fin.movimento_linha"].search(Filter.eq("movimento_id", mov.id), order="sequencia, id"))


def _exigir_balanceadas(linhas) -> Decimal:
    debito = credito = ZERO
    uteis = 0
    for ln in linhas:
        if (ln.tipo_linha or "") in ("secao", "nota"):
            continue
        d, c = _dinheiro(ln.debito), _dinheiro(ln.credito)
        if not ln.conta_id and d == 0 and c == 0:
            continue
        if not ln.conta_id:
            raise FaturaErro("Toda partida precisa de uma conta.")
        if d and c:
            raise FaturaErro("A linha tem débito ou crédito, não os dois.")
        debito += d
        credito += c
        if d or c:
            uteis += 1
    if uteis < 2:
        raise FaturaErro("O lançamento precisa de pelo menos duas partidas.")
    if debito != credito:
        raise FaturaErro(f"Débito ({debito}) e crédito ({credito}) não fecham.")
    if debito == 0:
        raise FaturaErro("O lançamento está zerado.")
    return debito


def _exigir_compensacao(env, linhas) -> None:
    """Partida em conta de compensação (fora do balanço) só fecha com outra de compensação (E1, C4)."""
    ids = {ln.conta_id for ln in linhas if ln.conta_id and (_dinheiro(ln.debito) or _dinheiro(ln.credito))}
    if not ids:
        return
    fora = {c.id for c in env["fin.conta"].browse(list(ids)) if c.grupo_interno == "fora"}
    if fora and fora != ids:
        raise FaturaErro("Lançamento de compensação usa só contas de compensação.")


def _completar_fatura(env, mov) -> None:
    """Itens com quantidade e preço viram partidas, mais a contrapartida a receber ou a pagar."""
    if mov.tipo not in ("venda", "compra", "devolucao_venda", "devolucao_compra"):
        raise FaturaErro("Informe o débito e o crédito de cada partida.")
    produtos = [ln for ln in _linhas(env, mov) if (ln.tipo_linha or "produto") == "produto"]
    if not produtos:
        raise FaturaErro("Inclua pelo menos um item.")
    debita_item = mov.tipo in ("compra", "devolucao_venda")
    credita_contra = mov.tipo in ("compra", "devolucao_venda")
    conta_contra = conta_do_parceiro(env, mov.parceiro_id, "pagar" if mov.tipo in ("compra", "devolucao_compra") else "receber")
    total = ZERO
    for i, ln in enumerate(produtos, start=1):
        sub = _subtotal(ln.quantidade, ln.preco_unitario, ln.desconto)
        if sub <= 0:
            raise FaturaErro(f"Item {i}: informe quantidade e preço.")
        vals = {"debito": sub if debita_item else ZERO, "credito": ZERO if debita_item else sub}
        if not ln.conta_id:
            vals["conta_id"] = conta_do_item(env, mov.tipo, ln.produto_id).id
        ln.write(vals)
        total += sub
    if not any(ln.tipo_linha == "contrapartida" for ln in _linhas(env, mov)):
        env["fin.movimento_linha"].create({
            "movimento_id": mov.id, "sequencia": 9000, "tipo_linha": "contrapartida",
            "conta_id": conta_contra.id, "parceiro_id": mov.parceiro_id, "nome": conta_contra.nome,
            "debito": ZERO if credita_contra else total, "credito": total if credita_contra else ZERO,
            "vencimento": mov.data_vencimento,
        })
    if mov.tipo in ("venda", "devolucao_venda"):
        _cmv(env, mov, produtos)
    if mov.tipo in ("venda", "compra"):
        _provisionar_comissao(env, mov, total)


def _provisionar_comissao(env, mov, total) -> None:
    """Fatura com comissão: despesa de comissão a débito e provisão a crédito, em nome do vendedor (venda) ou comprador (compra)."""
    pessoa = mov.vendedor_id if mov.tipo == "venda" else mov.comprador_id
    pct = _d(mov.comissao_percentual)
    if not pessoa or pct <= 0 or total <= 0:
        return
    if any(ln.tipo_linha == "comissao" for ln in _linhas(env, mov)):
        return
    valor = (_d(total) * pct / Decimal("100")).quantize(CENT, ROUND_HALF_UP)
    if valor <= 0:
        return
    papel = "provisao_comissao_venda" if mov.tipo == "venda" else "provisao_comissao_compra"
    rotulo = "VENDAS" if mov.tipo == "venda" else "COMPRAS"
    L = env["fin.movimento_linha"]
    L.create({"movimento_id": mov.id, "sequencia": 9500, "tipo_linha": "comissao", "conta_id": conta(env, "despesa_comissao").id,
              "parceiro_id": pessoa, "nome": "DESPESA COMISSAO", "debito": valor, "credito": ZERO})
    L.create({"movimento_id": mov.id, "sequencia": 9501, "tipo_linha": "comissao", "conta_id": conta(env, papel).id,
              "parceiro_id": pessoa, "nome": f"PROVISAO COMISSAO DE {rotulo}", "debito": ZERO, "credito": valor})
    mov.write({"comissao_valor": valor})


ORIGEM_DEBITO_COMISSAO = "Débito de comissão"        # lançamento do débito do vendedor, gerado pela devolução de venda


TIPOS_A_RECEBER = ("venda", "devolucao_compra")      # sem partida para olhar: o lado vem do tipo do documento


def lado_da_partida(debito, credito, mov_tipo: str | None = None) -> str:
    """Critério único de lado do título (a receber ou a pagar), o mesmo da baixa, dos cards e dos filtros.

    Vale o lado da partida da contrapartida: débito na conta do parceiro é direito (a receber), crédito é obrigação
    (a pagar). Assim a devolução de venda já paga fica a pagar ao cliente, a devolução de compra já paga fica a receber
    do fornecedor, e os títulos em lançamento (ICMS-ST/IPI do cliente, débito de comissão, guias) caem no lado certo.
    Sem valor na partida, o lado vem do tipo do documento (venda e devolução de compra a receber; o resto a pagar)."""
    liquido = _d(debito) - _d(credito)
    if liquido > 0:
        return "receber"
    if liquido < 0:
        return "pagar"
    return "receber" if mov_tipo in TIPOS_A_RECEBER else "pagar"


def acao_da_linha(mov_tipo: str, ln=None) -> str:
    """O que a linha de contrapartida pede: receber (débito na conta do parceiro: venda, devolução de compra, ICMS-ST/IPI
    do cliente, débito de comissão do vendedor) ou pagar (crédito: compra, devolução de venda, guia de imposto).
    Mesmo critério de ``lado_da_partida``, usado também pelos cards e filtros de contas a pagar e a receber."""
    if ln is None:
        return lado_da_partida(ZERO, ZERO, mov_tipo)
    return lado_da_partida(ln.debito, ln.credito, mov_tipo)


def diarios_de_pagamento(env) -> list:
    """Diários de banco e caixa (Banco Sicoob, Caixa…) para escolher no pagamento. Cria o diário Banco se não houver nenhum."""
    achados = [d for d in env["fin.diario"].search(Filter.TRUE, order="codigo", limit=500) if d.tipo in ("banco", "caixa")]
    if not achados:
        cb = env["fin.conta_bancaria"].create({"nome": "Banco", "tipo_conta": "corrente", "conta_id": conta(env, "banco").id})
        achados = [env["fin.diario"].create({"tipo": "banco", "codigo": "BNK", "nome": "Banco", "conta_bancaria_id": cb.id})]
    return achados


def _ligar_parcelas(env, mov) -> None:
    """Fatura com uma linha a pagar/receber por parcela: liga uma a uma, pela ordem (a baixa parcial usa esse vínculo)."""
    if "fin.parcela" not in env:
        return
    mov = env["fin.movimento"].browse([mov.id])
    if mov.tipo in ("venda", "compra", "devolucao_venda", "devolucao_compra") and not mov.estorno_de and not env[
            "fin.parcela"].search_count(Filter.eq("movimento_id", mov.id)) and _d(mov.valor_total) > 0:   # estorno não é título
        env["fin.parcela"].create({"movimento_id": mov.id, "numero": 1, "situacao": "aberta", "valor": _d(mov.valor_total),
                                   "vencimento": mov.data_vencimento or mov.data or _hoje(env)})   # sem condição: uma parcela só
    contras = [ln for ln in _linhas(env, mov) if ln.tipo_linha == "contrapartida"]
    parcelas = sorted(env["fin.parcela"].search(Filter.eq("movimento_id", mov.id), limit=1000),
                      key=lambda p: (p.numero or 0, str(p.vencimento), str(p.id)))
    if contras and len(contras) == len(parcelas):
        for ln, p in zip(contras, parcelas):
            if not ln.parcela_id:
                ln.write({"parcela_id": p.id})


def _parcelas_abertas(env, mov) -> list:
    ps = env["fin.parcela"].search(Filter.and_(Filter.eq("movimento_id", mov.id), Filter.eq("situacao", "aberta")), limit=1000)
    return sorted(ps, key=lambda p: (p.numero or 0, str(p.vencimento), str(p.id)))


def residual_da_linha(env, ln, mov=None) -> Decimal:
    """Quanto ainda falta pagar ou receber nesta linha: o saldo da parcela dela (ou, sem parcela ligada, o das parcelas abertas)."""
    if ln.tipo_linha != "contrapartida":
        return ZERO
    if ln.parcela_id:
        p = env["fin.parcela"].browse([ln.parcela_id])
        return _d(p.saldo) if p and p.situacao == "aberta" else ZERO
    mov = mov or env["fin.movimento"].browse([ln.movimento_id])
    abertas = _parcelas_abertas(env, mov)
    if abertas:
        return sum((_d(p.saldo) for p in abertas), ZERO)
    return ZERO if ln.pagamento_id else (_d(ln.debito) or _d(ln.credito))


def contas_da_diferenca(env) -> list:
    """Contas de despesa e de receita para lançar a diferença da baixa (juros, multa, desconto…)."""
    cs = env["fin.conta"].search(Filter.in_("tipo", ["expense", "expense_direct_cost", "income"]), order="codigo", limit=2000)
    return [c for c in cs if not c.obsoleta]


def conta_padrao_da_diferenca(env, receber: bool, a_mais: bool):
    """Conta escolhida em Configurações para a diferença da baixa: juros/multa (a mais) ou desconto (a menos)."""
    from mooduo.addons.mooduo_settings.models import get_value

    chave = {(False, True): "financeiro.conta_juros_pagos", (False, False): "financeiro.conta_desconto_obtido",
             (True, True): "financeiro.conta_juros_recebidos", (True, False): "financeiro.conta_desconto_concedido"}[(receber, a_mais)]
    try:
        cid = get_value(env, chave)
        conta = env["fin.conta"].browse([uuid.UUID(str(cid))]) if cid else None
    except Exception:  # noqa: BLE001
        return None
    return conta or None


def _pct_da_config(env, chave: str) -> Decimal:
    from mooduo.addons.mooduo_settings.models import get_value

    try:
        return _d(get_value(env, chave))
    except Exception:  # noqa: BLE001 — sem a configuração (módulo ou chave ausente): nada a cobrar
        return ZERO


def encargos_de_atraso(env, parcela, data=None, saldo=None) -> dict:
    """Juros e multa de uma parcela a receber vencida, na data (hoje, sem data). A regra é a mesma em qualquer tela
    (Financeiro ou caixa): a parcela pode ter a própria multa e os próprios juros; vazio vale a configuração da empresa
    (Configurações › Financeiro › Juros e multa por atraso). Multa uma vez sobre o saldo; juros simples ao mês,
    proporcionais aos dias de atraso (mês de 30 dias); a carência adia os dois.

    Devolve ``{"dias", "multa_pct", "juros_mes_pct", "multa", "juros", "total"}`` (valores em reais, 2 casas)."""
    hoje = data or _hoje(env)
    saldo = _d(parcela.saldo if saldo is None else saldo)
    multa_pct = _d(parcela.multa_pct) if getattr(parcela, "multa_pct", None) is not None \
        else _pct_da_config(env, "financeiro.multa_atraso")
    juros_pct = _d(parcela.juros_mes_pct) if getattr(parcela, "juros_mes_pct", None) is not None \
        else _pct_da_config(env, "financeiro.juros_mora_mes")
    venc = parcela.vencimento
    dias = (hoje - venc).days if venc and hoje > venc else 0
    carencia = int(_pct_da_config(env, "financeiro.carencia_atraso"))
    zero = {"dias": dias, "multa_pct": multa_pct, "juros_mes_pct": juros_pct, "multa": ZERO, "juros": ZERO,
            "total": ZERO}
    if dias <= 0 or dias <= carencia or saldo <= 0 or parcela.situacao != "aberta":
        return zero
    multa = (saldo * multa_pct / Decimal("100")).quantize(CENT, ROUND_HALF_UP)
    juros = (saldo * juros_pct / Decimal("100") / Decimal("30") * dias).quantize(CENT, ROUND_HALF_UP)
    return {**zero, "multa": multa, "juros": juros, "total": multa + juros}


def _conta_da_regra(env, codigo: str, lado: str):
    """Conta de um lado da regra contábil da empresa; sem a regra gravada, a conta padrão dela pelo código do plano."""
    try:
        from mooduo.addons.mooduo_financeiro import regras_contabeis as R

        conta = R.conta_da_regra(env, codigo, lado)
        if conta is None:
            padrao = next((r for r in R.REGRAS if r.codigo == codigo), None)
            if padrao is not None:
                conta = R.conta_por_codigo(env, padrao.credito if lado == "credito" else padrao.debito)
        return conta or None
    except Exception:  # noqa: BLE001 — sem o módulo financeiro ou sem as tabelas de regra
        return None


def conta_dos_juros_recebidos(env):
    """Conta dos juros por atraso recebidos: a das Configurações › Financeiro; sem ela, a da regra ``juros_recebidos``."""
    return conta_padrao_da_diferenca(env, True, True) or _conta_da_regra(env, "juros_recebidos", "credito")


def conta_da_multa_recebida(env):
    """Conta da multa por atraso recebida: a da regra ``multa_recebida`` (multa ativa); sem ela, a dos juros."""
    return _conta_da_regra(env, "multa_recebida", "credito") or conta_dos_juros_recebidos(env)


def boleto_da_parcela(env, parcela_id) -> dict:
    """Código de barras e nome do PDF do boleto da parcela (o arquivo só é lido no download)."""
    if not parcela_id:
        return {"codigo": "", "pdf_nome": "", "tem_pdf": False}
    p = env["fin.parcela"].browse([parcela_id])
    b = _um(env["fin.parcela_boleto"].search(Filter.eq("parcela_id", parcela_id), limit=1))
    return {"codigo": (p.boleto_codigo or "") if p else "", "pdf_nome": (b.nome or "boleto.pdf") if b else "",
            "tem_pdf": bool(b)}


def salvar_boleto(env, parcela_id, codigo=None, arquivo=None, nome=None) -> None:
    """Grava o código de barras e/ou o PDF do boleto na parcela. Sem arquivo novo, o PDF antigo continua."""
    if not parcela_id:
        return
    p = env["fin.parcela"].browse([parcela_id])
    if not p:
        raise FaturaErro("Parcela não encontrada.")
    codigo = " ".join((codigo or "").split())
    if codigo != (p.boleto_codigo or ""):
        p.write({"boleto_codigo": codigo or None})
    if arquivo:
        if not bytes(arquivo[:5]).startswith(b"%PDF"):
            raise FaturaErro("O boleto precisa ser um arquivo PDF.")
        b = _um(env["fin.parcela_boleto"].search(Filter.eq("parcela_id", parcela_id), limit=1))
        dados = {"nome": (nome or "boleto.pdf")[:120], "pdf": bytes(arquivo)}
        if b:
            b.write(dados)
        else:
            env["fin.parcela_boleto"].create({"parcela_id": parcela_id, **dados})


def pagar_ou_receber(env, linha_id, diario_id, data=None, valor=None, diferenca="aberto", conta_diferenca_id=None,
                     encargos: dict | None = None):
    """Baixa a linha a pagar ou a receber da fatura com um diário de banco ou caixa, como no Odoo:
    lança no diário a conta do banco contra a conta do parceiro e desconta do saldo da parcela.

    Sem `valor`, baixa o residual inteiro. Com valor menor, a parcela fica aberta com o que sobrou
    (`diferenca="aberto"`) ou é baixada por inteiro e a diferença vai para uma conta (`diferenca="baixar"`, desconto).
    Valor maior que o residual é juros, multa ou acréscimo: a diferença vai para a conta de despesa escolhida.

    ``encargos = {"juros": x, "multa": y}`` (só no a receber): além do ``valor`` que sai do saldo da parcela, entram
    juros e multa por atraso, cada um na sua conta de receita (juros recebidos e multa recebida). O dinheiro que entra
    no banco ou no caixa é ``valor + juros + multa``. O estorno do pagamento desfaz tudo junto."""
    # Trava a linha até o fim da transação: duas baixas simultâneas da mesma parcela entram em fila, e a segunda
    # lê o residual já descontado pela primeira (sem isso as duas liam o mesmo saldo e o dinheiro entrava em dobro).
    env.conn.execute("SELECT 1 FROM fin_movimento_linha WHERE id = %s FOR UPDATE", (linha_id,))
    ln = env["fin.movimento_linha"].browse([linha_id])
    if not ln or ln.tipo_linha != "contrapartida":
        raise FaturaErro("Só a linha a pagar ou a receber da fatura pode ser baixada.")
    mov = env["fin.movimento"].browse([ln.movimento_id])
    if mov.estado != "lancado":
        raise FaturaErro("Lance a fatura antes de pagar ou receber.")
    if mov.estornado or mov.estorno_de:
        raise FaturaErro("Documento estornado (ou documento de estorno) não tem título a pagar ou a receber.")
    residual = residual_da_linha(env, ln, mov)
    if residual <= 0:
        raise FaturaErro("Esta linha já foi baixada.")
    valor = _d(valor) if valor not in (None, "") else residual
    if valor <= 0:
        raise FaturaErro("Informe um valor maior que zero.")
    juros = _d((encargos or {}).get("juros"))
    multa = _d((encargos or {}).get("multa"))
    if juros < 0 or multa < 0:
        raise FaturaErro("Juros e multa não podem ser negativos.")
    if (juros or multa) and acao_da_linha(mov.tipo, ln) != "receber":
        raise FaturaErro("Juros e multa por atraso separados só no recebimento de cliente.")
    if (juros or multa) and valor > residual:
        raise FaturaErro("Com juros e multa separados, o valor do título não pode passar do saldo.")
    # o que sai do saldo da parcela (aplicado) e o que sobra para a conta da diferença
    if valor > residual or (valor < residual and diferenca == "baixar"):
        receber_ = acao_da_linha(mov.tipo, ln) == "receber"
        conta_dif = (env["fin.conta"].browse([conta_diferenca_id]) if conta_diferenca_id
                     else conta_padrao_da_diferenca(env, receber_, valor > residual))     # sem escolha: a padrão das Configurações
        if not conta_dif:
            raise FaturaErro("Escolha a conta da diferença (juros, multa ou desconto) ou defina uma padrão em "
                             "Configurações › Financeiro.")
        aplicado = residual
    else:
        conta_dif, aplicado = None, valor
    dif = valor - aplicado                                  # > 0 acréscimo (juros); < 0 desconto
    if dif < 0 and acao_da_linha(mov.tipo, ln) == "receber" and residual > 0:
        # Baixa a receber por menos é desconto concedido: respeita o limite do usuário.
        checar_limite_desconto(env, -dif * Decimal("100") / residual)
    dia = env["fin.diario"].browse([diario_id]) if diario_id else None
    if not dia or dia.tipo not in ("banco", "caixa"):
        raise FaturaErro("Escolha o diário de banco ou caixa.")
    conta_id = None
    if dia.conta_bancaria_id:
        conta_id = env["fin.conta_bancaria"].browse([dia.conta_bancaria_id]).conta_id
    conta_id = conta_id or dia.conta_padrao_id
    if not conta_id:
        raise FaturaErro(f"O diário {dia.display_name} não tem conta bancária. Escolha a conta bancária no cadastro do diário.")
    banco = env["fin.conta"].browse([conta_id])
    receber = acao_da_linha(mov.tipo, ln) == "receber"
    nome = mov.nome or ""
    encargos_linhas = []
    if juros:
        conta_j = conta_dos_juros_recebidos(env)
        if not conta_j:
            raise FaturaErro("Defina a conta de juros recebidos em Configurações › Financeiro.")
        encargos_linhas.append({"tipo_linha": "lancamento", "conta_id": conta_j.id, "parceiro_id": ln.parceiro_id,
                                "nome": "Juros por atraso — " + nome, "debito": ZERO, "credito": juros})
    if multa:
        conta_m = conta_da_multa_recebida(env)
        if not conta_m:
            raise FaturaErro("Defina a conta da multa recebida (regra contábil multa_recebida).")
        encargos_linhas.append({"tipo_linha": "lancamento", "conta_id": conta_m.id, "parceiro_id": ln.parceiro_id,
                                "nome": "Multa por atraso — " + nome, "debito": ZERO, "credito": multa})
    entra = valor + juros + multa                          # o que entra no banco ou no caixa
    pag = env["fin.movimento"].create({
        "tipo": "lancamento", "parceiro_id": ln.parceiro_id, "data": data or _hoje(env), "diario_id": dia.id,
        "origem": nome, "ref": f"{'Recebimento' if receber else 'Pagamento'} — {nome}", "valor_total": entra,
    })
    parceiro = {"tipo_linha": "lancamento", "conta_id": ln.conta_id, "parceiro_id": ln.parceiro_id,
                "nome": ln.nome, "debito": ZERO if receber else aplicado, "credito": aplicado if receber else ZERO}
    bancaria = {"tipo_linha": "lancamento", "conta_id": banco.id, "parceiro_id": ln.parceiro_id,
                "nome": dia.nome, "debito": entra if receber else ZERO, "credito": ZERO if receber else valor}
    novas = [bancaria, parceiro, *encargos_linhas] if receber else [parceiro, bancaria]
    if conta_dif and dif:
        # pagar: acréscimo é débito de despesa e desconto é crédito; receber: o contrário
        no_debito = (dif > 0) != receber
        novas.append({"tipo_linha": "lancamento", "conta_id": conta_dif.id, "parceiro_id": ln.parceiro_id,
                      "nome": ("Juros e acréscimos — " if dif > 0 else "Desconto — ") + nome,
                      "debito": abs(dif) if no_debito else ZERO, "credito": ZERO if no_debito else abs(dif)})
    pag.write({"linha_ids": [("create", n) for n in novas]})
    pag = lancar(env, env["fin.movimento"].browse([pag.id]))
    # desconta da parcela da linha; sem parcela ligada, das parcelas abertas na ordem
    alvo = [env["fin.parcela"].browse([ln.parcela_id])] if ln.parcela_id else _parcelas_abertas(env, mov)
    sobra = aplicado
    for p in alvo:
        if sobra <= 0:
            break
        usado = min(sobra, _d(p.saldo))
        resto = _d(p.saldo) - usado
        novo_pago = _d(p.pago) + usado
        p.write({"pago": novo_pago, "situacao": "paga"} if resto <= 0 else {"pago": novo_pago})
        env["fin.parcela_baixa"].create({
            "parcela_id": p.id, "pagamento_id": pag.id, "linha_id": linha_id, "valor": usado,
        })
        sobra -= usado
    if residual_da_linha(env, env["fin.movimento_linha"].browse([linha_id]), mov) <= 0:
        ln.write({"pagamento_id": pag.id})
    return pag


def comissao_liquida(env, ln) -> Decimal:
    """Provisão de comissão da fatura menos o que as devoluções de venda já estornaram dela."""
    valor = _d(ln.credito)
    for x in env["fin.movimento_linha"].search(Filter.and_(Filter.eq("linha_origem_id", ln.id), Filter.eq("tipo_linha", "comissao")), limit=5000):
        if _d(x.debito) > 0:
            dev = env["fin.movimento"].browse([x.movimento_id])
            if dev and dev.devolucao_de_id and not dev.estorno_de and dev.estado == "lancado" and not dev.estornado:
                valor -= _d(x.debito)
    return max(valor, ZERO)


def comissoes_a_faturar(env, ids) -> list:
    """Provisões de comissão (crédito) escolhidas nos itens do diário que ainda não viraram fatura."""
    out = []
    for i in ids:
        ln = env["fin.movimento_linha"].browse([i])
        if not ln:
            continue
        if ln.tipo_linha != "comissao" or _d(ln.credito) <= 0:
            raise FaturaErro("Selecione só as provisões de comissão (as linhas de crédito de comissão).")
        mov = env["fin.movimento"].browse([ln.movimento_id])
        if not mov or mov.estado != "lancado":
            raise FaturaErro(f"A fatura {mov.nome if mov else ''} ainda não foi lançada: lance antes de pagar a comissão.")
        if ln.comissao_fatura_id:
            raise FaturaErro("Uma das comissões escolhidas já foi faturada.")
        if comissao_liquida(env, ln) <= 0:
            raise FaturaErro("Uma das comissões escolhidas foi estornada por devolução de venda.")
        if not ln.parceiro_id:
            raise FaturaErro("A comissão está sem vendedor ou comprador.")
        out.append(ln)
    if not out:
        raise FaturaErro("Escolha pelo menos uma comissão.")
    return out


def debitos_de_comissao_abertos(env, pessoa_id) -> list:
    """Parcelas a receber do vendedor geradas por devolução de venda (comissão já faturada), a mais antiga primeiro."""
    movs = [m.id for m in env["fin.movimento"].search(Filter.and_(
        Filter.eq("origem", ORIGEM_DEBITO_COMISSAO), Filter.eq("parceiro_id", pessoa_id), Filter.eq("estado", "lancado")), limit=2000)
        if not m.estornado and not m.estorno_de]
    if not movs:
        return []
    ps = [p for p in env["fin.parcela"].search(Filter.and_(Filter.in_("movimento_id", movs), Filter.eq("situacao", "aberta")), limit=2000)
          if _d(p.saldo) > 0]
    return sorted(ps, key=lambda p: (str(p.vencimento), p.numero or 0, str(p.id)))


MSG_RASCUNHO_ANTIGO = "Rascunho anterior à regra nova; aguarde a conferência."


def _rascunho_antigo(env, mov) -> dict:
    """E1/E2 (parecer do Contador, §11.2): linhas do rascunho de fatura de comissão gerado antes da regra nova (G2),
    marcadas na subida pela migração 0039 em ``fin_comissao_rascunho_antigo``: ``{linha_id: (valor, situacao)}``.

    ``marcado``: a regra antiga já somou o valor ao ``pago`` do débito, sem baixa. ``conferir``: anterior à regra
    nova, mas o ``pago`` sem baixa do débito não sustenta o desconto; lançar e cancelar ficam recusados."""
    if (mov.origem or "") != "Comissão":
        return {}
    rows = env.conn.execute(
        "SELECT linha_id, valor, situacao FROM fin_comissao_rascunho_antigo "
        "WHERE movimento_id = %s AND resolvido_em IS NULL", (mov.id,)).fetchall()
    return {str(r[0]): (_d(r[1]), r[2]) for r in rows}


def _recusar_rascunho_antigo_a_conferir(antigos: dict) -> None:
    if any(situacao != "marcado" for _valor, situacao in antigos.values()):
        raise FaturaErro(MSG_RASCUNHO_ANTIGO)


def _resolver_rascunho_antigo(env, mov, resolucao: str) -> None:
    env.conn.execute("UPDATE fin_comissao_rascunho_antigo SET resolvido_em = now(), resolucao = %s "
                     "WHERE movimento_id = %s AND resolvido_em IS NULL", (resolucao, mov.id))


def _validar_descontos_de_comissao(env, mov) -> None:
    """A2 (parecer do Contador, §12.3): as recusas de ``_aplicar_descontos_de_comissao`` conferidas ANTES de ``lancar``
    gravar estado, nome e parcelas: débito cancelado, rascunho antigo "a conferir", pago sem baixa que não sustenta mais
    o desconto marcado e débito sem saldo. Soma por parcela, para fatura com mais de uma linha sobre o mesmo débito."""
    if (mov.origem or "") != "Comissão" or "fin.parcela_baixa" not in env:
        return
    antigos = _rascunho_antigo(env, mov)
    _recusar_rascunho_antigo_a_conferir(antigos)
    usado: dict = {}
    for ln in _linhas(env, mov):
        if not ln.parcela_id or _d(ln.credito) <= 0 or (ln.tipo_linha or "") != "lancamento":
            continue
        p = env["fin.parcela"].browse([ln.parcela_id])
        if not p:
            continue
        deb = env["fin.movimento"].browse([p.movimento_id])
        if p.situacao == "cancelada":
            raise FaturaErro(f"O débito de comissão {deb.nome or ''} desta fatura está cancelado ou estornado. "
                             "Cancele este rascunho e gere a fatura de comissão de novo.")
        ja = sum((_d(b.valor) for b in env["fin.parcela_baixa"].search(Filter.and_(
            Filter.eq("parcela_id", p.id), Filter.eq("pagamento_id", mov.id), Filter.eq("estornada", False)),
            limit=100)), ZERO)
        falta = _d(ln.credito) - ja
        if falta <= 0:
            continue
        antigo = antigos.get(str(ln.id))
        ja_no_pago = min(antigo[0], falta) if antigo else ZERO
        extra, sem_baixa = usado.get(p.id, (ZERO, ZERO))
        if sem_baixa + ja_no_pago > max(_d(p.pago) - _baixado_vivo(env, p.id), ZERO):
            raise FaturaErro(MSG_RASCUNHO_ANTIGO)
        if extra + falta - ja_no_pago > max(_d(p.valor) - _d(p.pago), ZERO):
            raise FaturaErro(f"O débito de comissão {deb.nome or ''} não tem mais saldo para o desconto desta fatura "
                             "(outra fatura de comissão já o descontou). Cancele este rascunho e gere de novo.")
        usado[p.id] = (extra + falta - ja_no_pago, sem_baixa + ja_no_pago)


def _aplicar_descontos_de_comissao(env, mov) -> None:
    """G2 (parecer do Contador, §10.4): a fatura de comissão lançada desconta os débitos do vendedor: soma ao ``pago`` da
    parcela do débito e grava a baixa (pagamento = a fatura de comissão).

    E1 (§11.2): o rascunho gerado antes desta regra e marcado na subida (``_rascunho_antigo``) já somou o desconto ao
    ``pago``: no lançamento grava só a baixa, sem somar de novo. Rascunho antigo "a conferir" é recusado."""
    if (mov.origem or "") != "Comissão" or "fin.parcela_baixa" not in env:
        return
    antigos = _rascunho_antigo(env, mov)
    _recusar_rascunho_antigo_a_conferir(antigos)
    for ln in _linhas(env, mov):
        if not ln.parcela_id or _d(ln.credito) <= 0 or (ln.tipo_linha or "") != "lancamento":
            continue
        p = env["fin.parcela"].browse([ln.parcela_id])
        if not p:
            continue
        env.conn.execute("SELECT 1 FROM fin_parcela WHERE id = %s FOR UPDATE", (p.id,))
        p = env["fin.parcela"].browse([p.id])
        if p.situacao == "cancelada":
            deb = env["fin.movimento"].browse([p.movimento_id])
            raise FaturaErro(f"O débito de comissão {deb.nome or ''} desta fatura está cancelado ou estornado. "
                             "Cancele este rascunho e gere a fatura de comissão de novo.")
        ja = sum((_d(b.valor) for b in env["fin.parcela_baixa"].search(Filter.and_(
            Filter.eq("parcela_id", p.id), Filter.eq("pagamento_id", mov.id), Filter.eq("estornada", False)),
            limit=100)), ZERO)
        falta = _d(ln.credito) - ja
        if falta <= 0:
            continue
        antigo = antigos.get(str(ln.id))
        ja_no_pago = min(antigo[0], falta) if antigo else ZERO      # E1: a regra antiga já somou ao pago no rascunho
        if ja_no_pago > max(_d(p.pago) - _baixado_vivo(env, p.id), ZERO):
            raise FaturaErro(MSG_RASCUNHO_ANTIGO)                     # o pago sem baixa não sustenta mais o desconto
        aplicar_pago = falta - ja_no_pago
        if aplicar_pago > max(_d(p.valor) - _d(p.pago), ZERO):
            deb = env["fin.movimento"].browse([p.movimento_id])
            raise FaturaErro(f"O débito de comissão {deb.nome or ''} não tem mais saldo para o desconto desta fatura "
                             "(outra fatura de comissão já o descontou). Cancele este rascunho e gere de novo.")
        if aplicar_pago > 0:
            novo_pago = _d(p.pago) + aplicar_pago
            p.write({"pago": novo_pago, "situacao": "paga"} if _d(p.valor) - novo_pago <= 0 else {"pago": novo_pago})
        _baixa_do_desconto_de_comissao(env, mov, p, falta)
    if antigos:
        _resolver_rascunho_antigo(env, mov, "lancado")


def _baixado_vivo(env, parcela_id) -> Decimal:
    return sum((_d(b.valor) for b in env["fin.parcela_baixa"].search(Filter.and_(
        Filter.eq("parcela_id", parcela_id), Filter.eq("estornada", False)), limit=1000)), ZERO)


def _baixa_do_desconto_de_comissao(env, fatura_comissao, parcela, valor) -> None:
    """O desconto do débito do vendedor na fatura de comissão é uma baixa da parcela do débito: grava o rastro em
    ``fin.parcela_baixa`` (pagamento = a fatura de comissão; linha = a contrapartida do débito)."""
    contra = next(iter(env["fin.movimento_linha"].search(Filter.and_(
        Filter.eq("parcela_id", parcela.id), Filter.eq("tipo_linha", "contrapartida")), limit=1)), None)
    env["fin.parcela_baixa"].create({"parcela_id": parcela.id, "pagamento_id": fatura_comissao.id,
                                     "linha_id": contra.id if contra else None, "valor": valor})


def _reabrir_debitos_de_comissao(env, mov, rascunho: bool = False) -> None:
    """Fatura de comissão cancelada ou estornada: o que ela descontou dos débitos do vendedor volta a ficar em aberto.

    O desconto com rastro (``fin.parcela_baixa``) que o estorno já reabriu (``_reabrir_baixas``) não reabre de novo;
    a baixa ainda viva (cancelamento do rascunho) reabre aqui e fica estornada; o desconto antigo, sem baixa, reabre
    pela regra de antes.

    E2 (§11.2): o rascunho antigo marcado na subida (``_rascunho_antigo``) não tem baixa, mas descontou o ``pago``: o
    cancelamento devolve o ``pago`` pela regra antiga. Rascunho antigo "a conferir" é recusado."""
    if (mov.origem or "") != "Comissão":
        return
    antigos = _rascunho_antigo(env, mov) if rascunho else {}
    _recusar_rascunho_antigo_a_conferir(antigos)
    for ln in _linhas(env, mov):
        if ln.parcela_id and _d(ln.credito) > 0 and (ln.tipo_linha or "") == "lancamento":
            p = env["fin.parcela"].browse([ln.parcela_id])
            if not p or p.situacao == "cancelada":
                continue
            baixas = list(env["fin.parcela_baixa"].search(Filter.and_(
                Filter.eq("parcela_id", p.id), Filter.eq("pagamento_id", mov.id)), limit=100))
            vivas = [b for b in baixas if not b.estornada]
            ja_reaberto = sum((_d(b.valor) for b in baixas if b.estornada), ZERO)
            if rascunho and not baixas and str(ln.id) not in antigos:
                continue        # G2: rascunho gerado pela regra nova não descontou nada
            tira = max(_d(ln.credito) - ja_reaberto, ZERO)
            for b in vivas:
                b.write({"estornada": True})
            if tira > 0:
                p.write({"pago": max(_d(p.pago) - tira, ZERO), "situacao": "aberta"})
    if antigos:
        _resolver_rascunho_antigo(env, mov, "cancelado")


def gerar_fatura_comissao(env, ids) -> list:
    """Uma fatura por vendedor/comprador: baixa a provisão (débito) e passa o saldo para a conta de pagamento dele (crédito).
    Débitos do vendedor (devolução de venda depois de a comissão ser faturada) são descontados do que ele recebe agora."""
    por_pessoa: dict = {}
    for ln in comissoes_a_faturar(env, ids):
        por_pessoa.setdefault(ln.parceiro_id, []).append(ln)
    faturas = []
    for pessoa, linhas in por_pessoa.items():
        total = sum((comissao_liquida(env, ln) for ln in linhas), ZERO)
        contra = conta_do_parceiro(env, pessoa, "pagar")
        nome = env["core.parceiro"].browse([pessoa]).display_name
        mov = env["fin.movimento"].create({
            "tipo": "lancamento", "parceiro_id": pessoa, "data": _hoje(env), "origem": "Comissão",
            "ref": f"Comissão — {nome}", "valor_total": total,
        })
        partidas = []
        for ln in linhas:
            origem = env["fin.movimento"].browse([ln.movimento_id])
            partidas.append({"tipo_linha": "lancamento", "conta_id": ln.conta_id, "parceiro_id": pessoa,
                             "nome": f"Baixa da provisão — {origem.nome}", "debito": comissao_liquida(env, ln), "credito": ZERO})
        restante, descontos = total, []
        for p in debitos_de_comissao_abertos(env, pessoa):
            if restante <= 0:
                break
            uso = min(_d(p.saldo), restante)
            doc = env["fin.movimento"].browse([p.movimento_id])
            partidas.append({"tipo_linha": "lancamento", "conta_id": p.conta_id, "parceiro_id": pessoa, "parcela_id": p.id,
                             "nome": f"Desconto do débito de comissão — {doc.nome}", "debito": ZERO, "credito": uso})
            descontos.append((p, uso))
            restante -= uso
        if restante > 0:
            partidas.append({"tipo_linha": "lancamento", "conta_id": contra.id, "parceiro_id": pessoa,
                             "nome": f"Comissão a pagar — {nome}", "debito": ZERO, "credito": restante})
        mov.write({"linha_ids": [("create", p) for p in partidas]})
        # G2: o desconto do débito (pago e baixa) só é aplicado quando a fatura de comissão é lançada (``lancar``).
        for ln in linhas:
            ln.write({"comissao_fatura_id": mov.id})
        faturas.append(env["fin.movimento"].browse([mov.id]))
    return faturas


def _cmv(env, mov, produtos) -> None:
    """Na venda, baixa o estoque pelo custo do produto e lança o CMV. Na devolução, o inverso."""
    if "valor_compra" not in env["core.produto"]._fields:
        return
    saida = mov.tipo == "venda"
    seq = 8000
    for ln in produtos:
        if not ln.produto_id:
            continue
        prod = env["core.produto"].browse([ln.produto_id])
        custo = custo_medio(env, ln.produto_id)                                 # custo médio do estoque
        if mov.tipo == "devolucao_venda" and getattr(mov, "devolucao_de_id", None):
            from .estoque import custo_da_venda

            custo = custo_da_venda(env, mov.devolucao_de_id, ln.produto_id) or custo   # volta pelo custo da venda original
        valor = (_d(ln.quantidade) * custo).quantize(CENT, ROUND_HALF_UP)
        if not prod or valor <= 0:
            continue
        if regras.tipo_sem_estoque(env, ln.produto_id):
            continue                                   # uso e consumo, serviço e outras: não há estoque a baixar
        cmv = _conta_do_tipo(env, ln.produto_id, "cmv") or conta(env, "cmv")
        estoque = _conta_do_tipo(env, ln.produto_id, "estoque") or conta(env, "estoque")
        nome = f"Custo {prod.display_name}"
        env["fin.movimento_linha"].create({
            "movimento_id": mov.id, "sequencia": seq, "tipo_linha": "custo", "conta_id": cmv.id,
            "produto_id": ln.produto_id, "quantidade": ln.quantidade, "nome": nome,
            "debito": valor if saida else ZERO, "credito": ZERO if saida else valor,
        })
        env["fin.movimento_linha"].create({
            "movimento_id": mov.id, "sequencia": seq + 1, "tipo_linha": "custo", "conta_id": estoque.id,
            "produto_id": ln.produto_id, "quantidade": ln.quantidade, "nome": nome,
            "debito": ZERO if saida else valor, "credito": valor if saida else ZERO,
        })
        seq += 2


def _total_comercial(linhas) -> Decimal:
    total = ZERO
    for ln in linhas:
        if (ln.tipo_linha or "produto") != "produto":
            continue
        total += _dinheiro(ln.debito) or _dinheiro(ln.credito)
    return total


def _recusar_titulos_dos_dois_lados(env, mov, linhas) -> None:
    """Título a receber e título a pagar no mesmo documento só com cada parcela ligada à sua partida. Sem o vínculo
    (número de contrapartidas diferente do de parcelas), o lado sairia da soma do documento e todas as parcelas iriam
    para um lado só (parecer do Contador, 7.2 e T4)."""
    if "fin.parcela" not in env:
        return
    contras = [ln for ln in linhas if ln.tipo_linha == "contrapartida"]
    if not (any(_d(ln.debito) > 0 for ln in contras) and any(_d(ln.credito) > 0 for ln in contras)):
        return
    parcelas = [p for p in env["fin.parcela"].search(Filter.eq("movimento_id", mov.id), limit=1000)
                if p.situacao != "cancelada"]
    if not parcelas or len(contras) == len(parcelas):
        return                                       # sem título, ou ``_ligar_parcelas`` liga uma a uma
    ligadas = {ln.parcela_id for ln in contras if ln.parcela_id}
    if all(p.id in ligadas for p in parcelas):
        return
    raise FaturaErro("Este documento tem título a receber e título a pagar. Ligue cada parcela à sua partida a "
                     "receber ou a pagar, ou separe em dois lançamentos.")


def lancar(env, mov):
    """Posta o documento. Fatura sem partidas é completada; lançamento manual só confere o balanço."""
    # Trava a linha até o fim da transação: dois cliques (ou duas abas) no mesmo rascunho não podem lançá-lo duas
    # vezes (número da sequência gasto duas vezes, estoque e parcelas repetidos). O segundo espera o primeiro
    # confirmar e então vê que já não é rascunho.
    env.conn.execute("SELECT 1 FROM fin_movimento WHERE id = %s FOR UPDATE", (mov.id,))
    mov = env["fin.movimento"].browse([mov.id])
    if not mov:
        raise FaturaErro("Lançamento não encontrado.")
    env = _na_empresa(env, mov.company_id)
    if mov.estado != "rascunho":
        raise FaturaErro("Só um rascunho pode ser lançado.")
    _validar_descontos_de_comissao(env, mov)      # E1/A2: recusa antes de qualquer mudança de estado
    if mov.tipo != "lancamento" and not mov.parceiro_id:
        raise FaturaErro("Informe o cliente ou o fornecedor.")
    linhas = _linhas(env, mov)
    tem_valor = any(_dinheiro(ln.debito) or _dinheiro(ln.credito) for ln in linhas)
    if mov.tipo == "lancamento" or tem_valor:
        total = _exigir_balanceadas(linhas)
        comercial = _total_comercial(linhas)
    else:
        _completar_fatura(env, mov)
        linhas = _linhas(env, mov)
        total = _exigir_balanceadas(linhas)
        comercial = _total_comercial(linhas)
    _exigir_compensacao(env, linhas)
    data = mov.data or _hoje(env)
    _codigo_no(env)                                  # nó sem código de numeração não confirma (Etapa 11a)
    for ln in linhas:
        if ln.data != data:                          # data contábil única: toda linha na data do cabeçalho (E6)
            ln.write({"data": data})
    _recusar_titulos_dos_dois_lados(env, mov, linhas)
    nome = mov.nome or _proximo(env, "fin.movimento", PREFIXO[mov.tipo], data, codigo=f"fin.movimento.{mov.tipo}")
    _conferir_parcelas(env, mov, comercial or total)
    mov.write({"estado": "lancado", "nome": nome, "data": data, "valor_total": comercial or total})
    _ligar_parcelas(env, mov)
    _aplicar_descontos_de_comissao(env, mov)      # G2: o desconto do débito do vendedor vale a partir do lançamento
    for campo, modelo in (("compra_id", "compra.pedido"), ("venda_id", "venda.pedido")):
        pid = getattr(mov, campo)
        if not pid:
            continue
        ped = env[modelo].browse([pid])
        if ped and ped.estado == "confirmado":
            ped.write({"estado": "faturado"})
    mov = env["fin.movimento"].browse([mov.id])
    from .estoque import acompanhar

    acompanhar(env, mov)                       # saldo físico: fatura de venda baixa, devolução devolve, estorno desfaz
    return mov


def _texto_justificativa(env, texto: str | None) -> str:
    from mooduo.addons.mooduo_settings.justificativa import conferir_justificativa

    try:
        return conferir_justificativa(env, "financeiro.exigir_justificativa", texto)
    except ValueError as exc:
        raise FaturaErro(str(exc)) from None


def _anotar_justificativa(env, mov, acao: str, texto: str) -> None:
    """O lançamento confirmado não aceita mudar a nota. O texto fica no histórico da ficha."""
    if not texto:
        return
    from mooduo.addons.mooduo_settings.justificativa import registrar_justificativa

    registrar_justificativa(env, modelo="fin.movimento", registro_id=mov.id, acao=acao, texto=texto)


def _baixas_do_pagamento(env, pagamento_id):
    return list(env["fin.parcela_baixa"].search(Filter.and_(
        Filter.eq("pagamento_id", pagamento_id), Filter.eq("estornada", False)), limit=1000))


def _reabrir_baixas(env, pagamento) -> None:
    """Devolve à parcela o valor que este pagamento tinha aplicado. A fatura volta a ter saldo."""
    faturas = set()
    for baixa in _baixas_do_pagamento(env, pagamento.id):
        env.conn.execute("SELECT 1 FROM fin_parcela WHERE id = %s FOR UPDATE", (baixa.parcela_id,))
        parcela = env["fin.parcela"].browse([baixa.parcela_id])
        if not parcela or parcela.situacao == "cancelada":
            baixa.write({"estornada": True})
            continue
        novo_pago = max(_d(parcela.pago) - _d(baixa.valor), ZERO)
        parcela.write({"pago": novo_pago, "situacao": "aberta" if novo_pago < _d(parcela.valor) else "paga"})
        baixa.write({"estornada": True})
        faturas.add(parcela.movimento_id)
        for ln in env["fin.movimento_linha"].search(Filter.eq("parcela_id", parcela.id), limit=20):
            fat = env["fin.movimento"].browse([ln.movimento_id])
            if ln.pagamento_id and residual_da_linha(env, ln, fat) > 0:
                ln.write({"pagamento_id": None})
    for fid in faturas:
        fat = env["fin.movimento"].browse([fid])
        if fat:
            fat.write({})


def _abatimentos_em_vigor(env, mov) -> list[tuple[str, object]]:
    """Baixas vivas das parcelas de ``mov`` vindas de devolução ou de fatura de comissão (as fontes que
    ``_pagamentos_da_fatura`` pula), sem contar as baixas do próprio ``mov``. Devolve [(fonte, documento)]."""
    parcelas = list(env["fin.parcela"].search(Filter.eq("movimento_id", mov.id), limit=1000))
    if not parcelas:
        return []
    achados, vistos = [], set()
    for baixa in env["fin.parcela_baixa"].search(Filter.and_(
            Filter.in_("parcela_id", [p.id for p in parcelas]), Filter.eq("estornada", False)), limit=1000):
        if not baixa.pagamento_id or baixa.pagamento_id == mov.id or baixa.pagamento_id in vistos:
            continue
        pag = env["fin.movimento"].browse([baixa.pagamento_id])
        if not pag or pag.estornado or pag.estado == "cancelado":
            continue
        if pag.devolucao_de_id:
            fonte = "devolucao"
        elif (pag.origem or "") == "Comissão":
            fonte = "comissao"
        else:
            continue
        vistos.add(pag.id)
        achados.append((fonte, pag))
    return achados


def _recusar_estorno_com_abatimento(env, mov) -> None:
    """G1 (parecer do Contador, §10.1): estornar um documento cujas parcelas têm baixa viva de devolução ou de fatura de
    comissão deixaria saldo no Razão da conta do parceiro sem título no card. A devolução e a fatura de comissão se
    estornam pelo próprio documento."""
    fontes = _abatimentos_em_vigor(env, mov)
    if not fontes:
        return
    partes = []
    for fonte, doc in fontes:
        nome = doc.nome or doc.ref or str(doc.id)
        partes.append(f"a devolução {nome}" if fonte == "devolucao" else f"a fatura de comissão {nome}")
    raise FaturaErro("Este documento tem abatimento em vigor. Estorne antes " + " e ".join(partes) + ".")


def _pagamentos_da_fatura(env, mov) -> list:
    """Pagamentos ainda válidos que baixaram parcelas desta fatura."""
    parcelas = list(env["fin.parcela"].search(Filter.eq("movimento_id", mov.id), limit=1000))
    if not parcelas:
        return []
    ids = [p.id for p in parcelas]
    vistos = []
    achados = []
    for baixa in env["fin.parcela_baixa"].search(Filter.and_(
            Filter.in_("parcela_id", ids), Filter.eq("estornada", False)), limit=1000):
        if baixa.pagamento_id in vistos or baixa.pagamento_id == mov.id:
            continue
        pag = env["fin.movimento"].browse([baixa.pagamento_id])
        if pag and pag.devolucao_de_id:
            continue            # abatimento de devolução: não é pagamento; desfaz-se pelo estorno da própria devolução
        if pag and (pag.origem or "") == "Comissão":
            continue            # desconto na fatura de comissão: desfaz-se pelo estorno da própria fatura de comissão
        if pag and pag.estado == "lancado" and not pag.estornado:
            vistos.append(pag.id)
            achados.append(pag)
    return achados


def _cancelar_parcelas(env, mov) -> None:
    """Fatura estornada não continua em aberto no contas a pagar ou a receber."""
    for p in env["fin.parcela"].search(Filter.and_(
            Filter.eq("movimento_id", mov.id), Filter.not_in("situacao", ["cancelada"])), limit=1000):
        p.write({"situacao": "cancelada"})


# Guarda do MCP (parecer do Fiscal, CA-F2): dentro de uma chamada MCP nenhum caminho cancela documento fiscal.
# Ligada pelo mooduo_mcp em toda ferramenta; a tela não muda de comportamento.
SEM_EFEITO_FISCAL: contextvars.ContextVar[bool] = contextvars.ContextVar("mooduo_sem_efeito_fiscal", default=False)
SITUACOES_FISCAIS_ENCERRADAS = ("cancelada", "inutilizada")
ORIENTACAO_FISCAL = (
    "Há documento fiscal ligado ({docs}). Pelo MCP não se cancela nem se estorna: faça pela tela fiscal. "
    "Prazos informados pelo Fiscal: NFC-e, 30 min da autorização e só se a mercadoria não saiu; NF-e, 24 h "
    "(depois só extemporâneo, a critério da UF). Se a mercadoria saiu, o caminho é a devolução na data do fato, "
    "não o cancelamento nem o estorno. Problema só na nota: pendência fiscal, venda mantida.")


def documentos_fiscais_ligados(env, *, movimentos=(), pedido=None) -> list[str]:
    """Documentos fiscais vivos (fora de cancelada/inutilizada) ligados pela fatura, pelo pedido ou pela venda do PDV,
    além de item na fila da contingência e pendência fiscal do PDV. Devolve descrições curtas (sem XML nem CPF)."""
    conn = env.conn
    movs = [str(m) for m in movimentos]
    origens: list[tuple[str, str]] = [("fin.movimento", m) for m in movs]
    if pedido is not None:
        origens.append((pedido._name, str(pedido.id)))
        campo = "venda_id" if pedido._name == "venda.pedido" else "compra_id"
        for (mid,) in conn.execute(f"SELECT id FROM fin_movimento WHERE {campo} = %s", (pedido.id,)).fetchall():
            movs.append(str(mid))
            origens.append(("fin.movimento", str(mid)))
    else:
        for (vid, cid) in conn.execute("SELECT venda_id, compra_id FROM fin_movimento WHERE id = ANY(%s::uuid[])",
                                       (movs,)).fetchall():
            if vid:
                origens.append(("venda.pedido", str(vid)))
            if cid:
                origens.append(("compra.pedido", str(cid)))
    achados: list[str] = []
    if movs and conn.execute("SELECT to_regclass('pos_venda') IS NOT NULL").fetchone()[0]:
        tem_pend = conn.execute("""SELECT 1 FROM information_schema.columns
                                   WHERE table_name='pos_venda' AND column_name='pendencia_fiscal'""").fetchone()
        for row in conn.execute("SELECT id, " + ("pendencia_fiscal" if tem_pend else "NULL") +
                                " FROM pos_venda WHERE movimento_id = ANY(%s::uuid[])", (movs,)).fetchall():
            origens.append(("pos.venda", str(row[0])))
            if row[1]:
                achados.append("venda do PDV com pendência fiscal")
    if conn.execute("SELECT to_regclass('rest_comanda') IS NOT NULL").fetchone()[0]:
        vendas = [o[1] for o in origens if o[0] == "venda.pedido"]
        for (cid,) in conn.execute("""SELECT id FROM rest_comanda WHERE movimento_id = ANY(%s::uuid[])
                                      OR venda_id = ANY(%s::uuid[])""", (movs, vendas)).fetchall():
            origens.append(("rest.comanda", str(cid)))
    if not origens or not conn.execute("SELECT to_regclass('fiscal_emitido') IS NOT NULL").fetchone()[0]:
        return achados
    docs = conn.execute("""SELECT e.id, e.documento, e.serie, e.numero, e.situacao FROM fiscal_emitido e
        WHERE (e.origem_modelo, e.origem_id::text) IN (SELECT * FROM unnest(%s::text[], %s::text[]))
          AND e.situacao <> ALL(%s)""",
        ([o[0] for o in origens], [o[1] for o in origens], list(SITUACOES_FISCAIS_ENCERRADAS))).fetchall()
    achados += [f"{d[1]} {d[2] or ''}/{d[3] or ''} {d[4]}".strip() for d in docs]
    if conn.execute("SELECT to_regclass('fiscal_fila_nfce') IS NOT NULL").fetchone()[0]:
        ids = [str(d[0]) for d in docs]
        if conn.execute("""SELECT 1 FROM fiscal_fila_nfce f JOIN fiscal_emitido e ON e.id = f.emitido_id
                WHERE (e.origem_modelo, e.origem_id::text) IN (SELECT * FROM unnest(%s::text[], %s::text[]))
                   OR f.emitido_id = ANY(%s::uuid[]) LIMIT 1""",
                        ([o[0] for o in origens], [o[1] for o in origens], ids)).fetchone():
            achados.append("NFC-e na fila de contingência")
    return achados


def recusar_se_fiscal(env, *, movimentos=(), pedido=None) -> None:
    docs = documentos_fiscais_ligados(env, movimentos=movimentos, pedido=pedido)
    if docs:
        raise FaturaErro(ORIENTACAO_FISCAL.format(docs="; ".join(docs[:5])))


def _cancelar_notas_fiscais(env, mov, texto: str) -> None:
    """NF-e/NFC-e ligada à fatura: autorizada cancela na SEFAZ; contingência é baixada para não ser autorizada depois.
    NFS-e autorizada: o estorno para e pede o cancelamento da NFS-e antes (com motivo, pela tela da nota)."""
    if SEM_EFEITO_FISCAL.get():
        recusar_se_fiscal(env, movimentos=[mov.id])     # pelo MCP: recusa e nunca chama cancelar_documento
        return
    if "fiscal.emitido" not in env:
        return
    docs = list(env["fiscal.emitido"].search(Filter.and_(
        Filter.eq("origem_modelo", "fin.movimento"), Filter.eq("origem_id", str(mov.id)),
        Filter.in_("situacao", ["autorizada", "contingencia"])), limit=10))
    if not docs:
        return
    nfse = [d for d in docs if d.documento == "nfse_nacional" and d.situacao == "autorizada"]
    if nfse:
        # A NFS-e pede motivo (1, 2 ou 9) e é irreversível: cancela-se pela tela da nota, não de carona no estorno.
        d = nfse[0]
        raise FaturaErro(f"Esta fatura tem a NFS-e {d.serie or 1}/{d.numero or ''} autorizada. Cancele a NFS-e antes de "
                         "estornar: abra a nota (Ver NFS-e) e use Cancelar NFS-e. Depois estorne de novo.")
    from mooduo.addons.mooduo_fiscal_br import servico as fiscal
    from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroFiscal

    for doc in docs:
        try:
            fiscal.cancelar_documento(env, doc, texto, permitir_producao=fiscal.ambiente_configurado(env) == 1)
        except ErroFiscal as exc:
            raise FaturaErro(str(exc)) from None


def cancelar(env, mov, justificativa: str | None = None):
    mov = env["fin.movimento"].browse([mov.id])
    if not mov or mov.estado != "rascunho":
        raise FaturaErro("Só um rascunho pode ser cancelado. Lançamento confirmado se estorna.")
    _recusar_rascunho_antigo_a_conferir(_rascunho_antigo(env, mov))     # E2: antes de cancelar notas ou mudar o estado
    texto = _texto_justificativa(env, justificativa)
    _cancelar_notas_fiscais(env, mov, texto)
    vals = {"estado": "cancelado"}
    if texto:
        atual = (mov.narracao or "").strip()
        vals["narracao"] = f"{atual}\nCancelamento: {texto}".strip() if atual else f"Cancelamento: {texto}"
    _reabrir_debitos_de_comissao(env, mov, rascunho=True)
    mov.write(vals)
    _anotar_justificativa(env, mov, "cancelar", texto)
    return mov


def _sinalizar_pagamentos_sem_baixa(env, mov) -> str:
    """Recebimento ou pagamento em vigor da fatura sem ``fin.parcela_baixa`` (antigo, do PDV ou do extrato): o estorno
    não o acha nem o estorna. Não gera lançamento (a correção depende da decisão do Contador e do Italo, D4): só avisa
    no log e devolve o texto que vai na narração do documento de estorno."""
    from .conciliacao_card_razao import aviso_pagamentos_sem_baixa, pagamentos_sem_baixa

    pags = pagamentos_sem_baixa(env, mov)
    if not pags:
        return ""
    import logging

    logging.getLogger(__name__).warning("estorno de %s: pagamento sem baixa não estornado: %s", mov.nome,
                                        ", ".join(p.nome or str(p.id) for p in pags))
    return "\n" + aviso_pagamentos_sem_baixa(pags)


def estornar_movimento(env, mov, justificativa: str | None = None):
    """Rascunho é cancelado. Lançado ganha um documento invertido e fica marcado como estornado.

    Estornar um pagamento devolve o valor à parcela (a fatura volta a ficar em aberto).
    Estornar uma fatura já paga estorna antes cada pagamento que a baixou.
    """
    mov = env["fin.movimento"].browse([mov.id])
    if not mov or mov.estado == "cancelado" or mov.estornado:
        return None
    texto = _texto_justificativa(env, justificativa)
    if mov.estado != "rascunho":
        _recusar_estorno_com_abatimento(env, mov)   # G1: antes de mexer em nota fiscal, pagamento ou parcela
    else:
        _recusar_rascunho_antigo_a_conferir(_rascunho_antigo(env, mov))   # A1: antes de cancelar nota ou mudar estado
    _cancelar_notas_fiscais(env, mov, texto)
    if mov.estado == "rascunho":
        vals = {"estado": "cancelado"}
        if texto:
            atual = (mov.narracao or "").strip()
            vals["narracao"] = f"{atual}\nCancelamento: {texto}".strip() if atual else f"Cancelamento: {texto}"
        _reabrir_debitos_de_comissao(env, mov, rascunho=True)
        mov.write(vals)
        _anotar_justificativa(env, mov, "cancelar", texto)
        return None
    for pag in _pagamentos_da_fatura(env, mov):
        estornar_movimento(env, pag, justificativa=texto or None)
    _reabrir_baixas(env, mov)
    linhas = []
    for ln in _linhas(env, mov):
        if (ln.tipo_linha or "") in ("secao", "nota"):
            continue
        if not (_dinheiro(ln.debito) or _dinheiro(ln.credito)):
            continue
        linhas.append({
            "conta_id": ln.conta_id, "parceiro_id": ln.parceiro_id, "produto_id": ln.produto_id,
            "nome": f"Estorno {ln.nome or ''}".strip(), "quantidade": ln.quantidade,
            "debito": _dinheiro(ln.credito), "credito": _dinheiro(ln.debito),
            "tipo_linha": "lancamento", "sequencia": ln.sequencia or 10,
        })
    if not linhas:
        raise FaturaErro("Não há partidas para estornar.")
    nota = f"Estorno de {mov.nome}" + (f"\n{texto}" if texto else "") + _sinalizar_pagamentos_sem_baixa(env, mov)
    rev = env["fin.movimento"].create({
        "tipo": ESTORNO.get(mov.tipo, "lancamento"), "parceiro_id": mov.parceiro_id,
        "diario_id": mov.diario_id, "data": _hoje(env), "ref": mov.nome, "origem": mov.nome,
        "venda_id": mov.venda_id, "compra_id": mov.compra_id, "estorno_de": mov.id,
        "narracao": nota,
    })
    rev.write({"linha_ids": [("create", ln) for ln in linhas]})
    lancar(env, rev)
    _cancelar_parcelas(env, rev)                   # o documento de estorno não é título (R1)
    _cancelar_parcelas(env, mov)                   # nem o estornado, fatura ou lançamento com título (guia, ST/IPI, débito)
    _reabrir_debitos_de_comissao(env, mov)
    mov.write({"estornado": True})
    _anotar_justificativa(env, mov, "estornar", texto)
    if texto:
        from mooduo.addons.mooduo_settings.justificativa import registrar_justificativa

        registrar_justificativa(env, modelo="fin.movimento", registro_id=rev.id, acao="estornar", texto=texto)
    return env["fin.movimento"].browse([rev.id])


# --------------------------------------------------------------------------- pedidos
def _conferir_itens(itens) -> None:
    if not itens:
        raise FaturaErro("Inclua pelo menos um item.")
    for it in itens:
        if not it.produto_id and not (it.descricao or "").strip():
            raise FaturaErro("Cada item precisa de produto ou descrição.")
        if _d(it.quantidade) <= 0:
            raise FaturaErro("A quantidade do item tem de ser maior que zero.")
        if _subtotal(it.quantidade, it.preco_unitario, it.desconto) < 0:
            raise FaturaErro("O total do item não pode ser negativo.")


def confirmar_venda(env, pedido):
    pedido = env["venda.pedido"].browse([pedido.id])
    env = _na_empresa(env, pedido.company_id if pedido else None)
    if not pedido or pedido.estado != "rascunho":
        raise FaturaErro("Só um pedido em rascunho pode ser confirmado.")
    if not pedido.parceiro_id:
        raise FaturaErro("Informe o cliente.")
    cliente = env["core.parceiro"].browse([pedido.parceiro_id])
    if cliente and getattr(cliente, "solicitar_autorizacao_venda", False):
        raise FaturaErro("Este cliente está bloqueado (pede autorização para vender). Libere o cadastro dele antes de confirmar.")
    itens = list(env["venda.item"].search(Filter.eq("pedido_id", pedido.id), order="sequencia"))
    _conferir_itens(itens)
    data = pedido.data or _hoje(env)
    pedido.write({"estado": "confirmado", "data": data, "nome": pedido.nome or _proximo(env, "venda.pedido", "PED", data)})
    ped = env["venda.pedido"].browse([pedido.id])
    _analitica_do_pedido(env, ped, itens)      # rastreio: a conta analítica nasce com o pedido
    gerar_carrinho(env, ped)
    faturar_venda(env, ped)                    # a venda confirmada já nasce com a fatura em rascunho
    return env["venda.pedido"].browse([pedido.id])


def _maior_analitica(env) -> int:
    """Maior número ET já usado pela empresa (ponto de partida quando a sequência ainda não existe)."""
    maior = 0
    for r in env["fin.analitica"].search(Filter.eq("company_id", _empresa(env)), limit=5000):
        nome = r.nome or ""
        if nome.startswith("ET") and nome[2:8].isdigit():
            maior = max(maior, int(nome[2:8]))
    return maior


def _proximo_analitica(env) -> str:
    """ET000001, ET000002… pela sequência configurada (Configurações › Sequências)."""
    if "settings.sequencia" in env:
        from ..mooduo_settings import sequencia as seq

        return seq.proximo(env, "fin.analitica", None, inicio=lambda: _maior_analitica(env) + 1)
    return f"ET{_maior_analitica(env) + 1:06d}"


def _analitica_do_pedido(env, pedido, itens=()):
    """Conta analítica automática do pedido: nasce na confirmação, vai para cada item e herda a fatura.

    Nome: "ET000001 - nome da cliente"."""
    an = pedido.analitica_id
    if not an:
        cliente = env["core.parceiro"].browse([pedido.parceiro_id]).nome if pedido.parceiro_id else ""
        numero = _proximo_analitica(env)
        nome = f"{numero} - {cliente}" if cliente else numero
        an = env["fin.analitica"].create({"nome": nome, "venda_id": pedido.id}).id
        pedido.write({"analitica_id": an})
    for it in itens:
        if not it.analitica_id:
            it.write({"analitica_id": an})
    return an


def faturar_venda(env, pedido):
    pedido = env["venda.pedido"].browse([pedido.id])
    env = _na_empresa(env, pedido.company_id if pedido else None)
    if not pedido or pedido.estado not in ("confirmado", "faturado"):
        raise FaturaErro("Confirme o pedido antes de faturar.")
    if not pedido.analitica_id:                  # pedido antigo, sem conta: ganha a conta antes de qualquer fatura
        _analitica_do_pedido(env, pedido, env["venda.item"].search(Filter.eq("pedido_id", pedido.id)))
        pedido = env["venda.pedido"].browse([pedido.id])
    aberta = _fatura_aberta(env, "venda_id", pedido.id)
    if aberta:
        return aberta
    itens = list(env["venda.item"].search(Filter.eq("pedido_id", pedido.id), order="sequencia"))
    _conferir_itens(itens)
    aid = _analitica_do_pedido(env, pedido, itens)
    linhas = []
    total = ZERO
    # Cupom do fechamento: entra como desconto efetivo adicional das linhas
    # (percentual equivalente sobre a base já descontada), para o total da
    # fatura bater com o total do pedido sem linha negativa.
    cupom_valor = _d(getattr(pedido, "cupom_desconto_valor", None))
    base_liquida = sum((_subtotal(it.quantidade, it.preco_unitario,
                                   _desconto_efetivo(it.desconto, pedido.desconto_percentual))
                        for it in itens), ZERO)
    cupom_pct = (min(cupom_valor, base_liquida) / base_liquida * Decimal("100")
                 if cupom_valor > 0 and base_liquida > 0 else ZERO)
    for it in itens:
        desc = _desconto_efetivo(it.desconto, pedido.desconto_percentual)
        if cupom_pct > 0:
            desc = _desconto_efetivo(desc, cupom_pct)
        sub = _subtotal(it.quantidade, it.preco_unitario, desc)
        total += sub
        linhas.append({
            "sequencia": it.sequencia or 10, "tipo_linha": "produto", "produto_id": it.produto_id,
            "conta_id": it.conta_id, "nome": it.descricao or None, "quantidade": it.quantidade,
            "preco_unitario": it.preco_unitario, "desconto": desc, "venda_item_id": it.id,
            "analitica_id": it.analitica_id or aid,
        })
    frete = _d(getattr(pedido, "frete_valor", None))
    if frete > 0:
        # O frete escolhido compõe a compra: linha própria na fatura, para o total bater com o pedido.
        rotulo = "Frete"
        if getattr(pedido, "frete_servico", None):
            rotulo = f"Frete — {pedido.frete_servico}"
        linhas.append({
            "sequencia": 900, "tipo_linha": "produto", "produto_id": None, "conta_id": None,
            "nome": rotulo, "quantidade": 1, "preco_unitario": frete, "desconto": 0,
            "venda_item_id": None, "analitica_id": aid,
        })
        total += frete
    mov = env["fin.movimento"].create({
        "tipo": "venda", "parceiro_id": pedido.parceiro_id, "data": pedido.data or _hoje(env),
        "ref": pedido.ref, "origem": pedido.nome, "venda_id": pedido.id, "valor_total": total, "analitica_id": aid,
        "desconto_percentual": pedido.desconto_percentual or 0,
        "vendedor_id": pedido.vendedor_id, "comissao_percentual": pedido.comissao_percentual or 0,
        "forma_pagamento_id": pedido.forma_pagamento_id,
    })
    mov.write({"linha_ids": [("create", ln) for ln in linhas]})
    mov = env["fin.movimento"].browse([mov.id])
    _gerar_parcelas(env, mov, pedido)
    return env["fin.movimento"].browse([mov.id])


def confirmar_compra(env, pedido, *, gerar_fatura=True):
    pedido = env["compra.pedido"].browse([pedido.id])
    env = _na_empresa(env, pedido.company_id if pedido else None)
    if not pedido:
        raise FaturaErro("Pedido não encontrado.")
    if pedido.estado == "confirmado":
        return faturar_compra(env, pedido) if gerar_fatura else None
    if pedido.estado != "rascunho":
        raise FaturaErro("Só um pedido em rascunho pode ser confirmado.")
    if not pedido.parceiro_id:
        raise FaturaErro("Informe o fornecedor.")
    itens = list(env["compra.item"].search(Filter.eq("pedido_id", pedido.id), order="sequencia"))
    _conferir_itens(itens)
    data = pedido.data or _hoje(env)
    pedido.write({"estado": "confirmado", "data": data,
                  "nome": pedido.nome or _proximo(env, "compra.pedido", "COM", data)})
    gerar_carrinho(env, env["compra.pedido"].browse([pedido.id]))
    if gerar_fatura:
        return faturar_compra(env, env["compra.pedido"].browse([pedido.id]))
    return None


def pedido_do_pdv(env, pedido) -> bool:
    """Venda nascida no PDV ou no restaurante: o cancelamento é sempre humano, pelo fluxo do PDV (§5.2)."""
    if pedido._name != "venda.pedido":
        return False
    conn = env.conn
    if conn.execute("""SELECT 1 FROM fin_movimento WHERE venda_id = %s AND (origem ILIKE 'PDV%%') LIMIT 1""",
                    (pedido.id,)).fetchone():
        return True
    for tabela in ("pos_venda", "rest_comanda"):
        if not conn.execute("SELECT to_regclass(%s) IS NOT NULL", (tabela,)).fetchone()[0]:
            continue
        coluna = "venda_id" if tabela == "rest_comanda" else "movimento_id"
        sql_ = (f"SELECT 1 FROM {tabela} WHERE venda_id = %s LIMIT 1" if coluna == "venda_id" else
                f"SELECT 1 FROM {tabela} t JOIN fin_movimento m ON m.id = t.movimento_id WHERE m.venda_id = %s LIMIT 1")
        if conn.execute(sql_, (pedido.id,)).fetchone():
            return True
    return False


def situacao_cancelamento(env, pedido) -> dict:
    """Diagnóstico da Seção A (plano do Arquiteto): o que o cancelamento faria e o que impede. Não grava nada."""
    model = pedido._name
    p = env[model].browse([pedido.id])
    venda = model == "venda.pedido"
    campo = "venda_id" if venda else "compra_id"
    faturas = list(env["fin.movimento"].search(Filter.and_(
        Filter.eq(campo, p.id), Filter.is_null("estorno_de"), Filter.not_in("estado", ["cancelado"])), limit=50))
    carrinhos = list(env["ped.carrinho"].search(Filter.and_(
        Filter.eq(campo, p.id), Filter.not_in("estado", ["cancelado"])), limit=20))
    entregue = any(_d(it.quantidade_feita) > 0 for car in carrinhos
                   for it in env["ped.carrinho_item"].search(Filter.eq("carrinho_id", car.id), limit=2000))
    pagas = []
    for f in faturas:
        parcelas = [x.id for x in env["fin.parcela"].search(Filter.eq("movimento_id", f.id), limit=500)]
        if parcelas and env["fin.parcela_baixa"].search(Filter.and_(
                Filter.in_("parcela_id", parcelas), Filter.eq("estornada", False)), limit=1):
            pagas.append(f.nome or str(f.id))
    impedimentos = []
    if venda and pedido_do_pdv(env, p):
        impedimentos.append("venda do PDV: o cancelamento é sempre pelo PDV")
    if p.estado == "faturado":
        impedimentos.append("pedido faturado: não se cancela (estorno da fatura ou devolução)")
    if not venda and getattr(p, "nota_entrada_id", None) and p.estado != "rascunho":
        impedimentos.append("compra nascida de NF-e de entrada: desfaça pela entrada")
    if any(f.estado != "rascunho" for f in faturas):
        impedimentos.append("há fatura lançada")
    if entregue:
        impedimentos.append("há entrega ou recebimento registrado no carrinho")
    if pagas:
        impedimentos.append("há pagamento na fatura")
    fiscais = documentos_fiscais_ligados(env, movimentos=[f.id for f in faturas], pedido=p)
    return {"estado": p.estado, "faturas": [f.nome or str(f.id) for f in faturas],
            "carrinhos": [getattr(c, "nome", None) or str(c.id) for c in carrinhos], "documentos_fiscais": fiscais,
            "pagamentos": pagas, "impedimentos": impedimentos + (["há documento fiscal ligado"] if fiscais else [])}


def cancelar_pedido(env, pedido, justificativa: str | None = None, *, permitir_confirmado: bool = False):
    """Serviço único de cancelamento de pedido de venda ou de compra (Seção A do plano do Arquiteto; D6).

    - rascunho: só a situação e a justificativa;
    - confirmado com fatura em rascunho, nada entregue, nada pago e sem documento fiscal: cancela a fatura em
      rascunho e o carrinho na mesma transação, só com ``permitir_confirmado`` (tela ou proposta aprovada);
    - faturado, venda do PDV, compra da NF-e de entrada, entrega, pagamento ou documento fiscal: recusa;
    - cancelado: idempotente.
    A situação nunca é gravada por fora deste serviço.
    """
    model = pedido._name
    if model not in ("venda.pedido", "compra.pedido"):
        raise FaturaErro("Só pedido de venda ou de compra.")
    p = env[model].browse([pedido.id])
    if not p:
        raise FaturaErro("Pedido não encontrado.")
    env = _na_empresa(env, p.company_id)
    if p.estado == "cancelado":
        return p
    diag = situacao_cancelamento(env, p)
    if diag["documentos_fiscais"]:
        raise FaturaErro(ORIENTACAO_FISCAL.format(docs="; ".join(diag["documentos_fiscais"][:5])))
    if diag["impedimentos"]:
        raise FaturaErro("Não dá para cancelar: " + "; ".join(diag["impedimentos"]) + ".")
    if p.estado == "confirmado" and not permitir_confirmado:
        raise FaturaErro("Pedido confirmado: o cancelamento precisa de confirmação humana.")
    texto = _texto_justificativa(env, justificativa)
    if p.estado == "confirmado":
        campo = "venda_id" if model == "venda.pedido" else "compra_id"
        for f in env["fin.movimento"].search(Filter.and_(
                Filter.eq(campo, p.id), Filter.is_null("estorno_de"), Filter.eq("estado", "rascunho")), limit=50):
            cancelar(env, f, texto or None)
        for car in env["ped.carrinho"].search(Filter.and_(
                Filter.eq(campo, p.id), Filter.not_in("estado", ["cancelado"])), limit=20):
            cancelar_carrinho(env, car)
    elif p.estado != "rascunho":
        raise FaturaErro("Situação do pedido não permite cancelar.")
    p.write({"estado": "cancelado"})
    if texto:
        from mooduo.addons.mooduo_settings.justificativa import registrar_justificativa

        registrar_justificativa(env, modelo=model, registro_id=p.id, acao="cancelar", texto=texto)
    return env[model].browse([p.id])


def faturar_compra(env, pedido):
    pedido = env["compra.pedido"].browse([pedido.id])
    env = _na_empresa(env, pedido.company_id if pedido else None)
    if not pedido or pedido.estado not in ("confirmado", "faturado"):
        raise FaturaErro("Confirme o pedido antes de faturar.")
    aberta = _fatura_aberta(env, "compra_id", pedido.id)
    if aberta:
        return aberta
    if pedido.nota_entrada_id:
        return _fatura_da_nota(env, pedido)
    itens = list(env["compra.item"].search(Filter.eq("pedido_id", pedido.id), order="sequencia"))
    _conferir_itens(itens)
    total = sum((_subtotal(it.quantidade, it.preco_unitario, _desconto_efetivo(it.desconto, pedido.desconto_percentual)) for it in itens), ZERO)
    mov = env["fin.movimento"].create({
        "tipo": "compra", "parceiro_id": pedido.parceiro_id, "data": pedido.data or _hoje(env),
        "ref": pedido.ref, "origem": pedido.nome, "compra_id": pedido.id, "valor_total": total,
        "comprador_id": pedido.comprador_id, "comissao_percentual": pedido.comissao_percentual or 0,
    })
    mov.write({"linha_ids": [("create", {
        "sequencia": it.sequencia or 10, "tipo_linha": "produto", "produto_id": it.produto_id,
        "conta_id": it.conta_id, "nome": it.descricao or None, "quantidade": it.quantidade,
        "preco_unitario": it.preco_unitario, "desconto": _desconto_efetivo(it.desconto, pedido.desconto_percentual), "compra_item_id": it.id,
    }) for it in itens]})
    mov = env["fin.movimento"].browse([mov.id])
    _gerar_parcelas(env, mov, pedido)
    return env["fin.movimento"].browse([mov.id])


def _valor_item(it) -> Decimal:
    imp = it.impostos or {}
    ipi = st = ZERO
    if isinstance(imp, dict):
        bloco = imp.get("ipi") or {}
        if isinstance(bloco, dict):
            ipi = _d(bloco.get("valor"))
        icms = imp.get("icms") or {}
        if isinstance(icms, dict):
            st = _d(icms.get("st_valor"))                # ICMS ST que veio na nota: faz parte do valor da mercadoria
    return _dinheiro(_d(it.valor_total) - _d(it.desconto) + _d(it.frete_rateado) + _d(it.outras_rateado) + ipi + st)


def _valores_nota(env, nota):
    brutos = []
    for it in env["entrada.item"].search(Filter.eq("nota_id", nota.id), order="n"):
        total = _valor_item(it)
        if total > 0:
            brutos.append((it, total))
    if not brutos:
        raise FaturaErro("A nota não tem valor para faturar.")
    dups = []
    for dup in nota.duplicatas or []:
        valor = _dinheiro(dup.get("valor"))
        if valor > 0:
            dups.append((dup, valor))
    alvo = sum((v for _, v in dups), ZERO) if dups else sum((v for _, v in brutos), ZERO)
    soma = sum((v for _, v in brutos), ZERO)
    if soma != alvo:
        it, valor = brutos[-1]
        novo = valor + (alvo - soma)
        if novo <= 0:
            raise FaturaErro("O total dos itens não fecha com as duplicatas da nota.")
        brutos[-1] = (it, novo)
    return brutos, dups, alvo


def _preco(qtd: Decimal, total: Decimal) -> tuple[Decimal, Decimal]:
    if qtd <= 0:
        return Decimal("1"), total
    preco = (total / qtd).quantize(PRECO, ROUND_HALF_UP)
    if (qtd * preco).quantize(CENT, ROUND_HALF_UP) == total:
        return qtd, preco
    return Decimal("1"), total


def _fiscal_da_linha(it) -> dict:
    """Tudo o que o SPED vai precisar do item, gravado na linha da fatura."""
    imp = it.impostos if isinstance(it.impostos, dict) else {}
    icms = imp.get("icms") or {}
    return {
        "ncm": it.ncm, "cest": it.cest, "grupo_tributacao_id": it.grupo_tributacao_id, "cfop": it.cfop_entrada,
        "cst_icms": icms.get("cst") or None, "icms_base": _d(icms.get("base")), "icms_aliquota": _d(icms.get("aliquota")),
        "icms_valor": _d(icms.get("valor")), "icms_st_valor": _d(icms.get("st_valor")),
        "ipi_valor": _d((imp.get("ipi") or {}).get("valor")), "pis_valor": _d((imp.get("pis") or {}).get("valor")),
        "cofins_valor": _d((imp.get("cofins") or {}).get("valor")), "icms_credito": _d(it.icms_credito),
        "pis_credito": _d(it.pis_credito), "cofins_credito": _d(it.cofins_credito), "icms_apurado": _d(it.icms_apurado), "custo_adicional": _d(it.custo_adicional), "apuracao": it.apuracao,
    }


def _partidas_fiscais(env, it, conta_item) -> list[dict]:
    """Lançamentos de ICMS do item (o valor da mercadoria já está no débito do estoque):

    * crédito aproveitado: débito em ICMS a recuperar, crédito no estoque (o custo cai);
    * ICMS ST ou DIFAL apurado: débito no estoque (o custo sobe), crédito na provisão;
    * antecipação (AT): débito em ICMS a recuperar, crédito na provisão de AT."""
    out = []
    seq = 8000 + (it.n or 1) * 10
    nome = it.descricao or ""

    def par(conta_d, conta_c, valor, rotulo, k):
        out.append({"sequencia": seq + k, "tipo_linha": "imposto", "conta_id": conta_d.id, "nome": f"{rotulo} — {nome}",
                    "debito": valor, "credito": ZERO})
        out.append({"sequencia": seq + k + 1, "tipo_linha": "imposto", "conta_id": conta_c.id, "nome": f"{rotulo} — {nome}",
                    "debito": ZERO, "credito": valor})

    cred = _dinheiro(it.icms_credito)
    if cred > 0:
        par(conta(env, "icms_recuperar"), conta_item, cred, "Crédito de ICMS", 0)
    credito_pis_cofins = regras.tem_credito_pis_cofins(env)     # Lucro Presumido é cumulativo: sem crédito de PIS/COFINS
    pis = _dinheiro(it.pis_credito) if credito_pis_cofins else ZERO
    if pis > 0:
        par(conta(env, "pis_recuperar"), conta_item, pis, "Crédito de PIS", 4)
    cofins = _dinheiro(it.cofins_credito) if credito_pis_cofins else ZERO
    if cofins > 0:
        par(conta(env, "cofins_recuperar"), conta_item, cofins, "Crédito de COFINS", 6)
    apurado = _dinheiro(it.icms_apurado)
    if apurado > 0:
        if it.apuracao == "antecipacao":
            # Simples Nacional não tem crédito de ICMS: a antecipação é custo da mercadoria, não ativo a recuperar
            debito_at = conta_item if regras.classe_regime(env) == "simples" else conta(env, "icms_recuperar")
            par(debito_at, conta(env, "prov_icms_at"), apurado, "Antecipação de ICMS (AT)", 2)
        elif it.apuracao == "difal":
            par(conta_item, conta(env, "prov_icms_difal"), apurado, "Diferencial de alíquota", 2)
        else:
            par(conta_item, conta(env, "prov_icms_st"), apurado, "ICMS ST apurado", 2)
    return out


def _fatura_da_nota(env, pedido):
    nota = env["entrada.nota"].browse([pedido.nota_entrada_id])
    if not nota:
        raise FaturaErro("A nota de entrada desta compra não está mais disponível.")
    brutos, dups, alvo = _valores_nota(env, nota)
    pagar = conta_do_parceiro(env, pedido.parceiro_id, "pagar")
    linhas = []
    for it, total in brutos:
        qtd, preco = _preco(_d(it.qtd_comprada), total)
        conta_item = conta_do_item(env, "compra", it.produto_id)
        linhas.append({
            "sequencia": (it.n or 1) * 10, "tipo_linha": "produto", "produto_id": it.produto_id,
            "conta_id": conta_item.id,
            "nome": it.descricao, "quantidade": qtd, "preco_unitario": preco,
            "debito": total, "credito": ZERO, **_fiscal_da_linha(it),
        })
        linhas.extend(_partidas_fiscais(env, it, conta_item))
    if dups:
        for i, (dup, valor) in enumerate(dups, start=1):
            linhas.append({
                "sequencia": 9000 + i, "tipo_linha": "contrapartida", "conta_id": pagar.id,
                "parceiro_id": pedido.parceiro_id, "nome": f"Duplicata {dup.get('numero') or i}",
                "credito": valor, "debito": ZERO, "vencimento": _data(dup.get("vencimento")),
            })
    else:
        linhas.append({
            "sequencia": 9000, "tipo_linha": "contrapartida", "conta_id": pagar.id,
            "parceiro_id": pedido.parceiro_id, "nome": pagar.nome, "credito": alvo, "debito": ZERO,
            "vencimento": _data(nota.data_entrega) or _data(nota.emissao),
        })
    mov = env["fin.movimento"].create({
        "tipo": "compra", "parceiro_id": pedido.parceiro_id,
        "data": _data(nota.emissao) or pedido.data or _hoje(env),
        "data_vencimento": _data((nota.duplicatas or [{}])[0].get("vencimento")) or _data(nota.data_entrega),
        "ref": nota.numero, "origem": pedido.nome, "compra_id": pedido.id, "valor_total": alvo,
        "forma_pagamento_id": pedido.forma_pagamento_id,
    })
    mov.write({"linha_ids": [("create", ln) for ln in linhas]})
    mov = env["fin.movimento"].browse([mov.id])
    _parcelas_da_nota(env, mov, nota, pedido.forma_pagamento_id)
    return env["fin.movimento"].browse([mov.id])


def _forma_da_nota(env, nota):
    """Forma de pagamento da empresa que corresponde ao tPag da NF-e. Cria as formas padrão se faltarem."""
    if "pgto.forma" not in env:
        return None
    codigo = ""
    for pag in nota.pagamentos or []:
        bruto = str((pag or {}).get("forma") or "").strip()
        if bruto:
            codigo = bruto.zfill(2) if bruto.isdigit() else bruto
            break
    if not codigo:
        return None
    from mooduo.addons.mooduo_settings.pagamento import CODIGO_NFE, garantir_padroes

    tipo = next((nome for nome, tpag in CODIGO_NFE.items() if tpag == codigo), None)
    if not tipo:
        return None
    garantir_padroes(env)
    achou = _um(env["pgto.forma"].search(Filter.and_(
        Filter.eq("tipo", tipo), Filter.eq("company_id", env.company_id), Filter.eq("ativo", True)), limit=1))
    return achou.id if achou else None


def _parcelas_da_nota(env, mov, nota, forma_id) -> None:
    """Duplicatas da NF-e viram as parcelas da fatura. Sem duplicata, uma parcela no valor da nota."""
    if "fin.parcela" not in env or env["fin.parcela"].search_count(Filter.eq("movimento_id", mov.id)):
        return
    linhas = []
    for i, dup in enumerate(nota.duplicatas or [], start=1):
        valor = _dinheiro((dup or {}).get("valor"))
        if valor <= 0:
            continue
        bruto = str((dup or {}).get("numero") or "").strip()
        numero = int(bruto) if bruto.isdigit() else i
        linhas.append({"numero": numero, "vencimento": _data(dup.get("vencimento")) or mov.data_vencimento or mov.data,
                       "valor": valor})
    if not linhas:
        linhas.append({"numero": 1, "vencimento": mov.data_vencimento or mov.data, "valor": _dinheiro(mov.valor_total)})
    env["fin.parcela"].create_batch([
        {"movimento_id": mov.id, "forma_id": forma_id, "situacao": "aberta", **ln} for ln in linhas if ln["vencimento"]])


def garantir_compra(env, nota):
    """Pedido confirmado para a NF-e. Não gera a fatura: quem chama decide."""
    ped = _um(env["compra.pedido"].search(Filter.and_(
        Filter.eq("nota_entrada_id", nota.id), Filter.not_in("estado", ["cancelado"])), limit=1))
    if ped:
        return ped
    brutos, _dups, _alvo = _valores_nota(env, nota)
    ped = env["compra.pedido"].create({
        "parceiro_id": nota.fornecedor_id, "data": _data(nota.emissao) or _hoje(env),
        "ref": nota.numero, "origem": f"NF-e {nota.numero or ''}".strip(), "chave": nota.chave,
        "nota_entrada_id": nota.id, "forma_pagamento_id": _forma_da_nota(env, nota),
    })
    ped.write({"item_ids": [("create", {
        "sequencia": (it.n or 1) * 10, "produto_id": it.produto_id, "descricao": it.descricao,
        "quantidade": qtd, "preco_unitario": preco, "entrada_item_id": it.id,
    }) for it, total in brutos for qtd, preco in [_preco(_d(it.qtd_comprada), total)]]})
    confirmar_compra(env, ped, gerar_fatura=False)
    return env["compra.pedido"].browse([ped.id])


def vincular_entrada(env, nota, *, lancar_fatura: bool):
    """Gera a compra da nota e, quando a fatura não fica para depois, lança a fatura ligada a ela."""
    ped = garantir_compra(env, nota)
    mov = None
    if lancar_fatura:
        mov = faturar_compra(env, ped)
        if mov.estado == "rascunho":
            mov = lancar(env, mov)
    vals = {}
    if nota.compra_id != ped.id:
        vals["compra_id"] = ped.id
    if mov and nota.movimento_id != mov.id:
        vals["movimento_id"] = mov.id
    if vals:
        nota.write(vals)
    if mov:
        from . import vinculo_fiscal as VF
        VF.apos_vincular_entrada(env, env["entrada.nota"].browse([nota.id]), mov)
    return ped, mov


def desfazer_entrada(env, nota, justificativa: str | None = None) -> None:
    if nota.movimento_id:
        mov = env["fin.movimento"].browse([nota.movimento_id])
        if mov:
            estornar_movimento(env, mov, justificativa=justificativa)
    if nota.compra_id:
        ped = env["compra.pedido"].browse([nota.compra_id])
        if ped and ped.estado != "cancelado":
            ped.write({"estado": "cancelado"})


# --------------------------------------------------------------------------- ganchos de gravação
def _movimento_vals(model, vals, rec):
    if rec and rec.estado == "cancelado":
        raise FaturaErro("Lançamento cancelado não pode ser alterado.")
    _pos = {"estornado", "entrada_nota_id", "emitido_id", "informacao_complementar", "chave_referenciada",
            "finalidade_nfe", "frete_modalidade", "transportadora_id", "frete_veiculo_id", "frete_placa",
            "frete_uf", "frete_rntc", "vol_quantidade", "vol_especie", "vol_marca", "vol_numeracao",
            "peso_liquido", "peso_bruto"}
    if rec and rec.estado == "lancado" and set(vals) - _pos:
        raise FaturaErro("Lançamento já confirmado. Para corrigir, estorne.")
    tipo = vals.get("tipo") or (rec.tipo if rec else None) or "lancamento"
    if rec is None:
        vals.setdefault("tipo", tipo)
        vals.setdefault("estado", "rascunho")
    if "diario_id" not in vals and (rec is None or not rec.diario_id):
        vals["diario_id"] = diario(model.env, tipo).id
    if rec is None and not vals.get("data"):
        vals["data"] = _hoje(model.env)
    return vals


def _linha_vals(model, vals, rec):
    mov_id = vals.get("movimento_id") or (rec.movimento_id if rec else None)
    mov = model.env["fin.movimento"].browse([mov_id]) if mov_id else None
    if mov and mov.estado == "lancado" and set(vals) - {"comissao_fatura_id", "pagamento_id", "parcela_id"}:
        raise FaturaErro("Lançamento já confirmado. Para corrigir, estorne.")
    if mov and mov.tipo == "lancamento" and rec is None and vals.get("tipo_linha") in (None, "produto"):
        vals["tipo_linha"] = "lancamento"
    if mov and mov.estado == "rascunho" and mov.data and ("data" in vals or rec is None):
        vals["data"] = mov.data                      # em rascunho, a linha segue a data do movimento (E6)
    debito = _d(vals.get("debito", rec.debito if rec else 0))
    credito = _d(vals.get("credito", rec.credito if rec else 0))
    if debito > 0 and credito > 0:
        raise FaturaErro("A linha tem débito ou crédito, não os dois.")
    desconto = _d(vals.get("desconto", rec.desconto if rec else 0))
    if desconto > 100:
        raise FaturaErro("O desconto fica entre 0 e 100%.")
    # Limite de desconto do usuário: vale ao aplicar/aumentar na linha manual da fatura de venda.
    # Linha copiada do pedido/devolução (desconto já existia) e fatura de compra (desconto recebido) não travam.
    copia = any(vals.get(c) or (rec and getattr(rec, c, None))
                for c in ("venda_item_id", "compra_item_id", "linha_origem_id"))
    if "desconto" in vals and not copia and (not mov or mov.tipo != "compra"):
        checar_limite_desconto(model.env, desconto, anterior=_d(rec.desconto) if rec else ZERO)
    # dados comerciais e saldo da linha (a tela mostra código, subtotal, desconto e total)
    prod_id = vals.get("produto_id") or (rec.produto_id if rec else None)
    if prod_id and (vals.get("produto_id") or not (rec and rec.codigo)):
        prod = model.env["core.produto"].browse([prod_id])
        if prod:
            vals["codigo"] = getattr(prod, "gtin", None) or prod.sku
    tipo_linha = vals.get("tipo_linha") or (rec.tipo_linha if rec else "produto")
    if tipo_linha == "produto":
        sub = (_d(vals.get("quantidade", rec.quantidade if rec else 0))
               * _d(vals.get("preco_unitario", rec.preco_unitario if rec else 0))).quantize(CENT, ROUND_HALF_UP)
        vd = (sub * desconto / Decimal("100")).quantize(CENT, ROUND_HALF_UP)
        vals["subtotal"], vals["valor_desconto"], vals["total"] = sub, vd, sub - vd
    vals["saldo"] = debito - credito
    return vals


def _pedido_vals(model, vals, rec):
    if rec and rec.estado == "cancelado":
        raise FaturaErro("Pedido cancelado não pode ser alterado.")
    if (rec and rec._name == "compra.pedido" and rec.nota_entrada_id and rec.estado != "rascunho"
            and set(vals) - {"estado"}):
        raise FaturaErro("Compra gerada pela nota de entrada. O valor segue a nota.")
    # etiqueta gerencial e conta analítica não mudam valor: podem ser ajustadas mesmo depois de faturado
    if rec and set(vals) - {"estado", "analitica_id", "etiqueta_ids"} and _tem_fatura(model.env, rec):
        raise FaturaErro("Já existe fatura para este pedido. Altere a fatura.")
    if rec is None and not vals.get("data"):
        vals["data"] = _hoje(model.env)
    # Limite de desconto do usuário no desconto do pedido de venda, já somado ao desconto
    # dos itens (efetivo da linha). Só trava ao aplicar/aumentar; desconto antigo fica.
    if model._name == "venda.pedido" and "desconto_percentual" in vals:
        novo = _d(vals.get("desconto_percentual"))
        antigo = _d(rec.desconto_percentual) if rec else ZERO
        desc_itens = [ZERO]
        if rec:
            desc_itens += [_d(it.desconto) for it in
                           model.env["venda.item"].search(Filter.eq("pedido_id", rec.id), limit=5000)]
        for cmd in vals.get("item_ids") or []:
            if isinstance(cmd, (list, tuple)) and len(cmd) >= 2 and isinstance(cmd[-1], dict):
                desc_itens.append(_d(cmd[-1].get("desconto")))
        checar_limite_desconto(
            model.env, max(_desconto_efetivo(d, novo) for d in desc_itens),
            anterior=max(_desconto_efetivo(d, antigo) for d in desc_itens))
    return vals


_CAMPOS_COMERCIAIS_ITEM = {"quantidade", "preco_unitario", "desconto", "produto_id", "pedido_id",
                            "conta_id", "descricao", "sequencia"}


def _item_pedido_vals(model, vals, rec):
    # a distribuição da conta analítica não altera valor: o item pode recebê-la mesmo com o pedido faturado
    if "analitica_id" in vals and not (set(vals) & _CAMPOS_COMERCIAIS_ITEM):
        return vals
    ped_id = vals.get("pedido_id") or (rec.pedido_id if rec else None)
    if not ped_id:
        return vals
    ped = model.env[model._fields["pedido_id"].comodel].browse([ped_id])
    if ped and ped.estado in ("faturado", "cancelado"):
        raise FaturaErro("Pedido já fechado.")
    if ped and ped._name == "compra.pedido" and ped.nota_entrada_id and ped.estado != "rascunho":
        raise FaturaErro("Compra gerada pela nota de entrada. O valor segue a nota.")
    if ped and _tem_fatura(model.env, ped):
        raise FaturaErro("Já existe fatura para este pedido. Altere a fatura.")
    # Limite de desconto do usuário no item do pedido de venda (efetivo: item + pedido).
    if model._name == "venda.item" and ped and "desconto" in vals:
        cabecalho = _d(ped.desconto_percentual)
        checar_limite_desconto(
            model.env, _desconto_efetivo(vals.get("desconto"), cabecalho),
            anterior=_desconto_efetivo(rec.desconto if rec else 0, cabecalho))
    return vals


for _modelo, _gancho in (
    (Movimento, _movimento_vals), (Linha, _linha_vals), (PedidoVenda, _pedido_vals),
    (PedidoCompra, _pedido_vals), (ItemVenda, _item_pedido_vals), (ItemCompra, _item_pedido_vals),
    (Parcela, _parcela_hook),
):
    if _gancho not in _modelo._vals_hooks:
        _modelo._vals_hooks.append(_gancho)



# --------------------------------------------------------------------------- carrinho (entregas e recebimentos)
def gerar_carrinho(env, pedido):
    """Pedido confirmado: abre o carrinho que os setores usam para controlar a entrega (venda) ou o recebimento (compra).

    A compra que nasce da entrada de NF-e já chegou, então não precisa de carrinho. Devolve o carrinho ou None."""
    env = _na_empresa(env, pedido.company_id)
    venda = pedido._name == "venda.pedido"
    campo, tipo = ("venda_id", "entrega") if venda else ("compra_id", "recebimento")
    if not venda and getattr(pedido, "nota_entrada_id", None):
        return None
    achado = _um(env["ped.carrinho"].search(Filter.eq(campo, pedido.id), limit=1))
    if achado:
        return achado
    itens = list(env["venda.item" if venda else "compra.item"].search(Filter.eq("pedido_id", pedido.id), order="sequencia"))
    if not itens:
        return None
    data = pedido.data or _hoje(env)
    car = env["ped.carrinho"].create({
        "nome": _proximo(env, "ped.carrinho", "CAR", data), "tipo": tipo, "parceiro_id": pedido.parceiro_id,
        campo: pedido.id, "data": data})
    env["ped.carrinho_item"].create_batch([
        {"carrinho_id": car.id, "sequencia": it.sequencia or 10, "produto_id": it.produto_id, "descricao": it.descricao,
         "quantidade": _d(it.quantidade), "quantidade_feita": ZERO} for it in itens])
    return env["ped.carrinho"].browse([car.id])


def atualizar_estado_carrinho(env, carrinho) -> None:
    """Pendente, parcial ou concluído conforme o que já foi entregue ou recebido. Cancelado fica cancelado."""
    car = env["ped.carrinho"].browse([carrinho.id])
    if not car or car.estado == "cancelado":
        return
    itens = list(env["ped.carrinho_item"].search(Filter.eq("carrinho_id", car.id)))
    if not itens:
        novo = "pendente"
    elif all(_d(i.quantidade_feita) >= _d(i.quantidade) for i in itens):
        novo = "concluido"
    elif any(_d(i.quantidade_feita) > 0 for i in itens):
        novo = "parcial"
    else:
        novo = "pendente"
    if novo != car.estado:
        Model.write(car, {"estado": novo})


def registrar_no_carrinho(env, carrinho, quantidades: dict) -> None:
    """Soma o que o setor entregou ou recebeu em cada item ({id do item: quantidade})."""
    car = env["ped.carrinho"].browse([carrinho.id])
    if car.estado == "cancelado":
        raise FaturaErro("Carrinho cancelado. Reabra antes de registrar.")
    for iid, qtd in quantidades.items():
        it = env["ped.carrinho_item"].browse([iid])
        if it and _d(qtd) != 0:
            it.write({"quantidade_feita": _d(it.quantidade_feita) + _d(qtd)})
    atualizar_estado_carrinho(env, car)


def concluir_carrinho(env, carrinho):
    """Marca tudo como entregue/recebido."""
    car = env["ped.carrinho"].browse([carrinho.id])
    if car.estado == "cancelado":
        raise FaturaErro("Carrinho cancelado. Reabra antes de concluir.")
    for it in env["ped.carrinho_item"].search(Filter.eq("carrinho_id", car.id)):
        it.write({"quantidade_feita": _d(it.quantidade)})
    atualizar_estado_carrinho(env, car)
    return env["ped.carrinho"].browse([car.id])


def cancelar_carrinho(env, carrinho):
    car = env["ped.carrinho"].browse([carrinho.id])
    Model.write(car, {"estado": "cancelado"})
    return env["ped.carrinho"].browse([car.id])


def reabrir_carrinho(env, carrinho):
    car = env["ped.carrinho"].browse([carrinho.id])
    Model.write(car, {"estado": "pendente"})
    atualizar_estado_carrinho(env, car)
    return env["ped.carrinho"].browse([car.id])


def _item_carrinho_hook(model, vals, rec):
    qtd = _d(vals.get("quantidade", rec.quantidade if rec else 0))
    feita = _d(vals.get("quantidade_feita", rec.quantidade_feita if rec else 0))
    if feita < 0:
        raise FaturaErro("A quantidade entregue ou recebida não pode ser negativa.")
    if feita > qtd:
        raise FaturaErro(f"A quantidade ({feita}) passa do que o pedido tem ({qtd}).")
    vals["pendente"] = qtd - feita
    return vals


CarrinhoItem._vals_hooks.append(_item_carrinho_hook)


def aviso_de_credito(env, pedido) -> str | None:
    """Texto de alerta quando o pedido passa do crédito que sobra ao cliente (só avisa; não bloqueia)."""
    cliente = env["core.parceiro"].browse([pedido.parceiro_id]) if pedido.parceiro_id else None
    if not cliente or not getattr(cliente, "credito_autorizado", False):
        return None
    total = _d(env["venda.pedido"].browse([pedido.id]).total)
    resta = _d(getattr(cliente, "credito_restante", 0))
    if total > resta:
        return f"O pedido (R$ {total:,.2f}) passa do crédito disponível do cliente (R$ {resta:,.2f}).".replace(",", "X").replace(".", ",").replace("X", ".")
    return None


def confirmar_e_faturar_venda(env, pedido):
    """Confirma o pedido e já gera a fatura em rascunho."""
    ped = confirmar_venda(env, pedido)
    return faturar_venda(env, ped)


# --------------------------------------------------------------------------- contas a pagar e a receber (cards do Financeiro)
def titulos_em_aberto(env) -> list[dict]:
    """Parcelas em aberto de documentos lançados e em vigor (nem estornados nem documento de estorno), cada uma com o
    seu lado pelo critério único (``lado_da_partida``): a partida da contrapartida ligada à parcela; sem linha ligada,
    a soma das contrapartidas do documento; sem contrapartida, o tipo do documento. Entram também os títulos em
    documento ``lancamento`` (ICMS-ST/IPI do cliente, guias de imposto, débito de comissão)."""
    if "fin.parcela" not in env:
        return []
    rows = env.conn.execute(
        """SELECT p.id, p.movimento_id, p.saldo, m.tipo,
                  lig.debito AS lig_debito, lig.credito AS lig_credito,
                  doc.debito AS doc_debito, doc.credito AS doc_credito
             FROM fin_parcela p
             JOIN fin_movimento m ON m.id = p.movimento_id
             LEFT JOIN LATERAL (SELECT l.debito, l.credito FROM fin_movimento_linha l
                                 WHERE l.parcela_id = p.id AND l.tipo_linha = 'contrapartida'
                                 ORDER BY l.sequencia, l.id LIMIT 1) lig ON true
             LEFT JOIN LATERAL (SELECT COALESCE(SUM(l.debito), 0) AS debito, COALESCE(SUM(l.credito), 0) AS credito
                                  FROM fin_movimento_linha l
                                 WHERE l.movimento_id = p.movimento_id AND l.tipo_linha = 'contrapartida') doc ON true
            WHERE p.company_id = %s AND p.situacao = 'aberta'
              AND m.estado = 'lancado' AND NOT COALESCE(m.estornado, false) AND m.estorno_de IS NULL""",
        (env.company_id,)).fetchall()
    out = []
    for pid, mid, saldo, tipo, ld, lc, dd, dc in rows:
        lado = lado_da_partida(ld, lc, tipo) if (ld is not None and (_d(ld) or _d(lc))) else lado_da_partida(dd, dc, tipo)
        out.append({"parcela_id": pid, "movimento_id": mid, "saldo": _d(saldo), "lado": lado})
    return out


def lado_do_titulo(env, parcela) -> str:
    """Lado ("pagar" ou "receber") de uma parcela pelo critério único (ver ``titulos_em_aberto``)."""
    ligadas = list(env["fin.movimento_linha"].search(Filter.and_(
        Filter.eq("parcela_id", parcela.id), Filter.eq("tipo_linha", "contrapartida")), order="sequencia", limit=1))
    mov = env["fin.movimento"].browse([parcela.movimento_id])
    if ligadas and (_d(ligadas[0].debito) or _d(ligadas[0].credito)):
        return lado_da_partida(ligadas[0].debito, ligadas[0].credito, mov.tipo)
    contras = [ln for ln in _linhas(env, mov) if ln.tipo_linha == "contrapartida"]
    return lado_da_partida(sum((_d(ln.debito) for ln in contras), ZERO), sum((_d(ln.credito) for ln in contras), ZERO),
                           mov.tipo)


def contas_em_aberto(env) -> dict:
    """Contas a pagar e a receber em aberto: total do saldo, quantidade de parcelas, documentos e linhas a pagar ou a
    receber de cada lado. O lado é o da baixa (``lado_da_partida``), não o tipo do documento.

    É a mesma regra dos filtros de "Contas a pagar" e "Contas a receber" na lista de itens de diário, assim o card, a
    lista e o botão Pagar/Receber sempre concordam."""
    titulos = titulos_em_aberto(env)
    out = {}
    for papel in ("pagar", "receber"):
        do_lado = [t for t in titulos if t["lado"] == papel]
        out[papel] = {"total": sum((t["saldo"] for t in do_lado), ZERO), "quantidade": len(do_lado),
                      "movimentos": sorted({str(t["movimento_id"]) for t in do_lado}),
                      "parcelas": sorted({str(t["parcela_id"]) for t in do_lado})}
    return out


def linhas_em_aberto(env, papel: str) -> list[str]:
    """Linhas a pagar ou a receber (contrapartida) com título em aberto do lado pedido: a linha ligada à parcela ou,
    sem vínculo, as contrapartidas do documento que são daquele lado."""
    titulos = [t for t in titulos_em_aberto(env) if t["lado"] == papel]
    if not titulos:
        return []
    pids = [t["parcela_id"] for t in titulos]
    mids = list({t["movimento_id"] for t in titulos})
    rows = env.conn.execute(
        """SELECT l.id, l.debito, l.credito, l.parcela_id, l.movimento_id, m.tipo
             FROM fin_movimento_linha l JOIN fin_movimento m ON m.id = l.movimento_id
            WHERE l.tipo_linha = 'contrapartida' AND l.movimento_id = ANY(%s)""", (mids,)).fetchall()
    abertas = {str(p) for p in pids}
    out = set()
    for lid, deb, cred, pid, _mid, tipo in rows:
        if pid is not None:
            if str(pid) in abertas:
                out.add(str(lid))
        elif lado_da_partida(deb, cred, tipo) == papel:
            out.add(str(lid))
    return sorted(out)


# --------------------------------------------------------------------------- kanban e painel das telas de contas
SITUACOES_TITULO = [("vencido", "Vencidos"), ("vence_hoje", "Vence hoje"),
                    ("parcial", "Parciais"), ("a_vencer", "A vencer")]


def situacao_titulo(titulo: dict, hoje: dt.date) -> str:
    """Coluna do kanban de contas: vencido manda; depois vence hoje; parcial é o que já teve baixa e ainda não
    venceu; o resto está a vencer."""
    venc = titulo.get("vencimento")
    if venc and venc < hoje:
        return "vencido"
    if venc and venc == hoje:
        return "vence_hoje"
    if _d(titulo.get("pago")) > 0:
        return "parcial"
    return "a_vencer"


def _ids_legiveis_contas(env, modelo, ids):
    """Autoriza cada registro fonte pelas mesmas regras da ficha de destino."""
    if not env.acesso.pode(modelo, "read"):
        return set()
    ids = sorted({i for i in ids if i})
    return {r["id"] for i in range(0, len(ids), 1000)
            for r in env[modelo]._select(Filter.in_("id", ids[i:i + 1000]), "id", None, None)}


def titulos_contas(env, papel: str) -> list[dict]:
    """Títulos em aberto de um lado (``pagar``/``receber``) com o que o kanban e o painel mostram: documento,
    parceiro, parcela, vencimento, valor, já baixado e saldo. Mesmo critério de lado de ``titulos_em_aberto``."""
    if "fin.parcela" not in env:
        return []
    rows = env.conn.execute(
        """SELECT p.id, p.movimento_id, p.numero, p.vencimento, p.valor, p.pago, p.saldo, m.tipo, m.nome,
                  COALESCE(p.parceiro_id, m.parceiro_id) AS parceiro_id, par.nome AS parceiro_nome,
                  lig.id AS linha_id, lig.debito AS lig_debito, lig.credito AS lig_credito,
                  doc.debito AS doc_debito, doc.credito AS doc_credito
             FROM fin_parcela p
             JOIN fin_movimento m ON m.id = p.movimento_id
             LEFT JOIN core_parceiro par ON par.id = COALESCE(p.parceiro_id, m.parceiro_id)
             LEFT JOIN LATERAL (SELECT l.id, l.debito, l.credito FROM fin_movimento_linha l
                                 WHERE l.parcela_id = p.id AND l.tipo_linha = 'contrapartida'
                                 ORDER BY l.sequencia, l.id LIMIT 1) lig ON true
             LEFT JOIN LATERAL (SELECT COALESCE(SUM(l.debito), 0) AS debito, COALESCE(SUM(l.credito), 0) AS credito
                                  FROM fin_movimento_linha l
                                 WHERE l.movimento_id = p.movimento_id AND l.tipo_linha = 'contrapartida') doc ON true
            WHERE p.company_id = %s AND p.situacao = 'aberta'
              AND m.estado = 'lancado' AND NOT COALESCE(m.estornado, false) AND m.estorno_de IS NULL
            ORDER BY p.vencimento, m.nome, p.numero""",
        (env.company_id,)).fetchall()
    movimentos_visiveis = _ids_legiveis_contas(env, "fin.movimento", (r[1] for r in rows))
    linhas_visiveis = _ids_legiveis_contas(env, "fin.movimento_linha", (r[11] for r in rows))
    out = []
    for (pid, mid, numero, venc, valor, pago, saldo, tipo, nome, parceiro_id, parceiro_nome,
         linha_id, ld, lc, dd, dc) in rows:
        if mid not in movimentos_visiveis or (linha_id and linha_id not in linhas_visiveis):
            continue
        lado = lado_da_partida(ld, lc, tipo) if (ld is not None and (_d(ld) or _d(lc))) else lado_da_partida(dd, dc, tipo)
        if lado != papel:
            continue
        out.append({"parcela_id": pid, "movimento_id": mid, "linha_id": linha_id, "numero": numero,
                    "documento": nome or "Documento", "parceiro_id": parceiro_id,
                    "parceiro_nome": parceiro_nome or "Sem parceiro", "vencimento": venc,
                    "valor": _d(valor), "pago": _d(pago), "saldo": _d(saldo), "lado": lado})
    return out


def baixas_painel_contas(env, papel: str, hoje: dt.date) -> list[dict]:
    """Baixas não estornadas do mês, usadas no indicador e em seu detalhamento."""
    if "fin.parcela_baixa" not in env:
        return ZERO
    inicio = hoje.replace(day=1)
    fim = (inicio + dt.timedelta(days=32)).replace(day=1)
    rows = env.conn.execute(
        """SELECT b.id, b.parcela_id, b.valor, pag.id, pag.data, pag.nome,
                  m.id, m.nome, p.numero, par.nome
             FROM fin_parcela_baixa b
             JOIN fin_parcela p ON p.id = b.parcela_id AND p.company_id = b.company_id
             JOIN fin_movimento m ON m.id = p.movimento_id AND m.company_id = p.company_id
             LEFT JOIN core_parceiro par ON par.id = COALESCE(p.parceiro_id, m.parceiro_id)
             JOIN fin_movimento pag ON pag.id = b.pagamento_id AND pag.company_id = b.company_id
            WHERE b.company_id = %s AND NOT COALESCE(b.estornada, false)
              AND pag.data >= %s AND pag.data < %s
            ORDER BY pag.data DESC, pag.nome, b.id""",
        (env.company_id, inicio, fim)).fetchall()
    if not rows:
        return []
    movimentos_visiveis = _ids_legiveis_contas(env, "fin.movimento", (i for r in rows for i in (r[3], r[6])))
    rows = [r for r in rows if r[3] in movimentos_visiveis and r[6] in movimentos_visiveis]
    if not rows:
        return []
    # o lado de cada parcela baixada, pelo mesmo critério dos títulos em aberto (a parcela pode já estar paga)
    pids = list({r[1] for r in rows})
    lados = {}
    for pid, tipo, ld, lc, dd, dc in env.conn.execute(
            """SELECT p.id, m.tipo, lig.debito, lig.credito, doc.debito, doc.credito
                 FROM fin_parcela p JOIN fin_movimento m ON m.id = p.movimento_id
                 LEFT JOIN LATERAL (SELECT l.debito, l.credito FROM fin_movimento_linha l
                                     WHERE l.parcela_id = p.id AND l.tipo_linha = 'contrapartida'
                                     ORDER BY l.sequencia, l.id LIMIT 1) lig ON true
                 LEFT JOIN LATERAL (SELECT COALESCE(SUM(l.debito), 0) AS debito, COALESCE(SUM(l.credito), 0) AS credito
                                      FROM fin_movimento_linha l
                                     WHERE l.movimento_id = p.movimento_id AND l.tipo_linha = 'contrapartida') doc ON true
                WHERE p.id = ANY(%s)""", (pids,)).fetchall():
        lados[pid] = lado_da_partida(ld, lc, tipo) if (ld is not None and (_d(ld) or _d(lc))) \
            else lado_da_partida(dd, dc, tipo)
    return [{"id": bid, "parcela_id": pid, "valor": _d(valor), "pagamento_id": pagamento_id,
             "data": data, "pagamento": pagamento, "movimento_id": mid, "documento": documento or "Documento",
             "numero": numero, "parceiro_nome": parceiro or "Sem parceiro"}
            for bid, pid, valor, pagamento_id, data, pagamento, mid, documento, numero, parceiro in rows
            if lados.get(pid) == papel]


RECORTES_PAINEL_CONTAS = {
    "aberto": "Total em aberto", "vencido": "Vencido", "vence_hoje": "Vence hoje",
    "proximos_7": "Próximos 7 dias (com hoje)", "proximos_30": "Próximos 30 dias (com hoje)",
    "parcial": "Parciais em aberto", "apos_hoje_7": "Próximos 7 dias (sem hoje)", "dias_8_30": "8 a 30 dias",
    "apos_30": "Depois de 30 dias ou sem vencimento", "parceiro": "Títulos do parceiro",
    "baixado_mes": "Baixas do mês",
}


def recorte_painel_contas(titulos, hoje, recorte, parceiro=None):
    """Indica os títulos que compõem um KPI, uma faixa ou a posição de um parceiro."""
    d7 = hoje + dt.timedelta(days=7)
    d30 = hoje + dt.timedelta(days=30)

    def inclui(t):
        v = t["vencimento"]
        match recorte:
            case "aberto":
                return True
            case "vencido":
                return v and v < hoje
            case "vence_hoje":
                return v == hoje
            case "proximos_7":
                return v and hoje <= v <= d7
            case "proximos_30":
                return v and hoje <= v <= d30
            case "parcial":
                return t["pago"] > 0
            case "apos_hoje_7":
                return v and hoje < v <= d7
            case "dias_8_30":
                return v and d7 < v <= d30
            case "apos_30":
                return not v or v > d30
            case "parceiro":
                return t["parceiro_id"] == parceiro
            case _:
                return False

    return [t for t in titulos if inclui(t)]


def painel_contas(env, papel: str, hoje: dt.date | None = None) -> dict:
    """Indicadores da tela de contas de um lado, calculados dos títulos em aberto e das baixas do mês."""
    hoje = hoje or _hoje(env)
    titulos = titulos_contas(env, papel)

    def soma(recorte) -> tuple[Decimal, int]:
        sel = recorte_painel_contas(titulos, hoje, recorte)
        return sum((t["saldo"] for t in sel), ZERO), len(sel)

    def faixa(recorte, rotulo=None):
        total, qtd = soma(recorte)
        return {"recorte": recorte, "rotulo": rotulo or RECORTES_PAINEL_CONTAS[recorte], "total": total, "quantidade": qtd}

    faixas = [
        faixa("vencido"),
        faixa("vence_hoje"),
        faixa("apos_hoje_7", "Próximos 7 dias"),
        faixa("dias_8_30"),
        faixa("apos_30", "Depois de 30 dias"),
    ]
    maior = max((f["total"] for f in faixas), default=ZERO)
    for f in faixas:
        f["pct"] = int(f["total"] * 100 / maior) if maior > 0 else 0
    por_parceiro: dict = {}
    for t in titulos:
        chave = str(t["parceiro_id"] or t["parceiro_nome"])
        item = por_parceiro.setdefault(chave, {"parceiro_id": t["parceiro_id"], "nome": t["parceiro_nome"],
                                               "total": ZERO, "quantidade": 0})
        item["total"] += t["saldo"]
        item["quantidade"] += 1
    vencido, vencido_qtd = soma("vencido")
    hoje_total, hoje_qtd = soma("vence_hoje")
    sete, sete_qtd = soma("proximos_7")
    trinta, trinta_qtd = soma("proximos_30")
    parcial, parcial_qtd = soma("parcial")
    return {"hoje": hoje, "titulos": titulos,
            "total": sum((t["saldo"] for t in titulos), ZERO), "quantidade": len(titulos),
            "vencido": vencido, "vencido_qtd": vencido_qtd,
            "vence_hoje": hoje_total, "vence_hoje_qtd": hoje_qtd,
            "proximos_7": sete, "proximos_7_qtd": sete_qtd,
            "proximos_30": trinta, "proximos_30_qtd": trinta_qtd,
            "parcial": parcial, "parcial_qtd": parcial_qtd,
            "baixado_mes": sum((r["valor"] for r in baixas_painel_contas(env, papel, hoje)), ZERO),
            "faixas": faixas,
            "maiores": sorted(por_parceiro.values(), key=lambda i: -i["total"])[:5]}
