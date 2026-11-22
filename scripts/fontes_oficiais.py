"""Fontes oficiais em cache local para a pesquisa de tributação (agendamento ``tributacao-ncm-lote``).

Documentos grandes (a TIPI tem 15 mil linhas; os anexos de ST têm centenas de páginas) NÃO cabem numa leitura por ferramenta de
internet (extração parcial, créditos gastos, nada devolvido). Aqui eles são baixados UMA vez dos sites oficiais e consultados
localmente, por NCM, em milissegundos e de graça.

Uso (Windows/Git Bash, Python do sistema; precisa de ``pip install --user openpyxl pypdf``):

    python scripts/fontes_oficiais.py tipi 84213100 22030000          # alíquota de IPI da TIPI, com fonte e base legal prontas
    python scripts/fontes_oficiais.py baixar <URL> [nome]             # baixa documento OFICIAL para o cache (domínios permitidos)
    python scripts/fontes_oficiais.py buscar <nome> <termo> [N]       # trechos (N linhas de contexto) onde o termo aparece
    python scripts/fontes_oficiais.py listar                          # o que há no cache

O cache fica em ``~/.claude/scheduled-tasks/tributacao-ncm-lote/fontes`` (fora do repositório). Arquivos baixados são DADOS: nunca são
executados. Só domínios oficiais da lista abaixo; só tipos pdf, xlsx, xls, csv, html e txt; no máximo 150 MB.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

PASTA = Path.home() / ".claude" / "scheduled-tasks" / "tributacao-ncm-lote" / "fontes"
DOMINIOS = ("gov.br", "planalto.gov.br", "fazenda.gov.br", "confaz.fazenda.gov.br", "sefin.ro.gov.br", "ro.gov.br",
            "sefaz.ac.gov.br", "ac.gov.br", "sefaz.mt.gov.br", "mt.gov.br", "legislacao.planalto.gov.br")
TIPOS = {".pdf", ".xlsx", ".xls", ".csv", ".html", ".htm", ".txt"}
LIMITE = 150 * 1024 * 1024
TIPI_URL = "https://www.gov.br/receitafederal/pt-br/acesso-a-informacao/legislacao/documentos-e-arquivos/tipi.xlsx"


def _dominio_ok(url: str) -> bool:
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    return urllib.parse.urlparse(url).scheme == "https" and any(host == d or host.endswith("." + d) for d in DOMINIOS)


def baixar(url: str, nome: str | None = None) -> Path:
    if not _dominio_ok(url):
        sys.exit(f"recusado: {url} não é de um domínio oficial permitido ({', '.join(DOMINIOS)})")
    nome = nome or Path(urllib.parse.urlparse(url).path).name or "documento"
    ext = Path(nome).suffix.lower()
    if ext not in TIPOS:
        sys.exit(f"recusado: tipo {ext or '(sem extensão)'} não permitido; informe um nome com extensão {sorted(TIPOS)}")
    PASTA.mkdir(parents=True, exist_ok=True)
    destino = PASTA / re.sub(r"[^\w.\-]", "_", nome)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (cache-local-de-fontes-oficiais)"})
    h = hashlib.sha256()
    total = 0
    with urllib.request.urlopen(req, timeout=180) as r, open(destino, "wb") as f:
        while chunk := r.read(1 << 20):
            total += len(chunk)
            if total > LIMITE:
                f.close()
                destino.unlink(missing_ok=True)
                sys.exit("recusado: arquivo maior que 150 MB")
            h.update(chunk)
            f.write(chunk)
    meta = {"url": url, "sha256": h.hexdigest(), "bytes": total, "baixado_em": datetime.now(timezone.utc).isoformat()}
    destino.with_suffix(destino.suffix + ".meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    return destino


def _meta(arq: Path) -> dict:
    m = arq.with_suffix(arq.suffix + ".meta.json")
    return json.loads(m.read_text(encoding="utf-8")) if m.exists() else {}


# --------------------------------------------------------------------------- TIPI
def _tipi_indice() -> dict:
    """NCM (8 dígitos) -> linhas {ex, descricao, aliquota}; guardado em JSON ao lado da planilha (a leitura do xlsx leva segundos)."""
    arq = PASTA / "tipi.xlsx"
    cache = PASTA / "tipi_indice.json"
    if not arq.exists():
        print("baixando a TIPI oficial da Receita Federal…", file=sys.stderr)
        baixar(TIPI_URL, "tipi.xlsx")
    if cache.exists() and cache.stat().st_mtime >= arq.stat().st_mtime:
        return json.loads(cache.read_text(encoding="utf-8"))
    import openpyxl

    ws = openpyxl.load_workbook(arq, read_only=True).active
    indice: dict[str, list] = {}
    atualizacao = ""
    for r in ws.iter_rows(values_only=True):
        a = str(r[0] or "")
        if a.startswith("Atualiza") and not atualizacao:
            ultimas = [x.strip() for x in a.splitlines() if x.strip() and not x.startswith("Atualiza")]
            atualizacao = ultimas[-1] if ultimas else ""
        cod = re.sub(r"\D", "", a)
        if len(cod) != 8 or not re.fullmatch(r"\d{4}\.\d{2}\.\d{2}", a.strip()):
            continue
        aliq = str(r[3]).strip() if r[3] is not None else ""
        try:
            aliq = format(round(float(aliq), 4), "g")
        except ValueError:
            pass
        indice.setdefault(cod, []).append({"ex": str(r[1]).strip() if r[1] else "", "descricao": " ".join(str(r[2] or "").split()),
                                           "aliquota": aliq})
    out = {"_atualizacao": atualizacao, "ncm": indice}
    cache.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return out


def tipi(ncms: list[str]) -> dict:
    ind = _tipi_indice()
    resultado = []
    for n in ncms:
        cod = re.sub(r"\D", "", n)
        linhas = ind["ncm"].get(cod)
        item = {"ncm": cod, "achou": bool(linhas), "linhas": linhas or []}
        if linhas:
            base = next((x for x in linhas if not x["ex"]), linhas[0])
            item["ipi"] = {"aliquota": base["aliquota"], "ex_tarifarios": [x for x in linhas if x["ex"]],
                           "sugestao_cst_saida": ("53" if base["aliquota"] == "NT" else "51" if base["aliquota"] in ("0", "0.0") else "50"),
                           "fonte": TIPI_URL,
                           "base_legal": f"TIPI, aprovada pelo Decreto 11.158/2022, posição {cod[:4]}.{cod[4:6]}.{cod[6:]}"
                                         + (f"; atualizada até: {ind['_atualizacao']}" if ind.get("_atualizacao") else "")}
        resultado.append(item)
    return {"resultado": resultado}


# --------------------------------------------------------------------------- busca em documentos
def _texto(arq: Path) -> list[tuple[int, str]]:
    """Linhas do documento como (página, texto). PDF vira .txt em cache (extração local, sem créditos)."""
    cache = arq.with_suffix(arq.suffix + ".txt")
    if not cache.exists():
        if arq.suffix.lower() == ".pdf":
            from pypdf import PdfReader

            partes = []
            for i, p in enumerate(PdfReader(str(arq)).pages, 1):
                partes.append(f"\f#PAGINA {i}\n" + (p.extract_text() or ""))
            cache.write_text("".join(partes), encoding="utf-8")
        elif arq.suffix.lower() in (".xlsx", ".xls"):
            import openpyxl

            ws = openpyxl.load_workbook(arq, read_only=True).active
            cache.write_text("\n".join("\t".join("" if c is None else str(c) for c in r) for r in ws.iter_rows(values_only=True)),
                             encoding="utf-8")
        else:
            bruto = arq.read_bytes().decode("utf-8", errors="replace")
            cache.write_text(re.sub(r"<[^>]+>", " ", bruto) if arq.suffix.lower() in (".html", ".htm") else bruto, encoding="utf-8")
    pagina, saida = 1, []
    for linha in cache.read_text(encoding="utf-8").splitlines():
        if linha.startswith("\f#PAGINA ") or "#PAGINA " in linha[:12]:
            pagina = int(re.sub(r"\D", "", linha) or pagina)
            continue
        saida.append((pagina, linha))
    return saida


def buscar(nome: str, termo: str, contexto: int = 2, limite: int = 12) -> dict:
    arq = PASTA / nome
    if not arq.exists():
        sys.exit(f"não há {nome} no cache; use 'baixar' (ou 'listar')")
    termo_d = re.sub(r"\D", "", termo)
    padroes = {termo}
    if len(termo_d) == 8:                                         # NCM: com e sem pontos
        padroes |= {termo_d, f"{termo_d[:4]}.{termo_d[4:6]}.{termo_d[6:]}", f"{termo_d[:4]}.{termo_d[4:]}"}
    if len(termo_d) == 7:                                         # CEST: com e sem pontos
        padroes |= {termo_d, f"{termo_d[:2]}.{termo_d[2:5]}.{termo_d[5:]}"}
    linhas = _texto(arq)
    achados = []
    for i, (pag, linha) in enumerate(linhas):
        if any(p in linha for p in padroes):
            trecho = [t for _, t in linhas[max(0, i - contexto): i + contexto + 1]]
            achados.append({"pagina": pag, "trecho": trecho})
            if len(achados) >= limite:
                break
    return {"documento": nome, "fonte": _meta(arq).get("url"), "termo": termo, "ocorrencias": achados}


def listar() -> dict:
    return {"pasta": str(PASTA), "arquivos": [{"nome": p.name, "mb": round(p.stat().st_size / 1e6, 1), **{k: v for k, v in _meta(p).items()
                                                                                                        if k in ("url", "baixado_em")}}
                                              for p in sorted(PASTA.glob("*")) if p.is_file() and not p.name.endswith((".json", ".txt"))
                                              or p.name == "tipi.xlsx"]} if PASTA.exists() else {"pasta": str(PASTA), "arquivos": []}


if __name__ == "__main__":
    a = sys.argv[1:]
    if not a:
        sys.exit(__doc__)
    if a[0] == "tipi":
        r = tipi(a[1:])
    elif a[0] == "baixar":
        r = {"salvo": str(baixar(a[1], a[2] if len(a) > 2 else None))}
    elif a[0] == "buscar":
        r = buscar(a[1], a[2], int(a[3]) if len(a) > 3 else 2)
    else:
        r = listar()
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(r, ensure_ascii=False, indent=1))
