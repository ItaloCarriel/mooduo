from types import SimpleNamespace

import pytest

from mooduo.orm import AccessError, fields as F
from mooduo.web.custo_exportacao_lab import caminho_permitido, validar_caminhos


def test_exportacao_rejeita_campo_desconhecido_duplicado_e_relacao_de_produto():
    idx = {"nome": {}}
    assert validar_caminhos(["nome"], idx, 10) == ["nome"]
    with pytest.raises(AccessError):
        validar_caminhos(["nome", "valor_compra"], idx, 10)
    with pytest.raises(ValueError):
        validar_caminhos(["nome", "nome"], idx, 10)
    with pytest.raises(AccessError):
        validar_caminhos([{}], idx, 10)
    outro = SimpleNamespace(_name="outro.modelo", _fields={"produto_id": F.Many2one("core.produto")})
    assert caminho_permitido(None, outro, "produto_id")
    assert not caminho_permitido(None, outro, "produto_id/valor_compra")
    assert not caminho_permitido(None, outro, "produto_id/margem_varejo")
