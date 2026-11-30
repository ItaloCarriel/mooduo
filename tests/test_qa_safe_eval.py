"""QA — avaliador seguro (mooduo/orm/safe_eval.py): linguagem permitida, limites e mensagens de erro.

Sem banco: o interpretador é puro. Os escapes de sandbox já estão em tests/test_studio.py; aqui o foco é cada
construção da linguagem (fluxo feliz e erro) e os limites numéricos/de tamanho. Casos em docs/qa/orm.md.
"""

from __future__ import annotations

import datetime as dt
import re
import uuid
from decimal import Decimal as D

import pytest

from mooduo.orm import safe_eval as SE
from mooduo.orm.safe_eval import Proxy, SafeCallable, SandboxError, safe_eval, safe_exec, validate


def _roda(code, **names):
    return safe_exec(code, names)


# ------------------------------------------------------------------ validação estática
@pytest.mark.parametrize("code,trecho", [
    ("", "vazio"), ("   \n ", "vazio"),
    ("x = (", "sintaxe"), ("1 +", "sintaxe"),
    ("import os", "import"), ("from os import path", "import"),
    ("lambda: 1", "lambda"), ("def f(): pass", "def"), ("class A: pass", "class"),
    ("global x", "global"), ("with a as b: pass", "with"), ("raise ValueError()", "raise"),
    ("del x", "del"), ("x = [*a]", "* e **"), ("(y := 1)", ":="), ("return 1", "return"),
    ("x = _a", "_"), ("x = a._b", "_"), ("f(**k)", "**"),
    ("try:\n    pass\nexcept Exception:\n    pass", "try"),
])
def test_deve_recusar_codigo_proibido_quando_validar(code, trecho):
    # Arrange / Act / Assert
    with pytest.raises(SandboxError, match=re.escape(trecho)):
        validate(code)


def test_deve_recusar_codigo_acima_do_limite_de_caracteres():
    with pytest.raises(SandboxError, match="longo demais"):
        validate("x = 1\n" * 2000)


def test_deve_recusar_codigo_nao_texto():
    with pytest.raises(SandboxError, match="vazio"):
        validate(None)  # type: ignore[arg-type]


def test_deve_recusar_aninhamento_extremo_sem_estourar_a_pilha():
    # Arrange: parênteses aninhados demais derrubam o parser do Python (RecursionError/SyntaxError)
    code = "(" * 3000 + "1" + ")" * 3000
    # Act / Assert: sempre vira SandboxError, nunca uma exceção crua
    with pytest.raises(SandboxError):
        safe_eval(code, {})


def test_deve_indicar_linha_do_erro_de_nome_proibido():
    with pytest.raises(SandboxError, match="linha 2"):
        validate("a = 1\nb = a.__class__")


# ------------------------------------------------------------------ aritmética e comparações
@pytest.mark.parametrize("expr,esperado", [
    ("1 + 2 * 3", 7), ("10 // 3", 3), ("10 % 4", 2), ("2 ** 10", 1024), ("7 / 2", 3.5),
    ("-5 + +3", -2), ("~5", -6), ("not 0", True), ("1 < 2 < 3", True), ("3 > 2 > 5", False),
    ("1 in [1, 2]", True), ("3 not in [1, 2]", True), ("None is None", True), ("1 is not None", True),
    ("1 and 2", 2), ("0 and 2", 0), ("0 or 5", 5), ("0 or ''", ""), ("1 if 0 else 2", 2),
    ("abs(-3)", 3), ("min(4, 2, 9)", 2), ("max([1, 7, 3])", 7), ("len('abc')", 3),
    ("sorted([3, 1, 2])", [1, 2, 3]), ("sorted([3, 1, 2], reverse=True)", [3, 2, 1]),
    ("list(enumerate(['a', 'b']))", [(0, 'a'), (1, 'b')]), ("zip([1, 2], ['a', 'b'])", [(1, 'a'), (2, 'b')]),
    ("any([0, 0, 1])", True), ("all([1, 1, 0])", False), ("int('7') + float('1.5')", 8.5),
    ("str(12) + 'x'", "12x"), ("bool([])", False), ("dict(a=1)", {"a": 1}),
    ("tuple([1, 2])", (1, 2)), ("set([1, 1, 2])", {1, 2}), ("[x * 2 for x in range(4) if x % 2 == 0]", [0, 4]),
    ("{x: x + 1 for x in range(2)}", {0: 1, 1: 2}), ("{x % 2 for x in range(6)}", {0, 1}),
    ("sum(x for x in range(5))", 10), ("'abc'[1]", "b"), ("[1, 2, 3][1:]", [2, 3]), ("[1, 2, 3, 4][::2]", [1, 3]),
    ("{'a': 1}['a']", 1), ("(1, 2)[0]", 1),
])
def test_deve_avaliar_expressoes_validas(expr, esperado):
    assert safe_eval(expr, {}) == esperado


