"""Receita v1 do Personalizador 3D (etapa E2): esquema, validador e valores do cliente.

A receita é o JSON de "m3d_modelo_versao.receita" (plano do Arquiteto, §5.2): parâmetros, partes (uma por cor) com
forma-base e operações, limites, modo de geração e formatos de saída. O servidor valida a receita (este arquivo) e o
navegador executa (motor/interpretador.js). A lista fechada de formas, operações e limites fica num arquivo só,
"motor/esquema_v1.json", lido pelos dois lados; o validador JS (motor/receita.js) é o espelho deste e os dois rodam
o mesmo corpo de receitas inválidas e o mesmo fuzz (motor/testes/).

Formato de erro (igual nos dois lados): {chave, parte, operacao, codigo, mensagem, valores}.

Regra do "se" (parte ou operação): vale quando o valor é diferente de zero exato (booleano vira 0/1; resto de
ponto flutuante conta como verdadeiro). Espelho de motor/interpretador.js.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from functools import lru_cache
from pathlib import Path

from mooduo.orm import DomainError

from . import expressoes as X

ARQUIVO_ESQUEMA = Path(__file__).with_name("motor") / "esquema_v1.json"
RE_CHAVE = re.compile(r"^[a-z][a-z0-9_]{0,29}$")
RE_REF = re.compile(r"^\$([a-z][a-z0-9_]{0,29})$")
RE_COR = re.compile(r"^#[0-9A-Fa-f]{6}$")
RE_FONTE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
RE_ARQUIVO = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
RE_PLANO = re.compile(r"^[a-z][a-z0-9_]{0,29}$")   # o mesmo de planos.CODIGO
RE_CONTROLE = re.compile(r"[\x00-\x1f\x7f]")
RE_BRANCO = re.compile(r"[ \t\n\r]*")
NUMERICOS = ("numero", "inteiro", "booleano")


@lru_cache(maxsize=1)
def esquema() -> dict:
    return json.loads(ARQUIVO_ESQUEMA.read_text(encoding="utf-8"))


def motor_versao() -> str:
    return esquema()["motor_versao"]


class ReceitaInvalida(DomainError):
    """Receita recusada; "erros" traz a lista no formato comum."""

    def __init__(self, erros: list[dict]):
        self.erros = erros
        resumo = "; ".join(f"{e['codigo']}" + (f" ({e['valores'].get('campo')})" if e.get("valores", {}).get("campo") else "")
                           for e in erros[:5])
        super().__init__(f"Receita 3D inválida: {resumo}" + (" …" if len(erros) > 5 else ""))


MENSAGENS = {
    "receita_invalida": "A receita precisa ser um objeto JSON.",
    "schema_desconhecido": "Versão do esquema da receita desconhecida (esperado 1).",
    "chave_desconhecida": "Campo desconhecido na receita.",
    "campo_obrigatorio": "Campo obrigatório ausente.",
    "tipo_errado": "Tipo de valor errado.",
    "unidade_invalida": "A unidade da receita é mm.",
    "geracao_invalida": "Geração deve ser auto ou botao.",
    "saidas_invalidas": "Saídas devem ser stl, obj e/ou 3mf, sem repetir.",
    "limite_excedido": "Itens demais.",
    "limite_acima_do_teto": "Limite acima do teto do Personalizador 3D.",
    "chave_invalida": "Chave do parâmetro: letras minúsculas, números e _ (começa com letra, até 30).",
    "chave_repetida": "Chave de parâmetro repetida.",
    "tipo_parametro_desconhecido": "Tipo de parâmetro desconhecido.",
    "ajuda_ausente": "Todo campo precisa de texto de ajuda.",
    "valor_invalido": "Valor inválido.",
    "plano_invalido": "Plano exigido deve ser um código técnico (ex.: pro).",
    "unidade_ausente": "Número sem unidade.",
    "faixa_ausente": "Falta o mínimo ou o máximo.",
    "faixa_invalida": "O mínimo precisa ser menor que o máximo.",
    "nao_inteiro": "O valor precisa ser inteiro.",
    "padrao_fora_da_faixa": "O valor padrão está fora da faixa permitida.",
    "cor_invalida": "Cor no formato #RRGGBB.",
    "opcoes_invalidas": "Lista de opções inválida.",
    "parte_invalida": "Id da parte: letras minúsculas, números e _ (começa com letra, até 30).",
    "parte_repetida": "Id de parte repetido.",
    "parte_desconhecida": "A parte citada não existe antes desta.",
    "forma_desconhecida": "Forma-base desconhecida.",
    "operacao_desconhecida": "Operação desconhecida.",
    "forma_ou_parte": "Informe forma ou parte (uma das duas).",
    "borda_depois_de_3d": "A borda só vale antes das outras operações.",
    "borda_em_forma_3d": "A borda só vale para forma plana.",
    "expressao_invalida": "Expressão inválida.",
    "divisao_por_zero": "Divisão por zero na expressão.",
    "parametro_desconhecido": "A expressão cita um parâmetro que não existe.",
    "parametro_nao_numerico": "A expressão cita um parâmetro que não é número.",
    "referencia_invalida": "O campo cita um parâmetro de tipo errado.",
    "texto_longo_demais": "Texto longo demais.",
    "medida_fora_do_limite": "Medida fora do limite permitido.",
    "valor_fora_do_limite": "Valor fora do limite do campo.",
    "valor_obrigatorio": "Campo obrigatório vazio.",
    "imagem_obrigatoria": "Este modelo precisa de uma imagem.",
    # do motor (navegador), repetidos aqui para o servidor mostrar o mesmo texto
    "relevo_sem_face_plana": "O relevo vai na face de cima da peça, e esta forma não tem face plana em cima (esfera). "
                             "Use outra forma ou tire o relevo.",
}


def erro(codigo: str, *, chave=None, parte=None, operacao=None, **valores) -> dict:
    return {"chave": chave, "parte": parte, "operacao": operacao, "codigo": codigo,
            "mensagem": MENSAGENS.get(codigo, codigo), "valores": valores}


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _inteiro(v) -> bool:
    return _num(v) and float(v) == math.floor(v)


def _texto(v, max_len: int | None = None) -> bool:
    return isinstance(v, str) and not _vazio(v) and (max_len is None or len(v) <= max_len)


def _vazio(v: str) -> bool:
    return RE_BRANCO.fullmatch(v) is not None


class _Validador:
    def __init__(self, receita, limites_empresa=None):
        self.r = receita
        self.e = esquema()
        self.L = self.e["limites"]
        self.emp = limites_empresa if isinstance(limites_empresa, dict) else {}
        self.erros: list[dict] = []
        self.params: dict[str, dict] = {}
        self.partes: list[str] = []
        self.expressoes: list[tuple[str, dict, str, dict]] = []   # (texto, spec, campo, ctx) avaliadas no fim

    def add(self, codigo, **kw):
        self.erros.append(erro(codigo, **kw))

    def desconhecidas(self, obj: dict, permitidas, prefixo: str, **ctx):
        for k in sorted(str(k) for k in obj if k not in permitidas):
            self.add("chave_desconhecida", campo=prefixo + k, **ctx)

    # ------------------------------------------------------------------ receita
    def rodar(self) -> list[dict]:
        r = self.r
        if not isinstance(r, dict):
            self.add("receita_invalida")
            return self.erros
        self.desconhecidas(r, self.e["chaves_receita"], "")
        sch = r.get("schema")
        if not (_num(sch) and sch == self.e["schema"]):
            self.add("schema_desconhecido", campo="schema")
            return self.erros
        if "unidade" in r and r["unidade"] != "mm":
            self.add("unidade_invalida", campo="unidade")
        if "geracao" in r and r["geracao"] not in self.e["geracao"]:
            self.add("geracao_invalida", campo="geracao")
        if "saidas" in r:
            s = r["saidas"]
            if (not isinstance(s, list) or not s or any(not isinstance(x, str) or x not in self.e["saidas"] for x in s)
                    or len(set(s)) != len(s)):
                self.add("saidas_invalidas", campo="saidas")
        if "limites" in r:
            self.limites(r["limites"])
        params = r.get("parametros", [])
        if not isinstance(params, list):
            self.add("tipo_errado", campo="parametros", esperado="lista")
            params = []
        if len(params) > self.L["parametros_max"]:
            self.add("limite_excedido", campo="parametros", max=self.L["parametros_max"])
        for i, p in enumerate(params):
            self.parametro(i, p)
        partes = r.get("partes")
        if not isinstance(partes, list):
            if partes is None:
                self.add("campo_obrigatorio", campo="partes")
            else:
                self.add("tipo_errado", campo="partes", esperado="lista")
            partes = []
        elif not partes:
            self.add("campo_obrigatorio", campo="partes")
        if len(partes) > self.L["partes_max"]:   # D15/A2: 8 no total (auxiliares contam aqui)...
            self.add("limite_excedido", campo="partes", max=self.L["partes_max"])
        if sum(1 for p in partes if not (isinstance(p, dict) and p.get("auxiliar") is True)) > self.L["partes_exportaveis_max"]:
            self.add("limite_excedido", campo="partes_exportaveis", max=self.L["partes_exportaveis_max"])   # ...e 4 no arquivo
        total_ops = sum(len(p["operacoes"]) for p in partes if isinstance(p, dict) and isinstance(p.get("operacoes"), list))
        if total_ops > self.L["operacoes_max"]:
            self.add("limite_excedido", campo="operacoes", max=self.L["operacoes_max"])
        for j, p in enumerate(partes):
            self.parte(j, p)
        if not self.erros:
            self.avaliar_padroes()
        return self.erros

    def limites(self, lim):
        if not isinstance(lim, dict):
            self.add("tipo_errado", campo="limites", esperado="objeto")
            return
        self.desconhecidas(lim, self.e["chaves_limites"], "limites.")
        if "triangulos_max" in lim:
            t = lim["triangulos_max"]
            if not _inteiro(t) or t < 1:
                self.add("tipo_errado", campo="limites.triangulos_max", esperado="inteiro")
            elif t > (teto := self.L["triangulos_teto"]):
                self.add("limite_acima_do_teto", campo="limites.triangulos_max", max=teto)
        if "caixa_max_mm" in lim:
            c = lim["caixa_max_mm"]
            if not isinstance(c, list) or len(c) != 3 or any(not _num(x) or x <= 0 for x in c):
                self.add("tipo_errado", campo="limites.caixa_max_mm", esperado="[x, y, z]")
            elif any(x > t for x, t in zip(c, teto_estrutural_caixa(self.L, self.emp), strict=True)):
                tetos = teto_estrutural_caixa(self.L, self.emp)
                self.add("limite_acima_do_teto", campo="limites.caixa_max_mm",
                         max=tetos[0] if len(set(tetos)) == 1 else tetos)

    # ------------------------------------------------------------------ parâmetros
    def parametro(self, i: int, p):
        campo = f"parametros[{i}]"
        if not isinstance(p, dict):
            self.add("tipo_errado", campo=campo, esperado="objeto")
            return
        ch = p.get("chave")
        chave = ch if isinstance(ch, str) else None
        if chave is None or not RE_CHAVE.match(chave):
            self.add("chave_invalida", chave=chave, campo=campo + ".chave")
            chave_ok = False
        elif chave in self.params:
            self.add("chave_repetida", chave=chave, campo=campo + ".chave")
            chave_ok = False
        else:
            chave_ok = True
        tipo = p.get("tipo")
        if not isinstance(tipo, str) or tipo not in self.e["tipos_parametro"]:
            self.add("tipo_parametro_desconhecido", chave=chave, campo=campo + ".tipo")
            return
        cp = self.e["chaves_parametro"]
        self.desconhecidas(p, cp["comum"] + cp[tipo], campo + ".", chave=chave)
        if not _texto(p.get("rotulo"), self.L["rotulo_len_max"]):
            self.add("campo_obrigatorio", chave=chave, campo=campo + ".rotulo")
        if not _texto(p.get("ajuda"), self.L["ajuda_len_max"]):
            self.add("ajuda_ausente", chave=chave, campo=campo + ".ajuda")
        if "secao" in p and p["secao"] not in self.e["secoes"]:
            self.add("valor_invalido", chave=chave, campo=campo + ".secao")
        if p.get("plano") is not None and not (isinstance(p["plano"], str) and RE_PLANO.match(p["plano"])):
            self.add("plano_invalido", chave=chave, campo=campo + ".plano")
        if "obrigatorio" in p and not isinstance(p["obrigatorio"], bool):
            self.add("tipo_errado", chave=chave, campo=campo + ".obrigatorio", esperado="booleano")
        antes = len(self.erros)
        getattr(self, "_p_" + tipo)(p, chave, campo)
        if chave_ok:
            self.params[chave] = p if len(self.erros) == antes else {**p, "_com_erro": True}

    def _p_numero(self, p, chave, campo, inteiro=False):
        if p.get("unidade") not in self.e["unidades"]:
            self.add("unidade_ausente", chave=chave, campo=campo + ".unidade")
        mn, mx, pd = p.get("min"), p.get("max"), p.get("padrao")
        if not (_num(mn) and _num(mx)):
            self.add("faixa_ausente", chave=chave, campo=campo + ".min")
            return
        if inteiro and not (_inteiro(mn) and _inteiro(mx)):
            self.add("nao_inteiro", chave=chave, campo=campo + ".min")
        if mn >= mx:
            self.add("faixa_invalida", chave=chave, campo=campo + ".min")
        if not _num(pd):
            self.add("campo_obrigatorio", chave=chave, campo=campo + ".padrao")
        elif inteiro and not _inteiro(pd):
            self.add("nao_inteiro", chave=chave, campo=campo + ".padrao")
        elif pd < mn or pd > mx:
            self.add("padrao_fora_da_faixa", chave=chave, campo=campo + ".padrao")
        if "passo" in p and not (_num(p["passo"]) and p["passo"] > 0):
            self.add("valor_invalido", chave=chave, campo=campo + ".passo")

    def _p_inteiro(self, p, chave, campo):
        self._p_numero(p, chave, campo, inteiro=True)

    def _p_texto(self, p, chave, campo):
        ml = p.get("max_len")
        if not (_inteiro(ml) and 1 <= ml <= self.L["texto_len_teto"]):
            self.add("faixa_ausente", chave=chave, campo=campo + ".max_len")
            return
        if "min_len" in p and not (_inteiro(p["min_len"]) and 0 <= p["min_len"] <= ml):
            self.add("faixa_invalida", chave=chave, campo=campo + ".min_len")
        pd = p.get("padrao")
        if not isinstance(pd, str):
            self.add("campo_obrigatorio", chave=chave, campo=campo + ".padrao")
        elif len(pd) > ml:
            self.add("padrao_fora_da_faixa", chave=chave, campo=campo + ".padrao")
        elif RE_CONTROLE.search(pd):
            self.add("valor_invalido", chave=chave, campo=campo + ".padrao")

    def _p_cor(self, p, chave, campo):
        if not (isinstance(p.get("padrao"), str) and RE_COR.match(p["padrao"])):
            self.add("cor_invalida", chave=chave, campo=campo + ".padrao")
        if "paleta" in p:
            pal = p["paleta"]
            ok = (_texto(pal, 40) or (isinstance(pal, list) and 1 <= len(pal) <= self.L["opcoes_max"]
                                       and all(isinstance(c, str) and RE_COR.match(c) for c in pal)))
            if not ok:
                self.add("valor_invalido", chave=chave, campo=campo + ".paleta")

    def _p_escolha(self, p, chave, campo):
        op = p.get("opcoes")
        valores: list = []
        ok = isinstance(op, list) and 1 <= len(op) <= self.L["opcoes_max"]
        if ok:
            for o in op:
                if (not isinstance(o, dict) or set(o) - {"valor", "rotulo"} or not _texto(o.get("rotulo"), self.L["rotulo_len_max"])
                        or not (_num(o.get("valor")) or _texto(o.get("valor"), 60))
                        or any(_mesmo(o.get("valor"), v) for v in valores)):
                    ok = False
                    break
                valores.append(o["valor"])
        if not ok:
            self.add("opcoes_invalidas", chave=chave, campo=campo + ".opcoes")
            return
        if not any(_mesmo(p.get("padrao"), v) for v in valores):
            self.add("padrao_fora_da_faixa", chave=chave, campo=campo + ".padrao")

    def _p_booleano(self, p, chave, campo):
        if not isinstance(p.get("padrao"), bool):
            self.add("campo_obrigatorio", chave=chave, campo=campo + ".padrao")

    def _p_fonte(self, p, chave, campo):
        op = p.get("opcoes")
        if "opcoes" in p and not (isinstance(op, list) and 1 <= len(op) <= self.L["opcoes_max"]
                                  and all(isinstance(f, str) and RE_FONTE.match(f) for f in op) and len(set(op)) == len(op)):
            self.add("opcoes_invalidas", chave=chave, campo=campo + ".opcoes")
            return
        pd = p.get("padrao")
        if not (isinstance(pd, str) and RE_FONTE.match(pd)):
            self.add("campo_obrigatorio", chave=chave, campo=campo + ".padrao")
        elif isinstance(op, list) and pd not in op:
            self.add("padrao_fora_da_faixa", chave=chave, campo=campo + ".padrao")

    def _p_imagem(self, p, chave, campo):
        if p.get("padrao") is not None:
            self.add("valor_invalido", chave=chave, campo=campo + ".padrao")

    def _p_forma(self, p, chave, campo):
        op = p.get("opcoes")
        if not (isinstance(op, list) and 1 <= len(op) <= self.L["opcoes_max"]
                and all(isinstance(f, str) and f in self.e["formas"] for f in op) and len(set(op)) == len(op)):
            self.add("opcoes_invalidas", chave=chave, campo=campo + ".opcoes")
            return
        if p.get("padrao") not in op:
            self.add("padrao_fora_da_faixa", chave=chave, campo=campo + ".padrao")

    # ------------------------------------------------------------------ partes
    def parte(self, j: int, p):
        campo = f"partes[{j}]"
        if not isinstance(p, dict):
            self.add("tipo_errado", campo=campo, esperado="objeto")
            return
        pid = p.get("id") if isinstance(p.get("id"), str) else None
        if pid is None or not RE_CHAVE.match(pid):
            self.add("parte_invalida", parte=pid, campo=campo + ".id")
            pid_ok = False
        elif pid in self.partes:
            self.add("parte_repetida", parte=pid, campo=campo + ".id")
            pid_ok = False
        else:
            pid_ok = True
        ctx = {"parte": pid}
        self.desconhecidas(p, self.e["chaves_parte"], campo + ".", **ctx)
        if "nome" in p and not _texto(p["nome"], self.L["rotulo_len_max"]):
            self.add("tipo_errado", campo=campo + ".nome", esperado="texto", **ctx)
        if "auxiliar" in p and not isinstance(p["auxiliar"], bool):
            self.add("tipo_errado", campo=campo + ".auxiliar", esperado="booleano", **ctx)
        if "cor" in p:
            self.arg({"t": "cor"}, p["cor"], campo + ".cor", ctx)
        elif p.get("auxiliar") is not True:
            self.add("campo_obrigatorio", campo=campo + ".cor", **ctx)
        if "se" in p:
            self.arg({"t": "num"}, p["se"], campo + ".se", ctx)
        plana = False
        if "forma" in p:
            plana = self.forma(p["forma"], campo + ".forma", ctx)
        else:
            self.add("campo_obrigatorio", campo=campo + ".forma", **ctx)
        ops = p.get("operacoes", [])
        if not isinstance(ops, list):
            self.add("tipo_errado", campo=campo + ".operacoes", esperado="lista", **ctx)
            ops = []
        if len(ops) > self.L["operacoes_por_parte_max"]:
            self.add("limite_excedido", campo=campo + ".operacoes", max=self.L["operacoes_por_parte_max"], **ctx)
        so_borda = True
        for k, op in enumerate(ops):
            so_borda = self.operacao(k, op, campo + f".operacoes[{k}]", plana, so_borda, pid)
        if self.oferece_esfera(p.get("forma")):   # relevo na esfera ficaria solto (parecer A6): recusa já na receita
            for k, op in enumerate(ops):
                if isinstance(op, dict) and op.get("op") in ("relevo_texto", "relevo_imagem") and op.get("altura") != 0:
                    self.add("relevo_sem_face_plana", campo=campo + f".operacoes[{k}]", forma="esfera", parte=pid,
                             operacao=k)
        if pid_ok:
            self.partes.append(pid)

    def operacao(self, k, op, campo, plana, so_borda, pid) -> bool:
        ctx = {"parte": pid, "operacao": k}
        if not isinstance(op, dict):
            self.add("tipo_errado", campo=campo, esperado="objeto", **ctx)
            return False
        nome = op.get("op")
        spec = self.e["operacoes"].get(nome) if isinstance(nome, str) else None
        if spec is None:
            self.add("operacao_desconhecida", campo=campo + ".op", **ctx)
            return False
        self.desconhecidas(op, ["op", "se", *spec["args"]], campo + ".", **ctx)
        if "um_de" in spec and sum(1 for a in spec["um_de"] if a in op) != 1:
            self.add("forma_ou_parte", campo=campo, **ctx)
        if spec.get("plana"):
            if not plana:
                self.add("borda_em_forma_3d", campo=campo, **ctx)
            elif not so_borda:
                self.add("borda_depois_de_3d", campo=campo, **ctx)
        if "se" in op:
            self.arg({"t": "num"}, op["se"], campo + ".se", ctx)
        self.args(spec["args"], op, campo, ctx)
        return so_borda and bool(spec.get("plana"))

    def oferece_esfera(self, f) -> bool:
        """A forma da parte é esfera, ou um parâmetro de forma que oferece esfera (espelho em motor/receita.js)."""
        tipo = f.get("tipo") if isinstance(f, dict) else None
        if not isinstance(tipo, str):
            return False
        m = RE_REF.match(tipo)
        if not m:
            return tipo == "esfera"
        p = self.params.get(m.group(1))
        return isinstance(p, dict) and p.get("tipo") == "forma" and isinstance(p.get("opcoes"), list) \
            and "esfera" in p["opcoes"]

    def forma(self, f, campo, ctx) -> bool:
        if not isinstance(f, dict):
            self.add("tipo_errado", campo=campo, esperado="objeto", **ctx)
            return False
        tipo = f.get("tipo")
        m = RE_REF.match(tipo) if isinstance(tipo, str) else None
        if m:
            p = self.params.get(m.group(1))
            if p is None:
                self.add("parametro_desconhecido", campo=campo + ".tipo", ref=m.group(1), **ctx)
                return False
            if p.get("tipo") != "forma" or p.get("_com_erro"):
                self.add("referencia_invalida", campo=campo + ".tipo", ref=m.group(1), **ctx)
                return False
            nomes = list(p["opcoes"])
        elif isinstance(tipo, str) and tipo in self.e["formas"]:
            nomes = [tipo]
        else:
            self.add("forma_desconhecida", campo=campo + ".tipo", **ctx)
            return False
        specs: dict[str, dict] = {}
        obrig: list[str] = []
        for n in nomes:
            for a, s in self.e["formas"][n]["args"].items():
                specs.setdefault(a, s)
                if s.get("obrig") and a not in obrig:
                    obrig.append(a)
        self.desconhecidas(f, ["tipo", *specs], campo + ".", **ctx)
        for a, s in specs.items():
            if a in f:
                self.arg(s, f[a], f"{campo}.{a}", ctx)
            elif a in obrig:
                self.add("campo_obrigatorio", campo=f"{campo}.{a}", **ctx)
        return all(self.e["formas"][n]["plana"] for n in nomes)

    def args(self, specs: dict, obj: dict, campo: str, ctx: dict):
        for a, s in specs.items():
            if a in obj:
                self.arg(s, obj[a], f"{campo}.{a}", ctx)
            elif s.get("obrig"):
                self.add("campo_obrigatorio", campo=f"{campo}.{a}", **ctx)

    def _ref(self, v):
        m = RE_REF.match(v) if isinstance(v, str) else None
        return m.group(1) if m else None

    def _ref_tipo(self, ref, tipos, campo, ctx) -> None:
        p = self.params.get(ref)
        if p is None:
            self.add("parametro_desconhecido", campo=campo, ref=ref, **ctx)
        elif p.get("tipo") not in tipos:
            self.add("referencia_invalida", campo=campo, ref=ref, **ctx)

    def arg(self, s: dict, v, campo: str, ctx: dict):
        t = s["t"]
        if t in ("num", "int"):
            if _num(v):
                if ("min" in s and v < s["min"]) or ("max" in s and v > s["max"]):
                    self.add("medida_fora_do_limite", campo=campo, valor=v, min=s.get("min"), max=s.get("max"), **ctx)
                elif t == "int" and not _inteiro(v):
                    self.add("nao_inteiro", campo=campo, **ctx)
                return
            if not isinstance(v, str):
                self.add("tipo_errado", campo=campo, esperado="número ou expressão", **ctx)
                return
            try:
                arvore = X.compilar(v)
            except X.ErroExpressao as ex:
                self.add("expressao_invalida", campo=campo, expressao=v[:X.LEN_MAX], motivo=ex.motivo, **ctx)
                return
            ok = True
            for ref in X.referencias(arvore):
                p = self.params.get(ref)
                if p is None:
                    self.add("parametro_desconhecido", campo=campo, ref=ref, **ctx)
                    ok = False
                elif not _parametro_numerico(p):
                    self.add("parametro_nao_numerico", campo=campo, ref=ref, **ctx)
                    ok = False
            if ok:
                self.expressoes.append((arvore, s, campo, ctx))
            return
        if t == "texto":
            ref = self._ref(v)
            if ref:
                self._ref_tipo(ref, ("texto",), campo, ctx)
            elif not isinstance(v, str):
                self.add("tipo_errado", campo=campo, esperado="texto", **ctx)
            elif len(v) > self.L["texto_len_teto"]:
                self.add("texto_longo_demais", campo=campo, max=self.L["texto_len_teto"], **ctx)
            elif RE_CONTROLE.search(v):
                self.add("valor_invalido", campo=campo, **ctx)
            return
        if t == "cor":
            ref = self._ref(v)
            if ref:
                self._ref_tipo(ref, ("cor",), campo, ctx)
            elif not (isinstance(v, str) and RE_COR.match(v)):
                self.add("cor_invalida", campo=campo, **ctx)
            return
        if t == "fonte":
            ref = self._ref(v)
            if ref:
                self._ref_tipo(ref, ("fonte",), campo, ctx)
            elif not (isinstance(v, str) and RE_FONTE.match(v)):
                self.add("valor_invalido", campo=campo, **ctx)
            return
        if t == "imagem":
            ref = self._ref(v)
            if ref:
                self._ref_tipo(ref, ("imagem",), campo, ctx)
            else:
                self.add("referencia_invalida", campo=campo, **ctx)
            return
        if t == "malha":
            if not (isinstance(v, str) and RE_ARQUIVO.match(v)):
                self.add("valor_invalido", campo=campo, **ctx)
            return
        if t == "enum":
            if not isinstance(v, str) or v not in s["valores"]:
                self.add("valor_invalido", campo=campo, **ctx)
            return
        if t == "forma":
            self.forma(v, campo, ctx)
            return
        if t == "parte":
            if not isinstance(v, str) or v not in self.partes:
                self.add("parte_desconhecida", campo=campo, **ctx)
            return

    # ------------------------------------------------------------------ medidas com os valores padrão
    def avaliar_padroes(self):
        valores = padroes(self.r)
        for arvore, s, campo, ctx in self.expressoes:
            try:
                v = X.avaliar_arvore(arvore, valores)
            except X.ErroExpressao as ex:
                self.add(ex.codigo, campo=campo, **({"ref": ex.ref} if ex.ref else {}), **ctx)
                continue
            if ("min" in s and v < s["min"]) or ("max" in s and v > s["max"]):
                self.add("medida_fora_do_limite", campo=campo, valor=v, min=s.get("min"), max=s.get("max"), **ctx)
            elif s["t"] == "int" and not _inteiro(v):
                self.add("nao_inteiro", campo=campo, **ctx)


def _mesmo(a, b) -> bool:
    """Igualdade de valor de opção como no JS (número com número, texto com texto)."""
    if _num(a) and _num(b):
        return float(a) == float(b)
    return isinstance(a, str) and isinstance(b, str) and a == b


def _parametro_numerico(p: dict) -> bool:
    if p.get("_com_erro"):
        return False
    if p.get("tipo") in NUMERICOS:
        return True
    return p.get("tipo") == "escolha" and all(_num(o.get("valor")) for o in p.get("opcoes") or [])


def teto_triangulos(L: dict, emp: dict | None = None) -> int:
    """Teto efetivo de triângulos na geração: o do esquema, ou o da empresa se for menor (gancho limites_empresa).
    O validador confere só o teto do esquema; o da empresa não invalida a receita."""
    t = (emp or {}).get("triangulos_max")
    return min(L["triangulos_teto"], t) if _inteiro(t) and t > 0 else L["triangulos_teto"]


def teto_estrutural_caixa(L: dict, emp: dict | None = None) -> list:
    """Teto que o validador confere na receita (D26): 250 mm sem limite da empresa; 350 (caixa_teto_empresa_mm) com ele.
    O limite da empresa não invalida a receita: ele só baixa o efetivo, aplicado na geração (teto_caixa)."""
    c = (emp or {}).get("caixa_max_mm")
    if isinstance(c, list) and len(c) == 3 and all(_num(x) and x > 0 for x in c):
        return [L["caixa_teto_empresa_mm"]] * 3
    return [L["caixa_teto_mm"]] * 3


def teto_caixa(L: dict, emp: dict | None = None) -> list:
    """Teto efetivo da caixa [x, y, z] em mm, usado na geração (D26). Sem limite da empresa: 250 (caixa_teto_mm). Com
    ele: o da empresa, até caixa_teto_empresa_mm (350). O efetivo final é o menor entre receita, empresa e 350."""
    c = (emp or {}).get("caixa_max_mm")
    if isinstance(c, list) and len(c) == 3 and all(_num(x) and x > 0 for x in c):
        return [min(L["caixa_teto_empresa_mm"], x) for x in c]
    return [L["caixa_teto_mm"]] * 3


def caixa_efetiva(receita: dict, emp: dict | None = None) -> list:
    """Caixa máxima [x, y, z] em mm que a geração e a exportação aplicam (D26), espelho de interpretador.js: o menor entre
    a receita, a empresa e 350; sem limite da empresa, o padrão do esquema (250)."""
    L = esquema()["limites"]
    teto = teto_caixa(L, emp) if emp else list(L["caixa_padrao_mm"])
    lim = (receita or {}).get("limites") or {}
    c = lim.get("caixa_max_mm")
    return [min(x, t) for x, t in zip(c, teto, strict=True)] if isinstance(c, list) and len(c) == 3 else teto


def triangulos_efetivo(receita: dict, emp: dict | None = None) -> int:
    """Teto de triângulos da geração (espelho de interpretador.js): o menor entre a receita (ou o padrão) e o teto."""
    L = esquema()["limites"]
    lim = (receita or {}).get("limites") or {}
    return min(lim.get("triangulos_max") or L["triangulos_padrao"], teto_triangulos(L, emp))


def validar_receita(receita, limites_empresa=None) -> list[dict]:
    """Lista de erros (vazia = receita válida). Não levanta exceção para receita malformada.

    limites_empresa (opcional, ainda sem uso; D26 entra na E4/E5): {"caixa_max_mm": [x, y, z], "triangulos_max": n}
    da empresa. Sem ele vale o esquema (250 mm, 500 mil triângulos)."""
    return _Validador(receita, limites_empresa).rodar()


def exigir_receita_valida(receita, limites_empresa=None) -> None:
    erros = validar_receita(receita, limites_empresa)
    if erros:
        raise ReceitaInvalida(erros)


def padroes(receita: dict) -> dict:
    """Valores padrão usados nas expressões (números, inteiros, sim/não e escolhas numéricas)."""
    out: dict = {}
    for p in receita.get("parametros") or []:
        if isinstance(p, dict) and isinstance(p.get("chave"), str) and p["chave"] not in out:
            if p.get("tipo") in NUMERICOS or (p.get("tipo") == "escolha" and _num(p.get("padrao"))):
                out[p["chave"]] = p.get("padrao")
    return out


def hash_receita(receita) -> str:
    """sha256 do JSON canônico (chaves ordenadas, sem espaços): igual para a mesma receita."""
    txt = json.dumps(receita, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(txt.encode("utf-8")).hexdigest()


def normalizar_valores(receita: dict, valores: dict | None, liberado=None) -> tuple[dict, list[dict]]:
    """Valores do cliente conferidos contra a receita: o que falta vira o padrão, campo com plano bloqueado volta ao
    padrão (decisão D21; "liberado(codigo) -> bool", None = tudo liberado) e valor inválido é recusado (erro) e trocado
    pelo padrão. Chave que a receita não tem é descartada. Espelho de "normalizarValores" em motor/receita.js."""
    valores = valores if isinstance(valores, dict) else {}
    out: dict = {}
    erros: list[dict] = []
    for p in receita.get("parametros") or []:
        chave, tipo, pd = p["chave"], p["tipo"], p.get("padrao")
        v = valores.get(chave, pd)
        if p.get("plano") and liberado is not None and not liberado(p["plano"]):
            v = pd
        codigo = _conferir_valor(p, v)
        if codigo:
            erros.append(erro(codigo, chave=chave, campo=chave))
            if codigo != "imagem_obrigatoria":
                v = pd
        out[chave] = v.upper() if tipo == "cor" and isinstance(v, str) else v
    return out, erros


def _conferir_valor(p: dict, v) -> str | None:
    tipo = p["tipo"]
    if tipo in ("numero", "inteiro"):
        if not _num(v) or (tipo == "inteiro" and not _inteiro(v)):
            return "valor_invalido"
        return "valor_fora_do_limite" if v < p["min"] or v > p["max"] else None
    if tipo == "texto":
        if not isinstance(v, str) or RE_CONTROLE.search(v):
            return "valor_invalido"
        if len(v) > p["max_len"]:
            return "texto_longo_demais"
        if (p.get("obrigatorio") and _vazio(v)) or len(v) < p.get("min_len", 0):
            return "valor_obrigatorio"
        return None
    if tipo == "cor":
        return None if isinstance(v, str) and RE_COR.match(v) else "valor_invalido"
    if tipo == "escolha":
        return None if any(_mesmo(v, o["valor"]) for o in p["opcoes"]) else "valor_invalido"
    if tipo == "booleano":
        return None if isinstance(v, bool) else "valor_invalido"
    if tipo == "fonte":
        if not (isinstance(v, str) and RE_FONTE.match(v)):
            return "valor_invalido"
        return "valor_invalido" if isinstance(p.get("opcoes"), list) and v not in p["opcoes"] else None
    if tipo == "imagem":
        if v is None:
            return "imagem_obrigatoria" if p.get("obrigatorio") else None
        return None if isinstance(v, str) and RE_ARQUIVO.match(v) else "valor_invalido"
    if tipo == "forma":
        return None if v in p["opcoes"] else "valor_invalido"
    return "valor_invalido"
