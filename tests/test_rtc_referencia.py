"""Contrato puro da referência CST/cClassTrib SVRS, sem dependência da planilha."""
from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

P = Path(__file__).resolve().parents[1] / "scripts/rtc_referencia.py"
SPEC = importlib.util.spec_from_file_location("rtc_referencia", P)
R = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(R)


def _classes(**overrides):
    r = dict.fromkeys(R.CAB_CLASSES)
    r.update({
        "CST-IBS/CBS": "000", "Descrição CST-IBS/CBS": "Tributação integral", "cClassTrib": "000001",
        "Nome cClassTrib": "Integral", "Descrição cClassTrib": "Hipótese específica",
        "Tipo de Alíquota": "Padrão", "pRedIBS": 0, "pRedCBS": 0, "tpRBSN": 1, "tpDoacao": 2,
        "dIniVig": date(2026, 1, 1), "DataAtualização": date(2026, 12, 1), "Link": "https://planalto.gov.br/",
        **dict.fromkeys(R.CAB_CLASSES[12:19] + R.CAB_CLASSES[24:41], 0), "indNFe": 1,
    })
    r.update(overrides)
    return [R.CAB_CLASSES, tuple(r[k] for k in R.CAB_CLASSES)]


def _cst():
    return [R.CAB_CST, ("000", "Tributação integral", 1, 0, 0, 0, 0, 0, 0, 0)]


def _cbs(n=0.104):
    return [("Contribuição Sobre Bens e Serviços - CBS", None, None, None),
            R.CAB_CBS, (2026, 0.009, "art. 346 LC 214", None), (2027, n, "Res. 61/2026", date(2026, 12, 15))]


def _tabelas(**overrides):
    t = R.interpretar_classes(_classes(**overrides), _cst(), minimo_classes=1, minimo_cst=1)
    t["cbs_documental"] = R.interpretar_cbs(_cbs())
    return t


def _piloto(aliq=10.4, db="2026-12-24"):
    return {"versao": {"versaoApp": "x", "versaoDb": "y", "dataVersaoDb": db},
            "aliquota": {"aliquotaPropria": aliq},
            "elegibilidade": {"cClassTrib": "000001", "ncm": "01012100",
                              "dataOcorrenciaFatoGerador": "2027-01-01", "valido": True}}


def _conferir(t=None, p=None, **overrides):
    vals = dict(ncm="01012100", cst="000", classe="000001", dia=date(2027, 1, 1), modelo=55,
                regime="real", uf_origem="RO", uf_destino="RO", operacao="venda_interna")
    vals.update(overrides)
    return R.conferir_candidato(t or _tabelas(), **vals, piloto=p or _piloto())


