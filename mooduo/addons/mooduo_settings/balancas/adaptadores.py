"""Interface comum das balanças e um adaptador por marca.

Todo adaptador tem três operações:

* ``testar_conexao()``: abre a conexão TCP/IP na porta configurada, aguarda a resposta pelo tempo limite e devolve
  o resultado (conectou, porta fechada, tempo esgotado…).
* ``ler_peso()``: lê o peso da balança.
* ``enviar_plu(itens)``: envia o cadastro de produtos (PLU) para a balança.

O adaptador TCP genérico só faz o teste de conexão. Toledo e Filizola herdam o teste, mas ``ler_peso`` e
``enviar_plu`` respondem "protocolo não confirmado": o protocolo de envio depende do manual do fabricante, e
nada é enviado a uma balança real enquanto ele não estiver confirmado.
"""

from __future__ import annotations

import socket
from abc import ABC, abstractmethod
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

NAO_CONFIRMADO = "protocolo não confirmado"
ESPERA_RESPOSTA = 1.0  # segundos que o teste aguarda uma resposta espontânea do equipamento
Conector = Callable[..., socket.socket]


@dataclass
class Resultado:
    ok: bool
    mensagem: str
    dados: dict = field(default_factory=dict)


class AdaptadorBalanca(ABC):
    chave = ""
    nome = ""

    def __init__(self, ip: str, porta: int, tempo_limite: float = 5, conectar: Conector | None = None):
        self.ip = ip
        self.porta = int(porta)
        self.tempo_limite = float(tempo_limite)
        self._conectar = conectar or socket.create_connection

    @property
    def endereco(self) -> str:
        return f"{self.ip}:{self.porta}"

    @abstractmethod
    def testar_conexao(self) -> Resultado: ...

    @abstractmethod
    def ler_peso(self) -> Resultado: ...

    @abstractmethod
    def enviar_plu(self, itens: Sequence[dict]) -> Resultado: ...


def _nao_confirmado(marca: str, operacao: str) -> Resultado:
    return Resultado(False, f"{operacao[0].upper()}{operacao[1:]} em {marca}: {NAO_CONFIRMADO}. "
                            "Nada foi enviado. Falta o manual do fabricante com o protocolo.")


class AdaptadorTcpGenerico(AdaptadorBalanca):
    """Só testa a conexão TCP/IP e lê a resposta. Não conhece protocolo de balança."""

    chave = "tcp"
    nome = "TCP genérico"

    def testar_conexao(self) -> Resultado:
        try:
            sock = self._conectar((self.ip, self.porta), timeout=self.tempo_limite)
        except TimeoutError:
            return Resultado(False, f"Tempo esgotado: {self.endereco} não respondeu em {self.tempo_limite:g} s.")
        except ConnectionRefusedError:
            return Resultado(False, f"Porta fechada: {self.endereco} recusou a conexão. Confira o IP, a porta "
                                    "e se o equipamento está ligado na rede.")
        except OSError as exc:
            return Resultado(False, f"Sem conexão com {self.endereco}: {exc.strerror or exc}.")
        try:
            resposta = self._ler_resposta(sock)
        finally:
            sock.close()
        if resposta:
            return Resultado(True, f"Conectou em {self.endereco} e recebeu {len(resposta)} byte(s).",
                             {"bytes": len(resposta), "resposta_hex": resposta[:64].hex()})
        return Resultado(True, f"Conectou em {self.endereco}. O equipamento não enviou nada em "
                               f"{min(self.tempo_limite, ESPERA_RESPOSTA):g} s (normal se ele só responde a comandos).",
                         {"bytes": 0})

    def _ler_resposta(self, sock: socket.socket) -> bytes:
        sock.settimeout(min(self.tempo_limite, ESPERA_RESPOSTA))
        try:
            return sock.recv(256)
        except OSError:  # tempo esgotado ou conexão fechada pelo equipamento: não é erro do teste
            return b""

    def ler_peso(self) -> Resultado:
        return _nao_confirmado(self.nome, "leitura de peso")

    def enviar_plu(self, itens: Sequence[dict]) -> Resultado:
        return _nao_confirmado(self.nome, "envio de PLU")


class AdaptadorToledo(AdaptadorTcpGenerico):
    """Teste de conexão genérico. Leitura e envio de PLU: aguardam o protocolo do manual Toledo."""

    chave = "toledo"
    nome = "Toledo"


class AdaptadorFilizola(AdaptadorTcpGenerico):
    """Teste de conexão genérico. Leitura e envio de PLU: aguardam o protocolo do manual Filizola."""

    chave = "filizola"
    nome = "Filizola"


ADAPTADORES: dict[str, type[AdaptadorBalanca]] = {
    AdaptadorTcpGenerico.chave: AdaptadorTcpGenerico,
    AdaptadorToledo.chave: AdaptadorToledo,
    AdaptadorFilizola.chave: AdaptadorFilizola,
}


def adaptador_para(chave: str, ip: str, porta: int, tempo_limite: float = 5,
                   conectar: Conector | None = None) -> AdaptadorBalanca:
    cls = ADAPTADORES.get(chave)
    if cls is None:
        raise ValueError(f"Adaptador desconhecido: {chave!r}.")
    return cls(ip, porta, tempo_limite, conectar=conectar)
