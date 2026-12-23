"""Verifica se uma instalação com Ponto deve ser promovida, sem login ou escrita."""

from __future__ import annotations

import argparse
import json
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, build_opener

ROTAS = ("/ponto", "/ponto/registros", "/ponto/cadastros/jornadas", "/ponto/cadastros/vinculos")


class SemRedirecionar(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def checar(origem: str, timeout: float) -> list[tuple[str, bool, str]]:
    """Exige saúde do banco e que as rotas protegidas redirecionem ao login."""
    base = urlsplit(origem)
    if (base.scheme not in ("http", "https") or not base.hostname or base.username is not None
            or base.password is not None or base.path not in ("", "/") or base.query or base.fragment):
        raise ValueError("Informe apenas a origem HTTP(S), sem caminho ou credencial.")
    abrir = build_opener(SemRedirecionar()).open
    resultados = []
    for rota in ("/health", *ROTAS):
        try:
            with abrir(origem.rstrip("/") + rota, timeout=timeout) as resp:
                if rota != "/health":
                    resultados.append((rota, False, f"HTTP {resp.status}: esperava redirecionamento ao login"))
                    continue
                corpo = json.loads(resp.read(32_768))
                ok = resp.status == 200 and isinstance(corpo, dict) and corpo.get("status") == "ok"
                resultados.append((rota, ok, "serviço saudável" if ok else "resposta de saúde inesperada"))
        except HTTPError as exc:
            with exc:
                local = urlsplit(exc.headers.get("Location", ""))
                ok = (rota != "/health" and exc.code in (302, 303, 307, 308)
                      and not local.scheme and not local.netloc and local.path == "/login")
                resultados.append((rota, ok, "solicita login" if ok else f"HTTP {exc.code} inesperado"))
        except (URLError, OSError, ValueError):
            resultados.append((rota, False, "sem resposta válida"))
    return resultados


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origem", help="Ex.: http://localhost:8180")
    parser.add_argument("--timeout", type=float, default=5, help="Segundos por requisição")
    args = parser.parse_args(argv)
    if not 0 < args.timeout <= 60:
        parser.error("--timeout deve ser maior que 0 e no máximo 60 segundos")
    try:
        resultados = checar(args.origem, args.timeout)
    except ValueError as exc:
        parser.error(str(exc))
    for rota, ok, mensagem in resultados:
        print(f"{'OK' if ok else 'FALHA'} {rota}: {mensagem}")
    return 0 if all(ok for _, ok, _ in resultados) else 1


if __name__ == "__main__":
    raise SystemExit(main())
