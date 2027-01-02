"""DPS Nacional 1.02 (NT009), recorte de laboratório, sem transporte.

O contrato 1.01 permanece independente. Não escolhe o tratamento tributário,
não calcula IBS/CBS, não assina nem transmite uma DPS.
"""

from __future__ import annotations

import hashlib
import re
import tempfile
import zipfile
from dataclasses import dataclass
from functools import lru_cache
from io import BytesIO
from pathlib import Path

from lxml import etree

from ..nucleo.erros import ErroArtefatoAusente, ErroConfiguracao, ErroSchema
from . import builder as legado

NS = legado.NS
VERSAO = "1.02"
PACOTE_SHA256 = "1674752917cda3f7d7ba318c4550e2dd9a1c5af93009680f24f42616db4529e3"
PACOTE = Path(__file__).resolve().parents[1] / "xsd/nfse_nacional/SNNFSe_1.02.zip"
_DEPENDENCIAS = ("DPS_v1.02.xsd", "tiposComplexos_v1.02.xsd",
                 "tiposSimples_v1.02.xsd", "xmldsig-core-schema.xsd")


@dataclass(frozen=True)
class RTCDeclarado:
    """Classificação ordinária informada, não determinada pelo builder."""

    ind_final: int
    codigo_indicador_operacao: str
    cst: str
    classificacao: str


def _erro(texto):
    raise ErroConfiguracao(f"DPS 1.02 (laboratório): {texto}")


@lru_cache(maxsize=1)
def _schema() -> etree.XMLSchema:
    # O ZIP é o pacote oficial integral, não uma adaptação de 1.01. Só
    # extraímos as dependências fixas da DPS, sem nomes de arquivo externos.
    try:
        bruto = PACOTE.read_bytes()
        if hashlib.sha256(bruto).hexdigest() != PACOTE_SHA256:
            raise ErroArtefatoAusente("Pacote XSD 1.02 diverge do SHA-256 oficial revisado.")
        with zipfile.ZipFile(BytesIO(bruto)) as z, tempfile.TemporaryDirectory(prefix="nfse102_") as tmp:
            pasta = Path(tmp)
            for nome in _DEPENDENCIAS:
                (pasta / nome).write_bytes(z.read(f"1.02/{nome}"))
            parser = etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True)
            return etree.XMLSchema(etree.parse(str(pasta / _DEPENDENCIAS[0]), parser))
    except (OSError, KeyError, zipfile.BadZipFile, etree.XMLSchemaParseError, etree.XMLSyntaxError) as exc:
        raise ErroArtefatoAusente("Pacote oficial da DPS 1.02 ausente ou ilegível.") from exc


def validar_dps(raiz: etree._Element) -> None:
    """Valida exclusivamente DPS 1.02; não consulta a matriz de emissão."""
    if raiz.tag != f"{{{NS}}}DPS" or raiz.get("versao") != VERSAO:
        _erro("informe um XML DPS com versão 1.02.")
    schema = _schema()
    if not schema.validate(raiz):
        erros = [(e.line, e.message) for e in schema.error_log]
        raise ErroSchema("DPS 1.02 não passou no XSD oficial.", erros)


def _pessoa(p, descricao):
    if p is None or not isinstance(p.documento, str) or not re.fullmatch(r"(?:[0-9]{11}|[0-9]{14})", p.documento):
        _erro(f"{descricao}: identifique CPF ou CNPJ nacional.")
    if not isinstance(p.nome, str) or not p.nome.strip():
        _erro(f"{descricao}: informe o nome.")


def _rtc(raiz, rtc):
    if not isinstance(rtc, RTCDeclarado):
        _erro("informe a classificação RTC explicitamente.")
    if type(rtc.ind_final) is not int or rtc.ind_final not in (0, 1):
        _erro("informe o indicador de consumo pessoal (0 ou 1).")
    if not isinstance(rtc.codigo_indicador_operacao, str) or not re.fullmatch(r"[0-9]{6}", rtc.codigo_indicador_operacao):
        _erro("informe cIndOp com seis dígitos, conforme tabela vigente.")
    # Somente o caso ordinário 000/000001 neste recorte. Não suponha que
    # demais classes dispensam grupos de crédito, diferimento ou reduções.
    if rtc.cst != "000" or rtc.classificacao != "000001":
        _erro("classificação RTC fora do recorte ordinário; requer revisão específica.")
    ibs = legado._el(raiz, "IBSCBS")
    legado._el(ibs, "indFinal", rtc.ind_final)
    legado._el(ibs, "cIndOp", rtc.codigo_indicador_operacao)
    trib = legado._el(legado._el(ibs, "valores"), "trib")
    legado._el(trib, "CST", rtc.cst)
    legado._el(trib, "cClassTrib", rtc.classificacao)


def montar(dps: legado.DPS, *, ind_dest: int, destinatario: legado.Pessoa | None,
           rtc: RTCDeclarado | None) -> tuple[etree._Element, str]:
    """Produz e valida XML não assinado de exemplo, somente ambiente 2.

    O chamador deve declarar o destinatário e a presença/ausência de RTC.
    A ausência explícita é cenário sintético, não autorização de omissão.
    """
    if dps.ambiente != 2 or dps.tp_emit != 1 or dps.trib_issqn != 1:
        _erro("somente prestação nacional ordinária pelo prestador, em testes.")
    if dps.emissao is None or dps.emissao.utcoffset() is None or dps.competencia is None:
        _erro("informe emissão com fuso horário e competência explícita.")
    if dps.servico.codigo_tributacao_nacional.startswith("99"):
        _erro("novos fatos geradores 99.xx exigem fluxo próprio.")
    _pessoa(dps.prestador, "Prestador")
    _pessoa(dps.tomador, "Tomador")
    if type(ind_dest) is not int or ind_dest not in (0, 1):
        _erro("informe indDest 0 (tomador) ou 1 (destinatário distinto).")
    if ind_dest == 0 and destinatario is not None:
        _erro("não informe grupo dest quando o destinatário é o tomador.")
    if ind_dest == 1:
        _pessoa(destinatario, "Destinatário")
        if destinatario.documento == dps.tomador.documento or destinatario.im:
            _erro("destinatário distinto exige outro documento e não admite IM neste grupo.")
    if rtc is None and not (dps.op_simp_nac == 2 or (dps.op_simp_nac == 3 and dps.reg_ap_trib_sn == 1)):
        _erro("neste recorte, a ausência de RTC só é testada para MEI/Simples integral.")
    raiz, ident = legado.montar(dps)
    raiz.set("versao", VERSAO)
    inf = raiz.find(f"{{{NS}}}infDPS")
    # NT009 moveu estes indicadores para infDPS, não dentro de IBSCBS.
    emit = inf.find(f"{{{NS}}}tpEmit")
    emit.addnext(etree.Element(f"{{{NS}}}finNFSe"))
    emit.getnext().text = "0"
    toma = inf.find(f"{{{NS}}}toma")
    toma.addnext(etree.Element(f"{{{NS}}}indDest"))
    ind = toma.getnext()
    ind.text = str(ind_dest)
    if destinatario is not None:
        dest = legado._pessoa(inf, "dest", destinatario, obrigatorio_nome=True)
        ind.addnext(dest)
    if rtc is not None:
        _rtc(inf, rtc)
    validar_dps(raiz)
    return raiz, ident
