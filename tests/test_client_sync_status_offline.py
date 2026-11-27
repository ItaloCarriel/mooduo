"""Bug log 270/277: ``[fetch] GET /api/sync-status falhou: Failed to fetch`` ia para o log como erro.

O /api/sync-status é a consulta de fundo do indicador on-line/off-line: falha de rede nela (servidor reiniciando ou fora
do ar) é estado esperado do sistema híbrido e só muda o indicador — não pode virar erro no log. Falha de rede de uma ação
da pessoa e HTTP 500 continuam sendo registrados.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

JS = Path(__file__).resolve().parents[1] / "mooduo/web/static/mooduo.js"
SRC = JS.read_text(encoding="utf-8")


def _bloco_erros() -> str:
    fim = SRC.find("})();") + len("})();")
    assert fim > 5
    return SRC[:fim]


def test_consulta_do_indicador_e_marcada_como_fundo():
    assert 'fetch("/api/sync-status", { credentials: "same-origin", mooduoBackground: true })' in SRC
    bloco = _bloco_erros()
    assert "isBackgroundPoll(url, init)" in bloco
    assert "/api\\/sync-status" in bloco


def test_indicador_mostra_reconectando_sem_alarde():
    ini = SRC.find('var pill = document.getElementById("sync-pill")')
    trecho = SRC[ini:ini + 1500]
    assert "o-sync-local" in trecho and "Reconectando" in trecho
    assert ".catch(function () {});" not in trecho


# --- comportamento de verdade, rodando o bloco de captura de erros no Node (pula se não houver Node) ---------------
NODE_HARNESS = r"""
const vm = require("vm");
const src = process.argv[1];
const cenarios = JSON.parse(process.argv[2]);
(async () => {
  const out = {};
  for (const c of cenarios) {
    const reports = [];
    const listeners = {};
    const origFetch = (url, init) => {
      if (String(url).indexOf("/api/log/client") !== -1) { reports.push(JSON.parse(init.body)); return Promise.resolve({ ok: true, status: 200 }); }
      if (String(url) === "/health") return Promise.resolve({ ok: true, status: 200 });  // servidor já voltou
      if (c.status) return Promise.resolve({ ok: false, status: c.status, headers: { get: () => null } });
      return Promise.reject(new TypeError("Failed to fetch"));
    };
    const win = { fetch: origFetch, addEventListener: (n, f) => { listeners[n] = f; } };
    const ctx = { window: win, navigator: { onLine: true }, location: { href: "http://x/site" }, setTimeout, Date, JSON, String,
                  Blob: function () {}, console: { debug() {}, warn() {}, log() {} } };
    vm.createContext(ctx);
    vm.runInContext(src, ctx);
    try { await win.fetch(c.url, c.init); } catch (e) { /* esperado */ }
    await new Promise((r) => setTimeout(r, 600));
    out[c.nome] = reports.length;
  }
  console.log(JSON.stringify(out));
})();
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="Node não instalado")
def test_falha_de_rede_do_sync_status_nao_vai_para_o_log():
    cenarios = [
        {"nome": "sync_status_rede", "url": "/api/sync-status", "init": {"credentials": "same-origin", "mooduoBackground": True}},
        {"nome": "sync_status_sem_flag", "url": "/api/sync-status"},
        {"nome": "health_rede", "url": "/health"},
        {"nome": "fundo_por_flag", "url": "/api/outra-consulta", "init": {"mooduoBackground": True}},
        {"nome": "acao_rede", "url": "/api/produtos", "init": {"method": "POST"}},
        {"nome": "sync_status_500", "url": "/api/sync-status", "status": 500},
    ]
    r = subprocess.run(["node", "-e", NODE_HARNESS, _bloco_erros(), json.dumps(cenarios)],
                       capture_output=True, text=True, timeout=30, check=True)
    n = json.loads(r.stdout.strip().splitlines()[-1])
    assert n["sync_status_rede"] == 0
    assert n["sync_status_sem_flag"] == 0
    assert n["health_rede"] == 0
    assert n["fundo_por_flag"] == 0
    assert n["acao_rede"] == 1          # falha de rede numa ação da pessoa, com servidor no ar, continua sendo registrada
    assert n["sync_status_500"] == 1    # erro do servidor no indicador continua sendo registrado
