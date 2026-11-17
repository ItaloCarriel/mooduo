"""Certificado digital A1 (.pfx) e a sessão HTTPS autenticada com ele.

Os webservices da SEFAZ exigem TLS mútuo. O ``ssl`` do Python só carrega certificado de
**arquivo**, então o par chave/certificado é escrito em PEM numa pasta temporária privada
(``mkdtemp``), carregado e apagado no ``finally``; antes de apagar, o arquivo é
sobrescrito com lixo. A senha do .pfx nunca vai para log nem para linha de comando.
"""

from __future__ import annotations

import datetime as dt
import logging
import os
import re
import shutil
import ssl
import tempfile
import warnings

import httpx
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.serialization import pkcs12

log = logging.getLogger("mooduo.dfe")
OID_CNPJ_ICP = "2.16.76.1.3.3"   # CNPJ do titular no subjectAltName (ICP-Brasil)


class ErroCertificado(Exception):
    """Certificado ausente, senha errada, expirado ou ilegível."""


class Certificado:
    def __init__(self, caminho: str, senha: str, *, bruto: bytes | None = None):
        """Abre o .pfx de um arquivo (``caminho``) ou dos ``bruto`` bytes já lidos (cadastro da empresa)."""
        if bruto is None:
            if not caminho:
                raise ErroCertificado("o certificado digital não está informado (cadastro da empresa)")
            if not os.path.exists(caminho):
                raise ErroCertificado(f"certificado não encontrado em {caminho}")
        if not senha:
            raise ErroCertificado("a senha do certificado não está informada (cadastro da empresa)")
        self.caminho = caminho or "certificado.pfx"
        self.avisos_leitura: list[str] = []
        try:
            if bruto is None:
                with open(caminho, "rb") as f:
                    bruto = f.read()
            # Muitos .pfx da ICP-Brasil vêm em BER e não em DER estrito; o aviso vai para o log, não para a tela.
            with warnings.catch_warnings(record=True) as apanhados:
                warnings.simplefilter("always")
                self._chave, self._cert, self._cadeia = pkcs12.load_key_and_certificates(bruto, senha.encode("utf-8"))
            self.avisos_leitura = [str(a.message) for a in apanhados]
            for m in self.avisos_leitura:
                log.info("aviso ao ler %s: %s", os.path.basename(self.caminho), m)
        except (ValueError, TypeError) as erro:
            raise ErroCertificado(f"não consegui abrir {os.path.basename(self.caminho)}: {erro}. "
                                  "Confira a senha e se o arquivo é mesmo um .pfx/.p12 A1.") from erro
        if self._chave is None or self._cert is None:
            raise ErroCertificado(f"{os.path.basename(self.caminho)} não tem par chave/certificado: "
                                  "certificado A3 (token/cartão) não serve, é preciso o A1.")

    @property
    def nome_comum(self) -> str:
        try:
            a = self._cert.subject.get_attributes_for_oid(x509.oid.NameOID.COMMON_NAME)
            return a[0].value if a else ""
        except Exception:  # noqa: BLE001
            return ""

    @property
    def validade(self) -> dt.datetime:
        return self._cert.not_valid_after_utc

    @property
    def dias_para_expirar(self) -> int:
        return (self.validade - dt.datetime.now(dt.timezone.utc)).days

    @property
    def cnpj(self) -> str:
        """CNPJ do titular (só dígitos) ou "" se não der para determinar."""
        try:
            san = self._cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
            for nome in san.get_values_for_type(x509.OtherName):
                if nome.type_id.dotted_string == OID_CNPJ_ICP:
                    achados = re.findall(rb"\d{14}", nome.value)
                    if achados:
                        return achados[0].decode()
        except Exception:  # noqa: BLE001
            pass
        achados = re.findall(r"\d{14}", self.nome_comum or "")
        return achados[0] if achados else ""

    def validar(self, avisar_dias_antes: int = 30) -> str:
        """Levanta se já expirou; devolve um aviso se estiver perto disso."""
        if self.dias_para_expirar < 0:
            raise ErroCertificado(f"o certificado expirou em {self.validade:%d/%m/%Y}: "
                                  "a SEFAZ vai recusar a conexão até ser trocado")
        if self.dias_para_expirar <= avisar_dias_antes:
            return (f"o certificado expira em {self.validade:%d/%m/%Y} ({self.dias_para_expirar} dias): "
                    "providencie a renovação")
        return ""

    def contexto_ssl(self) -> ssl.SSLContext:
        ctx = ssl.create_default_context()
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        # Servidores da SEFAZ ainda negociam parâmetros que o OpenSSL 3 recusa por padrão ("dh key too small").
        # Não desliga a verificação do servidor: só aceita algoritmos mais antigos no handshake.
        try:
            ctx.set_ciphers("DEFAULT@SECLEVEL=1")
        except ssl.SSLError:
            log.debug("OpenSSL não aceitou SECLEVEL=1; seguindo com os ciphers padrão")
        pasta = tempfile.mkdtemp(prefix="mooduo_cert_")
        pem = os.path.join(pasta, "certificado.pem")
        try:
            partes = [self._chave.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                serialization.NoEncryption()),
                      self._cert.public_bytes(serialization.Encoding.PEM)]
            partes += [c.public_bytes(serialization.Encoding.PEM) for c in (self._cadeia or [])]
            with open(pem, "wb") as f:
                f.write(b"".join(partes))
            try:
                os.chmod(pem, 0o600)
            except OSError:
                pass
            ctx.load_cert_chain(pem)
        finally:
            try:
                if os.path.exists(pem) and os.path.getsize(pem):
                    with open(pem, "r+b") as f:
                        f.write(os.urandom(os.path.getsize(pem)))
                        f.flush()
                        os.fsync(f.fileno())
            except OSError:
                pass
            shutil.rmtree(pasta, ignore_errors=True)
        return ctx

    def sessao(self) -> httpx.Client:
        """Cliente HTTPS que apresenta este certificado à SEFAZ."""
        return httpx.Client(verify=self.contexto_ssl(), headers={"User-Agent": "mooduo-dfe/0.1"})

    @property
    def chave_privada(self):
        return self._chave

    @property
    def certificado_x509(self):
        return self._cert
