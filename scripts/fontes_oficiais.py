"""Fontes oficiais em cache local para a pesquisa de tributação (agendamento ``tributacao-ncm-lote``).

Documentos grandes (a TIPI tem 15 mil linhas; os anexos de ST têm centenas de páginas) NÃO cabem numa leitura por ferramenta de
internet (extração parcial, créditos gastos, nada devolvido). Aqui eles são baixados UMA vez dos sites oficiais e consultados
localmente, por NCM, em milissegundos e de graça.

Uso (Windows/Git Bash, Python do sistema; precisa de ``pip install --user openpyxl pypdf``):

    python scripts/fontes_oficiais.py tipi 84213100 22030000          # alíquota de IPI da TIPI, com fonte e base legal prontas
    python scripts/fontes_oficiais.py baixar <URL> [nome]             # baixa documento OFICIAL para o cache (domínios permitidos)
    python scripts/fontes_oficiais.py buscar <nome> <termo> [N]       # trechos (N linhas de contexto) onde o termo aparece
    python scripts/fontes_oficiais.py listar                          # o que há no cache
    python scripts/fontes_oficiais.py catalogo                        # documentos essenciais: o que já está em cache e o que buscar
    python scripts/fontes_oficiais.py registrar <chave> <arq> "<norma e vigência>"   # marca o documento baixado como pronto
    python scripts/fontes_oficiais.py falhou <chave> "<motivo>"       # 404 etc.: 3 falhas = indisponível (segue sem ele)
    python scripts/fontes_oficiais.py reabrir <chave>                 # volta a tentar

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


# Documentos que a pesquisa precisa ter em cache. O AGENTE descobre os endereços oficiais (busca) e registra cada um:
# a lista diz O QUE procurar, não onde está (endereços de lei e de SEFAZ mudam e dão 404).
ESSENCIAIS = [
    {"chave": "tipi", "descricao": "TIPI vigente (IPI) - Receita Federal", "etapa": "federal", "automatico": True},
    {"chave": "pis_cofins_geral", "etapa": "federal",
     "descricao": "Lei 10.637/2002 (PIS nao cumulativo) e Lei 10.833/2003 (COFINS nao cumulativa): regime geral, aliquotas e hipoteses"},
    {"chave": "pis_cofins_monofasico", "etapa": "federal",
     "descricao": "Regimes monofasicos: Lei 10.147/2000 (medicamentos, perfumaria, higiene), Lei 10.485/2002 (autopecas e veiculos), "
                  "Lei 13.097/2015 (bebidas) e a norma dos combustiveis, com os anexos de NCM"},
    {"chave": "pis_cofins_aliquota_zero", "etapa": "federal",
     "descricao": "Aliquota zero, isencao, suspensao (ex.: Lei 10.925/2004 e alteracoes; Lei 11.033/2004): listas de NCM"},
    {"chave": "icms_ro", "etapa": "icms",
     "descricao": "RICMS de Rondonia vigente e seus anexos de isencao/beneficios e de substituicao tributaria (SEFIN-RO)"},
    {"chave": "icms_ac", "etapa": "icms",
     "descricao": "RICMS do Acre vigente e seus anexos de isencao/beneficios e de substituicao tributaria (SEFAZ-AC)"},
    {"chave": "icms_mt", "etapa": "icms",
     "descricao": "RICMS de Mato Grosso vigente e seus anexos de isencao/beneficios e de substituicao tributaria (SEFAZ-MT)"},
    {"chave": "cest_convenio_142", "etapa": "cest",
     "descricao": "Convenio ICMS 142/2018 (CONFAZ) com anexos de CEST x NCM e as alteracoes vigentes; Convenio ICMS 35/2011 (MVA ajustada)"},
]
_ESTADO = PASTA / "catalogo_estado.json"
MAX_FALHAS = 3


def _estado() -> dict:
    return json.loads(_ESTADO.read_text(encoding="utf-8")) if _ESTADO.exists() else {}


def _grava_estado(e: dict) -> None:
    PASTA.mkdir(parents=True, exist_ok=True)
    _ESTADO.write_text(json.dumps(e, ensure_ascii=False, indent=1), encoding="utf-8")


def catalogo() -> dict:
    """O que falta ter em cache. ``pronto`` = a pesquisa por NCM ja pode rodar; ``proximas`` = o que o agente deve buscar agora."""
    e = _estado()
    itens, proximas = [], []
    for it in ESSENCIAIS:
        s = e.get(it["chave"], {})
        ok = s.get("estado") == "ok" or (it.get("automatico") and (PASTA / "tipi.xlsx").exists())
        estado = "ok" if ok else s.get("estado", "pendente")
        itens.append({**it, "estado": estado, "falhas": s.get("falhas", 0), "arquivos": s.get("arquivos", []), "norma": s.get("norma"),
                      "nota": s.get("nota")})
        if estado == "pendente":
            proximas.append(it["chave"])
    return {"pronto": all(i["estado"] in ("ok", "indisponivel") for i in itens), "proximas": proximas, "itens": itens,
            "regra": f"cada item: ate {MAX_FALHAS} falhas, depois fica indisponivel (as etapas que dependem dele ficam para depois)"}


def registrar(chave: str, arquivo: str, norma: str) -> dict:
    if chave not in {i["chave"] for i in ESSENCIAIS}:
        sys.exit(f"chave desconhecida: {chave} (use 'catalogo')")
    if not (PASTA / arquivo).exists():
        sys.exit(f"{arquivo} nao esta no cache; baixe antes")
    e = _estado()
    s = e.setdefault(chave, {})
    s["estado"] = "ok"
    s["arquivos"] = sorted(set(s.get("arquivos", [])) | {arquivo})
    s["norma"] = " | ".join(x for x in [s.get("norma"), norma] if x and (x not in (s.get("norma") or "")))[:1000]
    e[chave] = s
    _grava_estado(e)
    return {"registrado": chave, "arquivos": s["arquivos"]}


def falhou(chave: str, motivo: str) -> dict:
    e = _estado()
    s = e.setdefault(chave, {})
    s["falhas"] = s.get("falhas", 0) + 1
    s["nota"] = motivo[:300]
    if s["falhas"] >= MAX_FALHAS and s.get("estado") != "ok":
        s["estado"] = "indisponivel"
    _grava_estado(e)
    return {"chave": chave, "falhas": s["falhas"], "estado": s.get("estado", "pendente")}


def reabrir(chave: str) -> dict:
    e = _estado()
    e.pop(chave, None)
    _grava_estado(e)
    return {"reaberto": chave}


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


def _padroes(termo: str) -> list[tuple[str, str]]:
    """(nivel, padrao) do mais especifico ao mais geral. Leis listam NCM por posicao (33.03), subposicao (3303.00) ou completo."""
    d = re.sub(r"\D", "", termo)
    if len(d) == 8:
        return [("ncm completo", d), ("ncm completo", f"{d[:4]}.{d[4:6]}.{d[6:]}"), ("subposicao", f"{d[:4]}.{d[4:6]}"),
                ("subposicao", f"{d[:4]}.{d[4]}"), ("posicao", f"{d[:2]}.{d[2:4]}"), ("posicao", f"{d[:4]}.")]
    if len(d) == 7:
        return [("cest", d), ("cest", f"{d[:2]}.{d[2:5]}.{d[5:]}")]
    return [("texto", termo)]


def buscar(nome: str, termo: str, contexto: int = 2, limite: int = 12) -> dict:
    """Procura o termo no documento. Para NCM tenta do mais especifico (8 digitos) ao mais geral (posicao 33.03 e subposicao 3303.00):
    lei de regime monofasico/aliquota zero costuma listar a POSICAO, nao o NCM inteiro. Cada ocorrencia diz o nivel em que casou:
    'posicao' ou 'subposicao' so vale se o texto cobre o NCM (leia o trecho: pode ser excecao/exclusao)."""
    arq = PASTA / nome
    if not arq.exists():
        sys.exit(f"nao ha {nome} no cache; use 'baixar' (ou 'listar')")
    linhas = _texto(arq)
    achados, vistos = [], set()
    for nivel, padrao in _padroes(termo):
        for i, (pag, linha) in enumerate(linhas):
            if padrao in linha and (pag, i) not in vistos:
                vistos.add((pag, i))
                achados.append({"nivel": nivel, "padrao": padrao, "pagina": pag,
                                "trecho": [x for _, x in linhas[max(0, i - contexto): i + contexto + 1]]})
                if len(achados) >= limite:
                    break
        if len(achados) >= limite or (achados and nivel == "ncm completo"):
            break
    return {"documento": nome, "fonte": _meta(arq).get("url"), "termo": termo, "ocorrencias": achados,
            "dica": None if achados else "nenhuma ocorrencia (NCM, subposicao ou posicao): se o documento foi lido por inteiro, "
                                         "isto indica que o texto nao trata deste NCM"}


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
    elif a[0] == "catalogo":
        r = catalogo()
    elif a[0] == "registrar":
        r = registrar(a[1], a[2], a[3] if len(a) > 3 else "")
    elif a[0] == "falhou":
        r = falhou(a[1], a[2] if len(a) > 2 else "")
    elif a[0] == "reabrir":
        r = reabrir(a[1])
    else:
        r = listar()
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(r, ensure_ascii=False, indent=1))