def test_deve_arredondar_decimal_com_meio_para_cima():
    # round(Decimal) usa ROUND_HALF_UP (round() nativo faria bancário)
    assert safe_eval("round(x, 2)", {"x": D("2.675")}) == D("2.68")
    assert safe_eval("round(x)", {"x": D("2.5")}) == D("3")
    assert safe_eval("round(2.5)", {}) == 2           # float segue o Python


def test_deve_converter_decimal_com_virgula_e_recusar_lixo():
    assert safe_eval("decimal('1,50') + 1", {}) == D("2.50")
    assert safe_eval("decimal(3)", {}) == D("3")
    with pytest.raises(SandboxError, match="não é um número"):
        safe_eval("decimal('abc')", {})


def test_deve_somar_decimal_com_float_sem_perder_precisao():
    # preço Decimal + literal float → conta em Decimal, não em float
    assert safe_eval("p + 0.1", {"p": D("0.2")}) == D("0.3")
    assert safe_eval("0.1 + p", {"p": D("0.2")}) == D("0.3")
    assert safe_eval("p * 0.5", {"p": D("3")}) == D("1.5")
    assert safe_eval("p > 0.1", {"p": D("0.2")}) is True


@pytest.mark.parametrize("expr,msg", [
    ("1 / 0", "divisão por zero"), ("1 // 0", "divisão por zero"), ("1 % 0", "divisão por zero"),
    ("'a' + 1", "operação inválida"), ("[1] - [1]", "operação inválida"),
    ("2 ** 1000", "potência grande"), ("2 ** -1000", "potência grande"),
    ("'a' * 200000", "grande demais"), ("[0] * 200000", "grande demais"), ("200000 * 'a'", "grande demais"),
    ("1 < 'a'", "comparação inválida"), ("xyz", "nome desconhecido"),
    ("[1, 2][5]", "não existe"), ("{'a': 1}['b']", "não existe"), ("5[0]", "não aceita"),
    ("len(5)", "len:"), ("int('x')", "int:"), ("range(1000000)", "range grande"),
    ("sorted([1, 'a'])", "sorted"), ("(1)(2)", "não é uma função"), ("'abc'.nada()", "não está disponível"),
    ("'abc'.format", "não está disponível"), ("(1).real", "não está disponível"),
    ("{**a}", r"\*\* não é permitido"), ("1 if", "sintaxe"),
])
def test_deve_traduzir_erros_de_execucao_para_sandbox_error(expr, msg):
    with pytest.raises(SandboxError, match=msg):
        safe_eval(expr, {"a": {}})


def test_deve_recusar_constantes_bytes_complex_e_ellipsis():
    for expr in ("b'abc'", "1j", "..."):
        with pytest.raises(SandboxError, match="tipo de valor não permitido"):
            safe_eval(expr, {})


def test_deve_recusar_inteiro_gigante_vindo_de_multiplicacoes():
    # cada passo é permitido, mas o resultado passa de 4096 bits
    with pytest.raises(SandboxError, match="grande demais"):
        safe_exec("n = 2 ** 100\nfor i in range(60):\n    n = n * n", {})


def test_deve_recusar_operacao_com_proxy():
    class P(Proxy):
        pass
    with pytest.raises(SandboxError, match="não permitida com registros"):
        safe_eval("p + 1", {"p": P()})
    with pytest.raises(SandboxError, match="não permitida com registros"):
        safe_eval("-p", {"p": P()})
    assert safe_eval("not p", {"p": P()}) is False


