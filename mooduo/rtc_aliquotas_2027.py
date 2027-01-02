"""Referência isolada do Ato Conjunto RFB/CGIBS 29/2026 (arts. 2–8).

Não classifica produto/operação, não determina tributo devido, não emite DFe,
não cobra, não altera cadastros. Somente percentuais para revisão.
"""
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation, localcontext
from types import MappingProxyType

D = Decimal
ATO_28 = "https://cgibs.gov.br/upload/arquivos/202612/29230731-ato-conjunto-rfb-cgibs-28-29-12-dou.pdf"
ATO_29 = "https://cgibs.gov.br/upload/arquivos/202612/29230730-ato-conjunto-rfb-cgibs-29-29-12-dou.pdf"
ATO_28_SHA256 = "bb3566f200753e251119cb0eb0a519fe4c87b5826b30fbbac0ad853cd165644a"
ATO_29_SHA256 = "d4cd95924465bbd3b34b834c5cc10b6192087bf9b96a0f55fd4766ad2413ed95"
PUBLICADO_EM = date(2026, 12, 29)
INICIO = date(2027, 1, 1)
FIM = date(2027, 12, 31)
FIM_TRANSICAO = date(2027, 2, 28)
CBS_REFERENCIA = D("10.5")
REDUTOR_CBS_PP = D("0.1")
IBS_UF = IBS_MUN = D("0.05")
REDUTOR_PUBLICO = D("39.7")
MIL_PONTO = D("0.001")


@dataclass(frozen=True)
class Aliquotas:
    cbs: Decimal
    ibs_uf: Decimal
    ibs_mun: Decimal

    @property
    def ibs_distrital(self) -> Decimal:
        return self.ibs_uf + self.ibs_mun

    @property
    def agregado(self) -> Decimal:
        return self.cbs + self.ibs_distrital


# Chaves são incisos do art. 5º, NUNCA NCM, CST ou dedução automática.
ART5 = MappingProxyType({
    "I": Aliquotas(D("10.746"), D("0.052"), D("0.052")),
    "II": Aliquotas(D("8.766"), D("0.042"), D("0.042")),
    "III": Aliquotas(D("0.990"), D("0.005"), D("0.005")),
    "IV": Aliquotas(D("2.060"), D("0.010"), D("0.010")),
    "V": Aliquotas(D("0.524"), D("0.003"), D("0.003")),
    "VI": Aliquotas(D("3.616"), D("0.017"), D("0.017")),
    "VII": Aliquotas(D("3.616"), D("0.017"), D("0.017")),
})


@dataclass(frozen=True)
class Referencia:
    data_fato: date
    aliquotas: Aliquotas
    base_legal: str
    etapa: str
    # Mesmo pós-transição o resultado não é montante exigível nem validação de contribuinte.
    aplicar_automaticamente: bool = False


def _data(data: date, transicao_vigente: bool) -> str:
    if type(data) is not date or not INICIO <= data <= FIM:
        raise ValueError("Referência restrita a fatos geradores do ano de 2027.")
    if data <= FIM_TRANSICAO:
        if transicao_vigente is not True:
            raise ValueError("Confirme a vigência do acordo judicial antes de usar a referência de transição.")
        return "transicao_documental_sem_cobranca"
    return "apos_transicao_revisar_exigibilidade"


def _percentual(valor: Decimal | str | int) -> Decimal:
    if isinstance(valor, bool) or not isinstance(valor, (Decimal, str, int)):
        raise ValueError("Informe o percentual explícito em Decimal, texto decimal ou inteiro.")
    try:
        n = D(valor)
    except (InvalidOperation, ValueError):
        raise ValueError("Percentual inválido.") from None
    if not n.is_finite() or not D(0) <= n <= D(100):
        raise ValueError("Percentual inválido.")
    return n


def arredondar_pp(valor: Decimal | str | int) -> Decimal:
    """Art. 7: três casas de ponto percentual, empate para cima."""
    with localcontext() as ctx:
        ctx.prec = 40
        return _percentual(valor).quantize(MIL_PONTO, ROUND_HALF_UP)


def _redutor(aliquota: Decimal, redutor: Decimal) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = 40
        return arredondar_pp(aliquota * (D(100) - redutor) / D(100))


def referencia_ordinaria(data: date, *, transicao_vigente: bool, enquadramento_confirmado: bool,
                         ausencia_lei_especifica_confirmada: bool, compra_publica_elegivel: bool,
                         aliquota_lei_especifica: Decimal | str | int | None = None,
                         fonte_lei_especifica: str | None = None) -> Referencia:
    """Caso ordinário sem benefício diferenciado ou regime específico.

    O chamador deve confirmar o enquadramento e a alternativa legal do art. 3º;
    a função não procura lei superveniente nem presume ausência por omissão.
    O redutor público só é aplicado após verificação explícita das exceções.
    """
    etapa = _data(data, transicao_vigente)
    if enquadramento_confirmado is not True or type(compra_publica_elegivel) is not bool:
        raise ValueError("Confirme o enquadramento ordinário e a elegibilidade do redutor público.")
    if aliquota_lei_especifica is None:
        if ausencia_lei_especifica_confirmada is not True or fonte_lei_especifica is not None:
            raise ValueError("Confirme ausência de lei específica ou informe a lei e sua alíquota vigente.")
        base = CBS_REFERENCIA
        regra = "Ato 29/2026 arts. 2–4; ausência de lei específica confirmada pelo chamador"
    else:
        if (ausencia_lei_especifica_confirmada is not False or not isinstance(fonte_lei_especifica, str)
                or not fonte_lei_especifica.strip()):
            raise ValueError("Identifique a lei específica vigente sem aplicar simultaneamente a referência subsidiária.")
        # Não interpreta nem valida o instrumento informado.
        base = _percentual(aliquota_lei_especifica)
        regra = "Ato 29/2026 arts. 3–4; lei específica informada: " + fonte_lei_especifica.strip()
    if base < REDUTOR_CBS_PP:
        raise ValueError("A alíquota informada é incompatível com o caso ordinário deste recorte.")
    with localcontext() as ctx:
        ctx.prec = 40
        taxas = Aliquotas(arredondar_pp(base - REDUTOR_CBS_PP), arredondar_pp(IBS_UF), arredondar_pp(IBS_MUN))
    if compra_publica_elegivel:
        taxas = Aliquotas(*(_redutor(v, REDUTOR_PUBLICO) for v in (taxas.cbs, taxas.ibs_uf, taxas.ibs_mun)))
        regra += "; arts. 6–7, elegibilidade e exceções confirmadas pelo chamador"
    return Referencia(data, taxas, regra, etapa)


def referencia_art5(data: date, inciso: str, *, transicao_vigente: bool,
                    enquadramento_confirmado: bool, compra_publica_elegivel: bool) -> Referencia:
    """Percentuais individualizados publicados. Não identifica operações elegíveis."""
    etapa = _data(data, transicao_vigente)
    if enquadramento_confirmado is not True or compra_publica_elegivel is not False:
        raise ValueError("Confirme o inciso e a ausência de redução cumulativa; demais casos exigem revisão.")
    if not isinstance(inciso, str) or inciso not in ART5:
        raise ValueError("Informe inciso I a VII do art. 5º após revisão do enquadramento.")
    return Referencia(data, ART5[inciso], f"Ato 29/2026 art. 5º, inciso {inciso}", etapa)
