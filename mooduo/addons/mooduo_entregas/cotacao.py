"""Cotação de frete por transportadora: a interface comum e a simulação.

Cada transportadora é um módulo instalável próprio (``mooduo_entrega_correios``, ``mooduo_entrega_uber``,
``mooduo_entrega_99``) que depende deste app e expõe ``cotador.criar()`` devolvendo um objeto com:

* ``codigo`` e ``nome`` (ex.: ``"correios"``, ``"Correios"``);
* ``configurado(env) -> bool`` / ``faltando(env) -> list[str]``: credenciais preenchidas em Configurações, ou os
  rótulos exatos dos campos que faltam; ``secao`` é a seção de Configurações do módulo e ``testar(env)`` confere
  as credenciais com uma chamada leve, quando a transportadora permite;
* ``cotar(env, pedido) -> list[OpcaoFrete]``: as opções de preço/prazo, ou levanta ``CotacaoErro`` com texto
  pronto para o operador (nunca com credencial dentro).

A simulação (``simular``) só chama as transportadoras **instaladas**; instalada sem credencial ou com a API fora
do ar vira um aviso na tela, sem quebrar o pedido. Não instalada nem aparece.
"""

from __future__ import annotations

import importlib
import re
from dataclasses import dataclass, field
from decimal import Decimal

# codigo da transportadora -> módulo instalável que a implementa
MODULOS = {
    "correios": "mooduo_entrega_correios",
    "uber": "mooduo_entrega_uber",
    "99": "mooduo_entrega_99",
}


class CotacaoErro(RuntimeError):
    """Falha ao cotar numa transportadora, com texto pronto para o operador. Nunca carrega credencial."""


@dataclass
class Endereco:
    cep: str = ""
    logradouro: str = ""
    numero: str = ""
    complemento: str = ""
    bairro: str = ""
    cidade: str = ""
    uf: str = ""

    @property
    def cep_limpo(self) -> str:
        return re.sub(r"\D", "", self.cep or "")

    def texto(self) -> str:
        """Endereço em uma linha, para as APIs que aceitam texto livre."""
        rua = ", ".join(p for p in [self.logradouro.strip(), self.numero.strip()] if p)
        if self.complemento.strip():
            rua = f"{rua} - {self.complemento.strip()}" if rua else self.complemento.strip()
        cidade_uf = "/".join(p for p in [self.cidade.strip(), self.uf.strip()] if p)
        return ", ".join(p for p in [rua, self.bairro.strip(), cidade_uf, self.cep_limpo] if p)


@dataclass
class Pacote:
    peso_kg: Decimal = Decimal("1")
    comprimento_cm: Decimal = Decimal("20")
    largura_cm: Decimal = Decimal("15")
    altura_cm: Decimal = Decimal("10")
    valor_declarado: Decimal = Decimal("0")


@dataclass
class PedidoCotacao:
    origem: Endereco
    destino: Endereco
    pacote: Pacote = field(default_factory=Pacote)


@dataclass
class OpcaoFrete:
    transportadora: str          # codigo (ex.: "correios")
    servico: str                 # nome para a tela (ex.: "SEDEX", "Uber Direct")
    preco: Decimal
    prazo: str = ""              # texto pronto (ex.: "2 dias úteis", "cerca de 45 min")
    referencia: str = ""         # id da cotação na transportadora, quando houver (quote_id)
    validade: str = ""           # até quando a cotação vale, texto pronto


@dataclass
class ResultadoTransportadora:
    codigo: str
    nome: str
    situacao: str                # "ok" | "sem_configuracao" | "erro"
    opcoes: list[OpcaoFrete] = field(default_factory=list)
    mensagem: str = ""           # aviso para a tela quando não é "ok"


def instalados(env) -> set[str]:
    """Módulos instalados no servidor (a mesma fonte da guarda das rotas sob demanda)."""
    try:
        return {r[0] for r in env.conn.execute(
            "SELECT name FROM mooduo_module_state WHERE state = 'installed'")}
    except Exception:  # noqa: BLE001 — banco sem a tabela: nenhuma transportadora
        return set()


