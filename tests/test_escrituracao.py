"""EFD ICMS/IPI 020 e EFD Contribuições 006: estrutura, regime, IBS fora do arquivo e isolamento."""

from __future__ import annotations

from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)
from datetime import date

import pytest

from mooduo.addons.mooduo_escrituracao.servico import EscrituracaoErro, gerar
from mooduo.addons.mooduo_escrituracao.validacao import digito_chave
from mooduo.orm import Filter


def _chave(base43: str) -> str:
    soma, peso = 0, 2
    for ch in reversed(base43):
        soma += int(ch) * peso
        peso = 2 if peso == 9 else peso + 1
    resto = soma % 11
    dv = 0 if resto < 2 else 11 - resto
    return base43 + str(dv)


def _nfe(chave: str, *, dia: str = "2026-03-15", icms: str = "1.70", ipi: str = "0.00", pis: str = "0.17",
         cofins: str = "0.76", cbs: str = "", cfop: str = "5102") -> str:
    reforma = f"<IBSCBS><gCBS><vCBS>{cbs}</vCBS></gCBS></IBSCBS>" if cbs else ""
    return f"""<nfeProc><NFe><infNFe Id="NFe{chave}"><ide><mod>55</mod><serie>1</serie><nNF>1</nNF>
<dhEmi>{dia}T10:00:00-03:00</dhEmi><tpNF>1</tpNF><natOp>VENDA</natOp></ide>
<dest><CNPJ>12345678000195</CNPJ><xNome>Cliente Teste</xNome>
<enderDest><cMun>1100205</cMun><xLgr>Rua A</xLgr><nro>10</nro><xBairro>Centro</xBairro></enderDest></dest>
<det nItem="1"><prod><cProd>P1</cProd><xProd>Peca</xProd><NCM>12345678</NCM><CFOP>{cfop}</CFOP>
<uCom>UN</uCom><qCom>1.0000</qCom><vProd>10.00</vProd></prod>
<imposto><ICMS><ICMS00><orig>0</orig><CST>00</CST><vBC>{"0.00" if cbs else "10.00"}</vBC>
<pICMS>17.00</pICMS><vICMS>{icms}</vICMS></ICMS00></ICMS>
<PIS><PISAliq><CST>01</CST><vBC>10.00</vBC><pPIS>1.65</pPIS><vPIS>{pis}</vPIS></PISAliq></PIS>
<COFINS><COFINSAliq><CST>01</CST><vBC>10.00</vBC><pCOFINS>7.60</pCOFINS><vCOFINS>{cofins}</vCOFINS></COFINSAliq></COFINS>
{reforma}</imposto></det>
<total><ICMSTot><vBC>{"0.00" if cbs else "10.00"}</vBC><vICMS>{icms}</vICMS><vBCST>0.00</vBCST><vST>0.00</vST>
<vProd>10.00</vProd><vFrete>0.00</vFrete><vSeg>0.00</vSeg><vDesc>0.00</vDesc><vIPI>{ipi}</vIPI>
<vPIS>{pis}</vPIS><vCOFINS>{cofins}</vCOFINS><vOutro>0.00</vOutro><vNF>10.00</vNF></ICMSTot></total>
</infNFe></NFe></nfeProc>"""


def _preparar(env, regime="presumido", *, icms=False, contrib=False):
    env.conn.execute(
        """UPDATE core_company SET uf='RO', municipio_ibge='1100205', municipio='Porto Velho',
                  regime_tributario=%s, inscricao_estadual='ISENTO', escrituracao_perfil='A',
                  escrituracao_atividade='1', escrituracao_obrigada_icms=%s, escrituracao_obrigada_contrib=%s
            WHERE id=%s""",
        (regime, icms, contrib, env.company_id))
    env["escrituracao.contabilista"].create({
        "nome": "Contador Silva", "cpf": "12345678901", "crc": "RO-123456", "municipio_ibge": "1100205",
    })


