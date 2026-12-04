"""Apuração do bloco M da EFD Contribuições, sem ORM (Guia Prático 1.35).

* ``classificar`` decide para onde vai cada item: DEBITO (M210/M610), DESONERADA (M400/M410/M800/M810),
  CREDITO (M100/M105/M500/M505) ou IGNORAR.
* Só a saída própria (``ind_oper == "1"`` e ``ind_emit == "0"``) com CFOP marcado ``true`` na tabela oficial do Fiscal
  (``data/cfop/cfop_receita.csv``, com vigência) é receita. O CST decide entre M210 e M400. CFOP fora da tabela é erro,
  nunca vira receita. A exceção de uma empresa para um CFOP da tabela entra por ``excecoes`` (ponto de extensão,
  ainda sem tela) e não muda o arquivo.
* Crédito só no Lucro Real, com o CST de entrada do adquirente (50–56 e 60–66) vindo do cadastro/Entrada.
* ``apurar`` agrupa e monta M100…M810; ``conferir_invariantes`` levanta ``ApuracaoInconsistente``.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from functools import lru_cache
from pathlib import Path

from mooduo.addons.mooduo_financeiro import aliquotas_pis_cofins as _aliq

DEBITO, DESONERADA, CREDITO, IGNORAR = "DEBITO", "DESONERADA", "CREDITO", "IGNORAR"

CST_DEBITO = frozenset({"01", "02"})                      # 03 (por unidade) e 05 (ST) são recusados na validação
CST_RECUSADO_SAIDA = frozenset({"03", "05"})
CST_DESONERADA = frozenset({"04", "06", "07", "08", "09"})
CST_SAIDA = frozenset({f"{n:02d}" for n in range(1, 10)} | {"49", "99"})
CST_CREDITO = frozenset({f"{n}" for n in range(50, 57)} | {f"{n}" for n in range(60, 67)})
CST_ENTRADA = CST_CREDITO | frozenset({f"{n}" for n in range(70, 76)} | {"98", "99"})
# COD_CONT da tabela 4.3.5 por (regime, CST). CST 03 e 05 ficam de fora até o Fiscal confirmar.
COD_CONT = {("real", "01"): "01", ("real", "02"): "02", ("presumido", "01"): "51", ("presumido", "02"): "52"}
COD_CONT_NAO_CUMULATIVO = frozenset({"01", "02", "03", "04", "32", "71"})
COD_CONT_CUMULATIVO = frozenset({"31", "32", "51", "52", "53", "54", "72"})
COD_CRED_BASICO = "101"      # tabela 4.3.6: alíquota básica, vinculado a receita tributada no mercado interno
NAT_BC_CRED_REVENDA = "01"   # tabela 4.3.7: bens para revenda

_DATA = Path(__file__).resolve().parents[2] / "data"
CENT = Decimal("0.01")
ZERO = Decimal("0")


class ApuracaoErro(ValueError):
    """Dado que impede a apuração (CFOP fora da tabela, CST sem destino, alíquota ausente)."""


class ApuracaoInconsistente(ApuracaoErro):
    """Os totais do bloco M não fecham entre si."""


def _dia(texto: str) -> date | None:
    texto = (texto or "").strip()
    return date.fromisoformat(texto) if texto else None


def _r(valor: Decimal) -> Decimal:
    return Decimal(valor).quantize(CENT, ROUND_HALF_UP)


# --------------------------------------------------------------------------- tabelas com vigência
@lru_cache(maxsize=1)
def _tabela_cfop() -> dict[str, tuple[tuple[bool, date, date | None], ...]]:
    out: dict[str, list] = {}
    with (_DATA / "cfop" / "cfop_receita.csv").open(encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            out.setdefault(r["cfop"].strip(), []).append((
                r["gera_receita"].strip().lower() == "true", _dia(r["vigencia_inicio"]) or date.min,
                _dia(r["vigencia_fim"])))
    return {k: tuple(v) for k, v in out.items()}


def cfop_na_tabela(cfop: str, dia: date) -> bool | None:
    """``True``/``False`` da tabela oficial vigente em ``dia``; ``None`` se o CFOP não está nela nessa data."""
    for gera, ini, fim in _tabela_cfop().get((cfop or "").strip(), ()):
        if ini <= dia and (fim is None or dia <= fim):
            return gera
    return None


def gera_receita(cfop: str, dia: date, excecoes: dict[str, bool] | None = None) -> bool | None:
    """O CFOP gera receita? Exceção da empresa só vale para CFOP que está na tabela; desconhecido continua ``None``."""
    base = cfop_na_tabela(cfop, dia)
    if base is None:
        return None
    if excecoes and cfop in excecoes:
        return bool(excecoes[cfop])
    return base


def excecoes_cfop_da_empresa(env, empresa) -> dict[str, bool]:
    """Ponto de extensão: regra da empresa para os CFOP duvidosos (ex.: cooperado marca 5132 como receita).

    Ainda não há tela nem tabela; devolve vazio. Quando houver, a regra fica por empresa e o CSV oficial não muda."""
    del env, empresa
    return {}


@lru_cache(maxsize=1)
def _tabela_cod_rec() -> tuple[tuple[str, str, str, str, date, date | None], ...]:
    with (_DATA / "cod_rec_dctf.csv").open(encoding="utf-8", newline="") as f:
        return tuple((r["tributo"], r["regime"], r["num_campo"], r["cod_rec"], _dia(r["vigencia_inicio"]) or date.min,
                      _dia(r["vigencia_fim"])) for r in csv.DictReader(f))


def cod_rec(tributo: str, regime: str, dia: date) -> tuple[str, str]:
    """(NUM_CAMPO, COD_REC) do M205/M605."""
    for trib, reg, campo, cod, ini, fim in _tabela_cod_rec():
        if trib == tributo and reg == regime and ini <= dia and (fim is None or dia <= fim):
            return campo, cod
    raise ApuracaoErro(f"Sem código de receita (M205/M605) de {tributo.upper()} para o regime {regime}.")


def aliquota(regime: str, tributo: str, dia: date) -> Decimal:
    try:
        return _aliq.aliquota(regime, tributo, dia)
    except _aliq.AliquotaAusente as exc:
        raise ApuracaoErro(str(exc)) from None


# --------------------------------------------------------------------------- classificação
def eh_saida_propria(doc) -> bool:
    return doc.ind_oper == "1" and doc.ind_emit == "0"


def cst_saida(item) -> str:
    """CST de saída do item. Documento sem grupo de PIS (NFS-e, CT-e) é tratado como tributado (01)."""
    return (item.cst_pis or "").zfill(2) if item.cst_pis else "01"


def cst_entrada(item) -> str:
    """CST de entrada do adquirente: o do cadastro/Entrada; o XML só vale se já trouxer um CST de entrada."""
    if item.cst_pis_entrada:
        return item.cst_pis_entrada.zfill(2)
    xml = (item.cst_pis or "").zfill(2) if item.cst_pis else ""
    return xml


def classificar(doc, item, regime: str, *, excecoes: dict[str, bool] | None = None) -> str:
    if doc.situacao != "autorizada" or doc.so_reforma:
        return IGNORAR
    if eh_saida_propria(doc):
        if doc.modelo != "nfse":
            gera = gera_receita(item.cfop, doc.data, excecoes)
            if gera is None:
                raise ApuracaoErro(f"Documento {doc.numero}, item {item.num}: CFOP {item.cfop or '(vazio)'} fora da "
                                   "tabela de CFOP que geram receita.")
            if not gera:
                return IGNORAR
        cst = cst_saida(item)
        if cst in CST_DEBITO:
            return DEBITO
        if cst in CST_DESONERADA:
            return DESONERADA
        if cst in CST_RECUSADO_SAIDA:
            raise ApuracaoErro(f"Documento {doc.numero}, item {item.num}: CST {cst} ainda não é apurado. Revisar com o Fiscal.")
        return IGNORAR
    if doc.ind_oper == "0" and regime == "real" and cst_entrada(item) in CST_CREDITO:
        return CREDITO
    return IGNORAR


# --------------------------------------------------------------------------- agrupamento
@dataclass
class Contribuicao:          # uma linha M210/M610
    cod_cont: str
    aliq: Decimal
    rec_brt: Decimal = ZERO
    bc: Decimal = ZERO
    xml: Decimal = ZERO      # soma do vPIS/vCOFINS do XML, só para o aviso de divergência

    @property
    def valor(self) -> Decimal:
        return _r(self.bc * self.aliq / 100)


@dataclass
class Desonerada:            # M400/M410 ou M800/M810
    cst: str
    por_nat: dict[str, Decimal] = field(default_factory=dict)

    @property
    def total(self) -> Decimal:
        return sum(self.por_nat.values(), ZERO)


@dataclass
class Credito:               # M100 + M105 (ou M500 + M505)
    cod_cred: str
    aliq: Decimal
    detalhe: dict[tuple[str, str], Decimal] = field(default_factory=dict)   # (NAT_BC_CRED, CST) -> base
    gravado: Decimal = ZERO

    @property
    def bc(self) -> Decimal:
        return sum(self.detalhe.values(), ZERO)

    @property
    def valor(self) -> Decimal:
        return _r(self.bc * self.aliq / 100)


@dataclass
class Tributo:
    nome: str                # "pis" ou "cofins"
    contribuicoes: dict[tuple[str, Decimal], Contribuicao] = field(default_factory=dict)
    desoneradas: dict[str, Desonerada] = field(default_factory=dict)
    creditos: dict[tuple[str, Decimal], Credito] = field(default_factory=dict)


@dataclass
class Apuracao:
    regime: str
    dia: date
    pis: Tributo
    cofins: Tributo
    avisos: list[str] = field(default_factory=list)


def _base_saida(item, tributo: str) -> Decimal:
    bc = item.bc_pis if tributo == "pis" else item.bc_cofins
    return bc if bc > 0 else item.vl - item.desc


def agrupar(docs, regime: str, *, excecoes: dict[str, bool] | None = None, dia: date | None = None) -> Apuracao:
    if regime not in ("presumido", "real"):
        raise ApuracaoErro("A EFD Contribuições só é apurada no Lucro Presumido ou no Lucro Real.")
    dia = dia or max((d.data for d in docs), default=date.today())
    ap = Apuracao(regime, dia, Tributo("pis"), Tributo("cofins"))
    for doc in docs:
        for it in doc.itens:
            destino = classificar(doc, it, regime, excecoes=excecoes)
            if destino == IGNORAR:
                continue
            for trib in (ap.pis, ap.cofins):
                t = trib.nome
                if destino == DEBITO:
                    cst = cst_saida(it)
                    aliq = aliquota(regime, t, doc.data) if cst == "01" else (it.aliq_pis if t == "pis" else it.aliq_cofins)
                    chave = (COD_CONT[(regime, cst)], Decimal(aliq))
                    c = trib.contribuicoes.setdefault(chave, Contribuicao(*chave))
                    c.rec_brt += it.vl
                    c.bc += _base_saida(it, t)
                    c.xml += it.pis if t == "pis" else it.cofins
                elif destino == DESONERADA:
                    cst = cst_saida(it)
                    d = trib.desoneradas.setdefault(cst, Desonerada(cst))
                    d.por_nat[it.nat_rec] = d.por_nat.get(it.nat_rec, ZERO) + it.vl
                else:
                    aliq = aliquota(regime, t, doc.data)
                    c = trib.creditos.setdefault((COD_CRED_BASICO, aliq), Credito(COD_CRED_BASICO, aliq))
                    k = (NAT_BC_CRED_REVENDA, cst_entrada(it))
                    c.detalhe[k] = c.detalhe.get(k, ZERO) + max(it.vl - it.desc - it.icms, ZERO)
                    c.gravado += it.credito_pis if t == "pis" else it.credito_cofins
    for trib in (ap.pis, ap.cofins):
        for c in trib.contribuicoes.values():
            if c.xml and abs(c.xml - c.valor) > CENT:
                ap.avisos.append(f"{trib.nome.upper()} {c.cod_cont}: o valor apurado ({c.valor}) difere do destacado nos "
                                 f"XML ({c.xml}). O bloco M usa base × alíquota da tabela.")
        for c in trib.creditos.values():
            if abs(c.gravado - c.valor) > CENT:
                ap.avisos.append(f"Crédito de {trib.nome.upper()}: o calculado ({c.valor}) difere do gravado pela "
                                 f"Entrada ({c.gravado}).")
    return ap


# --------------------------------------------------------------------------- totais do M200/M600
@dataclass
class Totais:
    campos: list[Decimal]            # M200/M600 campos 02..13 (12 valores)
    creditos: list[tuple[Credito, Decimal]]   # (crédito, VL_CRED_DESC)
    m205: list[tuple[str, str, Decimal]]      # (NUM_CAMPO, COD_REC, VL_DEBITO)


def totais(ap: Apuracao, trib: Tributo) -> Totais:
    nc = sum((c.valor for c in trib.contribuicoes.values() if c.cod_cont in COD_CONT_NAO_CUMULATIVO), ZERO)
    cum = sum((c.valor for c in trib.contribuicoes.values() if c.cod_cont in COD_CONT_CUMULATIVO), ZERO)
    resta, usados = nc, []
    for c in trib.creditos.values():
        usar = min(c.valor, resta)
        resta -= usar
        usados.append((c, usar))
    desc = sum((u for _, u in usados), ZERO)
    c02, c03, c04 = nc, desc, ZERO
    c05 = c02 - c03 - c04
    c06 = c07 = ZERO
    c08 = c05 - c06 - c07
    c09, c10, c11 = cum, ZERO, ZERO
    c12 = c09 - c10 - c11
    c13 = c08 + c12
    m205 = []
    if c08 > 0:
        campo, cod = cod_rec(trib.nome, "real", ap.dia)
        m205.append((campo, cod, c08))
    if c12 > 0:
        campo, cod = cod_rec(trib.nome, "presumido", ap.dia)
        m205.append((campo, cod, c12))
    return Totais([c02, c03, c04, c05, c06, c07, c08, c09, c10, c11, c12, c13], usados, m205)


def conferir_invariantes(trib: Tributo, tot: Totais) -> None:
    nome = trib.nome.upper()
    soma210 = sum((c.valor for c in trib.contribuicoes.values() if c.cod_cont in COD_CONT_NAO_CUMULATIVO), ZERO)
    if tot.campos[0] != soma210:
        raise ApuracaoInconsistente(f"{nome}: o total do M200/M600 (campo 02) não bate com a soma do M210/M610.")
    for d in trib.desoneradas.values():
        if d.total != sum(d.por_nat.values(), ZERO):
            raise ApuracaoInconsistente(f"{nome}: o M400/M800 do CST {d.cst} não bate com a soma do M410/M810.")
        if any(not (n.isdigit() and len(n) == 3) for n in d.por_nat):
            raise ApuracaoInconsistente(f"{nome}: M410/M810 do CST {d.cst} sem natureza da receita.")
    for c, usado in tot.creditos:
        if c.bc != sum(c.detalhe.values(), ZERO):
            raise ApuracaoInconsistente(f"{nome}: a base do M100/M500 não bate com a soma do M105/M505.")
        if usado > c.valor:
            raise ApuracaoInconsistente(f"{nome}: crédito descontado maior que o disponível.")
    if sum((v for _, _, v in tot.m205), ZERO) != tot.campos[6] + tot.campos[10]:
        raise ApuracaoInconsistente(f"{nome}: a soma do M205/M605 não bate com os campos 08 e 12 do M200/M600.")
    if tot.campos[3] != tot.campos[0] - tot.campos[1] - tot.campos[2]:
        raise ApuracaoInconsistente(f"{nome}: M200/M600 campo 05 diferente de 02 − 03 − 04.")
