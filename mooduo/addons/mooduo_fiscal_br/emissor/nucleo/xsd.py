"""Validação local contra os XSD OFICIAIS, antes de qualquer envio.

Os pacotes ficam em ``emissor/xsd/<documento>/<pacote>/`` (ou onde ``MOODUO_FISCAL_XSD`` apontar), exatamente
como a SEFAZ/Portal os distribui. Aqui não existe nenhum schema escrito à mão: se o arquivo oficial não
está lá, :class:`ErroArtefatoAusente` diz o que baixar e onde pôr.
"""

from __future__ import annotations

import datetime as dt
import re
from functools import lru_cache
from pathlib import Path

from lxml import etree

from .assinatura import NS_DSIG
from .erros import ErroArtefatoAusente, ErroConfiguracao, ErroSchema
from .matriz import Pacote, pacote_vigente


def _instrucao(p: Pacote, arquivo: str) -> str:
    return (f"Falta o XSD oficial {arquivo!r} do pacote {p.id} ({p.rotulo}). Coloque o pacote extraído em "
            f"{p.pasta} (rode scripts/fiscal_baixar_artefatos.py ou veja emissor/xsd/LEIAME.md).")


def tem_assinatura(raiz) -> bool:
    return raiz.find(f".//{{{NS_DSIG}}}Signature") is not None or raiz.tag == f"{{{NS_DSIG}}}Signature"


def arquivo_xsd(p: Pacote, papel: str, *, assinado: bool) -> Path:
    """Arquivo de entrada do XSD para o ``papel`` (nfe, envio, proc, evento, ...), escolhido pela matriz."""
    entrada = p.xsd.get(papel)
    if entrada is None:
        raise ErroConfiguracao(f"{p.documento}/{p.id}: a matriz não define o papel {papel!r} (há: {sorted(p.xsd)})")
    if isinstance(entrada, dict):
        entrada = entrada["assinado" if assinado else "sem_assinatura"]
    caminho = p.pasta / entrada
    if not caminho.is_file():
        raise ErroArtefatoAusente(_instrucao(p, entrada))
    return caminho


_PATTERN = re.compile(r'(<(?:xs|xsd):pattern\s+value=")([^"]*)(")')


@lru_cache(maxsize=8)
def _pasta_normalizada(pasta: str) -> str:
    """Cópia temporária do pacote com ``^`` e ``$`` removidos das bordas de ``xs:pattern`` (em XSD o padrão já é
    ancorado; o libxml2 os trata como literais e recusa valores válidos). O pacote oficial não é tocado."""
    import shutil
    import tempfile

    destino = Path(tempfile.mkdtemp(prefix="mooduo_xsd_"))
    for f in Path(pasta).rglob("*.xsd"):
        alvo = destino / f.relative_to(pasta)
        alvo.parent.mkdir(parents=True, exist_ok=True)
        texto = f.read_text(encoding="utf-8")
        texto = _PATTERN.sub(lambda m: m.group(1) + m.group(2).removeprefix("^").removesuffix("$") + m.group(3), texto)
        alvo.write_text(texto, encoding="utf-8")
    import atexit

    atexit.register(shutil.rmtree, destino, ignore_errors=True)
    return str(destino)


@lru_cache(maxsize=32)
def _schema(caminho: str) -> etree.XMLSchema:
    try:
        return etree.XMLSchema(etree.parse(caminho))
    except etree.XMLSchemaParseError as erro:
        raise ErroArtefatoAusente(f"XSD oficial ilegível ou incompleto em {caminho}: {erro}. Confira se o pacote "
                                  "foi extraído inteiro (os XSD se incluem entre si).") from erro


def validar(xml: bytes | str | etree._Element, documento: str, papel: str, *, em: dt.date | None = None,
            pacote: str | None = None) -> Pacote:
    """Valida ``xml`` no XSD do ``papel``. Devolve o pacote usado; levanta :class:`ErroSchema` com todas as
    violações (linha e texto do próprio validador)."""
    p = pacote_vigente(documento, em, forcar=pacote)
    if isinstance(xml, (bytes, str)):
        raiz = etree.fromstring(xml.encode() if isinstance(xml, str) else xml)
    else:
        raiz = xml
    arquivo = arquivo_xsd(p, papel, assinado=tem_assinatura(raiz))
    if p.normalizar_regex:
        arquivo = Path(_pasta_normalizada(str(p.pasta))) / arquivo.relative_to(p.pasta)
    schema = _schema(str(arquivo))
    if not schema.validate(raiz):
        erros = [(e.line, e.message) for e in schema.error_log]
        raise ErroSchema(f"{p.rotulo}: o XML não passou no XSD oficial {p.id} ({len(erros)} problema(s)): "
                         f"{erros[0][1]}", erros)
    return p


def arquivo_evento(p: Pacote, tp_evento: str) -> Path:
    """XSD do ``detEvento`` de um tipo de evento (ex.: 110111 cancelamento, 112110 da RTC). Cada pacote de evento
    mora em sua subpasta (``evento_*/``) com o seu ``tiposBasico``; o arquivo se chama ``e<tpEvento>_v*.xsd``."""
    achados = sorted(p.pasta.glob(f"evento*/e{tp_evento}_v*.xsd"))
    if not achados:
        raise ErroArtefatoAusente(f"Não há XSD oficial do evento {tp_evento} no pacote {p.id} ({p.rotulo}). Confira "
                                  f"se o pacote de eventos foi instalado em {p.pasta} (fontes_xsd.yaml).")
    return achados[-1]   # RTC por último: evento_rtc/ traz a versão mais nova quando houver sobreposição


def faltando(documento: str | None = None) -> list[str]:
    """Arquivos de entrada de XSD que a matriz espera e ainda não estão em ``emissor/xsd`` (para o --conferir)."""
    from .matriz import documentos, pacotes

    out = []
    for doc in ([documento] if documento else documentos()):
        for p in pacotes(doc):
            for papel, entrada in p.xsd.items():
                for nome in (entrada.values() if isinstance(entrada, dict) else [entrada]):
                    if not (p.pasta / nome).is_file():
                        out.append(f"{doc}/{p.id}/{nome}")
    return sorted(set(out))
