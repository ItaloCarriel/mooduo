"""Bloco M da EFD Contribuições (E14): só a saída própria com CFOP de receita entra; CST decide M210 × M400;
crédito só no Lucro Real com o CST de entrada do adquirente; Simples/MEI bloqueados; invariantes do M200.

Os valores são exemplos; as alíquotas saem da tabela com vigência (mooduo_financeiro/data/aliquotas_pis_cofins.csv).
O cenário do PVA (validar e gerar apuração no programa da Receita) é manual e não está aqui."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal as D

import pytest

import mooduo.addons.mooduo_core.models  # noqa: F401  (registra core.produto antes do catálogo estendê-lo)
from mooduo.addons.mooduo_catalogo import models as CAT
from mooduo.addons.mooduo_escrituracao.leiautes.efd_contribuicoes import apuracao as AP
from mooduo.addons.mooduo_escrituracao.servico import gerar
from mooduo.addons.mooduo_financeiro import aliquotas_pis_cofins as ALIQ
from tests.test_escrituracao import _chave, _conferir_arquivo, _emitir, _preparar

MARCO = (date(2026, 3, 1), date(2026, 3, 31))
_SEQ = iter(range(100, 100000))


def _nova_chave() -> str:
    return _chave(f"1126031122233300018155001{next(_SEQ):09d}123456780")


def _pis(cst: str, vbc: str, p: str, v: str, tag: str) -> str:
    if cst in ("01", "02"):
        return (f"<{tag}><{tag}Aliq><CST>{cst}</CST><vBC>{vbc}</vBC><p{tag}>{p}</p{tag}>"
                f"<v{tag}>{v}</v{tag}></{tag}Aliq></{tag}>")
    if cst in ("04", "05", "06", "07", "08", "09"):
        extra = f"<v{tag}>{v}</v{tag}>" if D(v) else ""     # XML incoerente: valor num grupo sem contribuição
        return f"<{tag}><{tag}NT><CST>{cst}</CST>{extra}</{tag}NT></{tag}>"
    return (f"<{tag}><{tag}Outr><CST>{cst}</CST><vBC>{vbc}</vBC><p{tag}>{p}</p{tag}>"
            f"<v{tag}>{v}</v{tag}></{tag}Outr></{tag}>")


def _xml(chave: str, itens: list[dict], *, fin: str = "1", dia: str = "2026-03-15") -> str:
    """NF-e (tpNF 1) com os itens pedidos. Cada item: cod, cfop, vprod, cst, vpis, vcofins, ncm."""
    dets, tot, tpis, tcof = [], D("0"), D("0"), D("0")
    for n, it in enumerate(itens, start=1):
        v = D(it["vprod"])
        cst = it.get("cst", "01")
        vpis, vcof = D(it.get("vpis", "0")), D(it.get("vcofins", "0"))
        tot, tpis, tcof = tot + v, tpis + vpis, tcof + vcof
        dets.append(
            f"""<det nItem="{n}"><prod><cProd>{it['cod']}</cProd><xProd>Item {it['cod']}</xProd><NCM>{it.get('ncm', '22021000')}</NCM>
<CFOP>{it['cfop']}</CFOP><uCom>UN</uCom><qCom>1.0000</qCom><vProd>{v:.2f}</vProd></prod>
<imposto><ICMS><ICMS40><orig>0</orig><CST>40</CST></ICMS40></ICMS>
{_pis(cst, f"{v:.2f}", it.get('ppis', '0'), f"{vpis:.2f}", "PIS")}
{_pis(cst, f"{v:.2f}", it.get('pcofins', '0'), f"{vcof:.2f}", "COFINS")}</imposto></det>""")
    return f"""<nfeProc><NFe><infNFe Id="NFe{chave}"><ide><mod>55</mod><serie>1</serie><nNF>{chave[25:34].lstrip('0') or '1'}</nNF>
