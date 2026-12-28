import pytest

from mooduo.mcp_origin import EMISSOR_LEGADO, resolver_emissor


@pytest.mark.parametrize("valor,esperado", [
    (None, EMISSOR_LEGADO), ("", EMISSOR_LEGADO),
    ("https://homologacao.mooduo.com.br", "https://homologacao.mooduo.com.br"),
    ("HTTPS://CLIENTE.MOODUO.COM.BR/", "https://cliente.mooduo.com.br"),
])
def test_emissor_configurado(valor, esperado):
    assert resolver_emissor(valor) == esperado


@pytest.mark.parametrize("valor", [
    "http://homologacao.mooduo.com.br", "homologacao.mooduo.com.br",
    "https://homologacao.mooduo.com.br/mcp", "https://host.test//",
    "https://host.test?x=true", "https://host.test#frag",
    "https://user:senha@host.test", "https://host.test:443", "https://host.test:8080",
    "https://host.test\\@evil.test", " https://host.test", "https://host.test\n",
    "https://127.0.0.1", "https://localhost", "https://-host.test", "https://host-.test",
    "https://hó st.test", "https://host..test", "https://host.test.",
    "https://" + "a" * 64 + ".test", "https://", "https://host.test/%2f",
])
def test_emissor_invalido_falha_fechado(valor):
    with pytest.raises(RuntimeError, match="MOODUO_MCP_OAUTH_ISSUER"):
        resolver_emissor(valor)
