"""Coleta e estagia referências oficiais de NCM, sem alterar cadastros ou calcular tributos.

O Classif devolve apenas a nomenclatura atualmente vigente. Ausências não são
revogações comprovadas, nem o código NCM define sozinho a tributação da operação.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import tempfile
from datetime import date, datetime
from pathlib import Path
from urllib import request
from zoneinfo import ZoneInfo

FONTE = "https://portalunico.siscomex.gov.br/classif/api/publico/nomenclatura/download/json?perfil=PUBLICO"
PAGINA_RFB = "https://www.gov.br/receitafederal/pt-br/assuntos/aduana-e-comercio-exterior/classificacao-fiscal-de-mercadorias/download-ncm-nomenclatura-comum-do-mercosul"
CSV_PADRAO = Path(__file__).resolve().parents[1] / "mooduo/addons/mooduo_catalogo/data/ncm.csv"
LIMITE_BYTES = 20 * 1024 * 1024
MINIMO_NCMS = 10_000  # guarda contra retornos truncados; revisar se houver reforma estrutural da tabela.
CODIGO_FOLHA = re.compile(r"[0-9]{4}\.[0-9]{2}\.[0-9]{2}")
CODIGO_NO = re.compile(r"(?:[0-9]{2}|[0-9]{2}\.[0-9]{2}|[0-9]{4}\.[0-9]{1,2}(?:\.[0-9]{1,2})?)")


def _json(valor) -> bytes:
    return json.dumps(valor, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")


def _sha(valor: bytes) -> str:
    return hashlib.sha256(valor).hexdigest()


def _texto(valor, campo: str, limite: int = 4096) -> str:
    if not isinstance(valor, str) or not valor.strip() or len(valor) > limite:
        raise ValueError(f"Campo inválido: {campo}")
    if any(ord(c) < 32 and c not in "\t\n\r" for c in valor):
        raise ValueError(f"Controle inválido: {campo}")
    return valor.strip()


def _data(valor) -> date:
    if not isinstance(valor, str) or not re.fullmatch(r"[0-9]{2}/[0-9]{2}/[0-9]{4}", valor):
        raise ValueError("Data Classif inválida")
    return datetime.strptime(valor, "%d/%m/%Y").date()


def _pares(pares):
    resultado = {}
    for k, v in pares:
        if k in resultado:
            raise ValueError("Chave JSON duplicada")
        resultado[k] = v
    return resultado


def _objeto(bruto: bytes):
    if not 0 < len(bruto) <= LIMITE_BYTES:
        raise ValueError("Tamanho do arquivo inválido")
    return json.loads(bruto, object_pairs_hook=_pares)


def _entrada(r: dict, vigente: date) -> tuple[str, dict]:
    codigo = _texto(r.get("Codigo"), "Codigo", 10)
    if not CODIGO_NO.fullmatch(codigo):
        raise ValueError(f"Código Classif não reconhecido: {codigo}")
    inicio, fim = _data(r.get("Data_Inicio")), _data(r.get("Data_Fim"))
    if not inicio <= vigente <= fim:
        raise ValueError(f"Vigência inconsistente para {codigo}")
    return codigo, {
        "descricao": _texto(r.get("Descricao"), "Descricao"),
        "inicio": inicio.isoformat(),
        "fim": fim.isoformat(),
        "ato_tipo": _texto(r.get("Tipo_Ato_Ini"), "Tipo_Ato_Ini", 100),
        "ato_numero": _texto(r.get("Numero_Ato_Ini"), "Numero_Ato_Ini", 40),
        "ato_ano": _texto(r.get("Ano_Ato_Ini"), "Ano_Ato_Ini", 4),
    }


def interpretar_classif(bruto: bytes, esperado: date, *, minimo: int = MINIMO_NCMS) -> dict:
    """Valida o retorno real antes de gerar referência; mantém descrição oficial e vigência."""
    dados = _objeto(bruto)
    if not isinstance(dados, dict):
        raise ValueError("Resposta Classif não é objeto")
    carimbo = _texto(dados.get("Data_Ultima_Atualizacao_NCM"), "Data_Ultima_Atualizacao_NCM", 40)
    if not carimbo.startswith("Vigente em ") or _data(carimbo.removeprefix("Vigente em ")) != esperado:
        raise ValueError("O Classif não confirmou a data de referência solicitada")
    ato = _texto(dados.get("Ato"), "Ato", 500)
    linhas = dados.get("Nomenclaturas")
    if not isinstance(linhas, list) or not linhas:
        raise ValueError("Lista Nomenclaturas ausente")
    vistos, folhas, nos = set(), {}, 0
    for r in linhas:
        if not isinstance(r, dict):
            raise ValueError("Nomenclatura inválida")
        codigo, item = _entrada(r, esperado)
        chave = codigo.replace(".", "")
        if chave in vistos:
            raise ValueError(f"NCM duplicado: {codigo}")
        vistos.add(chave)
        if CODIGO_FOLHA.fullmatch(codigo):
            folhas[chave] = item
        else:
            nos += 1
    if len(folhas) < minimo or not nos:
        raise ValueError(f"Possível resposta incompleta: {len(folhas)} folhas, {nos} nós")
    # A data da consulta e o hash dos bytes não entram na impressão semântica:
    # uma nova consulta diária idêntica não constitui uma mudança de regra.
    conteudo = {"ato": ato, "ncms": folhas}
    return {
        "versao_formato": 1, "fonte": FONTE, "data_referencia": esperado.isoformat(),
        "sha256_resposta": _sha(bruto), "sha256_conteudo": _sha(_json(conteudo)),
        "total_folhas": len(folhas), "total_nos": nos, **conteudo,
    }


def _anterior(manifesto: dict, atual: dict) -> dict:
    if manifesto.get("versao_formato") != 1 or manifesto.get("fonte") != FONTE:
        raise ValueError("Referência anterior incompatível")
    folhas = manifesto.get("ncms")
    if not isinstance(folhas, dict) or len(folhas) != manifesto.get("total_folhas"):
        raise ValueError("Contagem anterior inválida")
    if manifesto.get("sha256_conteudo") != _sha(_json({"ato": manifesto.get("ato"), "ncms": folhas})):
        raise ValueError("Referência anterior adulterada/corrompida")
    if date.fromisoformat(manifesto["data_referencia"]) > date.fromisoformat(atual["data_referencia"]):
        raise ValueError("Não é permitido retroceder a data da referência")
    # Se um erro de fonte omitir parte substancial da lista, não criar um lote
    # de remoções; não existe ação destrutiva mesmo quando o delta é pequeno.
    if len(atual["ncms"]) < 0.95 * len(folhas):
        raise ValueError("Variação abrupta do catálogo; revisão manual necessária")
    return folhas


def calcular_delta(atual: dict, anterior: dict | None = None, *, codigos_cadastro=()) -> dict:
    atuais = atual["ncms"]
    # O cadastro inicial contém descrições hierárquicas concatenadas;
    # portanto, só compara códigos. Alterações de descrição/ato/vigência
    # são verificadas entre duas referências oficiais, não contra o seed.
    if anterior is None:
        antigos = dict.fromkeys(codigos_cadastro)
        alterados = []
    else:
        antigos = _anterior(anterior, atual)
        alterados = [
            {"ncm": c, "antes": antigos[c], "depois": atuais[c]}
            for c in sorted(atuais.keys() & antigos.keys()) if antigos[c] != atuais[c]
        ]
    return {
        "base": "classif_anterior" if anterior is not None else "seed_mooduo",
        "sha256_anterior": anterior.get("sha256_conteudo") if anterior else None,
        "novos": sorted(atuais.keys() - antigos.keys()),
        "ausentes_revisar": sorted(antigos.keys() - atuais.keys()),
        "alterados_revisar": alterados,
        "ato_mudou": anterior is not None and anterior["ato"] != atual["ato"],
        "publicacao_automatica": False,
    }


class _SemRedirect(request.HTTPRedirectHandler):
    """A origem é fixa e pública; mudanças de rota devem ser verificadas."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def baixar_classif() -> bytes:
    opener = request.build_opener(_SemRedirect())
    req = request.Request(FONTE, headers={"Accept": "application/json", "User-Agent": "Mooduo-NCM-Referencia/1"})
    with opener.open(req, timeout=30) as resp:
        if resp.status != 200 or resp.headers.get_content_type() != "application/json":
            raise ValueError("Retorno Classif inesperado")
        dados = resp.read(LIMITE_BYTES + 1)
    if len(dados) > LIMITE_BYTES:
        raise ValueError("Arquivo Classif excede o limite")
    return dados


