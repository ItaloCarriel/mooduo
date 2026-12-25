"""Contrato do futuro canal DDL independente, sem execução ou conexão de dono."""
from dataclasses import replace
import json
from uuid import uuid4

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import pytest

from mooduo.ddl_intencao import ContextoRevisao, IntencaoErro, conferir_revisao, revisar


@pytest.fixture
def contexto():
    return ContextoRevisao(uuid4(), uuid4(), "a" * 64, "b" * 64,
                           frozenset({"studio.criar_modelo", "studio.adicionar_campo", "apps.instalar"}),
                           frozenset({"mooduo_x_lab"}),
                           frozenset({("mooduo_x_lab", "x_veiculo")}),
                           frozenset({("x_veiculo", "x_nome")}),
                           frozenset({"mooduo_core", "mooduo_estoque"}),
                           (("mooduo_estoque", ("mooduo_core", "mooduo_estoque")),))


def pedido(op="studio.adicionar_campo", **params):
    p = {"modulo": "mooduo_x_lab", "modelo": "x_veiculo", "rotulo": "Cor"}
    if op == "studio.adicionar_campo":
        p.update(campo="x_cor", tipo="char")
    elif op == "apps.instalar":
        p = {"modulo": "mooduo_estoque"}
    p.update(params)
    return {"id": str(uuid4()), "operacao": op, "parametros": p, "expira_em": 1200}


def test_planos_dados_sem_sql(contexto):
    for p in (pedido(), pedido("studio.criar_modelo", modelo="x_outro"),
              pedido("apps.instalar")):
        plano = revisar(p, contexto, agora=1000)
        doc = json.loads(plano.canonico)
        assert doc["executavel"] is False and doc["escopo_ddl"] == "instalacao"
        assert doc["instancia"] == str(contexto.instancia)
        assert plano == revisar(p, contexto, agora=1100)
        assert len(plano.digest) == 64
    doc = json.loads(revisar(pedido("apps.instalar"), contexto, agora=1000).canonico)
    assert doc["parametros"]["ordem"] == ["mooduo_core", "mooduo_estoque"]


@pytest.mark.parametrize("params", [
    {"sql": "SELECT 1"}, {"compute": "1"}, {"related": "a.b"},
    {"default": "qualquer"}, {"indexed": True}, {"relation": "core.user"},
    {"modelo": "core.produto"}, {"modelo": "x_veiculo;DROP TABLE a"},
    {"campo": "x_name"}, {"campo": "x_nome"}, {"campo": "x_" + "a" * 64},
    {"modulo": "mooduo_x_outro"}, {"tipo": "many2one"}, {"tipo": []},
    {"rotulo": "a\nb"}, {"rotulo": "a\u202eb"}, {"rotulo": " "},
    {"rotulo": "a" * 101},
])
def test_recusa_pedido_fora_da_estrutura(contexto, params):
    with pytest.raises(IntencaoErro):
        revisar(pedido(**params), contexto, agora=1000)


@pytest.mark.parametrize("mudanca", [
    {"ator": None}, {"operacao": "studio.executar_sql"}, {"operacao": []},
    {"id": "00000000-0000-0000-0000-000000000000"},
    {"expira_em": True}, {"expira_em": 1000}, {"expira_em": 1301},
    {"instancia": "outra"}, {"release": "a"}, {"chave_operador": "forjada"},
])
def test_recusa_identidade_prazo_e_operacao_forjados(contexto, mudanca):
    with pytest.raises(IntencaoErro):
        revisar({**pedido(), **mudanca}, contexto, agora=1000)


def test_escopo_global_e_permissao_independente(contexto):
    with pytest.raises(IntencaoErro):
        revisar(pedido(), replace(contexto, operacoes=frozenset()), agora=1000)
    with pytest.raises(IntencaoErro):
        revisar(pedido(), replace(contexto, ator=type(contexto.ator)(int=0)), agora=1000)
    with pytest.raises(IntencaoErro):
        revisar(pedido("studio.criar_modelo"), contexto, agora=1000)