def cotadores(env, modulos_instalados: set[str] | None = None) -> list:
    """Os cotadores das transportadoras instaladas, na ordem de ``MODULOS``."""
    ativos = instalados(env) if modulos_instalados is None else modulos_instalados
    out = []
    for _codigo, modulo in MODULOS.items():
        if modulo not in ativos:
            continue
        cotador = importlib.import_module(f"mooduo.addons.{modulo}.cotador").criar()
        out.append(cotador)
    return out


def simular(env, pedido: PedidoCotacao, modulos_instalados: set[str] | None = None) -> list[ResultadoTransportadora]:
    """Cota em todas as transportadoras instaladas. Uma que falha não derruba as outras nem o pedido."""
    resultados = []
    for cotador in cotadores(env, modulos_instalados):
        if not cotador.configurado(env):
            faltam = cotador.faltando(env) if hasattr(cotador, "faltando") else []
            detalhe = f"Falta preencher: {', '.join(faltam)}. " if faltam else "Sem credenciais. "
            resultados.append(ResultadoTransportadora(
                cotador.codigo, cotador.nome, "sem_configuracao",
                mensagem=f"{cotador.nome} instalado, mas ainda não dá para cotar. {detalhe}"
                         f"Informe em Configurações › {getattr(cotador, 'secao', cotador.nome)} e simule de novo — "
                         f"vale na hora, sem reiniciar."))
            continue
        try:
            opcoes = cotador.cotar(env, pedido)
        except CotacaoErro as exc:
            resultados.append(ResultadoTransportadora(cotador.codigo, cotador.nome, "erro", mensagem=str(exc)))
        except Exception:  # noqa: BLE001 — API fora do ar ou resposta estranha: aviso, não erro 500
            resultados.append(ResultadoTransportadora(
                cotador.codigo, cotador.nome, "erro",
                mensagem=f"Não foi possível cotar na {cotador.nome} agora. Tente de novo em instantes."))
        else:
            resultados.append(ResultadoTransportadora(cotador.codigo, cotador.nome, "ok", opcoes=opcoes))
    return resultados


# --------------------------------------------------------------------------- do pedido de venda para a cotação
def _endereco_da_empresa(env) -> Endereco:
    empresa = env["core.company"].browse([env.company_id]) if env.company_id else None
    if not empresa:
        return Endereco()
    return Endereco(cep=empresa.cep or "", logradouro=empresa.logradouro or "", numero=empresa.numero or "",
                    complemento=empresa.complemento or "", bairro=empresa.bairro or "",
                    cidade=empresa.municipio or "", uf=empresa.uf or "")


def _endereco_do_parceiro(parceiro) -> Endereco:
    if not parceiro:
        return Endereco()
    return Endereco(cep=getattr(parceiro, "cep", "") or "", logradouro=getattr(parceiro, "logradouro", "") or "",
                    numero=getattr(parceiro, "numero", "") or "", bairro=getattr(parceiro, "bairro", "") or "",
                    cidade=getattr(parceiro, "cidade", "") or "", uf=getattr(parceiro, "estado", "") or "")


def pacote_padrao(env) -> Pacote:
    """Peso e dimensões padrão da empresa (Configurações › Entregas › Simulação de frete).

    O produto não tem peso/dimensões no cadastro, então a simulação parte destes padrões e o operador ajusta
    na tela antes de cotar.
    """
    from ..mooduo_settings.models import get_values

    valores = get_values(env, ["entregas.peso_padrao_kg", "entregas.comprimento_padrao_cm",
                               "entregas.largura_padrao_cm", "entregas.altura_padrao_cm"])

    def _dec(chave: str, padrao: str) -> Decimal:
        try:
            d = Decimal(str(valores.get(chave) or padrao).replace(",", "."))
        except Exception:  # noqa: BLE001
            return Decimal(padrao)
        return d if d > 0 else Decimal(padrao)

    return Pacote(peso_kg=_dec("entregas.peso_padrao_kg", "1"),
                  comprimento_cm=_dec("entregas.comprimento_padrao_cm", "20"),
                  largura_cm=_dec("entregas.largura_padrao_cm", "15"),
                  altura_cm=_dec("entregas.altura_padrao_cm", "10"))