def _ler_limitado(path: Path) -> bytes:
    with path.open("rb") as arq:
        bruto = arq.read(LIMITE_BYTES + 1)
    if len(bruto) > LIMITE_BYTES:
        raise ValueError("Arquivo excede o limite")
    return bruto


def _codigos_csv(path: Path) -> set[str]:
    with path.open(encoding="utf-8", newline="") as arq:
        codigos = {r["codigo"] for r in csv.DictReader(arq, delimiter=";")}
    if not codigos or not all(re.fullmatch("[0-9]{8}", c) for c in codigos):
        raise ValueError("Seed NCM inválido")
    return codigos


def estagiar(diretorio: Path, atual: dict, delta: dict) -> Path:
    """Grava candidato imutável e atômico; nunca escreve em banco/seed."""
    diretorio.mkdir(parents=True, exist_ok=True)
    # Identidade inclui o delta: duas análises de bases distintas não
    # sobrescrevem uma à outra. Manifesto anterior é explícito.
    pacote = {**atual, "delta": delta}
    bruto = _json(pacote)
    destino = diretorio / f"classif-{atual['data_referencia']}-{_sha(bruto)}.json"
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=diretorio, prefix=".classif-", delete=False) as arq:
            temp = Path(arq.name)
            arq.write(bruto)
            arq.flush()
            os.fsync(arq.fileno())
        # hard link no mesmo filesystem: não sobrescreve um candidato
        # já gravado e nunca expõe um pacote incompleto.
        try:
            os.link(temp, destino)
        except FileExistsError:
            if _ler_limitado(destino) != bruto:
                raise ValueError("Colisão de manifesto")
        return destino
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def principal(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--arquivo", type=Path, help="JSON oficial já baixado; sem este campo, consulta Classif")
    parser.add_argument("--data", type=date.fromisoformat, default=datetime.now(ZoneInfo("America/Sao_Paulo")).date())
    parser.add_argument("--seed", type=Path, default=CSV_PADRAO)
    parser.add_argument("--anterior", type=Path, help="Manifesto anterior do Classif, para delta semântico")
    parser.add_argument("--saida", type=Path, required=True, help="Diretório isolado de candidatos")
    args = parser.parse_args(argv)
    try:
        bruto = _ler_limitado(args.arquivo) if args.arquivo else baixar_classif()
        atual = interpretar_classif(bruto, args.data)
        anterior = _objeto(_ler_limitado(args.anterior)) if args.anterior else None
        delta = calcular_delta(atual, anterior, codigos_cadastro=_codigos_csv(args.seed) if anterior is None else ())
        caminho = estagiar(args.saida, atual, delta)
    except (ValueError, TypeError, KeyError, OSError) as exc:
        parser.exit(2, f"Classif não atualizado: {exc}\n")
    print(json.dumps({
        "referencia": atual["data_referencia"], "ato": atual["ato"],
        "sha256_resposta": atual["sha256_resposta"], "sha256_conteudo": atual["sha256_conteudo"],
        "total_ncm": atual["total_folhas"], "novos": len(delta["novos"]),
        "ausentes_revisar": len(delta["ausentes_revisar"]), "alterados_revisar": len(delta["alterados_revisar"]),
        "ato_mudou": delta["ato_mudou"], "manifesto": str(caminho),
        "publicacao_automatica": False,
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(principal())
