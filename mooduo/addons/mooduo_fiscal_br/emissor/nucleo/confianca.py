"""Cadeias de confiança ICP-Brasil para falar com a SEFAZ (TLS).

Os autorizadores (SVRS, entre outros) usam certificado de servidor da ICP-Brasil, que as lojas de certificados do
Linux/Docker não trazem. Os certificados da pasta ``config/cadeias_icp/`` (raízes/intermediárias oficiais, com SHA-256
registrados no LEIAME) são acrescentados SÓ ao contexto TLS das conexões fiscais; a verificação do servidor continua
ligada (nunca se desliga ``verify``).
"""

from __future__ import annotations

import ssl
from pathlib import Path

PASTA = Path(__file__).resolve().parent.parent / "config" / "cadeias_icp"


def pem_das_cadeias() -> str:
    return "\n".join(f.read_text(encoding="ascii") for f in sorted(PASTA.glob("*.pem")))


def aplicar(ctx: ssl.SSLContext) -> ssl.SSLContext:
    """Soma as cadeias ICP-Brasil às autoridades já confiadas por ``ctx``."""
    pem = pem_das_cadeias()
    if pem.strip():
        ctx.load_verify_locations(cadata=pem)
    return ctx