<dhEmi>{dia}T10:00:00-03:00</dhEmi><tpNF>1</tpNF><finNFe>{fin}</finNFe><natOp>OPERACAO</natOp></ide>
<dest><CNPJ>12345678000195</CNPJ><xNome>Parceiro Teste</xNome>
<enderDest><cMun>1100205</cMun><xLgr>Rua A</xLgr><nro>10</nro><xBairro>Centro</xBairro></enderDest></dest>
{''.join(dets)}
<total><ICMSTot><vBC>0.00</vBC><vICMS>0.00</vICMS><vBCST>0.00</vBCST><vST>0.00</vST>
<vProd>{tot:.2f}</vProd><vFrete>0.00</vFrete><vSeg>0.00</vSeg><vDesc>0.00</vDesc><vIPI>0.00</vIPI>
<vPIS>{tpis:.2f}</vPIS><vCOFINS>{tcof:.2f}</vCOFINS><vOutro>0.00</vOutro><vNF>{tot:.2f}</vNF></ICMSTot></total>
</infNFe></NFe></nfeProc>"""


def _saida(env, itens: list[dict], **kw):
    chave = _nova_chave()
    _emitir(env, chave, _xml(chave, itens, **kw), date(2026, 3, 15))
    return chave


def _produto(env, sku: str, **vals):
    return env["core.produto"].create({"sku": sku, "nome": f"Produto {sku}", "preco_base": D("10"), **vals})


def _entrada(env, itens: list[dict], *, produtos: list, creditos: list[tuple[str, str]] | None = None):
    """Nota do fornecedor lançada pela Entrada: o XML traz o CST dele; a linha traz o produto, o CFOP de entrada e o
    crédito calculado (ICMS fora da base)."""
    chave = _nova_chave()
    nota = env["entrada.nota"].create({"chave": chave, "numero": "9", "estado": "confirmada",
                                       "emissao": datetime(2026, 3, 10, 10, 0), "xml": _xml(chave, itens, dia="2026-03-10")})
    for n, (it, prod) in enumerate(zip(itens, produtos), start=1):
        pis, cof = (creditos or [("0", "0")] * len(itens))[n - 1]
        env["entrada.item"].create({
            "nota_id": nota.id, "n": n, "descricao": f"Item {it['cod']}", "produto_id": prod.id, "cfop_entrada": "1102",
            "qtd_comprada": D("1"), "valor_total": D(it["vprod"]), "pis_credito": D(pis), "cofins_credito": D(cof)})
    return chave


def _regs(txt: str, reg: str) -> list[list[str]]:
    return [ln.split("|")[2:-1] for ln in txt.splitlines() if ln.split("|")[1] == reg]


def _n(valor: str) -> D:
    return D(valor.replace(",", ".")) if valor else D("0")


def _invariantes(txt: str):
    """Cenário 10: os totais do bloco M fecham em qualquer arquivo gerado."""
    _conferir_arquivo(txt)
    for tot, det, rec, nt, nt_det, cred, cred_det in (("M200", "M210", "M205", "M400", "M410", "M100", "M105"),
                                                      ("M600", "M610", "M605", "M800", "M810", "M500", "M505")):
        m200 = _regs(txt, tot)
        assert len(m200) == 1
        c = [_n(x) for x in m200[0]]
        nc = sum((_n(r[14]) for r in _regs(txt, det) if r[0] in AP.COD_CONT_NAO_CUMULATIVO), D("0"))
        cum = sum((_n(r[14]) for r in _regs(txt, det) if r[0] in AP.COD_CONT_CUMULATIVO), D("0"))
        assert c[0] == nc and c[7] == cum
        assert c[3] == c[0] - c[1] - c[2] and c[6] == c[3] - c[4] - c[5] and c[11] == c[6] + c[10]
        assert sum((_n(r[2]) for r in _regs(txt, rec)), D("0")) == c[6] + c[10]
        assert sum((_n(r[1]) for r in _regs(txt, nt)), D("0")) == sum((_n(r[1]) for r in _regs(txt, nt_det)), D("0"))
        assert sum((_n(r[2]) for r in _regs(txt, cred)), D("0")) == sum((_n(r[5]) for r in _regs(txt, cred_det)), D("0"))
        assert sum((_n(r[12]) for r in _regs(txt, cred)), D("0")) == c[1]


def _gerar(env):
    return gerar(env, tipo="contribuicoes", ini=MARCO[0], fim=MARCO[1])


def _ok(env):
    ger = _gerar(env)
    assert ger.status == "gerado", ger.relatorio
    _invariantes(ger.txt)
    return ger.txt


# --------------------------------------------------------------------------- 1. Real, saída + entrada com crédito
def test_1_real_saida_e_entrada_com_credito(make_env):
    with make_env("A") as env:
        _preparar(env, "real")
        _saida(env, [{"cod": "V1", "cfop": "5102", "vprod": "100", "cst": "01", "ppis": "1.65", "vpis": "1.65",
                      "pcofins": "7.60", "vcofins": "7.60"}])
        prod = _produto(env, "E1", pis_cst_entrada="50", cofins_cst_entrada="50")
        _entrada(env, [{"cod": "F1", "cfop": "5102", "vprod": "50", "cst": "01", "ppis": "1.65", "vpis": "0.83"}],
                 produtos=[prod], creditos=[("0.83", "3.80")])
        txt = _ok(env)
        pis, cof = ALIQ.par("real", date(2026, 3, 15))
        (m210,) = _regs(txt, "M210")
        assert m210[0] == "01" and _n(m210[2]) == D("100") and _n(m210[6]) == pis and _n(m210[14]) == D("1.65")
        (m100,) = _regs(txt, "M100")
        assert _n(m100[2]) == D("50") and _n(m100[6]) == D("0.83") and m100[11] == "0"
        assert [r[1] for r in _regs(txt, "M105")] == ["50"]
        (m200,) = _regs(txt, "M200")
        assert [_n(m200[i]) for i in (0, 1, 3, 6)] == [D("1.65"), D("0.83"), D("0.82"), D("0.82")]
        (m600,) = _regs(txt, "M600")
        assert [_n(m600[i]) for i in (0, 1, 3)] == [D("7.60"), D("3.80"), D("3.80")]
        assert _n(_regs(txt, "M610")[0][6]) == cof
        assert _regs(txt, "M205") == [["08", "691201", "0,82"]]
        entrada = [r for r in _regs(txt, "C170") if r[1] == "F1"]
        assert entrada and entrada[0][9] == "1102" and entrada[0][23] == "50"   # CFOP e CST do adquirente


# --------------------------------------------------------------------------- 2. Real, só entrada
def test_2_real_so_entrada_guarda_o_saldo(make_env):
    with make_env("A") as env:
        _preparar(env, "real")
        prod = _produto(env, "E2", pis_cst_entrada="50", cofins_cst_entrada="50")
        _entrada(env, [{"cod": "F2", "cfop": "5102", "vprod": "50", "cst": "01", "vpis": "0.83"}],
                 produtos=[prod], creditos=[("0.83", "3.80")])
        txt = _ok(env)
        assert _regs(txt, "M210") == [] and _n(_regs(txt, "M200")[0][0]) == 0
        (m100,) = _regs(txt, "M100")
        assert m100[11] == "1" and _n(m100[12]) == 0 and _n(m100[13]) == _n(m100[6]) == D("0.83")
        assert _regs(txt, "M205") == []


# --------------------------------------------------------------------------- 3. Presumido
def test_3_presumido_sem_credito_e_com_m205(make_env):
    with make_env("A") as env:
        _preparar(env, "presumido")
        _saida(env, [{"cod": "V3", "cfop": "5102", "vprod": "100", "cst": "01", "ppis": "0.65", "vpis": "0.65",
                      "pcofins": "3.00", "vcofins": "3.00"}])
        prod = _produto(env, "E3", pis_cst_entrada="70", cofins_cst_entrada="70")
        _entrada(env, [{"cod": "F3", "cfop": "5102", "vprod": "40", "cst": "01", "vpis": "0.66"}], produtos=[prod])
        txt = _ok(env)
        (m210,) = _regs(txt, "M210")
        assert m210[0] == "51" and _n(m210[14]) == D("0.65") and _n(m210[6]) == ALIQ.aliquota("presumido", "pis")
        assert _n(_regs(txt, "M610")[0][14]) == D("3.00")
        for reg in ("M100", "M105", "M500", "M505"):
            assert _regs(txt, reg) == [], reg
        (m200,) = _regs(txt, "M200")
        assert [_n(m200[i]) for i in (7, 10, 11)] == [D("0.65")] * 3
        assert _regs(txt, "M205") == [["12", "810902", "0,65"]]
        prod.write({"pis_cst_entrada": "50", "cofins_cst_entrada": "50"})
        ruim = _gerar(env)
        assert ruim.status == "invalido" and any("Presumido" in e for e in ruim.relatorio["erros"])


# --------------------------------------------------------------------------- 4. monofásico na revenda
def test_4_monofasico_cst_04_vai_para_m400_m410(make_env):
    with make_env("A") as env:
        _preparar(env, "real")
        _produto(env, "MONO", natureza_receita="201")
        _saida(env, [{"cod": "MONO", "cfop": "5405", "vprod": "80", "cst": "04"}])
        txt = _ok(env)
        assert _regs(txt, "M210") == [] and _regs(txt, "M610") == []
        assert _regs(txt, "M400") == [["04", "80,00", "", ""]] and _regs(txt, "M410") == [["201", "80,00", "", ""]]
        assert _regs(txt, "M800") == [["04", "80,00", "", ""]] and _regs(txt, "M810") == [["201", "80,00", "", ""]]
        assert _n(_regs(txt, "M200")[0][0]) == 0


# --------------------------------------------------------------------------- 5. mista
def test_5_mista_base_do_m210_sem_o_monofasico(make_env):
    with make_env("A") as env:
        _preparar(env, "presumido")
        _produto(env, "MONO5", natureza_receita="201")
        _saida(env, [{"cod": "V5", "cfop": "5102", "vprod": "100", "cst": "01", "ppis": "0.65", "vpis": "0.65",
                      "pcofins": "3.00", "vcofins": "3.00"},
                     {"cod": "MONO5", "cfop": "5405", "vprod": "80", "cst": "04"}])
        txt = _ok(env)
        (m210,) = _regs(txt, "M210")
        assert _n(m210[2]) == D("100") and _n(m210[1]) == D("100")
        assert _regs(txt, "M400") == [["04", "80,00", "", ""]]


# --------------------------------------------------------------------------- 6. entrada do fabricante (caso do Contador)
def test_6_entrada_do_fabricante_com_pis_destacado_nao_vira_debito_nem_credito(make_env):
    with make_env("A") as env:
        _preparar(env, "real")
        prod = _produto(env, "E6", pis_cst_entrada="70", cofins_cst_entrada="70")
        _entrada(env, [{"cod": "F6", "cfop": "5102", "vprod": "100", "cst": "02", "ppis": "5.00", "vpis": "5.00",
                        "pcofins": "23.00", "vcofins": "23.00"}], produtos=[prod])
        txt = _ok(env)
        assert _regs(txt, "M210") == [] and _regs(txt, "M100") == [] and _regs(txt, "M500") == []
        assert _n(_regs(txt, "M200")[0][0]) == 0
        assert [r[23] for r in _regs(txt, "C170") if r[1] == "F6"] == ["70"]


# --------------------------------------------------------------------------- 7. CFOP fora da receita
def test_7_devolucao_de_compra_remessa_e_ativo_ficam_fora_da_base(make_env):
    with make_env("A") as env:
        _preparar(env, "presumido")
        _saida(env, [{"cod": "V7", "cfop": "5102", "vprod": "100", "cst": "01", "ppis": "0.65", "vpis": "0.65"}])
        _saida(env, [{"cod": "D7", "cfop": "5202", "vprod": "50", "cst": "01", "ppis": "0.65", "vpis": "0.33"}], fin="4")
        _saida(env, [{"cod": "R7", "cfop": "5949", "vprod": "30", "cst": "49"},
                     {"cod": "T7", "cfop": "5152", "vprod": "20", "cst": "49"},
                     {"cod": "A7", "cfop": "5551", "vprod": "70", "cst": "01", "ppis": "0.65", "vpis": "0.46"}])
        txt = _ok(env)
        (m210,) = _regs(txt, "M210")
        assert _n(m210[2]) == D("100")
        assert {r[1] for r in _regs(txt, "C170")} >= {"V7", "D7", "R7", "T7", "A7"}   # continuam no C170


def test_tabela_cfop_oficial_x551_e_5949_fora_5102_dentro_desconhecido_erro(make_env):
    dia = date(2026, 3, 15)
    assert AP.gera_receita("5102", dia) is True
    for cfop in ("5551", "6551", "7551", "5949"):
        assert AP.gera_receita(cfop, dia) is False, cfop
    assert AP.gera_receita("5999", dia) is None
    assert AP.gera_receita("5999", dia, {"5999": True}) is None     # exceção da empresa não cria CFOP
    assert AP.gera_receita("5132", dia, {"5132": True}) is True     # duvidoso: regra da empresa
    assert AP.gera_receita("5102", date(2024, 5, 31)) is None       # antes da vigência da tabela
    with make_env("A") as env:
        _preparar(env, "presumido")
        _saida(env, [{"cod": "X1", "cfop": "5999", "vprod": "10", "cst": "01", "ppis": "0.65", "vpis": "0.07"}])
        ger = _gerar(env)
        assert ger.status == "invalido" and ger.txt is None
        assert any("5999" in e and "tabela" in e for e in ger.relatorio["erros"])


# --------------------------------------------------------------------------- 8. Simples e MEI
@pytest.mark.parametrize("regime", ["simples", "simples_excesso", "mei"])
def test_8_simples_e_mei_nao_geram_contribuicoes_nem_com_a_marca(make_env, regime):
    with make_env("A") as env:
        _preparar(env, regime, icms=True, contrib=True)
        _saida(env, [{"cod": "S8", "cfop": "5102", "vprod": "10", "cst": "99"}])
        ger = _gerar(env)
        assert ger.status == "invalido" and ger.txt is None
        assert any("Simples Nacional não entrega EFD-Contribuições" in e for e in ger.relatorio["erros"])
        if regime != "mei":
            icms = gerar(env, tipo="icms_ipi", ini=MARCO[0], fim=MARCO[1])
            assert icms.status == "gerado"


# --------------------------------------------------------------------------- 9. validações
def test_9_validacoes_de_cst(make_env):
    with make_env("A") as env:
        _preparar(env, "real")
        _produto(env, "N9", natureza_receita="201")
        _saida(env, [{"cod": "N9", "cfop": "5405", "vprod": "10", "cst": "04", "vpis": "0.17"}])
        _saida(env, [{"cod": "SEMNAT", "cfop": "5405", "vprod": "10", "cst": "04", "ncm": "22030000"}])
        prod = _produto(env, "E9")                       # sem CST de entrada no cadastro: sobra o 01 do fornecedor
        _entrada(env, [{"cod": "F9", "cfop": "5102", "vprod": "10", "cst": "01", "ppis": "1.65", "vpis": "0.17"}],
                 produtos=[prod])
        ger = _gerar(env)
        erros = ger.relatorio["erros"]
        assert ger.status == "invalido" and ger.txt is None
        assert any("CST 04" in e and "destacado" in e for e in erros)
        assert any("SEMNAT" in e and "22030000" in e and "natureza da receita" in e for e in erros)
        assert any("CST de entrada 01" in e for e in erros)


# --------------------------------------------------------------------------- 10. invariantes
def test_10_invariante_quebrada_vira_erro_gravado(make_env, monkeypatch):
    with make_env("A") as env:
        _preparar(env, "presumido")
        _saida(env, [{"cod": "V10", "cfop": "5102", "vprod": "100", "cst": "01", "ppis": "0.65", "vpis": "0.65"}])
        original = AP.totais

        def torto(ap, trib):
            tot = original(ap, trib)
            tot.m205.append(("12", "810902", D("1")))
            return tot

        monkeypatch.setattr(AP, "totais", torto)
        ger = _gerar(env)
        assert ger.status == "invalido" and ger.txt is None
        assert any("M205" in e for e in ger.relatorio["erros"])


# --------------------------------------------------------------------------- cadastro (CST por regime e papel)
def test_cadastro_monofasico_pelo_papel_e_cst_06_nunca_vira_05():
    mono = {"pis_cst_saida": "04", "cofins_cst_saida": "04", "pis_percentual_saida": D("2.1")}
    rev = CAT.ajustar_ao_regime(mono, "real", "revendedor")
    assert rev["pis_cst_saida"] == rev["cofins_cst_saida"] == "04" and rev["pis_percentual_saida"] == 0
    fab = CAT.ajustar_ao_regime(mono, "real", "fabricante")
    assert fab["pis_cst_saida"] == fab["cofins_cst_saida"] == "02" and fab["pis_percentual_saida"] == D("2.1")
    assert CAT.ajustar_ao_regime(mono, "presumido", "importador")["pis_cst_saida"] == "02"
    for regime in ("normal", "presumido", "real", "simples"):
        assert CAT.ajustar_ao_regime({"pis_cst_saida": "06"}, regime)["pis_cst_saida"] == "06", regime
    pres = CAT.ajustar_ao_regime({"pis_cst_saida": "01", "pis_percentual_saida": D("1.65"), "pis_cst_entrada": "50",
                                  "pis_percentual_entrada": D("1.65")}, "presumido")
    assert pres["pis_percentual_saida"] == ALIQ.aliquota("presumido", "pis")
    assert pres["pis_cst_entrada"] == "70" and pres["pis_percentual_entrada"] == 0
    real = CAT.ajustar_ao_regime({"cofins_cst_saida": "01", "cofins_percentual_saida": D("3"),
                                  "cofins_cst_entrada": "50"}, "real")
    assert real["cofins_percentual_saida"] == ALIQ.aliquota("real", "cofins")
    assert real["cofins_cst_entrada"] == "50" and real["cofins_percentual_entrada"] == ALIQ.aliquota("real", "cofins")
