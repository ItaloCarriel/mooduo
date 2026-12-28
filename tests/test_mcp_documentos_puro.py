"""Contrato MCP em laboratório: nenhuma consulta de documento não revisado."""
from types import SimpleNamespace
from uuid import uuid4

import pytest

from mooduo.addons.mooduo_mcp import catalogo as K, consultas as Q
from mooduo.orm import AccessError


class Conn:
    def __init__(self, mods):
        self.mods = mods
        self.db = "mooduo_test_mcp_documentos"
        self.result = None

    def execute(self, sql, params=None):
        if sql == "SELECT current_database()":
            self.result = (self.db,)
        else:
            assert sql.startswith("SELECT modulos_leitura FROM mcp_conexao")
            assert len(params) == 2
            self.result = (self.mods,)
        return self

    def fetchone(self):
        return self.result


def test_mcp_projecoes_fixadas_respeitam_fronteira_de_documentos(monkeypatch):
    mods = {"mooduo_fatura", "mooduo_entrada", "mooduo_dfe", "mooduo_clientes", "mooduo_infinitepay",
            "mooduo_fiscal_br", "mooduo_escrituracao", "mooduo_frete"}
    conn = Conn(sorted(mods))
    env = SimpleNamespace(conn=conn, company_id=uuid4(), user_id=uuid4(),
                          acesso=SimpleNamespace(pode=lambda *_: True))
    monkeypatch.setattr(K, "modulos_consulta_ativos", lambda _env: mods)
    cid = uuid4()
    pendentes = {f"{op}_{slug}" for op in ("buscar", "ler")
                 for slug in ("compras", "faturas", "notas_entrada", "documentos_recebidos",
                              "cobrancas_infinitepay", "documentos_emitidos", "geracoes_sped", "tabelas_frete")}
    comuns = {f"{op}_{slug}" for op in ("buscar", "ler") for slug in ("vendas", "clientes")}
    monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)
    assert Q.liberadas(env, cid).keys() == pendentes | comuns

    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    assert Q.liberadas(env, cid).keys() == comuns
    for nome in pendentes:
        _, op, view = Q.TOOLS[nome]
        # O objeto não tem acesso ORM: recusa antes de carregar qualquer registro.
        with pytest.raises(AccessError, match="Documento em revisão"):
            Q.chamar(env, op, view, {}, conexao=cid)
    conn.db = "mooduo_producao"
    with pytest.raises(AccessError, match="banco de teste isolado"):
        Q.liberadas(env, cid)
