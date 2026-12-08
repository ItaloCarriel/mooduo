"""Correções da auditoria (SM-47) na Barbearia: lista de atendimentos rápida e textos do painel."""

from __future__ import annotations

from decimal import Decimal as D

from mooduo.orm import Filter


def _cliente(env, nome="Cliente do crédito"):
    return env["core.parceiro"].create({"nome": nome, "tipo_pessoa": "fisica", "eh_cliente": True,
                                        "limite_credito": D("300")})


def test_credito_da_os_le_o_cliente_uma_vez_so_na_lista(make_env, monkeypatch):
    """A lista de atendimentos calcula limite, crédito restante e situação de cada OS. Antes cada OS abria o cadastro
    do cliente três vezes, e a lista de 39 atendimentos levava mais de 3 s. Agora é uma leitura por cliente."""
    with make_env("A") as env:
        cli = _cliente(env)
        outro = _cliente(env, "Outro cliente")
        criadas = [env["svc.ordem"].create({"parceiro_id": c.id, "defeito": "Corte", "atende": "nenhum"})
                   for c in (cli, cli, cli, outro)]
        Pessoa = type(env["core.parceiro"])
        original = Pessoa.browse
        lidos: list = []

        def contar(self, ids):
            lidos.extend(i for i in ids if i in (cli.id, outro.id))
            return original(self, ids)

        monkeypatch.setattr(Pessoa, "browse", contar)
        env2 = type(env)(env.conn, user_id=env.user_id, company_id=env.company_id, company_ids=env.company_ids,
                         node_id=env.node_id, node_tag=env.node_tag)
        ordens = env2["svc.ordem"].search(Filter.in_("id", [o.id for o in criadas]))
        assert len(ordens) == 4
        assert sorted(lidos, key=str) == sorted([cli.id, outro.id], key=str)      # um por cliente, não 3 por OS
        monkeypatch.setattr(Pessoa, "browse", original)
        pessoa = env["core.parceiro"].browse([cli.id])
        for o in ordens:
            if o.parceiro_id != cli.id:
                continue
            assert o.credito_limite == D("300.00")      # o mesmo valor que o cadastro do cliente mostra
            assert o.credito_restante == D(str(pessoa.credito_restante or 0)).quantize(D("0.01"))
            assert o.situacao_credito == (pessoa.situacao_credito or "")


def test_os_sem_cliente_nao_quebra_o_credito():
    from mooduo.addons.mooduo_service.models import _credito, _situacao_credito

    class Falsa:
        parceiro_id = None
        env = None

    assert _credito(Falsa(), "limite_credito") == D("0.00")
    assert _situacao_credito(Falsa()) == ""


def test_painel_sem_plural_com_parenteses():
    """O painel do ramo (barbearia, salão, pet) escrevia "6 atendimento(s) fechado(s)"; agora concorda com o número."""
    from pathlib import Path

    html = (Path(__file__).resolve().parents[1] / "mooduo" / "web" / "templates" / "painel_ramo.html").read_text("utf-8")
    assert "(s)" not in html
    from mooduo.web.app import plural

    assert plural(1, "atendimento fechado", "atendimentos fechados") == "1 atendimento fechado"
    assert plural(6, "atendimento fechado", "atendimentos fechados") == "6 atendimentos fechados"
