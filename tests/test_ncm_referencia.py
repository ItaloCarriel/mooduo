"""Testes puros da coleta oficial de nomenclaturas; não usam banco nem rede."""
from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

P = Path(__file__).resolve().parents[1] / "scripts/ncm_referencia.py"
spec = importlib.util.spec_from_file_location("ncm_referencia", P)
N = importlib.util.module_from_spec(spec)
spec.loader.exec_module(N)

DATA = date(2026, 12, 27)


def _linha(cod, descricao, inicio="01/04/2022", fim="31/12/9999"):
    return {"Codigo": cod, "Descricao": descricao, "Data_Inicio": inicio, "Data_Fim": fim,
            "Tipo_Ato_Ini": "Res Gecex", "Numero_Ato_Ini": "272", "Ano_Ato_Ini": "2021"}


def _bruto(linhas=None, data="27/12/2026", ato="Resolução Gecex nº 948/2026"):
    if linhas is None:
        linhas = [_linha("01", "Animais vivos."), _linha("01.01", "Cavalos:"),
                  _linha("0101.21.00", "Reprodutores"),
                  _linha("0101.29.00", "Outros")]
    return json.dumps({"Data_Ultima_Atualizacao_NCM": f"Vigente em {data}", "Ato": ato,
                       "Nomenclaturas": linhas}, ensure_ascii=False).encode()


def _parse(bruto=None, data=DATA):
    return N.interpretar_classif(bruto or _bruto(), data, minimo=1)


class TestNcmReferencia(unittest.TestCase):
    def test_contrato_real_folhas_vigencia_e_ato(self):
        a = _parse()
        self.assertEqual(a["total_nos"], 2)
        self.assertEqual(a["total_folhas"], 2)
        self.assertEqual(a["ncms"]["01012100"]["fim"], "9999-12-31")
        self.assertEqual(a["ncms"]["01012100"]["ato_numero"], "272")
        self.assertEqual(a["sha256_resposta"], N._sha(_bruto()))

    def test_seed_compara_codigo_sem_reescrever_descricao(self):
        a = _parse()
        d = N.calcular_delta(a, codigos_cadastro={"01012100", "99999999"})
        self.assertEqual(d["novos"], ["01012900"])
        self.assertEqual(d["ausentes_revisar"], ["99999999"])
        self.assertEqual(d["alterados_revisar"], [])
        self.assertFalse(d["publicacao_automatica"])

    def test_delta_evidencia_vigencias_e_alteracoes_por_codigo(self):
        a = _parse()
        b = _parse(_bruto([_linha("01", "Animais"), _linha("0101.21.00", "Outra descrição"),
                           _linha("0101.30.00", "Asininos")], ato="Ato posterior"))
        d = N.calcular_delta(b, a)
        self.assertEqual(d["novos"], ["01013000"])
        self.assertEqual(d["ausentes_revisar"], ["01012900"])
        self.assertEqual(d["alterados_revisar"][0]["antes"]["descricao"], "Reprodutores")
        self.assertTrue(d["ato_mudou"])

    def test_dia_seguinte_sem_mudanca_semantica(self):
        a = _parse()
        b = _parse(_bruto(data="28/12/2026"), date(2026, 12, 28))
        self.assertNotEqual(a["sha256_resposta"], b["sha256_resposta"])
        self.assertEqual(a["sha256_conteudo"], b["sha256_conteudo"])
        self.assertEqual(N.calcular_delta(b, a)["alterados_revisar"], [])

    def test_recusa_formato_data_duplicata_e_truncamento(self):
        for bruto in (
            _bruto(data="26/12/2026"),
            _bruto([_linha("01", "Animais"), _linha("0101.21.00", "x"), _linha("0101.21.00", "y")]),
            _bruto([_linha("01", "Animais"), _linha("0101.21.00", "x", fim="26/12/2026")]),
            _bruto([_linha("01", "Animais")]),
            b'<html>erro</html>',
            b'{"Ato":"x","Ato":"y"}',
        ):
            with self.subTest(bruto=bruto[:40]), self.assertRaises(ValueError):
                _parse(bruto)
        with self.assertRaises(ValueError):
            N.interpretar_classif(_bruto(), DATA)

    def test_recusa_manifesto_anterior_corrompido_ou_futuro(self):
        a = _parse()
        a["ncms"]["01012100"]["descricao"] = "alterado após a coleta"
        with self.assertRaises(ValueError):
            N.calcular_delta(_parse(), a)
        a = _parse(_bruto(data="28/12/2026"), date(2026, 12, 28))
        with self.assertRaises(ValueError):
            N.calcular_delta(_parse(), a)

    def test_recusa_retirada_abrupta(self):
        atual = _parse(_bruto([_linha("01", "Animais"), _linha("0101.21.00", "Reprodutores")]))
        with self.assertRaises(ValueError):
            N.calcular_delta(atual, _parse())

    def test_manifesto_atomico_idempotente(self):
        a = _parse()
        d = N.calcular_delta(a, codigos_cadastro={"01012100"})
        with tempfile.TemporaryDirectory() as pasta:
            pa = Path(pasta)
            primeiro = N.estagiar(pa, a, d)
            segundo = N.estagiar(pa, a, d)
            self.assertEqual(primeiro, segundo)
            self.assertEqual(list(pa.iterdir()), [primeiro])
            self.assertEqual(json.loads(primeiro.read_bytes())["delta"]["novos"], ["01012900"])
