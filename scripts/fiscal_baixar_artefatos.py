"""Instala e versiona os artefatos OFICIAIS do emissor fiscal (pacotes XSD e OpenAPI da NFS-e Nacional).

Origens: ``emissor/config/fontes_xsd.yaml`` (portais oficiais). A rede só é usada quando você pede.

  python scripts/fiscal_baixar_artefatos.py --listar
  python scripts/fiscal_baixar_artefatos.py --instalar nfe/PL_010h          # baixa dos portais e instala
  python scripts/fiscal_baixar_artefatos.py --instalar-todos
  python scripts/fiscal_baixar_artefatos.py --instalar nfe/PL_010h --zip a.zip --zip b.zip   # zips já baixados
  python scripts/fiscal_baixar_artefatos.py --openapi --url https://<host-do-ADN>/<caminho>/swagger.json
  python scripts/fiscal_baixar_artefatos.py --conferir

Cada pacote vira UMA pasta plana em emissor/xsd/<doc>/<pacote>/ (os zips são aplicados em ordem, o posterior
sobrepõe o anterior). Origem, data e SHA-256 de cada zip ficam em emissor/xsd/artefatos.lock.json.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import io
import json
import re
import shutil
import sys
import zipfile
from pathlib import Path

import yaml

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import matriz, xsd  # noqa: E402

FONTES = matriz.PASTA_CONFIG / "fontes_xsd.yaml"


def _fontes() -> dict:
    return (yaml.safe_load(FONTES.read_text(encoding="utf-8")) or {}).get("pacotes", {})


def _baixar(url: str) -> bytes:
    import httpx

    with httpx.Client(follow_redirects=True, timeout=120, headers={"User-Agent": "Mozilla/5.0"}) as c:
        r = c.get(url)          # o portal da NF-e exige o cookie de sessão que ele mesmo devolve
        r.raise_for_status()
        if not r.content.startswith(b"PK"):
            raise SystemExit(f"{url} não devolveu um .zip (recebi {r.headers.get('content-type')}); "
                             "baixe pelo navegador e use --zip")
        return r.content


def _aplicar(dados: bytes, destino: Path, somente_pasta: str = "") -> list[str]:
    """Extrai os .xsd achatados em ``destino``. Devolve os nomes gravados."""
    destino.mkdir(parents=True, exist_ok=True)
    gravados = []
    with zipfile.ZipFile(io.BytesIO(dados)) as z:
        for info in z.infolist():
            nome = info.filename
            if info.is_dir() or not nome.lower().endswith(".xsd"):
                continue                                           # só XSD (descarta .pdf, .bak etc.)
            if somente_pasta and "/" + somente_pasta not in "/" + nome:
                continue
            base = re.sub(r"\s+(\.xsd)$", r"\1", Path(nome).name, flags=re.I)   # "e112120_v1.00 .xsd" -> sem espaço
            if base.startswith(".") or "/" in base or "\\" in base:
                raise SystemExit(f"nome suspeito no zip: {nome}")
            alvo = (destino / base).resolve()
            if destino.resolve() not in alvo.parents:               # zip-slip
                raise SystemExit(f"entrada suspeita no zip, abortado: {nome}")
            alvo.write_bytes(z.read(info))
            gravados.append(base)
    return gravados


def _registrar(chave: str, entradas: list[dict]) -> None:
    lock = matriz.PASTA_XSD / "artefatos.lock.json"
    atual = json.loads(lock.read_text(encoding="utf-8")) if lock.exists() else {}
    atual[chave] = {"instalado_em": dt.datetime.now().isoformat(timespec="seconds"), "zips": entradas}
    lock.write_text(json.dumps(atual, indent=2, ensure_ascii=False), encoding="utf-8")


def instalar(chave: str, zips_locais: list[str] | None = None) -> None:
    cfg = _fontes().get(chave)
    if cfg is None:
        raise SystemExit(f"pacote {chave!r} não está em fontes_xsd.yaml (há: {sorted(_fontes())})")
    destino = matriz.PASTA_XSD / chave
    if destino.exists():
        shutil.rmtree(destino)                                      # instalação limpa: não sobra arquivo antigo
    destino.mkdir(parents=True)
    if zips_locais:     # zips já baixados: só o núcleo, aplicados na ordem dada
        fontes = [{"nome": Path(z).name, "_dados": Path(z).read_bytes(), "url": str(z)} for z in zips_locais]
    else:
        fontes = cfg["fontes"]
    cache: dict[str, bytes] = {}
    entradas = []
    for f in fontes:
        dados = f.get("_dados") or cache.setdefault(f["url"], None) or _baixar(f["url"])
        cache[f["url"]] = dados                                    # o mesmo zip pode alimentar duas subpastas
        sub = f.get("subpasta", "")
        n = len(_aplicar(dados, destino / sub if sub else destino, f.get("somente_pasta", "")))
        entradas.append({"nome": f["nome"], "origem": f["url"], "subpasta": sub, "sha256": hashlib.sha256(dados).hexdigest(),
                         "xsd": n})
        print(f"  {f['nome']} -> {sub or '.'}: {n} xsd")
    _registrar(chave, entradas)
    print(f"{chave}: {len(list(destino.rglob('*.xsd')))} arquivos em {destino}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--listar", action="store_true")
    ap.add_argument("--conferir", action="store_true", help="XSD esperados pela matriz e ainda ausentes")
    ap.add_argument("--instalar", metavar="DOC/PACOTE")
    ap.add_argument("--instalar-todos", action="store_true")
    ap.add_argument("--zip", action="append", help="zip já baixado (repetível; aplicados na ordem dada)")
    ap.add_argument("--openapi", action="store_true", help="guarda a OpenAPI/Swagger da NFS-e Nacional (use com --url)")
    ap.add_argument("--url")
    args = ap.parse_args()

    if args.listar:
        for k, v in _fontes().items():
            print(f"{k}\n    {v['descricao']}  ({len(v['fontes'])} zip)")
        return 0
    if args.conferir:
        falta = xsd.faltando()
        print("XSD oficiais ausentes:" if falta else "Todos os XSD esperados estão presentes.")
        for f in falta:
            print("  -", f)
        return 1 if falta else 0
    if args.instalar_todos:
        for k in _fontes():
            print(k)
            instalar(k)
        return 0
    if args.instalar:
        instalar(args.instalar, args.zip)
        return 0
    if args.openapi:
        if not args.url:
            raise SystemExit("informe --url do swagger.json")
        import httpx

        r = httpx.get(args.url, timeout=60, follow_redirects=True)
        r.raise_for_status()
        json.loads(r.content)
        destino = matriz.PASTA_XSD / "nfse_nacional" / "openapi" / "swagger.json"
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_bytes(r.content)
        _registrar("nfse_nacional/openapi", [{"nome": "swagger.json", "origem": args.url,
                                              "sha256": hashlib.sha256(r.content).hexdigest()}])
        print(f"OpenAPI guardada em {destino}")
        return 0
    ap.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
