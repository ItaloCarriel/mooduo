"""Conferência dos dígitos verificadores de CPF, CNPJ e código de barras (GTIN).

Só confere o que é digitado ao salvar: cadastros antigos não são mexidos por aqui.
"""

from __future__ import annotations

CPF_CONSUMIDOR = "00000000000"      # "consumidor final" do caixa (000.000.000-00): não é um CPF de pessoa, mas é aceito


def so_digitos(valor) -> str:
    return "".join(ch for ch in str(valor or "") if ch.isdigit())


def cpf_valido(valor) -> bool:
    """CPF com 11 números e os dois dígitos verificadores corretos (sequência repetida, como 111.111.111-11, não vale)."""
    c = so_digitos(valor)
    if len(c) != 11 or c == c[0] * 11:
        return False
    for tam in (9, 10):
        soma = sum(int(c[i]) * (tam + 1 - i) for i in range(tam))
        dv = (soma * 10) % 11 % 10
        if dv != int(c[tam]):
            return False
    return True


def cnpj_valido(valor) -> bool:
    """CNPJ com 14 números e os dois dígitos verificadores corretos."""
    c = so_digitos(valor)
    if len(c) != 14 or c == c[0] * 14:
        return False

    def dv(nums: str, pesos: list[int]) -> str:
        r = sum(int(n) * p for n, p in zip(nums, pesos)) % 11
        return "0" if r < 2 else str(11 - r)

    d1 = dv(c[:12], [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2])
    d2 = dv(c[:12] + d1, [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2])
    return c[12:] == d1 + d2


def gtin_valido(valor) -> bool:
    """GTIN-8, 12 (UPC), 13 (EAN) ou 14 só com números e o dígito verificador (módulo 10) correto."""
    g = str(valor or "").strip()
    if not g.isascii() or not g.isdigit() or len(g) not in (8, 12, 13, 14):
        return False
    soma = sum(int(d) * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(g[:-1])))
    return (10 - soma % 10) % 10 == int(g[-1])


def conferir_cpf_ou_cnpj(valor, rotulo: str = "CPF/CNPJ") -> None:
    """Levanta ValueError com a mensagem para o usuário quando o CPF (11 números) ou o CNPJ (14) está errado."""
    d = so_digitos(valor)
    if not d or d == CPF_CONSUMIDOR:
        return
    if len(d) == 11:
        if not cpf_valido(d):
            raise ValueError(f"{rotulo} inválido: confira os números (os dois últimos são dígitos de controle).")
    elif len(d) == 14:
        if not cnpj_valido(d):
            raise ValueError(f"{rotulo} inválido: confira os números (os dois últimos são dígitos de controle).")