# ------------------------------------------------------------------ comandos
def test_deve_executar_if_for_while_break_continue_else():
    code = (
        "pares = []\nfor i in range(10):\n    if i % 2:\n        continue\n    if i > 6:\n        break\n    pares.append(i)\n"
        "else:\n    pares.append('fim')\n"
        "n = 0\nwhile n < 3:\n    n += 1\n"
        "k = 0\nfor x in [1, 2]:\n    k += x\nelse:\n    k += 100\n"
        "if n == 3:\n    r = 'tres'\nelse:\n    r = 'outro'\n"
    )
    s = _roda(code)
    assert s["pares"] == [0, 2, 4, 6] and s["n"] == 3 and s["k"] == 103 and s["r"] == "tres"


def test_deve_pular_o_else_do_for_quando_houver_break():
    s = _roda("k = 0\nfor x in [1, 2]:\n    k += x\n    break\nelse:\n    k += 100\n")
    assert s["k"] == 1


def test_deve_continuar_no_while():
    s = _roda("i = 0\nsoma = 0\nwhile i < 5:\n    i += 1\n    if i == 3:\n        continue\n    soma += i\n")
    assert s["soma"] == 12


def test_deve_atribuir_em_tupla_lista_subscript_e_aug():
    s = _roda("a, b = 1, 2\n[c, d] = [3, 4]\nl = [0, 0]\nl[1] = 9\nd1 = {}\nd1['k'] = 5\nd1['k'] += 1\na += b\n")
    assert (s["a"], s["c"], s["d"], s["l"], s["d1"]) == (3, 3, 4, [0, 9], {"k": 6})


def test_deve_recusar_atribuicao_com_quantidade_diferente():
    with pytest.raises(SandboxError, match="quantidade de valores"):
        _roda("a, b = [1, 2, 3]")


@pytest.mark.parametrize("code,msg", [
    ("len = 3", "redefinir len"),
    ("x = 5\nx[0] = 1", "aceitam x"),
    ("x = 5\nx.y = 1", "alterar o atributo"),
    ("for i in 5:\n    pass", "percorrido"),
    ("a, b = 5", "percorrido"),
    ("break", "fora de um laço"), ("continue", "fora de um laço"),
    ("while True:\n    pass", "limite de passos"),
    ("for i in range(50000):\n    for j in range(3):\n        pass", "limite de passos"),
])
def test_deve_recusar_comandos_invalidos(code, msg):
    with pytest.raises(SandboxError, match=msg):
        _roda(code)


def test_deve_respeitar_max_steps_customizado():
    with pytest.raises(SandboxError, match="limite de passos"):
        safe_exec("for i in range(100):\n    pass", {}, max_steps=20)
    assert safe_exec("x = 1", {}, max_steps=5)["x"] == 1


def test_deve_isolar_variavel_de_compreensao_do_escopo():
    s = _roda("i = 99\nl = [i for i in range(3)]\n")
    assert s["i"] == 99 and s["l"] == [0, 1, 2]


def test_deve_limitar_tamanho_de_compreensao():
    with pytest.raises(SandboxError):
        safe_eval("[1 for a in range(100000) for b in range(2)]", {})


def test_deve_recusar_compreensao_async():
    # ast.comprehension com is_async só nasce em async def; montamos o nó na mão
    import ast
    node = ast.parse("[x for x in y]", mode="eval").body
    node.generators[0].is_async = 1
    it = SE.Interpreter({"y": [1]})
    with pytest.raises(SandboxError, match="async"):
        it.comp(node)


# ------------------------------------------------------------------ métodos liberados por tipo
@pytest.mark.parametrize("expr,esperado", [
    ("' Ab '.strip()", "Ab"), ("'ab'.upper()", "AB"), ("'AB'.lower()", "ab"), ("'ab cd'.title()", "Ab Cd"),
    ("'a-b'.replace('-', '+')", "a+b"), ("'a,b'.split(',')", ["a", "b"]), ("'-'.join(['a', 'b'])", "a-b"),
    ("'abc'.startswith('a')", True), ("'abc'.endswith('x')", False), ("'7'.zfill(3)", "007"),
    ("'12'.isdigit()", True), ("'ab'.isalpha()", True), ("'abc'.find('c')", 2), ("'aab'.count('a')", 2),
    ("'a'.ljust(3, '.')", "a.."), ("'a'.rjust(3, '.')", "..a"), ("'a'.center(3, '.')", ".a."),
    ("'a\\nb'.splitlines()", ["a", "b"]), ("'x'.capitalize()", "X"),
    ("[3, 1].index(1)", 1), ("[1, 1].count(1)", 2), ("[1, 2].copy()", [1, 2]),
    ("(1, 2).index(2)", 1), ("{'a': 1}.get('a')", 1), ("{'a': 1}.get('z', 0)", 0),
    ("list({'a': 1}.keys())", ["a"]), ("list({'a': 1}.values())", [1]), ("list({'a': 1}.items())", [("a", 1)]),
    ("{1, 2}.union({3})", {1, 2, 3}), ("{1, 2}.intersection({2})", {2}), ("{1, 2}.difference({2})", {1}),
    ("D.quantize(q)", D("1.20")),
])
def test_deve_permitir_metodos_da_lista_fechada(expr, esperado):
    assert safe_eval(expr, {"D": D("1.2"), "q": D("0.01")}) == esperado


