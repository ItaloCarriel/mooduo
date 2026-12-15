"""Avaliador de expressões das receitas do Personalizador 3D (etapa E2), sem eval nem exec.

Só aritmética: números, + - * / (também × ÷ −), parênteses, min(...), max(...) e referências $parametro. O mesmo
avaliador existe em JavaScript ("motor/expressoes.js") e os dois rodam a mesma bateria de casos
("motor/testes/expressoes_casos.json"): mesma entrada, mesmo resultado ou o mesmo código de erro.

Gramática::

    expr    := termo (("+" | "-") termo)*
    termo   := unario (("*" | "/") unario)*
    unario  := ("-" | "+") unario | primario
    primario:= NUMERO | $ref | ("min" | "max") "(" expr ("," expr)* ")" | "(" expr ")"
"""

from __future__ import annotations

import math
import re

LEN_MAX = 200
PROFUNDIDADE_MAX = 20
_BRANCO = re.compile(r"[ \t\n\r]*")
_ALIAS = {"×": "*", "÷": "/", "−": "-"}
_TOKEN = re.compile(r"[ \t\n\r]*(?:([0-9]+(?:\.[0-9]*)?|\.[0-9]+)|\$([a-z][a-z0-9_]{0,29})|([a-z]+)|(.))", re.S)


class ErroExpressao(ValueError):
    """codigo: expressao_invalida, divisao_por_zero ou parametro_desconhecido; motivo: detalhe curto; ref: o $parametro."""

    def __init__(self, codigo: str, motivo: str = "", ref: str | None = None):
        super().__init__(f"{codigo}: {motivo}" if motivo else codigo)
        self.codigo, self.motivo, self.ref = codigo, motivo, ref


def _tokens(texto: str) -> list[tuple[str, object]]:
    if not isinstance(texto, str):
        raise ErroExpressao("expressao_invalida", "nao_e_texto")
    if len(texto) > LEN_MAX:
        raise ErroExpressao("expressao_invalida", "longa_demais")
    texto = "".join(_ALIAS.get(ch, ch) for ch in texto)
    out: list[tuple[str, object]] = []
    pos = 0
    while pos < len(texto):
        if _BRANCO.fullmatch(texto, pos):
            break
        m = _TOKEN.match(texto, pos)
        if not m:  # pragma: no cover — o padrão sempre casa um caractere
            raise ErroExpressao("expressao_invalida", "caractere")
        num, ref, nome, outro = m.groups()
        if num is not None:
            out.append(("num", float(num)))
        elif ref is not None:
            out.append(("ref", ref))
        elif nome is not None:
            if nome not in ("min", "max"):
                raise ErroExpressao("expressao_invalida", "nome_desconhecido")
            out.append(("fn", nome))
        elif outro in "+-*/(),":
            out.append(("op", outro))
        else:
            raise ErroExpressao("expressao_invalida", "caractere")
        pos = m.end()
    if not out:
        raise ErroExpressao("expressao_invalida", "vazia")
    return out