def _emitir(env, chave: str, xml: str, dia: date):
    env["fiscal.emitido"].create({
        "documento": "nfe", "chave": chave, "ambiente": 2, "serie": 1, "numero": 1, "situacao": "autorizada",
        "xml_autorizado": xml, "data_documento": dia,
    })


def _blocos(txt: str) -> list[str]:
    ordem = []
    for ln in txt.splitlines():
        cod = ln.split("|")[1]
        bloco = "0" if cod[0] == "0" else "9" if cod[0] == "9" else cod[0]
        if not ordem or ordem[-1] != bloco:
            ordem.append(bloco)
    return ordem


def _conferir_arquivo(txt: str):
    linhas = [ln for ln in txt.splitlines()]
    assert linhas and all(ln.startswith("|") and ln.endswith("|") and ln.strip() for ln in linhas)
    assert linhas[-1].split("|")[2] == str(len(linhas))
    n9900 = [ln for ln in linhas if ln.split("|")[1] == "9900"]
    conta = next(ln for ln in n9900 if ln.split("|")[2] == "9900")
    assert conta.split("|")[3] == str(len(n9900))
    qtd9 = next(ln for ln in linhas if ln.split("|")[1] == "9990")
    assert qtd9.split("|")[2] == str(1 + len(n9900) + 1)
    txt.encode("latin-1")


CHAVE = _chave("1126031122233300018155001000000001123456780")
CHAVE_REFORMA = _chave("1126031122233300018155001000000002123456780")
CHAVE_2027 = _chave("1127021122233300018155001000000003123456780")


def test_icms_020_estrutura_e_ibs_fora(make_env):
    with make_env("A") as env:
        _preparar(env)
        env.conn.execute("UPDATE core_company SET escrituracao_incluir_ibs=true WHERE id=%s", (env.company_id,))
        _emitir(env, CHAVE, _nfe(CHAVE), date(2026, 3, 15))
        _emitir(env, CHAVE_REFORMA, _nfe(CHAVE_REFORMA, icms="0.00", pis="0.00", cofins="0.00", cbs="5.00"),
                date(2026, 3, 16))
        ger = gerar(env, tipo="icms_ipi", ini=date(2026, 3, 1), fim=date(2026, 3, 31))
        assert ger.status == "gerado" and ger.cod_ver == "020" and ger.txt
        assert digito_chave(CHAVE) == int(CHAVE[-1])
        _conferir_arquivo(ger.txt)
        assert _blocos(ger.txt) == ["0", "B", "C", "D", "E", "G", "H", "K", "1", "9"]
        assert "|B001|1|" in ger.txt and "|G001|1|" in ger.txt and "|H001|1|" in ger.txt
        assert "|K001|1|" in ger.txt and "|1001|1|" in ger.txt and "|C001|0|" in ger.txt
        assert "|0000|020|0|" in ger.txt and "1,70" in ger.txt and "0,17" in ger.txt
        assert "5,00" not in ger.txt and CHAVE_REFORMA not in ger.txt
        assert "|C170|" in ger.txt and "|C190|" in ger.txt
        assert any("não foram escritos" in a or "fora do C100" in a for a in ger.relatorio["avisos"])
        env.conn.execute("UPDATE core_company SET escrituracao_perfil='C' WHERE id=%s", (env.company_id,))
        perfil_c = gerar(env, tipo="icms_ipi", ini=date(2026, 3, 1), fim=date(2026, 3, 31))
        assert perfil_c.status == "gerado" and "|C170|" not in perfil_c.txt and "|C100|" in perfil_c.txt