def do_pedido(env, pedido_id, *, cep_destino: str = "", pacote: Pacote | None = None) -> PedidoCotacao:
    """Monta a cotação a partir do pedido de venda: origem é a empresa, destino é o cliente do pedido.

    ``cep_destino`` (digitado na simulação) ganha do CEP do cadastro do cliente. O valor declarado é o total
    do pedido.
    """
    pedido = env["venda.pedido"].browse([pedido_id])
    parceiro = env["core.parceiro"].browse([pedido.parceiro_id]) if pedido and pedido.parceiro_id else None
    destino = _endereco_do_parceiro(parceiro)
    if cep_destino.strip():
        destino.cep = cep_destino.strip()
    pacote = pacote or pacote_padrao(env)
    if pedido and not pacote.valor_declarado:
        pacote.valor_declarado = Decimal(str(pedido.total or 0))
    return PedidoCotacao(origem=_endereco_da_empresa(env), destino=destino, pacote=pacote)


# --------------------------------------------------------------------------- estado e escolha do frete
def situacao_transportadoras(env, modulos_instalados: set[str] | None = None) -> list[dict]:
    """Estado de cada transportadora instalada, para a tela mostrar antes mesmo de simular.

    ``situacao``: "pronta" (credenciais preenchidas), "sem_configuracao" (com os campos que faltam) ou
    "aguardando_documentacao" (99: credenciais podem ficar salvas, cotação ainda não ligada).
    """
    out = []
    for cotador in cotadores(env, modulos_instalados):
        faltam = cotador.faltando(env) if hasattr(cotador, "faltando") else []
        if getattr(cotador, "aguardando_documentacao", False):
            situacao = "aguardando_documentacao"
            mensagem = ("Cotação ainda não ligada: depende da documentação completa da conta empresarial "
                        "aprovada. As credenciais já podem ficar salvas.")
        elif faltam:
            situacao = "sem_configuracao"
            mensagem = f"Falta preencher: {', '.join(faltam)}."
        else:
            situacao = "pronta"
            mensagem = "Credenciais preenchidas. Pronta para cotar."
        out.append({"codigo": cotador.codigo, "nome": cotador.nome,
                    "secao": getattr(cotador, "secao", cotador.nome),
                    "situacao": situacao, "faltando": faltam, "mensagem": mensagem,
                    "pode_testar": situacao == "pronta"})
    return out


def aplicar_frete_no_pedido(env, pedido_id, opcao: OpcaoFrete, cep_destino: str = "") -> None:
    """Grava a opção escolhida no pedido de venda: o valor soma no total da compra (e vai para a fatura).

    É o ponto que o fechamento da compra (site/portal) e a tela de simulação usam depois que o cliente
    informa o CEP e escolhe a transportadora. Sem opção (nenhuma transportadora configurada), o pedido fica
    como está: frete a combinar, sem quebrar a compra.
    """
    pedido = env["venda.pedido"].browse([pedido_id])
    if not pedido:
        raise CotacaoErro("Pedido não encontrado para aplicar o frete.")
    if pedido.estado == "cancelado":
        raise CotacaoErro("Pedido cancelado não recebe frete.")
    pedido.write({
        "frete_valor": opcao.preco,
        "frete_transportadora": opcao.transportadora,
        "frete_servico": opcao.servico,
        "frete_prazo": opcao.prazo or None,
        "frete_cep_destino": re.sub(r"\D", "", cep_destino or "") or None,
        "frete_referencia": opcao.referencia or None,
    })


def limpar_frete_do_pedido(env, pedido_id) -> None:
    """Volta o pedido para frete a combinar (sem valor de frete no total)."""
    pedido = env["venda.pedido"].browse([pedido_id])
    if pedido:
        pedido.write({"frete_valor": None, "frete_transportadora": None, "frete_servico": None,
                      "frete_prazo": None, "frete_cep_destino": None, "frete_referencia": None})
