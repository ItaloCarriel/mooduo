"""Bug #20: confirmar pedido dava "Esse registro já existe" (venda_pedido_nome).

O número livre era procurado pelo ORM, que esconde documentos arquivados (``deleted_at``) e os que as regras de
acesso não mostram; o índice único enxerga todos, e a sequência entregava um número que já existia."""

from __future__ import annotations

from mooduo.addons.mooduo_settings import sequencia as S


def test_sequencia_pula_numero_de_documento_arquivado(make_env):
    S.registrar_padrao("teste.arq", "Teste arquivado", "ARQ-", digitos=3, reiniciar="nunca",
                       modelo="core.produto", campo="sku")
    with make_env("A") as env:
        P = env["core.produto"]
        for n in (1, 2, 3):
            P.create({"sku": f"ARQ-{n:03d}", "nome": f"a{n}"})
        ultimo = P.search(__import__("mooduo.orm", fromlist=["Filter"]).Filter.eq("sku", "ARQ-003"), limit=1)
        ultimo.archive()                         # some do ORM, mas o número continua gravado no banco
        numero = S.proximo(env, "teste.arq")
        assert numero == "ARQ-004"
        P.create({"sku": numero, "nome": "novo"})   # antes: UniqueViolation
        assert S.proximo(env, "teste.arq") == "ARQ-005"


def test_prefixo_com_curinga_de_like_nao_confunde_a_busca(make_env):
    S.registrar_padrao("teste.like", "Teste like", "L_K-", digitos=2, reiniciar="nunca",
                       modelo="core.produto", campo="sku")
    with make_env("A") as env:
        P = env["core.produto"]
        P.create({"sku": "LXK-90", "nome": "outro prefixo"})   # "_" não pode casar com qualquer letra
        P.create({"sku": "L_K-01", "nome": "um"})
        assert S.proximo(env, "teste.like") == "L_K-02"
