"""Leitura de extrato no formato que os bancos entregam: OFX (e QFX) e CSV.

OFX segue o mesmo recorte do Odoo: cada STMTTRN vira uma linha, o valor com sinal
vem de TRNAMT e o FITID impede importar o mesmo lançamento duas vezes.
"""

from __future__ import annotations

import csv
import io
import re
import unicodedata
from datetime import date, datetime
from decimal import Decimal, InvalidOperation


class ExtratoArquivoErro(Exception):
    """O arquivo não pôde ser lido como extrato."""


def ler(nome: str, conteudo: bytes) -> tuple[str, dict, list[dict]]:
    texto = _texto(conteudo)
    nome_l = (nome or "").lower()
    if nome_l.endswith((".ofx", ".qfx")) or "<ofx" in texto[:8000].lower():
        cab, linhas = _ofx(texto)
        return "ofx", cab, linhas
    if nome_l.endswith((".csv", ".txt")) or _parece_csv(texto):
        return "csv", {}, _csv(texto)
    raise ExtratoArquivoErro("Envie um OFX, QFX ou CSV. O arquivo não está em nenhum desses formatos.")


def _texto(conteudo: bytes) -> str:
    if conteudo.startswith(b"\xef\xbb\xbf"):
        conteudo = conteudo[3:]
    for codec in ("utf-8", "latin-1"):
        try:
            return conteudo.decode(codec)
        except UnicodeDecodeError:
            continue
    raise ExtratoArquivoErro("Não consegui ler o texto do arquivo.")


def _tag(trecho: str, nome: str) -> str:
    achou = re.search(rf"(?i)<{nome}>\s*([^<\r\n]+)", trecho)
    return achou.group(1).strip() if achou else ""


def _ofx(texto: str) -> tuple[dict, list[dict]]:
    inicio = texto.upper().find("<OFX")
    if inicio < 0:
        raise ExtratoArquivoErro("O arquivo não é um OFX.")
    corpo = texto[inicio:]
    blocos = re.split(r"(?i)<STMTTRN>", corpo)
    linhas = []
    for bloco in blocos[1:]:
        fim = re.search(r"(?i)</STMTTRN>", bloco)
        trecho = bloco[:fim.start()] if fim else bloco
        bruto = _tag(trecho, "TRNAMT")
        fitid = _tag(trecho, "FITID")
        if not bruto or not fitid:
            continue
        valor = _dinheiro(bruto)
        if valor == 0:
            continue
        quando = _data(_tag(trecho, "DTPOSTED"))
        nome = _tag(trecho, "NAME")
        memo = _tag(trecho, "MEMO")
        descricao = nome if not memo or memo == nome else (f"{nome} — {memo}" if nome else memo)
        linhas.append({
            "identificador": fitid[:180],
            "data": quando,
            "valor": abs(valor),
            "tipo": _tipo_ofx(_tag(trecho, "TRNTYPE"), valor),
            "descricao": descricao[:240],
            "documento": (_tag(trecho, "CHECKNUM") or _tag(trecho, "REFNUM"))[:80],
        })
    if not linhas:
        raise ExtratoArquivoErro("O OFX não tem lançamentos (STMTTRN).")
    saldo = None
    caixa = re.search(r"(?i)<LEDGERBAL>(.*?)(?:</LEDGERBAL>|<BANKTRANLIST>|$)", corpo, re.S)
    if caixa:
        saldo = _dinheiro_ou_nada(_tag(caixa.group(1), "BALAMT"))
    return {"conta_arquivo": _tag(corpo, "ACCTID")[:40], "saldo_final": saldo}, linhas


def _tipo_ofx(trn_type: str, valor) -> str:
    """CREDIT e DEBIT mandam no sentido. OTHER, ou tipo ausente, usa o sinal do TRNAMT.

    A Cresol manda a compra como DEBIT com valor positivo e o pagamento como CREDIT
    com valor negativo. Os dois dizem a mesma coisa; o tipo desempata.
    """
    tipo = (trn_type or "").strip().upper()
    if tipo == "CREDIT":
        return "credito"
    if tipo == "DEBIT":
        return "debito"
    return "credito" if valor > 0 else "debito"


def _parece_csv(texto: str) -> bool:
    primeira = next((ln for ln in texto.splitlines() if ln.strip()), "")
    return primeira.count(";") + primeira.count(",") >= 2


def _csv(texto: str) -> list[dict]:
    linhas_txt = [ln for ln in texto.splitlines() if ln.strip()]
    if not linhas_txt:
        raise ExtratoArquivoErro("O CSV está vazio.")
    delim = ";" if linhas_txt[0].count(";") >= linhas_txt[0].count(",") else ","
    tabela = [r for r in csv.reader(io.StringIO(texto), delimiter=delim) if any(c.strip() for c in r)]
    if not tabela:
        raise ExtratoArquivoErro("O CSV está vazio.")
    cab = [_chave(c) for c in tabela[0]]
    tem_cabecalho = _coluna(cab, "data", "date", "dtposted", "dtmov", "datalan", "datamov") is not None
    if tem_cabecalho:
        return _csv_com_cabecalho(cab, tabela[1:])
    return _csv_posicional(tabela)


