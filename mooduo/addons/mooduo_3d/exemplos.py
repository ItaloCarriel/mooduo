"""Personalizador 3D, E4b: os 5 modelos de exemplo (receitas_exemplo/*.json) como RASCUNHO da empresa.

Regra do Arquiteto (E4b): nenhuma migração publica modelo global e os exemplos entram só como rascunho, pelo código.
Quem publica é o Administrador do 3D, pela administração (E5), depois de conferir. Esta função não é chamada por
migração nem na instalação: é para a administração ou para o ambiente de teste (``semear_exemplos(env)``).
Os 5 exemplos já publicados em produção não são tocados (decisão do Italo, 15/12): a função só cria o que falta na
empresa do ambiente e nunca altera nem despublica um modelo que já existe.
"""

from __future__ import annotations

import json
from pathlib import Path

from mooduo.orm.domain import Filter

PASTA = Path(__file__).resolve().parent / "receitas_exemplo"
PREFIXO = "exemplo-"
NOMES = {"chaveiro_nome": "Chaveiro com nome", "enfeite_natal": "Enfeite de Natal", "medalhao_texto": "Medalhão com texto",
         "placa_nome": "Placa de nome", "tag_pet": "Tag de pet"}


def receitas_exemplo() -> dict[str, tuple[str, dict]]:
    """{código: (nome, receita)} dos exemplos que vêm com o módulo, em ordem de arquivo."""
    return {PREFIXO + p.stem.replace("_", "-"): (NOMES.get(p.stem, p.stem), json.loads(p.read_text(encoding="utf-8")))
            for p in sorted(PASTA.glob("*.json"))}


def semear_exemplos(env) -> list[str]:
    """Cria, na empresa do ambiente, os exemplos que ainda não existem, como rascunho (versão 1, não publicada).
    Devolve os códigos criados. Idempotente; não publica nem altera nada que já existe."""
    env.acesso.exigir("m3d.modelo", "create")
    criados = []
    for codigo, (nome, receita) in receitas_exemplo().items():
        if env["m3d.modelo"].search_count(Filter.eq("codigo", codigo)):
            continue
        m = env["m3d.modelo"].create({"codigo": codigo, "nome": nome, "estado": "rascunho"})
        env["m3d.modelo_versao"].create({"modelo_id": m.id, "numero": 1, "receita": receita})
        criados.append(codigo)
    return criados