def test_periodos_sem_pacote_e_regimes(make_env):
    with make_env("A") as env:
        _preparar(env)
        _emitir(env, CHAVE, _nfe(CHAVE), date(2026, 3, 15))
        velho = gerar(env, tipo="icms_ipi", ini=date(2025, 3, 1), fim=date(2025, 3, 31))
        assert velho.status == "invalido" and velho.txt is None
        assert any("019" in e for e in velho.relatorio["erros"])
        futuro = gerar(env, tipo="icms_ipi", ini=date(2027, 1, 1), fim=date(2027, 1, 31))
        assert futuro.status == "invalido" and any("2027" in e for e in futuro.relatorio["erros"])
        for regime in ("mei", "normal", "simples"):
            env.conn.execute("UPDATE core_company SET regime_tributario=%s WHERE id=%s", (regime, env.company_id))
            rec = gerar(env, tipo="icms_ipi", ini=date(2026, 3, 1), fim=date(2026, 3, 31))
            assert rec.status == "invalido" and rec.txt is None, regime
        env.conn.execute(
            "UPDATE core_company SET regime_tributario='simples', escrituracao_obrigada_icms=true WHERE id=%s",
            (env.company_id,))
        simples = gerar(env, tipo="icms_ipi", ini=date(2026, 3, 1), fim=date(2026, 3, 31))
        assert simples.status == "gerado"


def test_contribuicoes_006_e_2027(make_env):
    with make_env("A") as env:
        _preparar(env)
        _emitir(env, CHAVE, _nfe(CHAVE), date(2026, 3, 15))
        _emitir(env, CHAVE_REFORMA, _nfe(CHAVE_REFORMA, icms="0.00", pis="0.00", cofins="0.00", cbs="5.00"),
                date(2026, 3, 16))
        ger = gerar(env, tipo="contribuicoes", ini=date(2026, 3, 1), fim=date(2026, 3, 31))
        assert ger.status == "gerado" and ger.cod_ver == "006"
        _conferir_arquivo(ger.txt)
        assert _blocos(ger.txt) == ["0", "A", "C", "D", "F", "I", "M", "P", "1", "9"]
        assert "|0000|006|0|" in ger.txt and "|0110|2|||9|" in ger.txt and "|M210|51|" in ger.txt
        # Presumido: 0,65% e 3,00% da tabela de vigência sobre a base do item (o XML de teste destaca 1,65/7,60)
        assert "|M210|51|10,00|10,00|0,00|0,00|10,00|0,6500|||0,07|" in ger.txt
        assert "|M610|51|10,00|10,00|0,00|0,00|10,00|3,0000|||0,30|" in ger.txt
        assert "|M100|" not in ger.txt and "|M205|12|810902|0,07|" in ger.txt
        assert any("difere do destacado" in a for a in ger.relatorio["avisos"])
        assert "5,00" not in ger.txt and CHAVE_REFORMA not in ger.txt
        assert "|A001|1|" in ger.txt and "|F001|1|" in ger.txt and "|P001|1|" in ger.txt
        _emitir(env, CHAVE_2027, _nfe(CHAVE_2027, dia="2027-02-10"), date(2027, 2, 10))
        # A prorrogação de 24/12 mantém a apuração regular em janeiro/fevereiro.
        chave_jan = _chave("1127011122233300018155001000000004123456780")
        _emitir(env, chave_jan, _nfe(chave_jan, dia="2027-01-01"), date(2027, 1, 1))
        jan = gerar(env, tipo="contribuicoes", ini=date(2027, 1, 1), fim=date(2027, 1, 31))
        assert jan.status == "gerado" and chave_jan in jan.txt and CHAVE_2027 not in jan.txt
        novo = gerar(env, tipo="contribuicoes", ini=date(2027, 2, 1), fim=date(2027, 2, 28), finalidade="original")
        assert novo.status == "gerado" and CHAVE_2027 in novo.txt and chave_jan not in novo.txt
        for arquivo in (jan, novo):
            _conferir_arquivo(arquivo.txt)
            assert "|M210|51|10,00|10,00|0,00|0,00|10,00|0,6500|||0,07|" in arquivo.txt
            assert "|M610|51|10,00|10,00|0,00|0,00|10,00|3,0000|||0,30|" in arquivo.txt
        chave_mar = _chave("1127031122233300018155001000000005123456780")
        _emitir(env, chave_mar, _nfe(chave_mar, dia="2027-03-01"), date(2027, 3, 1))
        mar = gerar(env, tipo="contribuicoes", ini=date(2027, 3, 1), fim=date(2027, 3, 31))
        assert mar.status == "invalido" and mar.txt is None and any("01/03/2027" in e for e in mar.relatorio["erros"])
        misto = gerar(env, tipo="contribuicoes", ini=date(2027, 2, 1), fim=date(2027, 3, 31))
        assert misto.status == "invalido" and misto.txt is None and any("Separe" in e for e in misto.relatorio["erros"])
        vazio = gerar(env, tipo="contribuicoes", ini=date(2027, 4, 1), fim=date(2027, 4, 30))
        assert vazio.status == "gerado" and "|0110|2|||2|" in vazio.txt
        ret = gerar(env, tipo="contribuicoes", ini=date(2027, 4, 1), fim=date(2027, 4, 30), finalidade="retificadora")
        assert ret.status == "gerado" and ret.hash_anterior == vazio.sha256
        sem = gerar(env, tipo="contribuicoes", ini=date(2027, 5, 1), fim=date(2027, 5, 31), finalidade="retificadora")
        assert sem.status == "invalido" and any("retificadora" in e for e in sem.relatorio["erros"])


