"""Ciclo de vida dos módulos: instalar / atualizar (migrações) / estado persistido.

Máquina de estados igual à do Odoo (``uninstalled → to install → installed →
to upgrade → to remove``), gravada em ``mooduo_module_state`` no banco do nó.
"""

from __future__ import annotations

import importlib
import logging
import os
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

from .manifest import Manifest, auto_install_candidates, depth, downstream, load_manifests, resolve_order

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
-- Perfil da instalação (no máximo 1 linha), gravado antes da primeira instalação pelo ``criar-empresa --perfil``.
CREATE TABLE IF NOT EXISTS mooduo_install_profile (
  unica       boolean PRIMARY KEY DEFAULT true CHECK (unica),
  nome        text NOT NULL,
  aplicado_em timestamptz NOT NULL DEFAULT now()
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
            # módulo sem models.py, ou módulo do Studio (mooduo_x_*: vive no banco, sem pacote Python)
            if e.name not in (f"mooduo.addons.{n}.models", f"mooduo.addons.{n}"):
                raise


def _instalar_um(conn: psycopg.Connection, m: Manifest) -> str:
    """Roda as migrações que faltam e marca o módulo como instalado. Devolve o estado em que estava."""
    name = m.name
    if _cloud_only_fora(m):
        raise PerfilError(f"{name} roda só na central em nuvem (runtime cloud_only); este nó é "
                          f"{papel_instalacao()!r}.")
    with conn.transaction():
        row = conn.execute("SELECT version, state FROM mooduo_module_state WHERE name=%s", (name,)).fetchone()
        antes = "to install" if row is None or row[1] != "installed" else ("to upgrade" if row[0] != m.version else "installed")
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
                 depends=EXCLUDED.depends, runtime=EXCLUDED.runtime, updated_at=now(),
                 installed_at = coalesce(mooduo_module_state.installed_at, now())""",
            (name, m.version, Jsonb(m.depends), m.runtime),
        )
        if antes != "installed":
            log.info("módulo %s: %s → installed", name, antes)
    return antes


# ------------------------------------------------------------------ papel da instalação (cloud_only mínimo, D17)
# Enquanto o papel formal (central, loja, caixa) não existe no plano de nuvem (AM-9/AM-12), a central é o nó que não
# repassa para outra nuvem: MOODUO_PAPEL_INSTALACAO explícito ou, sem ele, relay desligado (intervalo 0).
# A aplicação vale só para os módulos abaixo; a aplicação geral do runtime fica para o plano de nuvem.
CLOUD_ONLY_APLICADO = frozenset({"mooduo_mcp"})
PAPEIS = ("central", "loja", "caixa")


def papel_instalacao() -> str:
    papel = os.environ.get("MOODUO_PAPEL_INSTALACAO", "").strip().lower()
    if papel in PAPEIS:
        return papel
    try:
        relay = int(os.environ.get("MOODUO_RELAY_INTERVAL_SECONDS", "0") or 0)
    except ValueError:
        relay = 0
    return "loja" if relay > 0 else "central"


def e_central() -> bool:
    return papel_instalacao() == "central"


def _cloud_only_fora(m: Manifest) -> bool:
    return m.runtime == "cloud_only" and m.name in CLOUD_ONLY_APLICADO and not e_central()


def instalados(conn: psycopg.Connection) -> set[str]:
    return {r[0] for r in conn.execute("SELECT name FROM mooduo_module_state WHERE state = 'installed'")}


class PerfilError(RuntimeError):
    """Operação que o perfil gravado na instalação não permite."""


def perfil_gravado(conn: psycopg.Connection) -> str | None:
    """Nome do perfil da instalação (``mooduo_install_profile``) ou None (banco sem perfil: comportamento de sempre)."""
    if conn.execute("SELECT to_regclass('mooduo_install_profile')").fetchone()[0] is None:
        return None
    row = conn.execute("SELECT nome FROM mooduo_install_profile").fetchone()
    return row[0] if row else None


def _perfil(nome: str) -> dict:
    from ..addons.mooduo_core.segmentos import PERFIS

    if nome not in PERFIS:
        raise PerfilError(f"Perfil de instalação desconhecido: {nome!r}.")
    return PERFIS[nome]


def gravar_perfil(conn: psycopg.Connection, nome: str) -> None:
    """Grava o perfil **antes** da primeira instalação. Regravar o mesmo não faz nada; trocar por outro é recusado."""
    _perfil(nome)
    with conn.transaction():
        conn.execute(META_DDL)
        atual = perfil_gravado(conn)
        if atual == nome:
            return
        if atual is not None:
            raise PerfilError(f"Esta instalação já tem o perfil {atual!r}; não dá para trocar por {nome!r}.")
        conn.execute("INSERT INTO mooduo_install_profile (nome) VALUES (%s)", (nome,))
    from ..addons.mooduo_core.segmentos import limpar_cache

    limpar_cache()


def a_instalar(conn: psycopg.Connection, addons_path: Path, name: str) -> list[str]:
    """O que o clique em Instalar traz junto: o módulo e as dependências que ainda não estão instaladas, na ordem."""
    manifests = load_manifests(addons_path)
    if name not in manifests or not manifests[name].installable:
        raise ValueError("Este módulo ainda não pode ser instalado.")
    ja = instalados(conn)
    novos = [n for n in resolve_order(manifests, [name]) if n not in ja]
    fora_central = [manifests[n].display_name or n for n in novos if _cloud_only_fora(manifests[n])]
    if fora_central:
        raise ValueError("Não dá para instalar: " + ", ".join(fora_central) + " roda só na central em nuvem.")
    nome_perfil = perfil_gravado(conn)
    if nome_perfil:
        fora = [manifests[n].display_name or n for n in novos if n in _perfil(nome_perfil)["proibidos"]]
        if fora:
            raise ValueError("Não dá para instalar: " + ", ".join(fora) + " fica fora do perfil da instalação.")
    return novos


def instalar_modulo(conn: psycopg.Connection, addons_path: Path, name: str) -> list[str]:
    """Instala o módulo e o que ele precisa (migrações e estado), como o botão Instalar de Apps. Devolve os instalados agora."""
    manifests = load_manifests(addons_path)
    novos = a_instalar(conn, addons_path, name)
    with conn.transaction():
        conn.execute(META_DDL)
        for n in novos:
            _instalar_um(conn, manifests[n])
    import_models(novos)
    return novos


def a_desinstalar(conn: psycopg.Connection, addons_path: Path, name: str) -> list[str]:
    """O que sai junto com o módulo: ele e os módulos instalados que dependem dele. Só módulos sob demanda podem sair."""
    manifests = load_manifests(addons_path)
    if name not in manifests:
        raise ValueError("Módulo desconhecido.")
    saem = [n for n in [*downstream(manifests, name), name] if n in instalados(conn)]
    fixos = [manifests[n].display_name or n for n in saem if not manifests[n].on_demand]
    if fixos:
        raise ValueError("Não dá para desinstalar: " + ", ".join(fixos) + " faz parte da base do sistema.")
    return saem


def desinstalar_modulo(conn: psycopg.Connection, addons_path: Path, name: str) -> list[str]:
    """Marca o módulo (e os que dependem dele) como não instalado. Os dados ficam guardados: ao instalar de novo, tudo volta."""
    saem = a_desinstalar(conn, addons_path, name)
    with conn.transaction():
        for n in saem:
            conn.execute("UPDATE mooduo_module_state SET state = 'uninstalled', updated_at = now() WHERE name = %s", (n,))
    return saem


# Módulos que saíram de dentro de outro (o código era do pai e as tabelas continuam as mesmas): num banco que já usava,
# o filho é instalado sozinho na atualização, para nada sumir. Chave: o filho; valor: (pai, consulta "está em uso?").
# A consulta roda com todas as empresas liberadas para o RLS só dentro da transação.
DESMEMBRADOS: dict[str, tuple[str, str]] = {
    "mooduo_oficina": ("mooduo_service", """
        SELECT EXISTS (SELECT 1 FROM svc_veiculo)
            OR EXISTS (SELECT 1 FROM svc_ordem WHERE veiculo_id IS NOT NULL OR atende = 'veiculo')
            OR EXISTS (SELECT 1 FROM core_company WHERE atividade = 'varejo.oficina')
            OR EXISTS (SELECT 1 FROM settings_value WHERE key = 'servicos.tipo_padrao' AND value = '"oficina"'::jsonb
                       AND deleted_at IS NULL)"""),
}


def _desmembrados_em_uso(conn: psycopg.Connection, manifests: dict, ja: set[str]) -> set[str]:
    """Filhos de DESMEMBRADOS a instalar agora: o pai está instalado, o filho nunca foi registrado neste banco e o banco usa."""
    out: set[str] = set()
    for filho, (pai, consulta) in DESMEMBRADOS.items():
        if filho not in manifests or pai not in ja or filho in ja:
            continue
        if conn.execute("SELECT 1 FROM mooduo_module_state WHERE name = %s", (filho,)).fetchone():
            continue                                     # já conhecido (desinstalado de propósito ou instalado): não mexe
        try:
            with conn.transaction():
                conn.execute("SELECT set_config('mooduo.allowed_company_ids', "
                             "coalesce((SELECT '{' || string_agg(id::text, ',') || '}' FROM core_company), '{}'), true)")
                usa = bool(conn.execute(consulta).fetchone()[0])
                conn.execute("SELECT set_config('mooduo.allowed_company_ids', '', true)")
        except psycopg.Error:
            log.warning("não deu para conferir se o banco usa %s", filho, exc_info=True)
            usa = False
        if usa:
            log.info("%s saiu de %s e este banco usa: instalando junto", filho, pai)
            out.add(filho)
    return out


def install_all(conn: psycopg.Connection, addons_path: Path) -> list[str]:
    """Instala/atualiza todos os módulos instaláveis, na ordem topológica.

    Cada módulo roda suas migrações numa transação própria; se uma falhar, nada
    daquele módulo é gravado (rollback) e o processo para.

    Com perfil gravado (``mooduo_install_profile``), o alvo é só o fecho dos módulos do perfil mais os já instalados,
    ``auto_install`` só vale dentro desse fecho e ``MOODUO_INSTALL_ALL=1`` é recusado. Sem perfil, nada muda.
    """
    manifests = load_manifests(addons_path)
    with conn.transaction():
        conn.execute(META_DDL)
    ja = {r[0] for r in conn.execute("SELECT name FROM mooduo_module_state WHERE state = 'installed'")}
    tudo = os.environ.get("MOODUO_INSTALL_ALL") == "1"       # testes e bancos de demonstração: instala também os sob demanda
    nome_perfil = perfil_gravado(conn)
    if nome_perfil:
        perfil = _perfil(nome_perfil)
        if tudo:
            raise PerfilError(f"MOODUO_INSTALL_ALL=1 não vale nesta instalação (perfil {nome_perfil!r}): "
                              "ela instala só os módulos do perfil.")
        from ..addons.mooduo_core.segmentos import fecho_do_perfil

        fecho = set(fecho_do_perfil(nome_perfil, manifests))
        proibidos = sorted((fecho | ja) & set(perfil["proibidos"]))
        if proibidos:
            raise PerfilError(f"Perfil {nome_perfil!r}: módulo(s) proibido(s) no alvo da instalação: "
                              + ", ".join(proibidos))
        ja |= {n for n in _desmembrados_em_uso(conn, manifests, ja) if n in fecho}
        targets = sorted(n for n in fecho | ja if n in manifests)
        order = resolve_order(manifests, targets)
        for extra in auto_install_candidates(manifests, set(order)):
            if extra in fecho:
                order = resolve_order(manifests, order + [extra])
    else:
        ja |= _desmembrados_em_uso(conn, manifests, ja)
        targets = [n for n, m in manifests.items()
                   if m.installable and not m.auto_install and (not m.on_demand or tudo or n in ja)]
        order = resolve_order(manifests, targets)
        for extra in auto_install_candidates(manifests, set(order)):
            order = resolve_order(manifests, order + [extra])
    installed: set[str] = set()
    pulados = [n for n in order if _cloud_only_fora(manifests[n])]
    if pulados:
        log.warning("cloud_only fora da central (%s): não instalado(s): %s", papel_instalacao(), ", ".join(pulados))
        order = [n for n in order if n not in pulados]
    for name in order:
        m = manifests[name]
        if not m.installable:
            raise RuntimeError(f"{name} não é instalável, mas é dependência de outro módulo")
        _instalar_um(conn, m)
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
            "on_demand": m.on_demand,
            "category": m.category,
            "state": states.get(name, "uninstalled"),
            "transactional_models": (m.multi_company or {}).get("transactional_models", []),
            "publish": (m.sync or {}).get("publish", []),
            "data": m.path is None,
        })
    return out
