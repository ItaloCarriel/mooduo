"""Padronização L4: cantos do CSS de módulo pelos tokens (--radius-s/m/l/pill)."""
from pathlib import Path
import re

S = Path(__file__).resolve().parents[1] / "mooduo" / "web" / "static"
ARQUIVOS = ["chat.css", "agenda.css", "mensagens.css", "devmodal.css", "petshop_termos.css",
            "busca.css", "importar.css", "relatorio.css", "conversa.css"]


def test_sem_raio_literal_fora_do_padrao():
    for nome in ARQUIVOS:
        css = (S / nome).read_text(encoding="utf-8")
        for valor in re.findall(r"border-radius:\s*([^;}]+)", css):
            for parte in re.sub(r"var\([^)]*\)", "", valor).split():
                assert parte in ("0", "50%"), (nome, valor)


def test_contadores_e_passos_em_pilula():
    assert "border-radius: var(--radius-pill)" in (S / "importar.css").read_text(encoding="utf-8")
    chat = (S / "chat.css").read_text(encoding="utf-8")
    assert re.search(r"\.ch-nao-lidas[^}]*border-radius: var\(--radius-pill\)", chat)
    assert re.search(r"\.ch-reacao[^}]*border-radius: var\(--radius-pill\)", chat)
