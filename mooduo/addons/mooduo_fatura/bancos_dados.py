"""Bancos que já vêm cadastrados (código COMPE e nome). A carga acontece uma vez por empresa, na primeira vez que a
tela de bancos, de contas bancárias ou de diários abre, e só se a empresa ainda não tem nenhum banco."""

from __future__ import annotations

from mooduo.orm import Filter

PADRAO = [
    ("001", "Banco do Brasil"), ("003", "Banco da Amazônia"), ("004", "Banco do Nordeste"), ("033", "Santander"),
    ("041", "Banrisul"), ("070", "BRB"), ("077", "Banco Inter"), ("085", "Ailos"), ("104", "Caixa Econômica Federal"),
    ("136", "Unicred"), ("197", "Stone"), ("212", "Banco Original"), ("237", "Bradesco"), ("260", "Nubank"),
    ("290", "PagBank"), ("323", "Mercado Pago"), ("336", "C6 Bank"), ("341", "Itaú"), ("380", "PicPay"),
    ("403", "Cora"), ("422", "Safra"), ("623", "Banco Pan"), ("655", "Votorantim"), ("748", "Sicredi"),
    ("756", "Sicoob"),
]


def garantir_padroes(env) -> int:
    if env.company_id is None:
        return 0
    B = env["fin.banco"]
    if B.search_count(Filter.TRUE) > 0:
        return 0
    B.create_batch([{"codigo": c, "nome": n} for c, n in PADRAO])
    return len(PADRAO)
