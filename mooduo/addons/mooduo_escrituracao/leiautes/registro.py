"""Linha do SPED: pipe nas pontas, campo vazio permanece, decimal com vírgula, Latin-1."""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP


def texto(valor, tamanho: int = 255) -> str:
    """Alfanumérico do Guia 3.2.2: sem pipe, sem controle, sem espaço nas pontas."""
    if valor is None:
        return ""
    s = str(valor).replace("|", " ").replace("\r", " ").replace("\n", " ").strip()
    s = "".join(ch for ch in s if ord(ch) >= 32)
    return s[:tamanho]


def data(valor) -> str:
    if valor is None or valor == "":
        return ""
    if hasattr(valor, "strftime"):
        return valor.strftime("%d%m%Y")
    s = str(valor)[:10]
    if len(s) == 10 and s[4] == "-":
        return f"{s[8:10]}{s[5:7]}{s[0:4]}"
    return texto(s, 8)


def numero(valor, casas: int = 2) -> str:
    if valor is None or valor == "":
        return ""
    q = Decimal("1") if casas == 0 else Decimal(10) ** -casas
    n = Decimal(str(valor)).quantize(q, ROUND_HALF_UP)
    if casas == 0:
        return str(int(n))
    sinal = "-" if n < 0 else ""
    inteiro, frac = f"{abs(n):.{casas}f}".split(".")
    return f"{sinal}{inteiro},{frac}"


def dinheiro(valor) -> str:
    """Valor obrigatório. Ausente vira zero."""
    return numero(valor or 0, 2)


def linha(codigo: str, *campos: str) -> str:
    partes = [texto(codigo, 4), *[texto(c) if not isinstance(c, str) else c for c in campos]]
    return "|" + "|".join(partes) + "|"


def codificar(linhas: list[str]) -> bytes:
    """Latin-1. Caractere que não cabe é trocado. Sem linha em branco."""
    corpo = "\r\n".join(ln for ln in linhas if ln.strip()) + "\r\n"
    return corpo.encode("latin-1", errors="replace")