def _csv_com_cabecalho(cab: list[str], linhas: list[list[str]]) -> list[dict]:
    i_data = _coluna(cab, "data", "date", "dtposted", "dtmov", "datalan", "datamov")
    i_desc = _coluna(cab, "descricao", "historico", "memo", "lancamento", "name")
    i_deb = _coluna(cab, "debito", "debit")
    i_cred = _coluna(cab, "credito", "credit")
    i_valor = _coluna(cab, "valor", "amount", "trnamt", evita=("debito", "credito", "debit", "credit"))
    if i_deb is not None and i_cred is not None:
        i_valor = None
    i_doc = _coluna(cab, "documento", "fitid", "id", "numero")
    if i_data is None or (i_valor is None and i_deb is None and i_cred is None):
        raise ExtratoArquivoErro("O CSV precisa das colunas data e valor, ou data, débito e crédito.")
    saida = []
    for i, row in enumerate(linhas, start=2):
        item = _linha_csv(row, i, i_data, i_desc, i_valor, i_deb, i_cred, i_doc)
        if item:
            saida.append(item)
    if not saida:
        raise ExtratoArquivoErro("O CSV não tem lançamentos com data e valor.")
    return saida


def _csv_posicional(tabela: list[list[str]]) -> list[dict]:
    saida = []
    for i, row in enumerate(tabela, start=1):
        if len(row) < 3:
            raise ExtratoArquivoErro(f"A linha {i} do CSV precisa de data, descrição e valor.")
        if len(row) >= 4 and _dinheiro_ou_nada(row[2]) is not None and _dinheiro_ou_nada(row[3]) is not None:
            item = _linha_csv(row, i, 0, 1, None, 2, 3, None)
        else:
            item = _linha_csv(row, i, 0, 1, 2, None, None, None)
        if item:
            saida.append(item)
    if not saida:
        raise ExtratoArquivoErro("O CSV não tem lançamentos com data e valor.")
    return saida


def _linha_csv(row, numero, i_data, i_desc, i_valor, i_deb, i_cred, i_doc) -> dict | None:
    def cel(i):
        return row[i].strip() if i is not None and i < len(row) else ""

    if i_valor is not None:
        valor = _dinheiro(cel(i_valor) or "0")
    else:
        debito = _dinheiro(cel(i_deb) or "0")
        credito = _dinheiro(cel(i_cred) or "0")
        valor = credito - abs(debito)
    if valor == 0:
        return None
    quando = _data(cel(i_data))
    descricao = cel(i_desc) or "Lançamento"
    doc = cel(i_doc)
    chave = doc or f"{quando.isoformat()}|{valor}|{descricao}|{numero}"
    return {
        "identificador": chave[:180],
        "data": quando,
        "valor": abs(valor),
        "tipo": "credito" if valor > 0 else "debito",
        "descricao": descricao[:240],
        "documento": doc[:80],
    }


def _coluna(cab: list[str], *nomes: str, evita: tuple[str, ...] = ()) -> int | None:
    for i, col in enumerate(cab):
        if any(n in col for n in nomes) and not any(e in col for e in evita):
            return i
    return None


def _chave(texto: str) -> str:
    base = unicodedata.normalize("NFD", texto or "")
    base = "".join(c for c in base if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]+", "", base.lower())


def _dinheiro(texto: str) -> Decimal:
    valor = _dinheiro_ou_nada(texto)
    if valor is None:
        raise ExtratoArquivoErro(f"Valor inválido no extrato: {texto!r}.")
    return valor


def _dinheiro_ou_nada(texto: str) -> Decimal | None:
    bruto = (texto or "").strip().replace("R$", "").replace(" ", "")
    if not bruto:
        return None
    negativo = bruto.startswith("(") and bruto.endswith(")")
    bruto = bruto.strip("()")
    if "," in bruto and "." in bruto:
        bruto = bruto.replace(".", "").replace(",", ".") if bruto.rfind(",") > bruto.rfind(".") else bruto.replace(",", "")
    elif "," in bruto:
        bruto = bruto.replace(".", "").replace(",", ".")
    try:
        valor = Decimal(bruto)
    except InvalidOperation:
        return None
    return -valor if negativo else valor


def _data(texto: str) -> date:
    bruto = (texto or "").strip()
    digitos = re.match(r"(\d{8})", bruto)
    if digitos and not re.search(r"[/-]", bruto[:10]):
        bruto = digitos.group(1)
    for fmt, tamanho in (("%Y-%m-%d", 10), ("%d/%m/%Y", 10), ("%d-%m-%Y", 10), ("%Y%m%d", 8)):
        try:
            return datetime.strptime(bruto[:tamanho], fmt).date()
        except ValueError:
            continue
    raise ExtratoArquivoErro(f"Data inválida no extrato: {texto!r}.")