def test_deve_executar_metodos_que_mudam_a_estrutura():
    s = _roda("l = [1]\nl.append(2)\nl.extend([3])\nl.insert(0, 0)\nl.remove(1)\nl.reverse()\nu = l.pop()\n"
              "d = {}\nd.update({'a': 1})\nd.setdefault('b', 2)\nv = d.pop('a')\n"
              "s = set()\ns.add(1)\ns.add(2)\ns.discard(2)\n")
    assert s["l"] == [3, 2] and s["u"] == 0 and s["d"] == {"b": 2} and s["v"] == 1 and s["s"] == {1}


def test_deve_acessar_metodos_de_data_e_hora():
    hoje = dt.date(2026, 3, 15)
    agora = dt.datetime(2026, 3, 15, 10, 20, 30)
    assert safe_eval("d.isoformat()", {"d": hoje}) == "2026-03-15"
    assert safe_eval("d.strftime('%d/%m/%Y')", {"d": hoje}) == "15/03/2026"
    assert safe_eval("d.replace(day=1)", {"d": hoje}) == dt.date(2026, 3, 1)
    assert safe_eval("d.weekday()", {"d": hoje}) == 6
    assert safe_eval("(d + dias(10)).isoformat()", {"d": hoje}) == "2026-03-25"
    assert safe_eval("(a - d).total_seconds()", {"a": dt.datetime(2026, 3, 16), "d": dt.datetime(2026, 3, 15)}) == 86400
    assert safe_eval("t.date()", {"t": agora}) == hoje


def test_deve_expor_data_e_hoje_como_funcoes():
    assert safe_eval("hoje()", {}) == dt.date.today()
    assert isinstance(safe_eval("agora()", {}), dt.datetime)
    assert safe_eval("data(2026, 2, 28).isoformat()", {}) == "2026-02-28"
    assert safe_eval("dias(2)", {}) == dt.timedelta(days=2)


def test_deve_limitar_tamanho_nos_metodos_que_alocam():
    for expr in ("'x'.ljust(200000)", "'x'.rjust(200000)", "'x'.center(200000)", "'x'.zfill(200000)",
                 "'abc'.replace('', 'y' * 50000)", "('x' * 60000).join(['a', 'b', 'c'])"):
        with pytest.raises(SandboxError, match="grande demais"):
            safe_eval(expr, {})


def test_deve_limitar_crescimento_de_lista_dict_e_set_por_extend_update_union():
    big = list(range(60000))
    with pytest.raises(SandboxError, match="grande demais"):
        safe_exec("l = big.copy()\nl.extend(big)", {"big": big})
    with pytest.raises(SandboxError, match="grande demais"):
        safe_exec("d = dd.copy()\nd.update(dd)", {"dd": {i: i for i in range(60000)}})
    with pytest.raises(SandboxError, match="grande demais"):
        safe_eval("a.union(b)", {"a": set(range(60000)), "b": set(range(60000, 120000))})


# ------------------------------------------------------------------ f-strings
@pytest.mark.parametrize("expr,esperado", [
    ("f'a{1 + 1}b'", "a2b"), ("f'{x:.2f}'", "3.14"), ("f'{x!r}'", "3.14159"), ("f'{n:05d}'", "00042"),
    ("f'{n:>4}'", "  42"), ("f'{\"a\"}'", "a"), ("f''", ""),
])
def test_deve_formatar_fstrings(expr, esperado):
    assert safe_eval(expr, {"x": 3.14159, "n": 42}) == esperado


