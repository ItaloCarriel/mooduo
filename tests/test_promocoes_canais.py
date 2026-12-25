"""Canal externo inexistente não pode prometer preço ou reservar cota."""
from types import SimpleNamespace
from uuid import uuid4

import pytest

from mooduo.addons.mooduo_catalogo import promocoes_uso


def test_marketplace_sem_adaptador_recusa_antes_de_acessar_conexao():
    cid = uuid4()
    env = SimpleNamespace(company_id=cid, company_ids=[cid])
    # A política não tenta contato externo, não toca a conexão,
    # não faz simulação nem reserva quando não existe adaptador real.
    with pytest.raises(ValueError, match="Canal sem integração"):
        promocoes_uso._empresa(env, "marketplace")
    assert promocoes_uso.CANAIS == {"pdv", "vendas", "ecommerce"}
