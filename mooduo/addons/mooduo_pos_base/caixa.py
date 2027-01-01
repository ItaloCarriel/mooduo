"""Controle de caixa unificado: um modelo só para todos os caixas da empresa.

Tipos de caixa (``fin.caixa.tipo``):

* ``pdv``: caixa do PDV, vende com NFC-e (a tela de venda é a do PDV Varejo);
* ``balcao``: venda de balcão no PDV e recebimento dos pedidos e faturas do balcão;
* ``recebimento``: só recebe títulos (crediário, boletos, ordens de serviço, pacotes do pet shop, faturas);
* ``comandas``: recebe as comandas e os pedidos do restaurante (o pagamento da comanda entra na sessão sozinho);
* ``outros``: caixa avulso (tesouraria, cofre, evento).

Todos usam a mesma sessão (``fin.sessao_caixa``): abertura com fundo de troco, sangria, suprimento, transferência para
o banco ou para outro caixa, recebimento de título, conferência por forma de pagamento no fechamento (sistema x
contado = diferença) e relatório do turno. Os lançamentos contábeis saem pelos ganchos de
``mooduo_financeiro.lancamentos_auto`` (idempotentes por ``auto:<regra>:<documento>``); o recebimento de título usa a
baixa do Financeiro (``mooduo_fatura.servico.pagar_ou_receber``), que já lança e baixa a parcela.

As funções rodam na transação do pedido: ou grava tudo ou nada.
"""

from __future__ import annotations

import logging
import uuid as _uuid
from contextlib import nullcontext
from decimal import Decimal

from mooduo.orm import AccessError, Filter, fields
from mooduo.orm.caixa_registro_lab import criar_zero, encerrar_zero

from .abertura_contabil_lab import abrir_com_fundo
from .models import Caixa, MovimentoCaixa, _dinheiro, _texto

log = logging.getLogger(__name__)

MENSAGEM_FINANCEIRO_LAB = "Recebimentos de títulos e operações bancárias em revisão de permissões neste laboratório."
MENSAGEM_CONTABIL_CAIXA_LAB = (
    "Movimentações e fechamento com valores aguardam a validação contábil neste laboratório. Nada foi registrado."
)


class CaixaFinanceiroEmRevisao(AccessError):
    """A fronteira financeira ainda não foi liberada no laboratório."""


def financeiro_em_revisao(env):
    from mooduo.orm.operacoes import modo_lab

    return modo_lab(env.conn)


def _exigir_financeiro_revisado(env):
    if financeiro_em_revisao(env):
        raise CaixaFinanceiroEmRevisao(MENSAGEM_FINANCEIRO_LAB)


CENT = Decimal("0.01")
ZERO = Decimal("0.00")

TIPOS_CAIXA = [
    ("pdv", "PDV (venda com NFC-e)"),
    ("balcao", "Balcão (venda e recebimento de pedidos)"),
    ("recebimento", "Recebimento de títulos"),
    ("comandas", "Comandas e pedidos (restaurante)"),
    ("outros", "Outros (tesouraria, cofre, evento)"),
]
# o que cada tipo de caixa faz; a tela mostra só o que vale para o tipo
CAPACIDADES = {
    "pdv": {"vende": True, "recebe_titulos": False, "comandas": False},
    "balcao": {"vende": True, "recebe_titulos": True, "comandas": False},
    "recebimento": {"vende": False, "recebe_titulos": True, "comandas": False},
    "comandas": {"vende": False, "recebe_titulos": True, "comandas": True},
    "outros": {"vende": False, "recebe_titulos": True, "comandas": False},
}
# Tipos de caixa que cada segmento usa (o primeiro é o sugerido para o caixa novo). A chave casa com o segmento da
# empresa (``core.company.segmento``) e com os subsegmentos do mapa de módulos (ex.: "varejo.petshop", "petshop").
TIPOS_POR_SEGMENTO = {
    "varejo": ["pdv", "balcao", "recebimento"],
    "vestuario": ["pdv", "recebimento"],
    "petshop": ["pdv", "recebimento"],
    "oficina": ["balcao", "recebimento"],
    "restaurante": ["comandas", "pdv"],
    "lanchonete": ["comandas", "pdv"],
    "servicos": ["recebimento", "balcao"],
}
TIPOS_PADRAO = ["pdv", "recebimento"]
# movimentos que mexem no saldo da sessão (entram +, saem -)
ENTRADAS = ("venda", "recebimento", "suprimento")
SAIDAS = ("sangria", "estorno")

# forma de pagamento do restaurante -> tipo da pgto.forma
FORMA_RESTAURANTE = {"dinheiro": "dinheiro", "cartao_credito": "cartao_credito", "cartao_debito": "cartao_debito",
                     "pix": "pix"}
# diário de caixa por tipo de forma (código, nome); a conta vem da regra contábil do recebimento no caixa
DIARIO_DA_FORMA = {
    "dinheiro": ("CXGAV", "Caixa — dinheiro na gaveta"),
    "pix": ("CXPIX", "Caixa — PIX"),
    "cartao_credito": ("CXCCR", "Caixa — cartão de crédito"),
    "cartao_debito": ("CXCDB", "Caixa — cartão de débito"),
    "boleto": ("CXBOL", "Caixa — boleto"),
}


class CaixaErro(ValueError):
    """Operação de caixa recusada: a mensagem diz o que fazer."""


def _exigir_caixa_sem_valores_no_lab(env, *valores):
    """O gancho legado registra a falha contábil e permite o commit do caixa.

    Até validar uma fronteira de lançamento atômica, não confirmar operações
    monetárias neste laboratório. Não conceder acesso financeiro ao operador.
    """
    if financeiro_em_revisao(env) and any(_dinheiro(v) != ZERO for v in valores):
        raise CaixaErro(MENSAGEM_CONTABIL_CAIXA_LAB)