def test_deve_recusar_fstring_com_formato_invalido_ou_gigante():
    with pytest.raises(SandboxError, match="formato inválido"):
        safe_eval("f'{x:z}'", {"x": 1})
    with pytest.raises(SandboxError, match="grande demais"):
        safe_eval("f'{x:>1000000}'", {"x": 1})
    with pytest.raises(SandboxError, match="grande demais"):
        safe_eval("f'{a}{a}'", {"a": "x" * 60000})


def test_deve_converter_proxy_em_texto_na_fstring():
    class P(Proxy):
        def __str__(self):
            return "REG"
    assert safe_eval("f'{p}'", {"p": P()}) == "REG"


# ------------------------------------------------------------------ valores aceitos e SafeCallable
def test_deve_recusar_valores_de_tipos_nao_permitidos_nas_variaveis_de_entrada():
    with pytest.raises(SandboxError, match="tipo de valor não permitido"):
        safe_eval("x", {"x": object()})
    with pytest.raises(SandboxError, match="tipo de valor não permitido"):
        safe_eval("x", {"x": [1, object()]})
    with pytest.raises(SandboxError, match="tipo de valor não permitido"):
        safe_eval("x", {"x": {"a": object()}})


def test_deve_aceitar_uuid_decimal_data_como_entrada():
    u = uuid.uuid4()
    assert safe_eval("x", {"x": u}) == u
    assert safe_eval("x", {"x": {"a": [D("1")]}}) == {"a": [D("1")]}


def test_deve_recusar_argumento_de_tipo_nao_permitido_em_chamada():
    fn = SafeCallable(lambda v: v, "eco")
    with pytest.raises(SandboxError):
        SE.Interpreter({"eco": fn}).call(fn, [object()], {})


def test_deve_recusar_retorno_de_tipo_nao_permitido_em_funcao_liberada():
    fn = SafeCallable(lambda: object(), "mau")
    with pytest.raises(SandboxError, match="tipo de valor não permitido"):
        safe_eval("mau()", {"mau": fn})


def test_deve_converter_excecoes_python_da_funcao_em_sandbox_error():
    for exc in (TypeError, ValueError, KeyError, IndexError, AttributeError, ZeroDivisionError, OverflowError):
        fn = SafeCallable(lambda e=exc: (_ for _ in ()).throw(e("x")), "boom")
        with pytest.raises(SandboxError, match="boom"):
            safe_eval("boom()", {"boom": fn})


def test_deve_repassar_sandbox_error_da_funcao_sem_embrulhar():
    fn = SafeCallable(lambda: (_ for _ in ()).throw(SandboxError("meu erro")), "f")
    with pytest.raises(SandboxError, match="^meu erro$"):
        safe_eval("f()", {"f": fn})


def test_deve_ter_repr_legivel_na_funcao_liberada():
    assert repr(SafeCallable(len, "len")) == "<função len>"


def test_deve_usar_proxy_sem_acesso_com_mensagens_padrao():
    p = Proxy()
    with pytest.raises(SandboxError, match="não existe"):
        p._safe_get("x")
    with pytest.raises(SandboxError, match="não dá para alterar"):
        p._safe_set("x", 1)
    with pytest.raises(SandboxError, match="não aceita"):
        p._safe_item(1)
    with pytest.raises(SandboxError, match="não pode ser percorrido"):
        safe_exec("for i in p:\n    pass", {"p": p})


def test_deve_gravar_atributo_e_item_em_proxy_com_set():
    guardado = {}

    class P(Proxy):
        def _safe_get(self, name):
            return guardado.get(name)

        def _safe_set(self, name, value):
            guardado[name] = value

        def _safe_item(self, key):
            return guardado.get(key)
    s = safe_exec("p.a = 1\np['b'] = 2\nx = p.a + p['b']", {"p": P()})
    assert s["x"] == 3 and guardado == {"a": 1, "b": 2}


def test_deve_recusar_atributo_privado_em_tempo_de_execucao_tambem():
    # validate() barra por AST; o interpretador tem a segunda barreira
    with pytest.raises(SandboxError, match="_"):
        SE.Interpreter({}).attr("abc", "_x")


def test_deve_calcular_expressao_de_campo_com_nomes_do_registro():
    # simula o contexto de um campo calculado: variáveis simples
    assert safe_eval("qtd * preco - desconto", {"qtd": D("3"), "preco": D("9.90"), "desconto": D("0.70")}) == D("29.00")
    assert safe_eval("'Atrasado' if venc < hoje() else 'Em dia'", {"venc": dt.date(2000, 1, 1)}) == "Atrasado"