class TestRTCReferencia(unittest.TestCase):
    def test_preserva_vigencia_ato_flag_e_reducoes_independentes(self):
        t = _tabelas(pRedIBS=60, pRedCBS=100)
        c = t["classes"]["000001"]
        self.assertEqual(c["reducao_ibs_pct"], "60")
        self.assertEqual(c["reducao_cbs_pct"], "100")
        self.assertEqual(c["vigencia_inicio"], "2026-01-01")
        self.assertEqual(c["indicadores"]["indNFe"], 1)
        self.assertEqual(t["cbs_documental"]["2027"]["aliquota_documental_pct"], "10.4")

    def test_legenda_real_da_planilha_cst_nao_e_registro(self):
        rodape = [(None, d, *([None] * 8)) for d in ("Legenda:", "0 = Não é permitido", "1 = Exige")]
        cst = _cst() + rodape
        self.assertEqual(len(R.interpretar_classes(_classes(), cst, minimo_classes=1, minimo_cst=1)["csts"]), 1)
        with self.assertRaises(ValueError):
            R.interpretar_classes(_classes(), cst + [_cst()[1]], minimo_classes=1, minimo_cst=1)
        with self.assertRaises(ValueError):
            R.interpretar_classes(_classes(), _cst() + rodape[:1], minimo_classes=1, minimo_cst=1)

    def test_rejeita_dados_fora_do_contrato(self):
        for classes in (_classes(cClassTrib="200001"), _classes(indNFe=2),
                        _classes(dFimVig=date(2025, 1, 1)), [R.CAB_CLASSES[:-1]],
                        _classes(pRedIBS=float("nan"))):
            with self.assertRaises(ValueError):
                R.interpretar_classes(classes, _cst(), minimo_classes=1, minimo_cst=1)
        with self.assertRaises(ValueError):
            R.interpretar_classes(_classes(), _cst())
        with self.assertRaises(ValueError):
            R.interpretar_cbs(_cbs(0.112))

    def test_candidato_nao_autoriza_classificar_nem_aplicar(self):
        x = _conferir()
        self.assertTrue(x["compatibilidade_tecnica"])
        self.assertTrue(x["exige_validacao_legal"])
        self.assertFalse(x["aplicar_automaticamente"])

    def test_piloto_desatualizado_nunca_libera_par(self):
        x = _conferir(p=_piloto(11.2, "2026-11-26"))
        self.assertFalse(x["compatibilidade_tecnica"])
        self.assertIn("aliquota_piloto_divergente_da_oficial", x["motivos"])
        self.assertIn("piloto_anterior_ao_comunicado_transicao", x["motivos"])

    def test_nova_resposta_referencia_sem_aliquota_propria(self):
        p = _piloto(db="2026-12-31")
        p["versao"].update(versaoDb="V0078", versaoApp="1.8.0-316e3018")
        p["aliquota"] = {"aliquotaReferencia": 10.4}
        x = _conferir(p=p)
        self.assertTrue(x["compatibilidade_tecnica"])
        self.assertEqual(x["fonte_aliquota_piloto"], "referencia")
        self.assertTrue(x["exige_validacao_legal"])
        self.assertFalse(x["aplicar_automaticamente"])

    def test_referencia_piloto_para_dezembro_2026_diverge(self):
        p = _piloto(db="2026-12-31")
        p["aliquota"] = {"aliquotaReferencia": 10.4}
        p["elegibilidade"]["dataOcorrenciaFatoGerador"] = "2026-12-31"
        x = _conferir(p=p, dia=date(2026, 12, 31))
        self.assertFalse(x["compatibilidade_tecnica"])
        self.assertIn("aliquota_piloto_divergente_da_oficial", x["motivos"])

    def test_alias_referencia_nao_permite_contrato_ambiguo_ou_desatualizado(self):
        for a, db in (
            ({"aliquotaReferencia": 10.4}, "2026-12-24"),
            ({"aliquotaReferencia": 10.4, "aliquotaPropria": 11.2}, "2026-12-31"),
            ({"aliquotaReferencia": 10.4, "aliquotaPropria": 0, "formaAplicacao": "ACRESCIMO"}, "2026-12-31"),
            ({"aliquotaReferencia": True}, "2026-12-31"),
            ({"aliquotaReferencia": float("nan")}, "2026-12-31"),
            ({"aliquotaReferencia": "10.4"}, "2026-12-31"),
        ):
            p = _piloto(db=db)
            p["aliquota"] = a
            x = _conferir(p=p)
            self.assertFalse(x["compatibilidade_tecnica"])
            self.assertIn("fonte_piloto_invalida", x["motivos"])
            self.assertFalse(x["aplicar_automaticamente"])

    def test_duas_aliquotas_coincidentes_sem_composicao(self):
        p = _piloto(db="2026-12-31")
        p["aliquota"] = {"aliquotaReferencia": 10.4, "aliquotaPropria": 10.4}
        x = _conferir(p=p)
        self.assertTrue(x["compatibilidade_tecnica"])
        self.assertEqual(x["fonte_aliquota_piloto"], "referencia_e_propria_coincidentes")

    def test_consulta_verifica_versao_antes_e_depois(self):
        p = _piloto(db="2026-12-31")
        itens = [p["versao"], p["elegibilidade"], p["aliquota"], p["versao"]]
        with patch.object(R, "baixar", side_effect=[json.dumps(v).encode() for v in itens]) as mock:
            self.assertEqual(R.consultar_piloto("01012100", "000001", date(2027, 1, 1)), p)
            self.assertEqual(mock.call_count, 4)
        itens[-1] = {**p["versao"], "versaoDb": "outro"}
        with patch.object(R, "baixar", side_effect=[json.dumps(v).encode() for v in itens]):
            with self.assertRaisesRegex(ValueError, "Versão do piloto mudou"):
                R.consultar_piloto("01012100", "000001", date(2027, 1, 1))

    def test_nao_converte_operacao_interestadual_em_interna(self):
        x = _conferir(operacao="venda_interestadual", uf_destino="AC")
        self.assertFalse(x["compatibilidade_tecnica"])
        self.assertIn("regra_interna_nao_aplicavel", x["motivos"])
        self.assertIn("operacao_uf_inconsistente", _conferir(uf_destino="AC")["motivos"])

    def test_vigencia_dfe_e_cst(self):
        self.assertIn("classe_inativa_ou_dfe_nao_permitido",
                      _conferir(t=_tabelas(dFimVig=date(2026, 12, 31)))["motivos"])
        self.assertIn("classe_inativa_ou_dfe_nao_permitido", _conferir(modelo=65)["motivos"])
        self.assertIn("cst_cclass_incompativel", _conferir(cst="200")["motivos"])

    def test_elegibilidade_precisa_echo_exato_e_booleano(self):
        p = _piloto()
        p["elegibilidade"]["ncm"] = "01012900"
        self.assertIn("elegibilidade_nao_confirmada", _conferir(p=p)["motivos"])
        p = _piloto()
        p["elegibilidade"]["valido"] = 1
        self.assertIn("elegibilidade_nao_confirmada", _conferir(p=p)["motivos"])

    def test_manifesto_atomico_idempotente(self):
        with tempfile.TemporaryDirectory() as pasta:
            d = Path(pasta)
            a = R.estagiar(_tabelas(), d)
            b = R.estagiar(_tabelas(), d)
            self.assertEqual(a, b)
            self.assertEqual(list(d.iterdir()), [a])
