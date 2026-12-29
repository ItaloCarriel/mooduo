"""Validação documental isolada da NT CT-e 2027.001 v1.00.

Não determina tributo, não calcula cobrança, não emite e não modifica XML.
Somente CT-e normal/OS (57/67); CT-e Simplificado requer revisão da
divergência entre os nomes das tags da NT e do XSD oficial.
"""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

INICIO_HOMOLOGACAO = date(2027, 2, 8)
INICIO_PRODUCAO = date(2027, 3, 1)
CENTAVO = Decimal("0.01")
MAXIMO = Decimal("9999999999999.99")


@dataclass(frozen=True)
class Resultado:
    total_documental: tuple[Decimal, ...]
    campos_novos_disponiveis: bool
    somente_simulacao: bool = True


def _valor(v, nome):
    if isinstance(v, (bool, float)) or v is None:
        raise ValueError(f"{nome}: informe valor decimal explícito.")
    try:
        d = Decimal(str(v))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"{nome}: valor decimal inválido.") from exc
    if not d.is_finite() or not 0 <= d <= MAXIMO or d != d.quantize(CENTAVO):
        raise ValueError(f"{nome}: informe valor não negativo com até duas casas decimais.")
    return d


def _contexto(modelo, ambiente, emissao):
    if type(modelo) is not int or modelo not in (57, 67):
        raise ValueError("Este recorte cobre exclusivamente CT-e modelo 57 e CT-e OS modelo 67.")
    if type(ambiente) is not int or ambiente not in (1, 2):
        raise ValueError("Informe o ambiente fiscal (1 produção, 2 homologação).")
    if type(emissao) is not date:
        raise ValueError("Informe a data documental de emissão.")
    return INICIO_PRODUCAO if ambiente == 1 else INICIO_HOMOLOGACAO


def conferir_total(*, modelo, ambiente, emissao, v_tprest, v_ibs, v_cbs, v_tot_dfe):
    """Compara apenas valores documentais explícitos (RV 365, NT p.3 e p.7).

    A janela até fevereiro não soma os destaques de teste em produção.
    Na homologação durante a transição, os dois cenários são aceitos
    neste comparador; nunca convertemos uma simulação em valor a cobrar.
    Os tributos informados devem ter sido apurados pelo fluxo fiscal;
    ausentes não são inferidos como zero.
    """
    inicio = _contexto(modelo, ambiente, emissao)
    bruto, ibs, cbs, total = (_valor(v, n) for v, n in (
        (v_tprest, "vTPrest"), (v_ibs, "vIBS"), (v_cbs, "vCBS"), (v_tot_dfe, "vTotDFe")))
    regular = _valor(bruto + ibs + cbs, "total com IBS/CBS")
    if emissao < INICIO_PRODUCAO:
        esperados = (bruto,) if ambiente == 1 else tuple(dict.fromkeys((bruto, regular)))
    else:
        esperados = (regular,)
    if total not in esperados:
        raise ValueError("Conferência RV 365: total do DF-e diverge da composição documental do período.")
    return Resultado(esperados, emissao >= inicio)


def conferir_campos_novos(*, modelo, ambiente, emissao, prestacao_final=None,
                          receber_liquido=None, receber_final=None, componentes=()):
    """Confere disponibilidade e formato dos campos opcionais novos.

    Componentes são pares (vCompLiq, vCompFinal). Preserva os valores
    explícitos; sem ratear IBS/CBS entre prestação, recebimento e itens.
    Nenhuma validação completa de XSD ou obrigatoriedade global alegada.
    """
    inicio = _contexto(modelo, ambiente, emissao)
    valores = [("vTPrestFinal", prestacao_final), ("vRecLiq", receber_liquido),
               ("vRecFinal", receber_final)]
    for indice, par in enumerate(componentes, 1):
        if not isinstance(par, (list, tuple)) or len(par) != 2:
            raise ValueError("Informe o par líquido/final do componente.")
        valores.extend(((f"Comp {indice} vCompLiq", par[0]), (f"Comp {indice} vCompFinal", par[1])))
    presentes = [(nome, v) for nome, v in valores if v is not None]
    if presentes and emissao < inicio:
        raise ValueError("Campos da NT CT-e 2027.001 ainda indisponíveis nessa data e ambiente.")
    return tuple((nome, _valor(v, nome)) for nome, v in presentes)


def conferir_complementos(*, modelo, ambiente, emissao, tipo, quantidade):
    """RV 1119 na data de implantação; não gera nem valida chave fiscal."""
    inicio = _contexto(modelo, ambiente, emissao)
    if type(tipo) is not int or tipo not in (0, 1, 3):
        raise ValueError("Tipo de CT-e fora do escopo de conferência.")
    if type(quantidade) is not int or quantidade < 0:
        raise ValueError("Quantidade de referências inválida.")
    if tipo == 1 and emissao >= inicio and quantidade > 1:
        raise ValueError("Conferência RV 1119: CT-e complementar aceita apenas um documento referenciado.")