def _reais(valor) -> str:
    """R$ 1.234,50: valor em reais para as mensagens ao operador do caixa."""
    return "R$ " + f"{Decimal(str(valor)):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _registrar_campos() -> None:
    if "tipo" not in Caixa._fields:
        Caixa._add_field("tipo", fields.Selection(
            TIPOS_CAIXA, "Tipo de caixa", required=True, default="pdv",
            help="PDV vende com NFC-e. Balcão vende e recebe pedidos. Recebimento só recebe títulos (crediário, "
                 "boletos, ordens de serviço). Comandas recebe as contas do restaurante."))
    if "chave" not in MovimentoCaixa._fields:
        MovimentoCaixa._add_field("chave", fields.Char("Chave"))
        MovimentoCaixa._add_field("baixa_id", fields.Many2one(
            "fin.movimento", "Baixa no financeiro", check_company=True,
            help="Lançamento de recebimento que este movimento gerou no Financeiro."))
    if "taxa_servico" not in MovimentoCaixa._fields:
        MovimentoCaixa._add_field("taxa_servico", fields.Monetary(
            "Taxa de serviço", default=0, help="Parte do pagamento da comanda que é taxa de serviço (fora da fatura)."))
        MovimentoCaixa._add_field("juros", fields.Monetary("Juros por atraso", default=0))
        MovimentoCaixa._add_field("multa", fields.Monetary("Multa por atraso", default=0))
        MovimentoCaixa._add_field("desconto_encargos", fields.Monetary(
            "Juros e multa dispensados", default=0,
            help="Quanto dos juros e da multa calculados o caixa deixou de cobrar (desconto ou isenção)."))


_registrar_campos()


# ------------------------------------------------------------------ apoio
def exigir_loja_ativa_no_lab(env, registro):
    """Visão de várias lojas permite consulta, não operar o turno de outra loja.

    O controle de terminal, formas e lançamentos do turno usa a empresa ativa.
    Não altera a regra de caixa compartilhado entre operadores da mesma loja.
    """
    if financeiro_em_revisao(env) and registro and registro.company_id != env.company_id:
        raise CaixaErro("Troque para a empresa deste caixa no topo da tela antes de operar.")


def _id(valor):
    if valor is None or valor == "":
        return None
    try:
        return _uuid.UUID(str(valor))
    except (ValueError, TypeError, AttributeError):
        raise CaixaErro("Registro inválido.") from None


def _travar(env, tabela: str, registro_id) -> None:
    chave = _id(registro_id)
    if chave is not None:
        env.conn.execute(f"SELECT 1 FROM {tabela} WHERE id = %s FOR UPDATE", (chave,))


def tipo_do_caixa(caixa) -> str:
    return (getattr(caixa, "tipo", None) or "pdv") if caixa else "pdv"


def capacidades(caixa_ou_tipo) -> dict:
    tipo = caixa_ou_tipo if isinstance(caixa_ou_tipo, str) else tipo_do_caixa(caixa_ou_tipo)
    return dict(CAPACIDADES.get(tipo, CAPACIDADES["outros"]))


