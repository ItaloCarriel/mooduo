"""Origem pública do OAuth MCP, determinada exclusivamente pelo operador."""
import re

EMISSOR_LEGADO = "https://app.mooduo.com.br"
_ROTULO = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_DOMINIO = re.compile(rf"(?:{_ROTULO}\.)+{_ROTULO}", re.ASCII)


def resolver_emissor(valor: str | None) -> str:
    """Aceita somente origem HTTPS DNS canônica, sem rota, porta ou credencial.

    Vazio mantém a compatibilidade da instalação original. Nunca derive o
    emissor de Host, cabeçalhos de proxy ou parâmetros fornecidos pelo cliente.
    """
    if valor is None or valor == "":
        return EMISSOR_LEGADO
    origem = valor.lower().removesuffix("/")
    dominio = origem.removeprefix("https://")
    if (not origem.startswith("https://") or not valor.isascii()
            or len(dominio) > 253 or not _DOMINIO.fullmatch(dominio)
            or not any(c.isalpha() for c in dominio.rsplit(".", 1)[-1])):
        raise RuntimeError("MOODUO_MCP_OAUTH_ISSUER deve ser uma origem HTTPS, sem caminho, porta ou credenciais.")
    return origem
