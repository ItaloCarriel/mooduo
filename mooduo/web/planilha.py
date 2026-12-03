"""Planilha CSV e XLSX sem biblioteca extra.

O XLSX é o pacote Office Open XML mínimo: texto em cada célula, para o arquivo
que a gente gera voltar igual na leitura. CSV sai com ponto e vírgula e BOM,
que é o que o Excel em português abre sem juntar as colunas.
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
import xml.etree.ElementTree as ET

_XML = "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>"
_ILLEGAL = re.compile(r"[\x00-\x08\x0B\x0C\x0E-\x1F]")


def escrever_csv(cabecalhos: list[str], linhas: list[list[str]]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";", lineterminator="\n")
    w.writerow(cabecalhos)
    for linha in linhas:
        w.writerow(["" if v is None else str(v) for v in linha])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def escrever_xlsx(cabecalhos: list[str], linhas: list[list[str]]) -> bytes:
    todas = [cabecalhos, *linhas]
    rows = []
    for i, linha in enumerate(todas, start=1):
        cells = []
        for j, valor in enumerate(linha):
            ref = f"{_coluna(j)}{i}"
            cells.append(f'<c r="{ref}" t="inlineStr"><is><t{_espaco(valor)}>{_xml(valor)}</t></is></c>')
        rows.append(f'<row r="{i}">{"".join(cells)}</row>')
    sheet = (
        f'{_XML}<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<sheetData>{''.join(rows)}</sheetData></worksheet>"
    )
    partes = {
        "[Content_Types].xml": (
            f'{_XML}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            "</Types>"
        ),
        "_rels/.rels": (
            f'{_XML}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
            'Target="xl/workbook.xml"/></Relationships>'
        ),
        "xl/workbook.xml": (
            f'{_XML}<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<sheets><sheet name="Dados" sheetId="1" r:id="rId1"/></sheets></workbook>'
        ),
        "xl/_rels/workbook.xml.rels": (
            f'{_XML}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            'Target="worksheets/sheet1.xml"/></Relationships>'
        ),
        "xl/worksheets/sheet1.xml": sheet,
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for nome, texto in partes.items():
            z.writestr(nome, texto.encode("utf-8"))
    return buf.getvalue()


def ler_planilha(nome: str, conteudo: bytes) -> tuple[list[str], list[list[str]]]:
    """Primeira linha vira cabeçalho. O resto são as linhas, todas como texto."""
    if not conteudo:
        raise ValueError("O arquivo está vazio.")
    baixo = (nome or "").lower()
    if baixo.endswith(".xls") and not baixo.endswith(".xlsx"):
        raise ValueError("O formato XLS antigo não entra. Salve como XLSX ou CSV.")
    if baixo.endswith(".xlsx") or conteudo[:2] == b"PK":
        tabela = _ler_xlsx(conteudo)
    else:
        tabela = _ler_csv(conteudo)
    if not tabela:
        raise ValueError("A planilha está vazia.")
    cab = [_cabecalho(c, i) for i, c in enumerate(tabela[0])]
    linhas = [list(r) for r in tabela[1:] if any(str(c).strip() for c in r)]
    largura = max([len(cab), *[len(r) for r in linhas]] or [0])
    while len(cab) < largura:
        cab.append(f"Coluna {len(cab) + 1}")
    for r in linhas:
        r.extend([""] * (largura - len(r)))
        del r[largura:]
    if not any(c.strip() for c in cab):
        raise ValueError("A primeira linha precisa ter o nome das colunas.")
    return cab, linhas


def _cabecalho(valor, indice: int) -> str:
    texto = str(valor or "").strip()
    return texto or f"Coluna {indice + 1}"


def _ler_csv(conteudo: bytes) -> list[list[str]]:
    texto = _decodificar(conteudo)
    amostra = texto[:4096]
    delim = ";" if amostra.count(";") >= amostra.count(",") else ","
    return [list(r) for r in csv.reader(io.StringIO(texto), delimiter=delim)]


def _decodificar(conteudo: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return conteudo.decode(enc)
        except UnicodeDecodeError:
            continue
    return conteudo.decode("latin-1", errors="replace")


def _ler_xlsx(conteudo: bytes) -> list[list[str]]:
    try:
        z = zipfile.ZipFile(io.BytesIO(conteudo))
    except zipfile.BadZipFile:
        raise ValueError("O arquivo XLSX está corrompido.") from None
    nomes = set(z.namelist())
    folha = "xl/worksheets/sheet1.xml"
    if folha not in nomes:
        folha = next((n for n in sorted(nomes) if n.startswith("xl/worksheets/sheet") and n.endswith(".xml")), "")
    if not folha:
        raise ValueError("A planilha não tem uma aba de dados.")
    textos = _textos_compartilhados(z, nomes)
    root = ET.fromstring(z.read(folha))
    tabela = []
    for linha in root.iter():
        if _local(linha.tag) != "row":
            continue
        celulas: dict[int, str] = {}
        seq = 0
        for c in list(linha):
            if _local(c.tag) != "c":
                continue
            ref = c.get("r") or ""
            idx = _indice_coluna(ref) if ref else seq
            seq = idx + 1
            celulas[idx] = _valor_celula(c, textos)
        if not celulas:
            tabela.append([])
            continue
        largura = max(celulas) + 1
        tabela.append([celulas.get(i, "") for i in range(largura)])
    return tabela


def _textos_compartilhados(z: zipfile.ZipFile, nomes: set[str]) -> list[str]:
    if "xl/sharedStrings.xml" not in nomes:
        return []
    root = ET.fromstring(z.read("xl/sharedStrings.xml"))
    saida = []
    for si in root.iter():
        if _local(si.tag) != "si":
            continue
        saida.append("".join(t.text or "" for t in si.iter() if _local(t.tag) == "t"))
    return saida


def _valor_celula(c: ET.Element, textos: list[str]) -> str:
    tipo = c.get("t") or ""
    if tipo == "inlineStr":
        return "".join(t.text or "" for t in c.iter() if _local(t.tag) == "t")
    v = next((el for el in c.iter() if _local(el.tag) == "v"), None)
    if v is None or v.text is None:
        return ""
    if tipo == "s":
        try:
            return textos[int(v.text)]
        except (ValueError, IndexError):
            return ""
    if tipo == "b":
        return "1" if v.text == "1" else "0"
    return v.text


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _indice_coluna(ref: str) -> int:
    n = 0
    for ch in ref:
        if not ch.isalpha():
            break
        n = n * 26 + ord(ch.upper()) - 64
    return max(n - 1, 0)


def _coluna(n: int) -> str:
    s = ""
    n += 1
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _xml(valor) -> str:
    texto = _ILLEGAL.sub("", "" if valor is None else str(valor))
    return (texto.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def _espaco(valor) -> str:
    texto = "" if valor is None else str(valor)
    return ' xml:space="preserve"' if texto[:1].isspace() or texto[-1:].isspace() else ""
