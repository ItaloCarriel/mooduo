"""Erros do emissor. Tudo que sai daqui carrega um ``codigo`` estável para log e tela."""

from __future__ import annotations


class ErroFiscal(Exception):
    codigo = "fiscal"

    def __init__(self, mensagem: str, detalhe: str = ""):
        super().__init__(mensagem)
        self.detalhe = detalhe or mensagem


class ErroArtefatoAusente(ErroFiscal):
    """Falta um XSD / tabela oficial. A mensagem diz onde colocá-lo; nada é inventado no lugar."""
    codigo = "artefato_ausente"


class ErroSchema(ErroFiscal):
    """O XML não passou no XSD oficial; ``erros`` traz (linha, mensagem) de cada violação."""
    codigo = "schema"

    def __init__(self, mensagem: str, erros: list[tuple[int, str]]):
        super().__init__(mensagem, "\n".join(f"linha {ln}: {m}" for ln, m in erros))
        self.erros = erros


class ErroJanelaVirada(ErroSchema):
    """Na janela de virada de uma virada ESTRITA (``janela_estrita``), o XML passa no pacote vigente mas não no outro:
    não é transmitido. Fora disso a recusa no outro pacote é só aviso."""
    codigo = "janela_virada"


class ErroAssinatura(ErroFiscal):
    codigo = "assinatura"


class ErroTransporte(ErroFiscal):
    """Falha de rede/TLS/HTTP. ``transitorio`` diz se vale tentar de novo (5xx, timeout) ou não (4xx, TLS)."""
    codigo = "transporte"

    def __init__(self, mensagem: str, detalhe: str = "", *, transitorio: bool = False, status: int | None = None):
        super().__init__(mensagem, detalhe)
        self.transitorio = transitorio
        self.status = status


class ErroRejeicao(ErroFiscal):
    """A SEFAZ/ADN respondeu e recusou. Nunca é repetido automaticamente: exige correção."""
    codigo = "rejeicao"

    def __init__(self, cstat, motivo: str, detalhe: str = ""):
        super().__init__(f"rejeição {cstat}: {motivo}", detalhe)
        self.cstat = cstat
        self.motivo = motivo


class ErroConfiguracao(ErroFiscal):
    codigo = "configuracao"
