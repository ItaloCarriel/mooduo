"""Apoio dos testes de QA fiscal/frete: certificado de teste gerado na hora (cryptography) e um assinador A1 pronto.

Nada aqui toca rede nem o banco. O certificado é autoassinado, vale 30 dias e traz o CNPJ de teste no CN, como os
certificados A1 reais (``NOME:CNPJ``).
"""

from __future__ import annotations

import datetime as dt

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import assinatura

CNPJ_TESTE = "12345678000195"


def gerar_par(cn: str = f"EMPRESA QA:{CNPJ_TESTE}", dias: int = 30, *, bits: int = 2048):
    """Devolve ``(chave_privada, certificado_x509)`` autoassinado."""
    chave = rsa.generate_private_key(public_exponent=65537, key_size=bits)
    nome = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    agora = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(nome).issuer_name(nome).public_key(chave.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(agora - dt.timedelta(days=1))
            .not_valid_after(agora + dt.timedelta(days=dias)).sign(chave, hashes.SHA256()))
    return chave, cert


@pytest.fixture(scope="module")
def par_qa():
    return gerar_par()


@pytest.fixture(scope="module")
def assinador_qa(par_qa):
    return assinatura.AssinadorA1(*par_qa)
