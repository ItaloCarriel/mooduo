"""Instala e versiona os artefatos OFICIAIS do emissor fiscal (pacotes XSD e OpenAPI da NFS-e Nacional).

Nada é baixado sem você pedir: o script só acessa a rede com ``--url`` explícito (as URLs dos pacotes mudam e
os portais da SEFAZ nem sempre dão link direto; copie o link do portal oficial). O caminho mais seguro é baixar o
.zip pelo navegador no portal oficial e instalar com ``--zip``.

Uso:
  python scripts/fiscal_baixar_artefatos.py --conferir
  python scripts/fiscal_baixar_artefatos.py --doc nfe --pacote PL_010 --zip C:/Downloads/PL_010.zip
  python scripts/fiscal_baixar_artefatos.py --doc cte --pacote PL_CTe_400 --url https://.../PL_CTe_400.zip
  python scripts/fiscal_baixar_artefatos.py --openapi --url https://<host-do-ADN>/Swagger/contribuintesissqn/docs/v1/swagger.json

Cada instalação registra origem, data e SHA-256 em emissor/xsd/artefatos.lock.json (o que foi usado fica
rastreável). Os arquivos extraídos entram em emissor/xsd/<doc>/<pacote>/ (ou onde MOODUO_FISCAL_XSD apontar).
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import io
import json
import sys
import zipfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import matriz, xsd  # noqa: E402


def _extrair(dados: bytes, destino: Path) -> int:
    destino.mkdir(parents=True, exist_ok=True)
    n = 0
    raiz = destino.resolve()
    with zipfile.ZipFile(io.BytesIO(dados)) as z:
        for info in z.infolist():
            if info.is_dir():
                continue
            alvo = (destino / info.filename).resolve()
            if raiz not in alvo.parents:                       # zip-slip
                raise SystemExit(f"entrada suspeita no zip, abortado: {info.filename}")
            alvo.parent.mkdir(parents=True, exist_ok=True)
            alvo.write_bytes(z.read(info))
            n += 1
    # muitos pacotes vêm com uma pasta única por dentro: sobe o conteúdo um nível
    filhos = [p for p in destino.iterdir()]
    if len(filhos) == 1 and filhos[0].is_dir():
        pasta = filhos[0]
        for item in list(pasta.iterdir()):
            item.rename(destino / item.name)
        pasta.rmdir()
    return n


def _registrar(chave: str, origem: str, sha: str, extra: dict) -> None:
    lock = matriz.PASTA_XSD / "artefatos.lock.json"
    atual = json.loads(lock.read_text(encoding="utf-8")) if lock.exists() else {}
    atual[chave] = {"origem": origem, "sha256": sha, "em": dt.datetime.now().isoformat(timespec="seconds"), **extra}
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_text(json.dumps(atual, indent=2, ensure_ascii=False), encoding="utf-8")


def _obter(args) -> tuple[bytes, str]:
    if args.zip or args.arquivo:
        caminho = Path(args.zip or args.arquivo)
        return caminho.read_bytes(), str(caminho)
    if args.url:
        import httpx

        r = httpx.get(args.url, timeout=120, follow_redirects=True)
        r.raise_for_status()
        return r.content, args.url
    raise SystemExit("informe --zip <arquivo> ou --url <endereço>")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--conferir", action="store_true", help="lista XSD esperados pela matriz e ainda ausentes")
    ap.add_argument("--doc", help="nfe | nfce | cte | mdfe | nfse_nacional")
    ap.add_argument("--pacote", help="id do pacote na matriz (ex.: PL_010)")
    ap.add_argument("--zip", help="pacote .zip já baixado do portal oficial")
    ap.add_argument("--arquivo", help="(com --openapi) swagger.json local")
    ap.add_argument("--url", help="endereço do pacote/OpenAPI (só então a rede é usada)")
    ap.add_argument("--openapi", action="store_true", help="guarda a OpenAPI da NFS-e Nacional")
    args = ap.parse_args()

    if args.conferir:
        falta = xsd.faltando()
        pend = [f"{d}/{p.id}" for d in matriz.documentos() for p in matriz.pacotes(d) if p.verificar]
        print("XSD oficiais ausentes:" if falta else "Todos os XSD esperados estão presentes.")
        for f in falta:
            print("  -", f)
        print("\nEntradas da matriz ainda marcadas verificar: true (conferir no pacote/NT oficial):")
        for f in pend:
            print("  -", f)
        return 1 if falta else 0

    dados, origem = _obter(args)
    sha = hashlib.sha256(dados).hexdigest()
    if args.openapi:
        destino = matriz.PASTA_XSD / "nfse_nacional" / "openapi" / "swagger.json"
        json.loads(dados)                                       # tem de ser JSON válido
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_bytes(dados)
        _registrar("nfse_nacional/openapi", origem, sha, {"arquivo": str(destino.relative_to(matriz.PASTA_XSD))})
        print(f"OpenAPI guardada em {destino} (sha256 {sha[:16]}…)")
        return 0
    if not (args.doc and args.pacote):
        raise SystemExit("informe --doc e --pacote")
    p = matriz.pacote_vigente(args.doc, forcar=args.pacote)
    n = _extrair(dados, p.pasta)
    _registrar(f"{args.doc}/{args.pacote}", origem, sha, {"arquivos": n})
    print(f"{n} arquivo(s) extraídos em {p.pasta} (sha256 {sha[:16]}…)")
    falta = [f for f in xsd.faltando(args.doc) if f"/{args.pacote}/" in f]
    if falta:
        print("Atenção: a matriz espera estes arquivos de entrada e o pacote não os trouxe; confira os nomes "
              "(emissor/config/matriz_versoes.yaml):")
        for f in falta:
            print("  -", f)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