class _Parser:
    def __init__(self, toks):
        self.t, self.i, self.prof = toks, 0, 0

    def _ver(self):
        return self.t[self.i] if self.i < len(self.t) else ("fim", None)

    def _comer(self, tipo, valor=None):
        tk = self._ver()
        if tk[0] != tipo or (valor is not None and tk[1] != valor):
            raise ErroExpressao("expressao_invalida", "sintaxe")
        self.i += 1
        return tk

    def _entrar(self):
        self.prof += 1
        if self.prof > PROFUNDIDADE_MAX:
            raise ErroExpressao("expressao_invalida", "profunda_demais")

    def expr(self):
        self._entrar()
        no = self.termo()
        while self._ver() in (("op", "+"), ("op", "-")):
            op = self._comer("op")[1]
            no = (op, no, self.termo())
        self.prof -= 1
        return no

    def termo(self):
        no = self.unario()
        while self._ver() in (("op", "*"), ("op", "/")):
            op = self._comer("op")[1]
            no = (op, no, self.unario())
        return no

    def unario(self):
        if self._ver() in (("op", "-"), ("op", "+")):
            op = self._comer("op")[1]
            self._entrar()
            filho = self.unario()
            self.prof -= 1
            return ("neg", filho) if op == "-" else filho
        return self.primario()

    def primario(self):
        tk = self._ver()
        if tk[0] == "num":
            self.i += 1
            return ("num", tk[1])
        if tk[0] == "ref":
            self.i += 1
            return ("ref", tk[1])
        if tk[0] == "fn":
            self.i += 1
            self._comer("op", "(")
            args = [self.expr()]
            while self._ver() == ("op", ","):
                self.i += 1
                args.append(self.expr())
            self._comer("op", ")")
            return (tk[1], *args)
        if tk == ("op", "("):
            self.i += 1
            no = self.expr()
            self._comer("op", ")")
            return no
        raise ErroExpressao("expressao_invalida", "sintaxe")


def compilar(texto: str):
    """Árvore da expressão (tuplas). Erro de sintaxe: ErroExpressao("expressao_invalida")."""
    p = _Parser(_tokens(texto))
    no = p.expr()
    if p.i != len(p.t):
        raise ErroExpressao("expressao_invalida", "sintaxe")
    return no


def referencias(no) -> list[str]:
    """$parametros usados, na ordem em que aparecem (sem repetição)."""
    out: list[str] = []

    def visita(n):
        if n[0] == "ref":
            if n[1] not in out:
                out.append(n[1])
        elif n[0] != "num":
            for filho in n[1:]:
                visita(filho)

    visita(no)
    return out


def avaliar_arvore(no, valores: dict) -> float:
    tipo = no[0]
    if tipo == "num":
        return no[1]
    if tipo == "ref":
        if no[1] not in valores:
            raise ErroExpressao("parametro_desconhecido", no[1], ref=no[1])
        v = valores[no[1]]
        if isinstance(v, bool):
            return 1.0 if v else 0.0
        if not isinstance(v, (int, float)):
            raise ErroExpressao("parametro_desconhecido", no[1], ref=no[1])
        try:                                   # inteiro gigante (ex.: 10**400) não vira float: mesmo erro do JS (Infinity)
            f = float(v)
        except OverflowError:
            raise ErroExpressao("parametro_desconhecido", no[1], ref=no[1]) from None
        if not math.isfinite(f):
            raise ErroExpressao("parametro_desconhecido", no[1], ref=no[1])
        return f
    if tipo == "neg":
        return -avaliar_arvore(no[1], valores)
    if tipo in ("min", "max"):
        vals = [avaliar_arvore(a, valores) for a in no[1:]]
        r = vals[0]
        for v in vals[1:]:
            r = (v if v < r else r) if tipo == "min" else (v if v > r else r)
        return r
    a, b = avaliar_arvore(no[1], valores), avaliar_arvore(no[2], valores)
    if tipo == "+":
        r = a + b
    elif tipo == "-":
        r = a - b
    elif tipo == "*":
        r = a * b
    else:
        if b == 0:
            raise ErroExpressao("divisao_por_zero")
        r = a / b
    if not math.isfinite(r):
        raise ErroExpressao("expressao_invalida", "fora_do_alcance")
    return r


def avaliar(expr, valores: dict) -> float:
    """Valor de um número ou de uma expressão em texto, com os valores dos parâmetros (sem o "$")."""
    if isinstance(expr, bool):
        raise ErroExpressao("expressao_invalida", "nao_e_numero")
    if isinstance(expr, (int, float)):
        if not math.isfinite(expr):
            raise ErroExpressao("expressao_invalida", "fora_do_alcance")
        return float(expr)
    return avaliar_arvore(compilar(expr), valores)
