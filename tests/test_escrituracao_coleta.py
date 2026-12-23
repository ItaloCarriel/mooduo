"""Coleta do mês sem teto de 5.000: filtro no banco, fuso da empresa e conciliação.

Aceite E0-a. A página interna é de 1.000; estes testes passam de 5.000 de propósito.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from mooduo.addons.mooduo_escrituracao.coleta import _conciliar, coletar
from mooduo.addons.mooduo_escrituracao.servico import gerar
from mooduo.addons.mooduo_settings.models import set_values
from mooduo.orm import Filter

from tests.test_escrituracao import CHAVE, _chave, _conferir_arquivo, _emitir, _nfe, _preparar

MARCO = date(2026, 3, 15)
JANEIRO = date(2026, 1, 15)
ANTIGO = datetime(2020, 1, 1, tzinfo=timezone.utc)
RECENTE = datetime(2026, 3, 20, tzinfo=timezone.utc)
MANAUS = ZoneInfo("America/Manaus")


def _chave_n(n: int) -> str:
    return f"{n:044d}"


def _xml(chave: str, dia: str, valor: str = "1.00", hora: str = "10:00:00-04:00",
         modelo: str = "65", serie: str = "1") -> str:
    return (
        f'<nfeProc><NFe><infNFe Id="NFe{chave}"><ide><mod>{modelo}</mod><serie>{serie}</serie>'
        f"<nNF>1</nNF><dhEmi>{dia}T{hora}</dhEmi><tpNF>1</tpNF></ide>"
        f"<total><ICMSTot><vNF>{valor}</vNF></ICMSTot></total></infNFe></NFe></nfeProc>"
    )


def _lotes(env, modelo: str, linhas: list[dict], tamanho: int = 400) -> None:
    for i in range(0, len(linhas), tamanho):
        env[modelo].create_batch(linhas[i:i + tamanho])


def _soma(docs, situacao: str | None = "autorizada") -> Decimal:
    escolhidos = docs if situacao is None else [d for d in docs if d.situacao == situacao]
    return sum((d.vl_doc for d in escolhidos), Decimal("0"))


def test_divergencia_de_conciliacao_e_erro_nao_aviso():
    vazio_a, vazio_e = _conciliar("entradas", {}, {})
    assert vazio_e == [] and vazio_a == ["Conciliação entradas: nenhum documento no período."]
    ok_a, ok_e = _conciliar(
        "saídas",
        {("65", "1", "autorizada"): (2, Decimal("20"))},
        {("65", "1", "autorizada"): (2, Decimal("20.00"))},
    )
    assert ok_e == [] and ok_a and ok_a[0].startswith("Conciliação saídas:") and "2 documentos" in ok_a[0]
    ruim_a, ruim_e = _conciliar(
        "saídas",
        {("65", "1", "autorizada"): (1, Decimal("10"))},
        {("65", "1", "autorizada"): (2, Decimal("20"))},
    )
    assert ruim_a == [] and len(ruim_e) == 1 and ruim_e[0].startswith("Conciliação saídas divergente:")


def test_mes_com_mais_de_5000_e_mes_antigo_e_data_nula(make_env, companies):
    """5.001 NFC-e no mês, um mês antigo com a base maior que 5.000, e data nula além desse lote."""
    with make_env("A", allowed="AB") as env:
        linhas = []
        for n in range(1, 4001):
            chave = _chave_n(n)
            linhas.append({
                "documento": "nfce", "chave": chave, "ambiente": 2, "serie": 1, "modelo": 65,
                "numero": n, "situacao": "autorizada", "criado_em": RECENTE,
                "xml_autorizado": _xml(chave, "2026-03-15", serie="1"),
            })
        for n in range(4001, 5002):
            chave = _chave_n(n)
            linhas.append({
                "documento": "nfce", "chave": chave, "ambiente": 2, "serie": 2, "modelo": 65,
                "numero": n, "situacao": "autorizada", "criado_em": RECENTE,
                "xml_autorizado": _xml(chave, "2026-03-15", serie="2"),
            })
        jan = []
        for n in range(2):
            chave = _chave_n(6000 + n)
            jan.append(chave)
            linhas.append({
                "documento": "nfce", "chave": chave, "ambiente": 2, "serie": 1, "modelo": 65,
                "numero": n + 1, "situacao": "autorizada", "criado_em": ANTIGO,
                "xml_autorizado": _xml(chave, "2026-01-15", "2.50"),
            })
        sem_data = _chave_n(7000)
        linhas.append({
            "documento": "nfce", "chave": sem_data, "ambiente": 2, "serie": 1, "modelo": 65,
            "numero": 9, "situacao": "autorizada", "criado_em": datetime(2026, 3, 21, tzinfo=timezone.utc),
            "xml_autorizado": "<x/>",
        })
        _lotes(env, "fiscal.emitido", linhas)
        outra = _chave_n(8000)
        env["fiscal.emitido"].create({
            "company_id": companies["B"], "documento": "nfce", "chave": outra, "ambiente": 2,
            "serie": 1, "modelo": 65, "numero": 1, "situacao": "autorizada", "criado_em": RECENTE,
            "data_documento": MARCO, "xml_autorizado": _xml(outra, "2026-03-15"),
        })

        docs, avisos, erros = coletar(env, date(2026, 3, 1), date(2026, 3, 31))
        chaves = {d.chave for d in docs}
        assert len(docs) == 5001
        assert _soma(docs) == Decimal("5001.00")
        assert outra not in chaves and sem_data not in chaves
        assert sum(1 for d in docs if d.serie == "1") == 4000
        assert sum(1 for d in docs if d.serie == "2") == 1001
        assert any("série 1" in a and "4000 documentos, soma 4000,00" in a for a in avisos)
        assert any("série 2" in a and "1001 documentos, soma 1001,00" in a for a in avisos)
        assert any(sem_data in e and "sem data" in e for e in erros)
        assert not any("divergente" in e for e in erros)

        antigos, avisos_jan, erros_jan = coletar(env, date(2026, 1, 1), date(2026, 1, 31))
        assert {d.chave for d in antigos} == set(jan)
        assert _soma(antigos) == Decimal("5.00")
        assert any("2 documentos, soma 5,00" in a for a in avisos_jan)
        assert not any("divergente" in e for e in erros_jan)
        assert not any(sem_data in e for e in erros_jan)


def test_xml_ilegivel_diverge_do_banco(make_env):
    with make_env("A") as env:
        chave = _chave_n(42)
        env["fiscal.emitido"].create({
            "documento": "nfce", "chave": chave, "ambiente": 2, "serie": 1, "modelo": 65,
            "situacao": "autorizada", "data_documento": date(2026, 4, 2), "xml_autorizado": "<x/>",
        })
        docs, _avisos, erros = coletar(env, date(2026, 4, 1), date(2026, 4, 30))
        assert docs == []
        assert any(chave in e for e in erros)
        assert any("divergente" in e for e in erros)


def test_fuso_da_empresa_na_virada_e_multiempresa(make_env, companies):
    """23:30 entra no mês; 00:30 do dia seguinte não. O mesmo instante muda de mês se o fuso mudar."""
    with make_env("A", allowed="AB") as env:
        set_values(env, {"geral.fuso": "America/Manaus"})
        # 31/01 23:30 em Manaus (UTC−4) e 01/02 00:30 em Manaus.
        dentro = datetime(2026, 2, 1, 3, 30, tzinfo=timezone.utc)
        fora = datetime(2026, 2, 1, 4, 30, tzinfo=timezone.utc)
        abertura = datetime(2026, 1, 1, 4, 30, tzinfo=timezone.utc)   # 01/01 00:30 Manaus
        vespera = datetime(2026, 1, 1, 3, 30, tzinfo=timezone.utc)    # 31/12 23:30 Manaus
        notas = {}
        dfes = {}
        xml_dia = {
            "dentro": ("2026-01-31", "23:30:00-04:00"),
            "fora": ("2026-02-01", "00:30:00-04:00"),
            "abertura": ("2026-01-01", "00:30:00-04:00"),
            "vespera": ("2025-12-31", "23:30:00-04:00"),
        }
        for i, (nome, quando) in enumerate((
            ("dentro", dentro), ("fora", fora), ("abertura", abertura), ("vespera", vespera),
        )):
            chave = _chave_n(9000 + i)
            chave_dfe = _chave_n(9100 + i)
            notas[nome] = chave
            dfes[nome] = chave_dfe
            dia, hora = xml_dia[nome]
            env["entrada.nota"].create({
                "chave": chave, "serie": "3", "estado": "confirmada", "emissao": quando,
                "xml": _xml(chave, dia, "3.00", hora=hora, modelo="55", serie="3"),
            })
            env["dfe.documento"].create({
                "servico": "nfe", "nsu": f"{i + 1:015d}", "tipo": "nfe", "chave": chave_dfe,
                "serie": "3", "situacao": "Autorizada", "sha256": "ab" * 32, "data_documento": quando,
                "xml": _xml(chave_dfe, dia, "3.00", hora=hora, modelo="55", serie="3"),
            })
        # Fornecedor em UTC−3 emite 01/02 00:30: em Manaus ainda é 31/01 23:30, mas o dia do XML é 01/02.
        sp = _chave_n(9400)
        sp_quando = datetime(2026, 2, 1, 3, 30, tzinfo=timezone.utc)
        env["entrada.nota"].create({
            "chave": sp, "serie": "3", "estado": "confirmada", "emissao": sp_quando,
            "xml": _xml(sp, "2026-02-01", "3.00", hora="00:30:00-03:00", modelo="55", serie="3"),
        })
        env["dfe.documento"].create({
            "servico": "nfe", "nsu": "000000000000099", "tipo": "nfe", "chave": _chave_n(9401),
            "serie": "3", "situacao": "Autorizada", "sha256": "ab" * 32, "data_documento": sp_quando,
            "xml": _xml(_chave_n(9401), "2026-02-01", "3.00", hora="00:30:00-03:00", modelo="55", serie="3"),
        })
        # Emitido: a data civil sai do dhEmi (já no offset da empresa), não do relógio UTC.
        borda_dentro = _chave_n(9201)
        borda_fora = _chave_n(9202)
        env["fiscal.emitido"].create({
            "documento": "nfce", "chave": borda_dentro, "ambiente": 2, "serie": 4, "modelo": 65,
            "situacao": "autorizada",
            "xml_autorizado": _xml(borda_dentro, "2026-01-31", hora="23:30:00-04:00", serie="4"),
        })
        env["fiscal.emitido"].create({
            "documento": "nfce", "chave": borda_fora, "ambiente": 2, "serie": 4, "modelo": 65,
            "situacao": "autorizada",
            "xml_autorizado": _xml(borda_fora, "2026-02-01", hora="00:30:00-04:00", serie="4"),
        })
        da_outra = _chave_n(9300)
        env["entrada.nota"].create({
            "company_id": companies["B"], "chave": da_outra, "serie": "3", "estado": "confirmada",
            "emissao": datetime(2026, 1, 15, 15, tzinfo=MANAUS),
            "xml": _xml(da_outra, "2026-01-15", "9.00", modelo="55", serie="3"),
        })
        rascunho = _chave_n(9301)
        env["entrada.nota"].create({
            "chave": rascunho, "serie": "3", "estado": "rascunho",
            "emissao": datetime(2026, 1, 15, 15, tzinfo=MANAUS),
            "xml": _xml(rascunho, "2026-01-15", "8.00", modelo="55", serie="3"),
        })

        docs, avisos, erros = coletar(env, date(2026, 1, 1), date(2026, 1, 31))
        assert not any("divergente" in e for e in erros)
        chaves = {d.chave for d in docs}
        assert notas["dentro"] in chaves and notas["abertura"] in chaves
        assert notas["fora"] not in chaves and notas["vespera"] not in chaves
        assert dfes["dentro"] in chaves and dfes["abertura"] in chaves
        assert dfes["fora"] not in chaves and dfes["vespera"] not in chaves
        assert borda_dentro in chaves and borda_fora not in chaves
        assert da_outra not in chaves and rascunho not in chaves
        assert sp not in chaves and _chave_n(9401) not in chaves
        assert any("situação confirmada" in a and "série 3" in a for a in avisos)
        assert any("sem data de entrada" in a for a in avisos)

        fev, _avisos_fev, erros_fev = coletar(env, date(2026, 2, 1), date(2026, 2, 28))
        assert not any("divergente" in e for e in erros_fev)
        assert sp in {d.chave for d in fev} and _chave_n(9401) in {d.chave for d in fev}
        entrada_sp = next(d for d in fev if d.chave == sp)
        assert entrada_sp.data == date(2026, 2, 1) and entrada_sp.entrada == date(2026, 2, 1)


def test_entradas_acima_de_5000(make_env, companies):
    with make_env("A", allowed="AB") as env:
        quando = datetime(2026, 3, 15, 15, tzinfo=MANAUS)
        linhas = []
        for n in range(1, 4001):
            chave = _chave_n(10000 + n)
            linhas.append({
                "chave": chave, "serie": "1", "estado": "confirmada", "emissao": quando, "numero": str(n),
                "xml": _xml(chave, "2026-03-15", modelo="55", serie="1"),
            })
        for n in range(4001, 5002):
            chave = _chave_n(10000 + n)
            linhas.append({
                "chave": chave, "serie": "2", "estado": "confirmada", "emissao": quando, "numero": str(n),
                "xml": _xml(chave, "2026-03-15", modelo="55", serie="2"),
            })
        _lotes(env, "entrada.nota", linhas)
        rascunho = _chave_n(16000)
        env["entrada.nota"].create({
            "chave": rascunho, "serie": "1", "estado": "rascunho", "emissao": quando,
            "xml": _xml(rascunho, "2026-03-15", "4.00", modelo="55"),
        })
        outra = _chave_n(16001)
        env["entrada.nota"].create({
            "company_id": companies["B"], "chave": outra, "serie": "1", "estado": "confirmada",
            "emissao": quando, "xml": _xml(outra, "2026-03-15", modelo="55"),
        })
        docs, avisos, erros = coletar(env, date(2026, 3, 1), date(2026, 3, 31))
        entradas = [d for d in docs if d.ind_emit == "1"]
        assert len(entradas) == 5001
        assert _soma(entradas) == Decimal("5001.00")
        assert rascunho not in {d.chave for d in docs} and outra not in {d.chave for d in docs}
        assert any("entradas:" in a and "série 1" in a and "4000 documentos, soma 4000,00" in a for a in avisos)
        assert any("entradas:" in a and "série 2" in a and "1001 documentos, soma 1001,00" in a for a in avisos)
        assert not any("divergente" in e for e in erros)


def test_dfe_acima_de_5000(make_env, companies):
    with make_env("A", allowed="AB") as env:
        quando = datetime(2026, 3, 15, 15, tzinfo=MANAUS)
        linhas = []
        for n in range(1, 5002):
            chave = _chave_n(20000 + n)
            serie = "1" if n <= 4000 else "2"
            linhas.append({
                "servico": "nfe", "nsu": f"{n:015d}", "tipo": "nfe", "chave": chave, "serie": serie,
                "situacao": "autorizada", "sha256": "cd" * 32, "data_documento": quando,
                "xml": _xml(chave, "2026-03-15", modelo="55", serie=serie),
            })
        _lotes(env, "dfe.documento", linhas)
        resumo = _chave_n(26000)
        env["dfe.documento"].create({
            "servico": "nfe", "nsu": f"{6000:015d}", "tipo": "resumo_nfe", "chave": resumo,
            "serie": "1", "situacao": "autorizada", "sha256": "ef" * 32, "data_documento": quando,
            "xml": "<resNFe><chNFe>" + resumo + "</chNFe></resNFe>",
        })
        outra = _chave_n(26001)
        env["dfe.documento"].create({
            "company_id": companies["B"], "servico": "nfe", "nsu": f"{1:015d}", "tipo": "nfe",
            "chave": outra, "serie": "1", "situacao": "autorizada", "sha256": "00" * 32,
            "data_documento": quando, "xml": _xml(outra, "2026-03-15", modelo="55"),
        })
        docs, avisos, erros = coletar(env, date(2026, 3, 1), date(2026, 3, 31))
        recebidos = [d for d in docs if d.ind_emit == "1"]
        assert len(recebidos) == 5001
        assert _soma(recebidos) == Decimal("5001.00")
        assert resumo not in {d.chave for d in docs} and outra not in {d.chave for d in docs}
        assert any("DF-e:" in a and "4000 documentos, soma 4000,00" in a for a in avisos)
        assert any("DF-e:" in a and "1001 documentos, soma 1001,00" in a for a in avisos)
        assert not any("divergente" in e for e in erros)


def test_cancelada_denegada_fora_da_soma_e_contingencia_uma_vez(make_env):
    with make_env("A") as env:
        origem = "11111111-1111-1111-1111-111111111111"
        normal = _chave_n(30001)
        gemea = _chave_n(30002)
        so_contingencia = _chave_n(30003)
        cancelada = _chave_n(30004)
        denegada = _chave_n(30005)
        base = {
            "documento": "nfce", "ambiente": 2, "serie": 7, "modelo": 65, "numero": 1,
            "data_documento": MARCO, "origem_modelo": "venda.pedido", "origem_id": origem,
        }
        env["fiscal.emitido"].create({
            **base, "chave": normal, "situacao": "autorizada", "tp_emis": 1,
            "xml_autorizado": _xml(normal, "2026-03-15", "10.00", serie="7"),
        })
        env["fiscal.emitido"].create({
            **base, "chave": gemea, "situacao": "autorizada", "tp_emis": 9, "numero": 2,
            "xml_autorizado": _xml(gemea, "2026-03-15", "15.00", serie="7"),
        })
        env["fiscal.emitido"].create({
            **base, "chave": so_contingencia, "situacao": "contingencia", "tp_emis": 9, "numero": 3,
            "xml_autorizado": _xml(so_contingencia, "2026-03-15", "7.00", serie="7"),
        })
        env["fiscal.emitido"].create({
            **base, "chave": cancelada, "situacao": "cancelada", "tp_emis": 1, "numero": 4,
            "origem_id": "22222222-2222-2222-2222-222222222222",
            "xml_autorizado": _xml(cancelada, "2026-03-15", "77.77", serie="7"),
        })
        env["fiscal.emitido"].create({
            **base, "chave": denegada, "situacao": "denegada", "tp_emis": 1, "numero": 5,
            "origem_id": "33333333-3333-3333-3333-333333333333",
            "xml_autorizado": _xml(denegada, "2026-03-15", "66.66", serie="7"),
        })
        # As duas autorizadas com tpEmis 1, ligadas pela fila: conta só a normal.
        pela_fila_cont = _chave_n(30006)
        pela_fila_normal = _chave_n(30007)
        cont = env["fiscal.emitido"].create({
            "documento": "nfce", "chave": pela_fila_cont, "ambiente": 2, "serie": 8, "modelo": 65,
            "numero": 1, "situacao": "autorizada", "tp_emis": 1, "data_documento": MARCO,
            "xml_autorizado": _xml(pela_fila_cont, "2026-03-15", "8.00", serie="8"),
        })
        env["fiscal.emitido"].create({
            "documento": "nfce", "chave": pela_fila_normal, "ambiente": 2, "serie": 8, "modelo": 65,
            "numero": 2, "situacao": "autorizada", "tp_emis": 1, "data_documento": MARCO,
            "xml_autorizado": _xml(pela_fila_normal, "2026-03-15", "4.00", serie="8"),
        })
        normal_rec = env["fiscal.emitido"].search(Filter.eq("chave", pela_fila_normal), limit=1)
        env["fiscal.fila_nfce"].create({
            "emitido_id": cont.id, "normal_emitido_id": normal_rec.id, "chave": pela_fila_cont,
            "dh_emi": datetime(2026, 3, 15, 12, tzinfo=MANAUS), "estado": "contingencia",
        })

        docs, avisos, erros = coletar(env, date(2026, 3, 1), date(2026, 3, 31))
        chaves = {d.chave for d in docs}
        assert normal in chaves and cancelada in chaves and pela_fila_normal in chaves
        assert denegada not in chaves
        assert gemea not in chaves and so_contingencia not in chaves and pela_fila_cont not in chaves
        assert _soma(docs) == Decimal("14.00")  # 10 da normal + 4 da normal ligada pela fila
        situacoes = {d.chave: d.situacao for d in docs}
        assert situacoes[cancelada] == "cancelada"
        assert any(gemea in a and "15,00" in a and "Pendência fiscal" in a for a in avisos)
        assert any(denegada in a and "não é escriturado" in a for a in avisos)
        assert not any("divergente" in e for e in erros)
        serie7 = [a for a in avisos if "série 7" in a and "autorizada" in a]
        assert serie7 and "2 documentos, soma 25,00" in serie7[0]

        # Normal no mês seguinte: a contingência de março não volta a contar.
        tarde = _chave_n(30008)
        gemea_marco = _chave_n(30009)
        origem_m = "44444444-4444-4444-4444-444444444444"
        env["fiscal.emitido"].create({
            "documento": "nfce", "chave": gemea_marco, "ambiente": 2, "serie": 9, "modelo": 65,
            "numero": 1, "situacao": "autorizada", "tp_emis": 9, "data_documento": date(2026, 3, 31),
            "origem_modelo": "venda.pedido", "origem_id": origem_m,
            "xml_autorizado": _xml(gemea_marco, "2026-03-31", "11.00", serie="9"),
        })
        env["fiscal.emitido"].create({
            "documento": "nfce", "chave": tarde, "ambiente": 2, "serie": 9, "modelo": 65,
            "numero": 2, "situacao": "autorizada", "tp_emis": 1, "data_documento": date(2026, 4, 2),
            "origem_modelo": "venda.pedido", "origem_id": origem_m,
            "xml_autorizado": _xml(tarde, "2026-04-02", "11.00", serie="9"),
        })
        marco, avisos_m, erros_m = coletar(env, date(2026, 3, 1), date(2026, 3, 31))
        assert gemea_marco not in {d.chave for d in marco}
        assert any(gemea_marco in a and "Pendência fiscal" in a for a in avisos_m)
        assert not any("divergente" in e for e in erros_m)


def test_golden_sped_base_pequena_e_cancelada_listada(make_env):
    """Base pequena: o TXT segue o de uma NF-e autorizada. Cancelada e denegada aparecem e não somam."""
    with make_env("A") as env:
        _preparar(env)
        _emitir(env, CHAVE, _nfe(CHAVE), date(2026, 3, 15))
        ger = gerar(env, tipo="icms_ipi", ini=date(2026, 3, 1), fim=date(2026, 3, 31))
        assert ger.status == "gerado" and ger.txt
        # SHA-256 do TXT da mesma base gerado na main (5ff21c58), antes desta correção.
        assert ger.sha256 == "49d28ede1eec9b3686cbde7eb8917344ca21b7518672dbd2fb8ecfa3d73f9037"
        _conferir_arquivo(ger.txt)
        c100 = [ln for ln in ger.txt.splitlines() if ln.startswith("|C100|")]
        assert len(c100) == 1 and CHAVE in c100[0] and "|55|00|" in c100[0]
        assert "10,00" in ger.txt and "1,70" in ger.txt
        outra = gerar(env, tipo="icms_ipi", ini=date(2026, 3, 1), fim=date(2026, 3, 31))
        assert outra.txt == ger.txt

        can = _chave("1126031122233300018155001000000077123456780")
        den = _chave("1126031122233300018155001000000066123456780")
        xml_can = _nfe(can).replace("<vNF>10.00</vNF>", "<vNF>77.77</vNF>")
        xml_den = _nfe(den).replace("<vNF>10.00</vNF>", "<vNF>66.66</vNF>")
        env["fiscal.emitido"].create({
            "documento": "nfe", "chave": can, "ambiente": 2, "serie": 1, "numero": 77,
            "situacao": "cancelada", "modelo": 55, "data_documento": date(2026, 3, 18),
            "xml_autorizado": xml_can,
        })
        env["fiscal.emitido"].create({
            "documento": "nfe", "chave": den, "ambiente": 2, "serie": 1, "numero": 66,
            "situacao": "denegada", "modelo": 55, "data_documento": date(2026, 3, 19),
            "xml_autorizado": xml_den,
        })
        com = gerar(env, tipo="icms_ipi", ini=date(2026, 3, 1), fim=date(2026, 3, 31))
        assert com.status == "gerado" and com.txt
        assert can in com.txt and den not in com.txt
        assert "|55|02|" in com.txt and "|55|04|" not in com.txt
        assert "77,77" not in com.txt and "66,66" not in com.txt
        assert "10,00" in com.txt
        contrib = gerar(env, tipo="contribuicoes", ini=date(2026, 3, 1), fim=date(2026, 3, 31))
        assert den not in (contrib.txt or "") and "|04|" not in (contrib.txt or "")


def test_sem_empresa_recusa_e_filial_nao_usa_a_sessao(make_env, companies):
    with make_env(None, allowed="A") as env:
        try:
            coletar(env, date(2026, 3, 1), date(2026, 3, 31))
            raise AssertionError("coleta sem empresa tinha de recusar")
        except Exception as exc:
            assert "empresa" in str(exc).lower()
    chave_b = _chave_n(41001)
    with make_env("A", allowed="AB") as env:
        env["fiscal.emitido"].create({
            "company_id": companies["B"], "documento": "nfce", "chave": chave_b, "ambiente": 2,
            "serie": 1, "modelo": 65, "situacao": "autorizada", "data_documento": MARCO,
            "xml_autorizado": _xml(chave_b, "2026-03-15"),
        })
        docs_a, _a, _e = coletar(env, date(2026, 3, 1), date(2026, 3, 31))
        assert chave_b not in {d.chave for d in docs_a}
        docs_b, _a, erros_b = coletar(env.with_company(companies["B"]), date(2026, 3, 1), date(2026, 3, 31))
        assert chave_b in {d.chave for d in docs_b}
        assert not any("divergente" in e for e in erros_b)


def test_entrada_estornada_sai_e_devolucao_mantem_a_entrada(make_env):
    with make_env("A") as env:
        quando = datetime(2026, 3, 10, 12, tzinfo=MANAUS)
        viva = _chave_n(42001)
        morta = _chave_n(42002)
        env["entrada.nota"].create({
            "chave": viva, "serie": "1", "estado": "confirmada", "emissao": quando, "confirmado_em": quando,
            "xml": _xml(viva, "2026-03-08", "20.00", modelo="55"),
        })
        env["entrada.nota"].create({
            "chave": morta, "serie": "1", "estado": "estornada", "emissao": quando, "confirmado_em": quando,
            "xml": _xml(morta, "2026-03-08", "9.00", modelo="55"),
        })
        # Devolução ao fornecedor é saída própria; a entrada confirmada continua.
        dev = _chave_n(42003)
        env["fiscal.emitido"].create({
            "documento": "nfe", "chave": dev, "ambiente": 2, "serie": 1, "modelo": 55,
            "situacao": "autorizada", "data_documento": date(2026, 3, 12),
            "xml_autorizado": _xml(dev, "2026-03-12", "5.00", modelo="55"),
        })
        docs, _avisos, erros = coletar(env, date(2026, 3, 1), date(2026, 3, 31))
        chaves = {d.chave for d in docs}
        assert viva in chaves and dev in chaves and morta not in chaves
        entrada = next(d for d in docs if d.chave == viva)
        assert entrada.data == date(2026, 3, 8) and entrada.entrada == date(2026, 3, 10)
        assert not any("divergente" in e for e in erros)


def test_dfe_cancelada_e_denegada(make_env):
    with make_env("A") as env:
        quando = datetime(2026, 3, 15, 12, tzinfo=MANAUS)
        can = _chave_n(43001)
        den = _chave_n(43002)
        env["dfe.documento"].create({
            "servico": "nfe", "nsu": "000000000000011", "tipo": "nfe", "chave": can, "serie": "1",
            "situacao": "Cancelada", "sha256": "11" * 32, "data_documento": quando,
            "xml": _xml(can, "2026-03-15", "6.00", modelo="55"),
        })
        env["dfe.documento"].create({
            "servico": "nfe", "nsu": "000000000000012", "tipo": "nfe", "chave": den, "serie": "1",
            "situacao": "Denegada", "sha256": "22" * 32, "data_documento": quando,
            "xml": _xml(den, "2026-03-15", "7.00", modelo="55"),
        })
        docs, avisos, erros = coletar(env, date(2026, 3, 1), date(2026, 3, 31))
        por = {d.chave: d for d in docs}
        assert por[can].situacao == "cancelada"
        assert den not in por
        assert any(den in a and "não é escriturado" in a for a in avisos)
        assert not any("divergente" in e for e in erros)


def test_coleta_erro_vira_geracao_invalida(make_env, monkeypatch):
    from mooduo.addons.mooduo_escrituracao import servico
    from mooduo.addons.mooduo_escrituracao.coleta import ColetaErro

    def _quebra(*_a, **_k):
        raise ColetaErro("A paginação da coleta repetiu um registro. A leitura parou com erro, sem cortar o mês.")

    monkeypatch.setattr(servico, "coletar", _quebra)
    with make_env("A") as env:
        _preparar(env)
        ger = gerar(env, tipo="icms_ipi", ini=date(2026, 3, 1), fim=date(2026, 3, 31))
        assert ger.status == "invalido"
        assert "Geração inválida" in (ger.resumo or "")
        assert "paginação" in (ger.resumo or "")


def test_tela_nao_da_500_quando_a_coleta_falha(monkeypatch):
    from fastapi.testclient import TestClient

    from mooduo.addons.mooduo_escrituracao.coleta import ColetaErro
    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web.app import app
    import mooduo.web.escrituracao_web as tela

    def _quebra(*_a, **_k):
        raise ColetaErro("A paginação da coleta repetiu um registro. A leitura parou com erro, sem cortar o mês.")

    monkeypatch.setattr(tela, "gerar", _quebra)
    with TestClient(app) as client:
        client.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        resp = client.post(
            "/fiscal/sped",
            data={"tipo": "icms_ipi", "competencia": "2026-03", "finalidade": "original"},
            follow_redirects=False,
        )
        assert resp.status_code == 303
        pagina = client.get("/fiscal/sped")
        assert pagina.status_code == 200
        assert "Geração inválida" in pagina.text and "paginação" in pagina.text
