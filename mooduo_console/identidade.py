"""Quem está usando o console. **Falha fechada**: sem JWT válido do Access, 401; e-mail fora da equipe, 403.

* ``access`` (padrão): valida o JWT ``Cf-Access-Jwt-Assertion`` (``access.py``) e busca o e-mail na equipe (``equipe.py``).
  Exige MOODUO_CONSOLE_ACCESS_TEAM e MOODUO_CONSOLE_ACCESS_AUD; sem eles, 401 para todos.
* ``dev`` (MOODUO_CONSOLE_IDENTIDADE=dev): pessoas FICTÍCIAS, só para ver o visual; recusado com MOODUO_AMBIENTE=producao.
"""

from __future__ import annotations

import os

from fastapi import HTTPException, Request

from .access import Chaves, ChavesAccess, ConfigAccess, JwtInvalido, config_do_ambiente, validar
from .equipe import Equipe, EquipeEnv, Membro

_TODAS = ("vendedor", "implantador", "tecnico", "suporte", "admin")
_DEV = {
    "vendedor": Membro("marina@exemplo.invalid", "Marina Souza", _TODAS),
    "implantador": Membro("rafael@exemplo.invalid", "Rafael Lima", _TODAS),
    "tecnico": Membro("paulo@exemplo.invalid", "Paulo Reis", _TODAS),
    "suporte": Membro("carla@exemplo.invalid", "Carla Mendes", _TODAS),
}
_CARGO_DEV = {"vendedor": "Vendedora", "implantador": "Implantador", "tecnico": "Técnico", "suporte": "Suporte"}


def cargo(m: Membro, visao: str) -> str:
    return _CARGO_DEV.get(visao, m.cargo) if m.email.endswith("@exemplo.invalid") else m.cargo


class Identidade:
    def __init__(self, chaves: Chaves | None = None, cfg: ConfigAccess | None = None, equipe: Equipe | None = None):
        self.cfg = cfg if cfg is not None else config_do_ambiente()
        self.chaves = chaves if chaves is not None else (ChavesAccess(self.cfg.dominio_time) if self.cfg else None)
        self.equipe = equipe if equipe is not None else EquipeEnv()

    def membro(self, request: Request) -> Membro:
        modo = (os.getenv("MOODUO_CONSOLE_IDENTIDADE") or "").strip().lower()
        if modo == "dev" and (os.getenv("MOODUO_AMBIENTE") or "").strip().lower() != "producao":
            return _DEV.get(request.query_params.get("visao") or "", _DEV["vendedor"])
        if not (self.cfg and self.chaves):
            raise HTTPException(401, "Acesso não configurado")
        try:
            claims = validar(request.headers.get("Cf-Access-Jwt-Assertion"), self.chaves, self.cfg)
        except JwtInvalido as e:
            raise HTTPException(401, "Acesso negado") from e
        m = self.equipe.buscar(claims["email"])
        if m is None:
            raise HTTPException(403, "Você não faz parte da equipe")
        return m
