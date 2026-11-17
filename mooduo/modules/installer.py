"""Ciclo de vida dos módulos: instalar / atualizar (migrações) / estado persistido.

Máquina de estados igual à do Odoo (``uninstalled → to install → installed →
to upgrade → to remove``), gravada em ``mooduo_module_state`` no banco do nó.
"""

from __future__ import annotations

import importlib
import logging
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

from .manifest import Manifest, auto_install_candidates, depth, load_manifests, resolve_order

log = logging.getLogger("mooduo.modules")

META_DDL = """
CREATE TABLE IF NOT EXISTS mooduo_module_state (
  name         text PRIMARY KEY,
  version      text NOT NULL,
  state        text NOT NULL CHECK (state IN ('uninstalled','to install','installed','to upgrade','to remove')),
  depends      jsonb NOT NULL DEFAULT '[]',
  runtime      text NOT NULL,
  installed_at timestamptz,
  updated_at   timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS mooduo_migration (
  module     text NOT NULL,
  filename   text NOT NULL,
  applied_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (module, filename)
);
"""


def _migrations(m: Manifest) -> list[Path]:
    d = (m.path or Path(".")) / "migrations"
    return sorted(p for p in d.glob("*.sql")) if d.is_dir() else []


def import_models(names: list[str]) -> None:
    for n in names:
        try:
            importlib.import_module(f"mooduo.addons.{n}.models")
        except ModuleNotFoundError as e:
            if e.name != f"mooduo.addons.{n}.models":
                raise


def install_all(conn: psycopg.Connection, addons_path: Path) -> list[str]:
    """Instala/atualiza todos os módulos instaláveis, na ordem topológica.

    Cada módulo roda suas migrações numa transação própria; se uma falhar, nada
    daquele módulo é gravado (rollback) e o processo para.
    """
    manifests = load_manifests(addons_path)
    with conn.transaction():
        conn.execute(META_DDL)
    targets = [n for n, m in manifests.items() if m.installable and not m.auto_install]
    installed: set[str] = set()
    order = resolve_order(manifests, targets)
    for extra in auto_install_candidates(manifests, set(order)):
        order = resolve_order(manifests, order + [extra])
    for name in order:
        m = manifests[name]
        if not m.installable:
            raise RuntimeError(f"{name} não é instalável, mas é dependência de outro módulo")
        with conn.transaction():
            row = conn.execute("SELECT version, state FROM mooduo_module_state WHERE name=%s", (name,)).fetchone()
            new_state = "to install" if row is None or row[1] != "installed" else (
                "to upgrade" if row[0] != m.version else "installed")
            done = {r[0] for r in conn.execute("SELECT filename FROM mooduo_migration WHERE module=%s", (name,))}
            for mig in _migrations(m):
                if mig.name in done:
                    continue
                log.info("migração %s/%s", name, mig.name)
                conn.execute(mig.read_text(encoding="utf-8"))
                conn.execute("INSERT INTO mooduo_migration (module, filename) VALUES (%s,%s)", (name, mig.name))
            conn.execute(
                """INSERT INTO mooduo_module_state (name, version, state, depends, runtime, installed_at)
                   VALUES (%s,%s,'installed',%s,%s, now())
                   ON CONFLICT (name) DO UPDATE SET version=EXCLUDED.version, state='installed',
                     depends=EXCLUDED.depends, runtime=EXCLUDED.runtime, updated_at=now()""",
                (name, m.version, Jsonb(m.depends), m.runtime),
            )
            if new_state != "installed":
                log.info("módulo %s: %s → installed", name, new_state)
        installed.add(name)
    # módulos conhecidos mas não instalados ficam registrados como 'uninstalled'
    with conn.transaction():
        for name, m in manifests.items():
            if name not in installed:
                conn.execute(
                    """INSERT INTO mooduo_module_state (name, version, state, depends, runtime)
                       VALUES (%s,%s,'uninstalled',%s,%s)
                       ON CONFLICT (name) DO UPDATE SET version=EXCLUDED.version,
                         depends=EXCLUDED.depends, runtime=EXCLUDED.runtime, updated_at=now()
                       WHERE mooduo_module_state.state = 'uninstalled'""",
                    (name, m.version, Jsonb(m.depends), m.runtime),
                )
    import_models(order)
    return order


def module_overview(conn: psycopg.Connection, addons_path: Path, extra: dict | None = None) -> list[dict]:
    """Lista para a tela de Módulos: ordem resolvida, profundidade, estado.

    ``extra``: manifestos guardados no banco (módulos criados no Studio).
    """
    manifests = {**load_manifests(addons_path), **(extra or {})}
    states = {r[0]: r[1] for r in conn.execute("SELECT name, state FROM mooduo_module_state")}
    memo: dict = {}
    out = []
    for i, name in enumerate(resolve_order(manifests), start=1):
        m = manifests[name]
        out.append({
            "ordem": i,
            "name": name,
            "display_name": m.display_name or name,
            "version": m.version,
            "summary": m.summary,
            "runtime": m.runtime,
            "depends": m.depends,
            "depth": depth(manifests, name, memo),
            "installable": m.installable,
            "auto_install": m.auto_install,
            "state": states.get(name, "uninstalled"),
            "transactional_models": (m.multi_company or {}).get("transactional_models", []),
            "publish": (m.sync or {}).get("publish", []),
            "data": m.path is None,
        })
    return out
