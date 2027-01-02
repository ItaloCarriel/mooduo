"""Validação documental isolada da NT 2026.012 v1.00 (NF-e/NFC-e).

Recebe valores explícitos de um cálculo já validado. Não calcula tributos,
não modifica valores antigos, não gera XML e não é chamada pelo emissor.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

ZERO = Decimal(0)
CENT = Decimal("0.01")

# Cronograma da p. 3, separado por ambiente da autorização.
_CRONOGRAMA = {
    1: (date(2027, 3, 15), date(2027, 4, 5)),
    2: (date(2027, 1, 25), date(2027, 3, 15)),
}


@dataclass(frozen=True)
class Pendencia:
    campo: str
    mensagem: str
    item: int | None = None
    codigo_nt: int | None = None


# campo bruto, código de ausência obrigatória, trio de regras quando fornecido
_COMPONENTES = (
    ("vFrete", 1372, 1376, 1377, 1378, "frete"),
    ("vSeg", 1373, 1379, 1380, 1381, "seguro"),
    ("vDesc", 1374, 1382, 1383, 1384, "desconto"),
    ("vOutro", 1375, 1385, 1386, 1387, "outras despesas"),
)
_TOTAIS = (
    ("vProdFinal", 1388),
    ("vDescLiq", 1390),
    ("vDescFinal", 1392),
    ("vFreteLiq", 1394),
    ("vFreteFinal", 1396),
    ("vSegLiq", 1398),
    ("vSegFinal", 1400),
    ("vOutroLiq", 1402),
    ("vOutroFinal", 1404),
)
_CAMPOS_ITEM = {"vUnComFinal"} | {campo for campo, _ in _TOTAIS}
_CAMPOS_TOTAL = {campo + "Tot" for campo, _ in _TOTAIS}


def fase_nt(data_autorizacao: date, ambiente: int) -> str:
    """Calendário do ambiente de autorização, não competência ou data do pagamento."""
    if type(data_autorizacao) is not date or type(ambiente) is not int or ambiente not in _CRONOGRAMA:
        raise ValueError("Informe data local de autorização e ambiente fiscal 1 ou 2.")
    inicio, obrigatorio = _CRONOGRAMA[ambiente]
    if data_autorizacao < inicio:
        return "anterior"
    return "obrigatorio" if data_autorizacao >= obrigatorio else "opcional"


def _valor(dados: Mapping, campo: str, *, casas: int = 2, inteiros: int = 13) -> Decimal | None:
    if campo not in dados or dados[campo] is None:
        return None
    bruto = dados[campo]
    if isinstance(bruto, bool) or not isinstance(bruto, (str, Decimal, int)):
        raise TypeError(f"{campo}: use valor decimal exato, sem float.")
    try:
        v = Decimal(bruto)
    except ArithmeticError as exc:
        raise ValueError(f"{campo}: valor decimal inválido.") from exc
    if not v.is_finite() or v < ZERO or v >= Decimal(10) ** inteiros or v.as_tuple().exponent < -casas:
        raise ValueError(f"{campo}: valor fora do domínio ou precisão do leiaute.")
    return v


def _precisa(dados, campo, **precisao):
    v = _valor(dados, campo, **precisao)
    if v is None:
        raise ValueError(f"{campo}: informe o valor fiscal original.")
    return v


def somar_valores_finais(itens: Sequence[Mapping]) -> dict[str, Decimal]:
    """Totaliza somente campos novos presentes em algum item, inclusive zero explícito."""
    out = {}
    for campo, _ in _TOTAIS:
        vals = [_valor(i, campo) for i in itens]
        if any(v is not None for v in vals):
            out[campo + "Tot"] = sum((v for v in vals if v is not None), ZERO)
            _valor(out, campo + "Tot")
    return out


def validar_valores_finais(*, modelo: int, finalidade: int, data_autorizacao: date, ambiente: int,
                          itens: Sequence[Mapping], totais: Mapping) -> tuple[Pendencia, ...]:
    """Pré-validação dos grupos I/W; códigos NT são referências, não respostas SEFAZ."""
    if type(modelo) is not int or modelo not in (55, 65):
        raise ValueError("O recorte da NT 2026.012 atende apenas NF-e e NFC-e.")
    if type(finalidade) is not int or finalidade not in (1, 2, 3, 4, 5, 6):
        raise ValueError("Finalidade da NF-e inválida.")
    if not itens:
        raise ValueError("Informe ao menos um item.")
    fase = fase_nt(data_autorizacao, ambiente)
    erros: list[Pendencia] = []

    if fase == "anterior":
        if any(k in item and item[k] is not None for item in itens for k in _CAMPOS_ITEM) or any(
            k in totais and totais[k] is not None for k in _CAMPOS_TOTAL
        ):
            return (Pendencia("NT 2026.012", "Campos de valor final ainda não previstos neste ambiente e data."),)
        return ()

    for n, item in enumerate(itens, 1):
        def erro(campo, msg, codigo=None, n_item=n):
            erros.append(Pendencia(campo, msg, n_item, codigo))

        produto = _precisa(item, "vProd")
        unit = _valor(item, "vUnComFinal", casas=10, inteiros=11)
        final = _valor(item, "vProdFinal")
        if fase == "obrigatorio" and (unit is None or final is None):
            erro("vProdFinal", "Informe o valor unitário e total final do produto.", 1369)
        elif (unit is None) != (final is None):
            erro("vProdFinal", "Informe os dois campos do grupo de valor final.")
        if final is not None:
            if finalidade == 1 and unit is not None:
                qtd = _precisa(item, "qCom", casas=4, inteiros=11)
                esperado = (unit * qtd).quantize(CENT, ROUND_HALF_UP)
                if abs(final - esperado) > CENT:
                    erro("vProdFinal", "Valor final difere do unitário final × quantidade.", 1370)
            if final < produto:
                erro("vProdFinal", "Valor final do produto menor que o valor bruto.", 1371)
        for bruto, obrig, ausente, menor, maior, rotulo in _COMPONENTES:
            v = _valor(item, bruto)
            liq = _valor(item, bruto + "Liq")
            fin = _valor(item, bruto + "Final")
            if (liq is not None or fin is not None) and v is None:
                erro(bruto, f"Informe o valor original de {rotulo}.", ausente)
            if liq is not None and v is not None and liq > v:
                erro(bruto + "Liq", f"Valor líquido de {rotulo} maior que o bruto.", menor)
            if fin is not None and v is not None and v > fin:
                erro(bruto + "Final", f"Valor bruto de {rotulo} maior que o final.", maior)
            if fase == "obrigatorio" and v is not None and v > ZERO and fin is None:
                erro(bruto + "Final", f"Informe o valor final de {rotulo}.", obrig)
            if (liq is None) != (fin is None):
                erro(bruto + "Final", f"Informe os valores líquido e final de {rotulo} no mesmo grupo.")

    calculados = somar_valores_finais(itens)
    for campo, codigo in _TOTAIS:
        nome = campo + "Tot"
        total = _valor(totais, nome)
        soma = calculados.get(nome)
        if soma is not None and total is None:
            erros.append(Pendencia(nome, f"Informe o total {nome}.", codigo_nt=codigo))
        elif total is not None and total != (soma if soma is not None else ZERO):
            erros.append(Pendencia(nome, f"{nome} difere da soma dos itens.", codigo_nt=codigo + 1))
    return tuple(erros)