def test_ver_todas_recusa(make_env):
    with make_env("A", allowed="AB") as env:
        with pytest.raises(EscrituracaoErro, match="várias empresas"):
            gerar(env, tipo="icms_ipi", ini=date(2026, 3, 1), fim=date(2026, 3, 31))
    with make_env(None, allowed="A") as env:
        with pytest.raises(EscrituracaoErro, match="uma empresa"):
            gerar(env, tipo="icms_ipi", ini=date(2026, 3, 1), fim=date(2026, 3, 31))


def test_rls_isola_a_geracao(make_env, companies):
    with make_env("A", allowed="AB") as env:
        env.company_ids = (companies["A"],)
        _preparar(env)
        _emitir(env, CHAVE, _nfe(CHAVE), date(2026, 3, 15))
        ger = gerar(env, tipo="icms_ipi", ini=date(2026, 3, 1), fim=date(2026, 3, 31))
        assert ger.status == "gerado"
        env.conn.execute("SELECT set_config('mooduo.allowed_company_ids', %s, true)",
                         ("{" + str(companies["B"]) + "}",))
        assert env["escrituracao.geracao"].search_count(Filter.TRUE) == 0


def test_geracao_guarda_resumo_e_botao_de_baixar(make_env):
    import mooduo.web.app  # noqa: F401  (carrega o app antes das rotas)
    from mooduo.web.escrituracao_web import botoes

    with make_env("A") as env:
        _preparar(env)
        _emitir(env, CHAVE, _nfe(CHAVE), date(2026, 3, 15))
        ger = gerar(env, tipo="icms_ipi", ini=date(2026, 3, 1), fim=date(2026, 3, 31))
        assert ger.status == "gerado"
        assert (ger.resumo or "").count("\n- ") == len(ger.relatorio["avisos"])
        assert [b["label"] for b in botoes(ger)] == ["Baixar TXT"]
        ruim = gerar(env, tipo="icms_ipi", ini=date(2026, 4, 1), fim=date(2026, 4, 30), finalidade="retificadora")
        assert ruim.status == "invalido" and "Impedem o arquivo" in ruim.resumo and botoes(ruim) == []


def test_telas_do_sped_e_download_respondem():
    """O download do TXT já caiu com 'UUID is not iterable' (browse sem lista): rota e telas ficam cobertas."""
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    with TestClient(app) as c:
        c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        for url in ("/fiscal/sped", "/fiscal/sped/geracoes", "/fiscal/sped/geracoes?view=kanban",
                    "/fiscal/sped/contabilistas", "/fiscal/sped/contabilistas/novo"):
            assert c.get(url).status_code == 200, url
        assert c.get("/fiscal/sped/geracoes/novo", follow_redirects=False).status_code == 303
        assert c.get("/fiscal/sped/00000000-0000-0000-0000-000000000000/txt").status_code == 404