@pytest.mark.parametrize("ordem", [(), ("mooduo_estoque", "mooduo_core"),
                                   ("mooduo_core", "mooduo_core", "mooduo_estoque"),
                                   ("mooduo_x_lab", "mooduo_estoque"),
                                   ("mooduo_fiscal", "mooduo_estoque")])
def test_instalacao_recusa_dependencia_fora_da_politica(contexto, ordem):
    ctx = replace(contexto, instalacoes=(("mooduo_estoque", ordem),))
    with pytest.raises(IntencaoErro):
        revisar(pedido("apps.instalar"), ctx, agora=1000)


def test_revisao_assinada_vincula_todo_o_plano(contexto):
    p = pedido()
    chave = Ed25519PrivateKey.generate()
    plano = revisar(p, contexto, agora=1000)
    sig = chave.sign(plano.mensagem_assinatura)
    args = dict(plano_aprovado=plano.canonico, assinatura=sig, chave_operador=chave.public_key())
    assert conferir_revisao(p, contexto, agora=1001, **args) == plano
    # Replay da revisão não é consumo: até a futura execução transacional fica bloqueado.
    assert json.loads(conferir_revisao(p, contexto, agora=1002, **args).canonico)["executavel"] is False
    for ctx in (replace(contexto, ator=uuid4()), replace(contexto, instancia=uuid4()),
                replace(contexto, release="c" * 64), replace(contexto, hash_estado="c" * 64)):
        with pytest.raises(IntencaoErro):
            conferir_revisao(p, ctx, agora=1001, **args)
    for alterado in ({**p, "id": str(uuid4())}, {**p, "expira_em": 1201},
                     {**p, "parametros": {**p["parametros"], "rotulo": "Outra cor"}}):
        with pytest.raises(IntencaoErro):
            conferir_revisao(alterado, contexto, agora=1001, **args)
    with pytest.raises(IntencaoErro):
        conferir_revisao(p, contexto, agora=1200, **args)
    with pytest.raises(IntencaoErro):
        conferir_revisao(p, contexto, agora=1001,
                         **{**args, "chave_operador": Ed25519PrivateKey.generate().public_key()})
    with pytest.raises(IntencaoErro):
        conferir_revisao(p, contexto, agora=1001, **{**args, "assinatura": sig[:-1] + bytes([sig[-1] ^ 1])})


def test_alteracao_na_ordem_de_dependencias_exige_nova_revisao(contexto):
    p = pedido("apps.instalar")
    plano = revisar(p, contexto, agora=1000)
    chave = Ed25519PrivateKey.generate()
    ctx = replace(contexto, instalacoes=(("mooduo_estoque", ("mooduo_estoque",)),))
    with pytest.raises(IntencaoErro):
        conferir_revisao(p, ctx, agora=1001, plano_aprovado=plano.canonico,
                         assinatura=chave.sign(plano.mensagem_assinatura), chave_operador=chave.public_key())


def test_contrato_com_resolvedor_nativo_e_manifestos_reais(contexto):
    from pathlib import Path

    from mooduo.modules.installer import a_instalar

    class EstadoSintetico:
        # Só leitura; usa o resolvedor nativo e os manifestos reais do artefato.
        def execute(self, query, params=()):
            if query == "SELECT name FROM mooduo_module_state WHERE state = 'installed'":
                return [("mooduo_core",)]
            assert query == "SELECT to_regclass('mooduo_install_profile')"
            return self

        def fetchone(self):
            return (None,)

    addons = Path(__file__).resolve().parents[1] / "mooduo" / "addons"
    ordem = tuple(a_instalar(EstadoSintetico(), addons, "mooduo_estoque"))
    assert ordem[-1] == "mooduo_estoque" and "mooduo_entrada" in ordem
    p = pedido("apps.instalar")
    ctx = replace(contexto, instalacoes=(("mooduo_estoque", ordem),),
                  nativos_permitidos=frozenset(ordem))
    assert json.loads(revisar(p, ctx, agora=1000).canonico)["parametros"]["ordem"] == list(ordem)
    with pytest.raises(IntencaoErro):
        revisar(p, replace(ctx, nativos_permitidos=ctx.nativos_permitidos - {"mooduo_entrada"}),
                agora=1000)
