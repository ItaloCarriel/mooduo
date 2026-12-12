"""Etapa 1 do plano do cloud: o compose de produção não publica portas e liga as travas da demo."""

from __future__ import annotations

from pathlib import Path

import yaml

RAIZ = Path(__file__).resolve().parent.parent
COMPOSE = RAIZ / "deploy" / "compose.cloud.yml"


def _c():
    return yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))


def test_nenhum_servico_publica_porta():
    c = _c()
    assert set(c["services"]) == {"db", "app", "proxy", "cloudflared"}
    for nome, s in c["services"].items():
        assert "ports" not in s, nome
    assert c["networks"]["interna"]["internal"] is True


def test_travas_da_demo_ligadas_e_midia_do_site_em_volume():
    app = _c()["services"]["app"]
    env = app["environment"]
    assert env["MOODUO_AMBIENTE"] == "producao"
    assert env["MOODUO_AMBIENTE_FISCAL"] == "homologacao"
    assert env["MOODUO_COOKIE_SECURE"] == "1"
    assert env["MOODUO_SITE_MEDIA_DIR"].startswith("/app/data/")
    assert any(v.endswith(":/app/data") for v in app["volumes"])
    assert app["tmpfs"]


def test_proxy_de_borda_serve_pagina_de_falha_sem_esperar_o_app():
    c = _c()
    proxy = c["services"]["proxy"]
    assert any("erro/nginx.conf" in v for v in proxy["volumes"])
    assert any(v.endswith(":/usr/share/nginx/html/erro:ro") for v in proxy["volumes"])
    # O proxy precisa estar de pé justamente quando o app está fora: nada de service_healthy.
    assert proxy["depends_on"]["app"]["condition"] == "service_started"
    assert c["services"]["cloudflared"]["depends_on"]["proxy"]["condition"] == "service_started"
    assert proxy["networks"]["borda"]["ipv4_address"].startswith("172.31.250.")


def test_modelo_de_env_nao_tem_valores():
    for linha in (RAIZ / "deploy" / "env.cloud.example").read_text(encoding="utf-8").splitlines():
        if linha.startswith("#") or "=" not in linha:
            continue
        chave, valor = linha.split("=", 1)
        if chave in ("POSTGRES_USER", "MOODUO_DB_NAME", "MOODUO_DB_USER", "MOODUO_SEED_DEMO", "MOODUO_2FA_OBRIGATORIO_ADMIN"):
            continue
        assert valor.strip() == "", chave