def _sem_acento(texto: str) -> str:
    import unicodedata

    return "".join(c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn")


# palavras do nome do segmento -> chave de TIPOS_POR_SEGMENTO
APELIDOS_SEGMENTO = {"pet": "petshop", "roupa": "vestuario", "moda": "vestuario", "confec": "vestuario",
                     "calcad": "vestuario", "mecanic": "oficina", "auto_center": "oficina", "autocenter": "oficina",
                     "lanch": "lanchonete", "bar": "restaurante", "pizza": "restaurante", "food": "restaurante",
                     "servic": "servicos"}


def tipos_do_segmento(segmento: str | None) -> list[str]:
    """Tipos de caixa que fazem sentido para o segmento (o primeiro é o sugerido). Aceita "varejo", "restaurante",
    "servicos" e subsegmentos como "varejo.petshop", "Varejo > Oficina Mecânica" ou "Loja de Roupas"."""
    s = _sem_acento((segmento or "").strip().lower())
    for sep in (">", "/", ":", "›"):
        s = s.replace(sep, ".")
    partes = [p.strip().replace(" ", "").replace("_", "").replace("-", "") for p in s.split(".") if p.strip()]
    for parte in reversed(partes):                      # o subsegmento manda; senão o segmento
        if parte in TIPOS_POR_SEGMENTO:
            return list(TIPOS_POR_SEGMENTO[parte])
        for chave in TIPOS_POR_SEGMENTO:
            if chave in parte:
                return list(TIPOS_POR_SEGMENTO[chave])
        for apelido, chave in APELIDOS_SEGMENTO.items():
            if apelido.replace("_", "") in parte:
                return list(TIPOS_POR_SEGMENTO[chave])
    return list(TIPOS_PADRAO)


def tipos_da_empresa(env) -> list[str]:
    seg = None
    if env.company_id:
        # o ramo de atividade (varejo.oficina, varejo.petshop...) manda; sem ramo, o segmento
        row = env.conn.execute("SELECT coalesce(nullif(atividade, ''), segmento) FROM core_company WHERE id = %s",
                               (env.company_id,)).fetchone()
        seg = row[0] if row else None
    return tipos_do_segmento(seg)


def forma_dinheiro(env, empresa_id=None):
    filtro = Filter.and_(Filter.eq("tipo", "dinheiro"), Filter.eq("ativo", True))
    if financeiro_em_revisao(env):
        filtro = Filter.and_(filtro, Filter.eq("company_id", empresa_id or env.company_id))
    return env["pgto.forma"].search(filtro, limit=1)


def _forma_do_tipo(env, tipo: str, nome: str):
    achou = env["pgto.forma"].search(Filter.and_(Filter.eq("tipo", tipo), Filter.eq("ativo", True)), limit=1)
    return achou or env["pgto.forma"].create({"nome": nome, "tipo": tipo})


def sessao_aberta(env, caixa_id):
    """Sessão aberta do caixa ou ``None``."""
    achou = env["fin.sessao_caixa"].search(
        Filter.and_(Filter.eq("caixa_id", _id(caixa_id)), Filter.eq("estado", "aberta")), limit=1)
    return achou or None


def sessao_travada(env, sessao_id):
    """Sessão aberta, travada até o fim da transação (fechamento repetido e sangria durante o fechamento esperam)."""
    if financeiro_em_revisao(env):
        visivel = env["fin.sessao_caixa"].browse([_id(sessao_id)])
        if not visivel:
            raise CaixaErro("Este caixa não está aberto.")
        exigir_loja_ativa_no_lab(env, visivel)
    _travar(env, "fin_sessao_caixa", sessao_id)
    sessao = env["fin.sessao_caixa"].browse([_id(sessao_id)])
    exigir_loja_ativa_no_lab(env, sessao)
    if not sessao or sessao.estado != "aberta":
        raise CaixaErro("Este caixa não está aberto.")
    return sessao


def _log(env, tipo: str, sessao_id, usuario_id, detalhe: dict) -> None:
    env["pos.log"].create({"tipo": tipo, "sessao_id": sessao_id, "usuario_id": usuario_id, "detalhe": detalhe})


# ------------------------------------------------------------------ abertura
def abrir(env, caixa_id, fundo=0, usuario_id=None, *, token_terminal=None):
    """Abre o caixa com o fundo de troco: a sessão e o movimento de abertura (o lançamento do fundo sai pelo gancho)."""
    caixa = env["fin.caixa"].browse([_id(caixa_id)])
    if not caixa:
        raise CaixaErro("Este caixa não existe nesta loja.")
    exigir_loja_ativa_no_lab(env, caixa)
    if not caixa.ativo:
        raise CaixaErro(f"O {caixa.nome} está inativo. Reative no cadastro antes de abrir.")
    valor = _dinheiro(fundo)
    if financeiro_em_revisao(env) and valor != ZERO:
        return abrir_com_fundo(env, caixa.id, valor, usuario_id, token_terminal=token_terminal)
    with env.conn.transaction() if financeiro_em_revisao(env) else nullcontext():
        sessao = criar_zero(env, "fin.sessao_caixa", {"caixa_id": caixa.id, "fundo_troco": valor,
                                                         "aberta_por": usuario_id})
        criar_zero(env, "fin.movimento_caixa", {"sessao_id": sessao.id, "tipo": "abertura", "valor": valor,
                                                 "usuario_id": usuario_id})
        return sessao


# ------------------------------------------------------------------ sangria, suprimento e transferência
def _movimento_dinheiro(env, sessao, tipo: str, valor, motivo: str, usuario_id, **extra):
    _exigir_caixa_sem_valores_no_lab(env, valor)
    forma = forma_dinheiro(env)
    mov = env["fin.movimento_caixa"].create({"sessao_id": sessao.id, "tipo": tipo, "valor": valor,
                                             "forma_id": forma.id if forma else None, "motivo": motivo,
                                             "usuario_id": usuario_id, **extra})
    _log(env, tipo, sessao.id, usuario_id, {"valor": str(_dinheiro(valor)), "motivo": motivo})
    return mov


def sangria(env, sessao_id, valor, motivo: str, usuario_id=None):
    """Tira dinheiro da gaveta (limitado ao que há nela). Lança gaveta -> caixa geral."""
    sessao = sessao_travada(env, sessao_id)
    return _movimento_dinheiro(env, sessao, "sangria", valor, motivo, usuario_id)


def suprimento(env, sessao_id, valor, motivo: str, usuario_id=None):
    """Põe dinheiro na gaveta. Lança caixa geral -> gaveta."""
    sessao = sessao_travada(env, sessao_id)
    return _movimento_dinheiro(env, sessao, "suprimento", valor, motivo, usuario_id)


def destinos_de_transferencia(env, sessao_id=None) -> list[dict]:
    """Para onde o dinheiro da gaveta pode ir: contas bancárias e os outros caixas abertos."""
    saida = []
    if not financeiro_em_revisao(env):
        for cb in env["fin.conta_bancaria"].search(Filter.TRUE, order="nome", limit=200):
            saida.append({"valor": f"banco:{cb.id}", "nome": f"Banco — {cb.nome}"})
    atual = env["fin.sessao_caixa"].browse([_id(sessao_id)]) if sessao_id else None
    for s in env["fin.sessao_caixa"].search(Filter.eq("estado", "aberta"), limit=200):
        if atual and s.id == atual.id:
            continue
        cx = env["fin.caixa"].browse([s.caixa_id])
        if cx and cx.company_id == env.company_id:
            saida.append({"valor": f"caixa:{cx.id}", "nome": f"Caixa — {cx.codigo} {cx.nome}"})
    return saida


def transferir(env, sessao_id, valor, destino: str, motivo: str = "", usuario_id=None):
    """Leva dinheiro da gaveta para o banco (``banco:<conta_bancaria>``) ou para outro caixa aberto
    (``caixa:<caixa>``). Vira sangria aqui (e suprimento no outro caixa); o depósito no banco lança caixa geral ->
    banco pela tesouraria. Devolve o movimento de saída."""
    tipo, _sep, alvo = (destino or "").partition(":")
    if tipo == "banco":
        _exigir_financeiro_revisado(env)
    sessao = sessao_travada(env, sessao_id)
    valor = _dinheiro(valor)
    if valor <= 0:
        raise CaixaErro("Informe um valor maior que zero.")
    texto = _texto(motivo)
    if tipo == "banco":
        cb = env["fin.conta_bancaria"].browse([_id(alvo)]) if alvo else None
        if not cb:
            raise CaixaErro("Escolha a conta bancária de destino.")
        rotulo = f"Depósito no banco {cb.nome}" + (f" — {texto}" if texto else "")
        mov = _movimento_dinheiro(env, sessao, "sangria", valor, rotulo, usuario_id,
                                  origem_modelo="fin.conta_bancaria", origem_id=cb.id)
        from mooduo.addons.mooduo_financeiro import tesouraria

        tesouraria.transferir(env, "caixa", cb.id, valor, chave=f"caixa:{mov.id}", historico=rotulo)
        _log(env, "transferencia", sessao.id, usuario_id, {"valor": str(valor), "destino": f"banco:{cb.id}"})
        return mov
    if tipo == "caixa":
        outro = env["fin.caixa"].browse([_id(alvo)]) if alvo else None
        if not outro:
            raise CaixaErro("Escolha o caixa de destino.")
        exigir_loja_ativa_no_lab(env, outro)
        if outro.id == sessao.caixa_id:
            raise CaixaErro("O caixa de destino é o mesmo de origem.")
        destino_sessao = sessao_aberta(env, outro.id)
        if destino_sessao is None:
            raise CaixaErro(f"O {outro.nome} está fechado. Abra o caixa de destino antes de transferir.")
        _travar(env, "fin_sessao_caixa", destino_sessao.id)
        origem = env["fin.caixa"].browse([sessao.caixa_id])
        saida = _movimento_dinheiro(env, sessao, "sangria", valor,
                                    f"Transferência para {outro.nome}" + (f" — {texto}" if texto else ""), usuario_id,
                                    origem_modelo="fin.sessao_caixa", origem_id=destino_sessao.id)
        _movimento_dinheiro(env, destino_sessao, "suprimento", valor,
                            f"Transferência de {origem.nome}" + (f" — {texto}" if texto else ""), usuario_id,
                            origem_modelo="fin.movimento_caixa", origem_id=saida.id)
        _log(env, "transferencia", sessao.id, usuario_id, {"valor": str(valor), "destino": f"caixa:{outro.id}"})
        return saida
    raise CaixaErro("Escolha para onde vai o dinheiro: uma conta bancária ou outro caixa aberto.")


# ------------------------------------------------------------------ recebimento de títulos
def _conta_contrapartida(env, parcela):
    """Linha a receber da fatura ligada à parcela (ou a primeira linha a receber da fatura)."""
    from mooduo.addons.mooduo_fatura import servico as F

    mov = env["fin.movimento"].browse([parcela.movimento_id])
    linhas = [ln for ln in F._linhas(env, mov) if ln.tipo_linha == "contrapartida"]
    ligada = next((ln for ln in linhas if ln.parcela_id == parcela.id), None)
    return mov, (ligada or (linhas[0] if linhas else None))


def titulos_em_aberto(env, q: str = "", limit: int = 50, fatura_id=None) -> list[dict]:
    """Parcelas a receber em aberto (faturas de cliente lançadas), as mais vencidas primeiro. ``q`` busca pelo nome
    do cliente, pelo CPF/CNPJ ou pelo número da fatura; ``fatura_id`` mostra só as parcelas de uma fatura (a da OS).
    Parcela vencida já traz os juros e a multa calculados pelo Financeiro."""
    from mooduo.addons.mooduo_fatura import servico as F

    _exigir_financeiro_revisado(env)
    termo = _texto(q).lower()
    digitos = "".join(c for c in termo if c.isdigit())
    filtro = Filter.eq("situacao", "aberta")
    if fatura_id:
        filtro = Filter.and_(filtro, Filter.eq("movimento_id", _id(fatura_id)))
    parcelas = env["fin.parcela"].search(filtro, order="vencimento", limit=5000)
    faturas: dict = {}
    saida = []
    for p in parcelas:
        mov = faturas.get(p.movimento_id)
        if mov is None:
            mov = env["fin.movimento"].browse([p.movimento_id])
            faturas[p.movimento_id] = mov
        if not mov or mov.estado != "lancado" or mov.estornado or mov.tipo not in ("venda", "devolucao_compra"):
            continue
        saldo = _dinheiro(p.saldo)
        if saldo <= 0:
            continue
        parceiro = env["core.parceiro"].browse([mov.parceiro_id]) if mov.parceiro_id else None
        nome = (parceiro.display_name if parceiro else "") or ""
        doc = (getattr(parceiro, "cpf_cnpj", None) or "") if parceiro else ""
        if termo and not (termo in nome.lower() or termo in (mov.nome or "").lower()
                          or (digitos and digitos in "".join(c for c in doc if c.isdigit()))):
            continue
        enc = F.encargos_de_atraso(env, p)
        saida.append({"parcela_id": str(p.id), "fatura": mov.nome or "", "fatura_id": str(mov.id), "cliente": nome,
                      "numero": p.numero or 1, "vencimento": p.vencimento, "saldo": saldo,
                      "vencida": bool(p.vencimento and p.vencimento < F._hoje(env)),
                      "dias_atraso": enc["dias"], "juros": enc["juros"], "multa": enc["multa"],
                      "total": saldo + enc["total"]})
        if len(saida) >= limit:
            break
    return saida


def diario_da_forma(env, forma):
    """Diário de caixa onde entra o recebimento desta forma (criado no primeiro uso). A conta é a mesma da venda do
    PDV: dinheiro na gaveta, PIX no banco, cartão no a receber da operadora."""
    from mooduo.addons.mooduo_financeiro import lancamentos_auto as L

    tipo = forma.tipo or "outros"
    codigo, nome = DIARIO_DA_FORMA.get(tipo, ("CXOUT", "Caixa — outras formas"))
    achou = env["fin.diario"].search(Filter.eq("codigo", codigo), limit=1)
    if achou:
        return achou
    regra = L.RECEBIMENTO_PDV.get(tipo, "recebimento_banco")
    conta = L.contas(env, regra)[0]
    if conta is None:
        raise CaixaErro(f"A regra contábil {regra} não tem conta de débito. Ajuste em Financeiro › Regras contábeis.")
    return env["fin.diario"].create({"codigo": codigo, "nome": nome, "tipo": "caixa", "conta_padrao_id": conta.id})


def pode_dispensar_encargos(env) -> bool:
    """Desconto ou isenção de juros e multa: administrador do sistema, do PDV ou do Financeiro."""
    from mooduo.addons.mooduo_core.models import is_admin

    if is_admin(env):
        return True
    try:
        return env.acesso.tem_grupo("pdv", "Administrador") or env.acesso.tem_grupo("financeiro", "Administrador")
    except Exception:  # noqa: BLE001 — banco sem as tabelas de acesso
        return False


def _encargo(informado, calculado: Decimal, rotulo: str) -> Decimal:
    if informado in (None, ""):
        return calculado
    v = _dinheiro(informado)
    if v < 0:
        raise CaixaErro(f"{rotulo} não pode ser negativo.")
    if v > calculado:
        raise CaixaErro(f"{rotulo} passa do calculado ({_reais(calculado)}). O caixa só cobra o que o Financeiro calcula.")
    return v


def receber_titulo(env, sessao_id, parcela_id, forma_id, valor=None, usuario_id=None, chave: str | None = None,
                   juros=None, multa=None):
    """Recebe no caixa a parcela de um título a receber (crediário, boleto, OS, pacote, fatura).

    Baixa a parcela pelo Financeiro (lança a conta da forma contra Clientes) e registra o movimento ``recebimento`` na
    sessão (entra na conferência da forma). ``chave`` evita receber duas vezes com clique duplo ou reenvio.

    Título vencido: juros e multa vêm do Financeiro (``encargos_de_atraso``) sobre o valor recebido agora. ``juros`` e
    ``multa`` informados menores que o calculado são desconto ou isenção e pedem permissão
    (``pode_dispensar_encargos``). O movimento do caixa é o principal mais os encargos cobrados."""
    from mooduo.addons.mooduo_fatura import servico as F

    _exigir_financeiro_revisado(env)
    chave = _texto(chave) or None
    if chave:
        feito = env["fin.movimento_caixa"].search(Filter.eq("chave", chave), limit=1)
        if feito:
            return feito
    sessao = sessao_travada(env, sessao_id)
    caixa = env["fin.caixa"].browse([sessao.caixa_id])
    if not capacidades(caixa)["recebe_titulos"]:
        raise CaixaErro(f"O {caixa.nome} é um caixa de PDV e não recebe títulos. Use um caixa de recebimento, "
                        "de balcão ou mude o tipo do caixa no cadastro.")
    parcela = env["fin.parcela"].browse([_id(parcela_id)])
    if not parcela or parcela.situacao != "aberta":
        raise CaixaErro("Esta parcela não está em aberto.")
    forma = env["pgto.forma"].browse([_id(forma_id)]) if forma_id else None
    if not forma:
        raise CaixaErro("Escolha a forma de pagamento.")
    if (forma.tipo or "") == "crediario":
        raise CaixaErro("Crediário não quita título. Escolha dinheiro, PIX, cartão ou boleto.")
    mov, linha = _conta_contrapartida(env, parcela)
    if not mov or mov.estado != "lancado" or linha is None:
        raise CaixaErro("A fatura deste título não está lançada.")
    if F.acao_da_linha(mov.tipo, linha) != "receber":
        raise CaixaErro("Este título é a pagar. O caixa só recebe títulos de clientes.")
    saldo = _dinheiro(parcela.saldo)
    valor = saldo if valor in (None, "") else _dinheiro(valor)
    if valor <= 0:
        raise CaixaErro("Informe um valor maior que zero.")
    if valor > saldo:
        raise CaixaErro(f"O valor passa do saldo da parcela ({_reais(saldo)}). Juros e multa entram nos campos próprios.")
    calc = F.encargos_de_atraso(env, parcela, saldo=valor)
    v_juros = _encargo(juros, calc["juros"], "Juros")
    v_multa = _encargo(multa, calc["multa"], "Multa")
    dispensado = calc["total"] - v_juros - v_multa
    if dispensado > 0 and not pode_dispensar_encargos(env):
        raise CaixaErro("Desconto ou isenção de juros e multa só com permissão de administrador do PDV ou do "
                        "Financeiro. Cobre o valor calculado ou chame o gerente.")
    diario = diario_da_forma(env, forma)
    if not linha.parcela_id:
        linha.write({"parcela_id": parcela.id})          # a baixa parcial desconta desta parcela
    pag = F.pagar_ou_receber(env, linha.id, diario.id, valor=valor, encargos={"juros": v_juros, "multa": v_multa})
    parceiro = env["core.parceiro"].browse([mov.parceiro_id]) if mov.parceiro_id else None
    texto = f"Recebimento {mov.nome or ''} parcela {parcela.numero or 1}" + (
        f" — {parceiro.display_name}" if parceiro else "")
    if v_juros or v_multa:
        texto += f" (juros {_reais(v_juros)}, multa {_reais(v_multa)})"
    if dispensado > 0:
        texto += f" — dispensado {_reais(dispensado)}"
    total = valor + v_juros + v_multa
    rec = env["fin.movimento_caixa"].create({
        "sessao_id": sessao.id, "tipo": "recebimento", "valor": total, "forma_id": forma.id, "usuario_id": usuario_id,
        "origem_modelo": "fin.parcela", "origem_id": parcela.id, "motivo": texto[:250], "chave": chave,
        "baixa_id": pag.id if pag else None, "juros": v_juros, "multa": v_multa,
        "desconto_encargos": max(dispensado, ZERO)})
    _log(env, "recebimento", sessao.id, usuario_id,
         {"valor": str(total), "principal": str(valor), "juros": str(v_juros), "multa": str(v_multa),
          "dispensado": str(max(dispensado, ZERO)), "parcela": str(parcela.id), "fatura": mov.nome or "",
          "forma": forma.nome})
    return rec


def estornar_recebimento(env, movimento_id, motivo: str, usuario_id=None):
    """Desfaz um recebimento da sessão aberta: estorna a baixa no Financeiro (a parcela volta a ficar em aberto) e
    tira o valor da forma na conferência."""
    _exigir_financeiro_revisado(env)
    _travar(env, "fin_movimento_caixa", movimento_id)
    rec = env["fin.movimento_caixa"].browse([_id(movimento_id)])
    if not rec or rec.tipo != "recebimento":
        raise CaixaErro("Recebimento não encontrado.")
    texto = _texto(motivo)
    if len(texto) < 3:
        raise CaixaErro("Informe o motivo do estorno, com pelo menos 3 caracteres.")
    sessao = sessao_travada(env, rec.sessao_id)
    ja = env["fin.movimento_caixa"].search(Filter.and_(
        Filter.eq("origem_modelo", "fin.movimento_caixa"), Filter.eq("origem_id", rec.id), Filter.eq("tipo", "estorno")),
        limit=1)
    if ja:
        return ja
    if rec.baixa_id:
        from mooduo.addons.mooduo_fatura import servico as F

        F.estornar_movimento(env, env["fin.movimento"].browse([rec.baixa_id]), justificativa=texto)
    est = env["fin.movimento_caixa"].create({
        "sessao_id": sessao.id, "tipo": "estorno", "valor": rec.valor, "forma_id": rec.forma_id,
        "usuario_id": usuario_id, "origem_modelo": "fin.movimento_caixa", "origem_id": rec.id,
        "motivo": f"Estorno do recebimento — {texto}"[:250]})
    return est


# ------------------------------------------------------------------ conferência e fechamento
def sistema_por_forma(env, sessao, *, exigir_completo=False) -> dict:
    """Valor do sistema por forma: vendas, recebimentos e suprimentos somam; sangrias e estornos tiram; o fundo
    de troco conta como dinheiro."""
    dinheiro = forma_dinheiro(env, sessao.company_id)
    por_forma: dict = {}
    fundo = Decimal(str(sessao.fundo_troco or 0))
    if fundo:
        por_forma[dinheiro.id if dinheiro else None] = fundo
    estrito = financeiro_em_revisao(env) and exigir_completo
    movimentos = env["fin.movimento_caixa"].search(
        Filter.eq("sessao_id", sessao.id), limit=20001 if estrito else 20000)
    if estrito and len(movimentos) > 20000:
        raise CaixaErro("Não foi possível conferir o histórico completo do turno. Nada foi registrado.")
    for m in movimentos:
        if m.tipo not in ENTRADAS + SAIDAS:
            continue
        sinal = 1 if m.tipo in ENTRADAS else -1
        por_forma[m.forma_id] = por_forma.get(m.forma_id, Decimal("0")) + sinal * Decimal(str(m.valor))
    return por_forma


def previa_fechamento(env, sessao_id) -> list[dict]:
    """O que o sistema espera em cada forma, antes da contagem. Não grava nada."""
    sessao = sessao_travada(env, sessao_id)
    linhas = []
    for forma_id, valor in sistema_por_forma(env, sessao, exigir_completo=True).items():
        if forma_id is None:
            continue
        forma = env["pgto.forma"].browse([forma_id])
        linhas.append({"forma_id": forma_id, "nome": forma.nome, "valor_sistema": _dinheiro(valor)})
    return sorted(linhas, key=lambda l: l["nome"] or "")


def _validar_contagens(env, sessao, contagens):
    sistema = sistema_por_forma(env, sessao, exigir_completo=True)
    contados = {_id(k) if not isinstance(k, _uuid.UUID) else k: _dinheiro(v) for k, v in contagens.items()}
    if any(v < 0 for v in contados.values()):
        raise CaixaErro("O valor contado não pode ser negativo.")
    if financeiro_em_revisao(env):
        # Formas históricas desativadas permanecem na conferência se já
        # pertencem ao turno. Não aceitar novas formas inativas ou crediário
        # que a própria interface não oferece.
        for fid in set(sistema) | set(contados):
            if fid is None and fid not in contados:
                continue
            forma = env["pgto.forma"].browse([fid]) if fid is not None else None
            if (not forma or forma.company_id != sessao.company_id
                    or (fid not in sistema and (not forma.ativo or forma.tipo == "crediario"))):
                raise CaixaErro("Forma de pagamento inválida para a conferência desta empresa.")
    # Verificar inclusive valores sem forma e o valor esperado quando o
    # operador informa zero: uma falta também exige lançamento contábil.
    _exigir_caixa_sem_valores_no_lab(env, *sistema.values(), *contados.values())
    return sistema, contados


def validar_fechamento_remoto_no_lab(env, sessao_id, contagens):
    """A mesma validação sob lock antes de registrar o histórico remoto."""
    if financeiro_em_revisao(env):
        _validar_contagens(env, sessao_travada(env, sessao_id), contagens)


def fechar_sessao(env, sessao_id, contagens: dict, usuario_id=None) -> list[dict]:
    """Fecha o caixa conferindo forma a forma. ``contagens``: {forma_id: valor contado}. A diferença do dinheiro vira
    quebra (falta/sobra) e o dinheiro contado volta ao caixa geral (ganchos contábeis da conferência)."""
    sessao = sessao_travada(env, sessao_id)
    sistema, contados = _validar_contagens(env, sessao, contagens)
    with env.conn.transaction() if financeiro_em_revisao(env) else nullcontext():
        linhas = []
        for forma_id in sorted({*sistema.keys(), *contados.keys()}, key=lambda k: str(k or "")):
            if forma_id is None:
                continue
            valor_sistema = _dinheiro(sistema.get(forma_id, 0))
            valor_contado = contados.get(forma_id, Decimal("0.00"))
            criar_zero(env, "fin.sessao_forma", {"sessao_id": sessao.id, "forma_id": forma_id,
                                               "valor_sistema": valor_sistema, "valor_contado": valor_contado})
            linhas.append({"forma_id": forma_id, "valor_sistema": valor_sistema, "valor_contado": valor_contado,
                           "diferenca": valor_contado - valor_sistema})
        total_contado = sum((l["valor_contado"] for l in linhas), Decimal("0"))
        criar_zero(env, "fin.movimento_caixa", {"sessao_id": sessao.id, "tipo": "fechamento", "valor": total_contado,
                                                 "usuario_id": usuario_id})
        encerrar_zero(sessao, usuario_id)
        _log(env, "fechamento", sessao.id, usuario_id,
             {"diferenca_total": str(sum((l["diferenca"] for l in linhas), Decimal("0")))})
        return linhas


def _usuario(env, uid) -> str:
    if not uid:
        return ""
    u = env["core.user"].browse([uid])
    return (u.display_name or getattr(u, "login", "") or "") if u else ""


ROTULO_MOVIMENTO = {"abertura": "Abertura", "venda": "Venda", "recebimento": "Recebimento de título",
                    "suprimento": "Suprimento", "sangria": "Sangria", "estorno": "Estorno", "fechamento": "Fechamento"}


def relatorio(env, sessao_id) -> dict:
    """Relatório do turno (aberto ou fechado): totais por tipo de movimento, conferência por forma e a lista dos
    movimentos. Não grava nada."""
    sessao = env["fin.sessao_caixa"].browse([_id(sessao_id)])
    if not sessao:
        raise CaixaErro("Sessão de caixa não encontrada.")
    caixa = env["fin.caixa"].browse([sessao.caixa_id])
    nomes_forma: dict = {}

    def nome_forma(fid):
        if fid is None:
            return "—"
        if fid not in nomes_forma:
            f = env["pgto.forma"].browse([fid])
            nomes_forma[fid] = f.nome if f else "—"
        return nomes_forma[fid]

    movimentos, totais = [], {t: ZERO for t in ROTULO_MOVIMENTO}
    for m in sorted(env["fin.movimento_caixa"].search(Filter.eq("sessao_id", sessao.id), limit=20000),
                    key=lambda m: (str(m.criado_em or ""), str(m.id))):
        valor = _dinheiro(m.valor)
        if m.tipo in totais and m.tipo not in ("abertura", "fechamento"):
            totais[m.tipo] += valor
        movimentos.append({"id": str(m.id), "tipo": m.tipo, "rotulo": ROTULO_MOVIMENTO.get(m.tipo, m.tipo),
                           "forma": nome_forma(m.forma_id), "valor": valor, "motivo": m.motivo or "",
                           "quando": m.criado_em, "operador": _usuario(env, m.usuario_id),
                           "entrada": m.tipo in ENTRADAS, "saida": m.tipo in SAIDAS,
                           "estornavel": m.tipo == "recebimento" and sessao.estado == "aberta"})
    origem_estorno = {str(m.origem_id) for m in env["fin.movimento_caixa"].search(Filter.and_(
        Filter.eq("sessao_id", sessao.id), Filter.eq("tipo", "estorno"), Filter.eq("origem_modelo", "fin.movimento_caixa")),
        limit=5000)}
    for m in movimentos:
        if m["id"] in origem_estorno:
            m["estornavel"] = False
    # o que é taxa de serviço (comandas) e juros/multa (recebimentos), sem o que foi estornado
    taxa = juros = multa = dispensado = ZERO
    for m in env["fin.movimento_caixa"].search(Filter.eq("sessao_id", sessao.id), limit=20000):
        if m.tipo == "venda":
            taxa += _dinheiro(m.taxa_servico)
        elif m.tipo == "recebimento" and str(m.id) not in origem_estorno:
            juros += _dinheiro(m.juros)
            multa += _dinheiro(m.multa)
            dispensado += _dinheiro(m.desconto_encargos)
    totais["taxa_servico"] = taxa
    totais["venda_sem_taxa"] = totais["venda"] - taxa
    totais["juros"], totais["multa"], totais["encargos_dispensados"] = juros, multa, dispensado
    if sessao.estado == "fechada":
        conferencia = []
        for c in env["fin.sessao_forma"].search(Filter.eq("sessao_id", sessao.id), limit=500):
            conferencia.append({"forma": nome_forma(c.forma_id), "sistema": _dinheiro(c.valor_sistema),
                                "contado": _dinheiro(c.valor_contado),
                                "diferenca": _dinheiro(c.valor_contado) - _dinheiro(c.valor_sistema)})
    else:
        conferencia = [{"forma": nome_forma(fid), "sistema": _dinheiro(v), "contado": None, "diferenca": None}
                       for fid, v in sistema_por_forma(env, sessao).items() if fid is not None]
    conferencia.sort(key=lambda l: l["forma"])
    vendas = env["pos.venda"].search_count(Filter.and_(Filter.eq("sessao_id", sessao.id), Filter.eq("estado", "paga"))) \
        if "pos.venda" in env else 0
    from .models import dinheiro_na_gaveta

    return {
        "sessao_id": str(sessao.id), "estado": sessao.estado, "caixa_id": str(caixa.id),
        "caixa": f"{caixa.codigo} {caixa.nome}", "tipo": tipo_do_caixa(caixa),
        "tipo_rotulo": dict(TIPOS_CAIXA).get(tipo_do_caixa(caixa), ""), "capacidades": capacidades(caixa),
        "aberta_em": sessao.aberta_em, "aberta_por": _usuario(env, sessao.aberta_por),
        "fechada_em": sessao.fechada_em, "fechada_por": _usuario(env, sessao.fechada_por),
        "fundo": _dinheiro(sessao.fundo_troco), "totais": totais, "vendas_pagas": vendas,
        "gaveta": dinheiro_na_gaveta(env, sessao.id) if sessao.estado == "aberta" else None,
        "conferencia": conferencia,
        "diferenca_total": sum((l["diferenca"] for l in conferencia if l["diferenca"] is not None), ZERO),
        "movimentos": movimentos,
        "historico": _historico_computador(env, sessao.id),
    }


def _historico_computador(env, sessao_id) -> list[dict]:
    from .terminal import historico_computador

    return historico_computador(env, sessao_id)


def painel(env) -> list[dict]:
    """Caixas ativos da empresa com o tipo, se estão abertos, quem abriu e o dinheiro na gaveta."""
    from .models import dinheiro_na_gaveta

    abertas = {s.caixa_id: s for s in env["fin.sessao_caixa"].search(Filter.eq("estado", "aberta"), limit=500)}
    saida = []
    for c in env["fin.caixa"].search(Filter.and_(Filter.eq("ativo", True), Filter.eq("company_id", env.company_id)),
                                     order="codigo, nome", limit=200):
        s = abertas.get(c.id)
        tipo = tipo_do_caixa(c)
        saida.append({"id": str(c.id), "codigo": c.codigo, "nome": c.nome, "tipo": tipo,
                      "tipo_rotulo": dict(TIPOS_CAIXA).get(tipo, tipo), "capacidades": capacidades(tipo),
                      "computador": bool(c.terminal_id), "aberta": s is not None,
                      "sessao_id": str(s.id) if s else "", "aberta_em": s.aberta_em if s else None,
                      "aberta_por": _usuario(env, s.aberta_por) if s else "",
                      "gaveta": dinheiro_na_gaveta(env, s.id) if s else None})
    return saida


# ------------------------------------------------------------------ atalho "Receber no caixa" (ordem de serviço)
TIPOS_DO_ATALHO = ("balcao", "recebimento")


def sessao_para_receber(env, usuario_id=None):
    """Turno aberto onde o usuário recebe títulos: o caixa de balcão ou de recebimento que ele abriu; sem usuário (ou
    se ele não abriu nenhum), ``None``. Caixa de PDV e de comandas não entram."""
    if not usuario_id:
        return None
    abertas = list(env["fin.sessao_caixa"].search(Filter.and_(Filter.eq("estado", "aberta"),
                                                              Filter.eq("aberta_por", usuario_id)),
                                                  order="aberta_em desc", limit=50))
    for s in abertas:
        caixa = env["fin.caixa"].browse([s.caixa_id])
        if caixa and caixa.ativo and tipo_do_caixa(caixa) in TIPOS_DO_ATALHO:
            return s
    return None


def receber_ordem(env, ordem_id, usuario_id=None, lancar: bool = False) -> dict:
    """O que o atalho da OS precisa: o turno do usuário, a fatura da OS (``lancar=True`` lança o recebimento da OS
    aberta pelo mesmo caminho do botão Receber) e as parcelas em aberto dela.

    ``{"sessao": turno ou None, "ordem": OS, "fatura_id": id ou None, "titulos": [...], "valor_os": total}``."""
    _exigir_financeiro_revisado(env)
    ordem = env["svc.ordem"].browse([_id(ordem_id)]) if "svc.ordem" in env else None
    if not ordem:
        raise CaixaErro("Ordem de serviço não encontrada nesta empresa.")
    sessao = sessao_para_receber(env, usuario_id)
    if lancar and not ordem.movimento_id:
        if sessao is None:
            raise CaixaErro("Abra um caixa de balcão ou de recebimento antes de receber a OS.")
        if ordem.estado != "aberta":
            raise CaixaErro("Só a OS aberta lança o recebimento.")
        from mooduo.addons.mooduo_service import servico as SV

        SV.receber(env, ordem)
        ordem = env["svc.ordem"].browse([ordem.id])
    fatura_id = ordem.movimento_id
    titulos = titulos_em_aberto(env, fatura_id=fatura_id, limit=200) if fatura_id else []
    return {"sessao": sessao, "ordem": ordem, "fatura_id": fatura_id, "titulos": titulos,
            "valor_os": _dinheiro(getattr(ordem, "total", 0))}


# ------------------------------------------------------------------ comandas do restaurante
def caixa_de_comandas_aberto(env):
    """Sessão aberta do primeiro caixa de comandas da empresa (ou ``None``)."""
    for c in env["fin.caixa"].search(Filter.and_(Filter.eq("ativo", True), Filter.eq("tipo", "comandas"),
                                                 Filter.eq("company_id", env.company_id)), order="codigo", limit=50):
        s = sessao_aberta(env, c.id)
        if s is not None:
            return s
    return None


def registrar_pagamento_comanda(env, pag) -> None:
    """Pagamento recebido da comanda entra como venda na sessão do caixa de comandas aberto (uma vez por pagamento).
    Sem caixa de comandas aberto, o restaurante segue como antes."""
    if (pag.estado or "") != "pago" or "fin.movimento_caixa" not in env:
        return
    if env["fin.movimento_caixa"].search(Filter.and_(Filter.eq("origem_modelo", "rest.pagamento"),
                                                     Filter.eq("origem_id", pag.id)), limit=1):
        return
    sessao = caixa_de_comandas_aberto(env)
    if sessao is None:
        return
    tipo = FORMA_RESTAURANTE.get(pag.forma or "")
    if tipo is None:
        return                                           # pago no aplicativo: não passa pela gaveta
    forma = _forma_do_tipo(env, tipo, {"dinheiro": "Dinheiro", "cartao_credito": "Cartão de crédito",
                                       "cartao_debito": "Cartão de débito", "pix": "PIX"}[tipo])
    comanda = env["rest.comanda"].browse([pag.comanda_id]) if pag.comanda_id else None
    env["fin.movimento_caixa"].create({
        "sessao_id": sessao.id, "tipo": "venda", "valor": _dinheiro(pag.valor), "forma_id": forma.id,
        "origem_modelo": "rest.pagamento", "origem_id": pag.id,
        "motivo": f"Comanda {comanda.nome}" if comanda else "Comanda"})


def baixar_comanda_faturada(env, comanda) -> int:
    """Comanda faturada: os pagamentos que passaram pelo caixa baixam a fatura (gaveta, banco ou operadora contra
    Clientes), até o valor da fatura. Uma vez por pagamento. Devolve quantos pagamentos baixaram."""
    if not comanda.movimento_id:
        return 0
    from mooduo.addons.mooduo_fatura import servico as F

    fatura = env["fin.movimento"].browse([comanda.movimento_id])
    if not fatura or fatura.estado != "lancado" or fatura.estornado:
        return 0
    pags = [p.id for p in env["rest.pagamento"].search(Filter.eq("comanda_id", comanda.id), limit=500)]
    if not pags:
        return 0
    feitos = 0
    for m in env["fin.movimento_caixa"].search(Filter.and_(Filter.eq("origem_modelo", "rest.pagamento"),
                                                           Filter.in_("origem_id", pags)), limit=500):
        if m.baixa_id or not m.forma_id:
            continue
        linhas = [ln for ln in F._linhas(env, fatura) if ln.tipo_linha == "contrapartida"]
        if not linhas:
            break
        residual = F.residual_da_linha(env, linhas[0], fatura)
        valor = min(_dinheiro(m.valor), residual)
        if valor <= 0:
            break                                        # o que passa da fatura é a taxa de serviço (fica no caixa)
        forma = env["pgto.forma"].browse([m.forma_id])
        pag = F.pagar_ou_receber(env, linhas[0].id, diario_da_forma(env, forma).id, valor=valor)
        m.write({"baixa_id": pag.id})
        feitos += 1
    return feitos


def taxa_por_pagamento(env, comanda) -> list[tuple]:
    """[(movimento do caixa, parte que é taxa)] dos pagamentos da comanda que passaram pelo caixa. O consumo é pago
    primeiro (na ordem dos pagamentos, como a baixa da fatura); o que passa do consumo, até a taxa, é a taxa."""
    from mooduo.addons.mooduo_pos_restaurant.conta import conta

    c = conta(env, comanda.id)
    taxa = _dinheiro(c["taxa"])
    if taxa <= 0:
        return []
    pags = [p.id for p in env["rest.pagamento"].search(Filter.eq("comanda_id", comanda.id), limit=500)]
    if not pags:
        return []
    movs = sorted(env["fin.movimento_caixa"].search(Filter.and_(Filter.eq("origem_modelo", "rest.pagamento"),
                                                                Filter.in_("origem_id", pags),
                                                                Filter.eq("tipo", "venda")), limit=500),
                  key=lambda m: (str(m.criado_em or ""), str(m.id)))
    consumo = _dinheiro(c["subtotal"])
    saida, resta_taxa = [], taxa
    for m in movs:
        valor = _dinheiro(m.valor)
        usa = min(valor, consumo)
        consumo -= usa
        parte = min(valor - usa, resta_taxa)
        if parte > 0:
            saida.append((m, parte))
            resta_taxa -= parte
    return saida


def registrar_taxa_servico(env, comanda):
    """Comanda fechada: marca nos movimentos do caixa a parte que é taxa de serviço (o relatório do turno separa da
    venda) e lança a receita da taxa (``auto:taxa_servico_comanda:<comanda>``, uma vez). Devolve o lançamento."""
    if (comanda.estado or "") != "fechada":
        return None
    partes = taxa_por_pagamento(env, comanda)
    if not partes:
        return None
    from mooduo.addons.mooduo_financeiro import lancamentos_auto as L

    por_tipo: dict = {}
    for m, parte in partes:
        if _dinheiro(m.taxa_servico) != parte:
            m.write({"taxa_servico": parte})
        forma = env["pgto.forma"].browse([m.forma_id]) if m.forma_id else None
        tipo = (forma.tipo if forma else None) or "dinheiro"
        por_tipo[tipo] = por_tipo.get(tipo, ZERO) + parte
    return L.lancar_taxa_servico(env, comanda.id, sorted(por_tipo.items()),
                                 nome=f"Taxa de serviço — comanda {comanda.nome}")


def _gancho(records, action) -> None:
    nome = getattr(records, "_name", "")
    if nome not in ("rest.pagamento", "rest.comanda") or not records:
        return
    env = records.env
    for rec in records:
        try:
            with env.conn.transaction():                # o restaurante não pode travar por causa do caixa
                if nome == "rest.pagamento":
                    registrar_pagamento_comanda(env, rec)
                else:
                    if rec.movimento_id:
                        baixar_comanda_faturada(env, rec)
                    registrar_taxa_servico(env, rec)
        except Exception:  # noqa: BLE001
            log.warning("caixa: %s %s não entrou no caixa de comandas", nome, rec.id, exc_info=True)


def instalar_hooks() -> None:
    from mooduo.orm import post_write_hooks

    if _gancho not in post_write_hooks:
        post_write_hooks.append(_gancho)


instalar_hooks()
