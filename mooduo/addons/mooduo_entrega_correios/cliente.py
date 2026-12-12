"""Cliente das APIs oficiais dos Correios: Token, Preço e Prazo (só cotação, que é o que a simulação usa).

Manuais oficiais: https://www.correios.com.br/atendimento/developers/manuais/manual-api-preco-1,
.../manual-api-prazo e .../manual-uso-da-api-token

* Só para cliente com contrato a faturar, cartão de postagem e os serviços 38202 (API Preços) e
  38210 (API Prazos) liberados no contrato. Não há cotação oficial sem contrato.
* Token: ``POST /token/v1/autentica/cartaopostagem`` com Basic (idCorreios:código de acesso do CWS) e o
  número do cartão; Preço e Prazo usam ``Authorization: Bearer <token>``. A validade do token não é fixa
  nos manuais: o cache aqui é curto e um 401 renova uma vez.
* Preço em lote: ``POST /preco/v1/nacional`` (até 100); Prazo em lote: ``POST /prazo/v1/nacional`` (até 20).
  Resposta 206 é sucesso parcial: item com ``txErro`` é serviço indisponível naquele trecho.
* Valores monetários vêm como texto com vírgula decimal (``"11,64"``); peso vai em gramas (``psObjeto``).

Os exemplos dos manuais usam os caminhos ``v1``; a seção de ambientes cita bases ``v3``. Ficamos com os
exemplos (``v1``) até o Swagger do CWS do contrato real confirmar — ver o relatório do módulo.
"""

from __future__ import annotations

import base64
import json
import time
import urllib.error
import urllib.request
from decimal import Decimal, InvalidOperation

from ..mooduo_entregas.cotacao import CotacaoErro, OpcaoFrete, PedidoCotacao

BASES = {"producao": "https://api.correios.com.br", "homologacao": "https://apihom.correios.com.br"}
NOMES_SERVICO = {"03220": "SEDEX", "03298": "PAC", "03158": "SEDEX 10", "03140": "SEDEX 12"}

# (usuario, cartao) -> (token, instante monotônico em que deixa de valer)
_TOKENS: dict[tuple[str, str], tuple[str, float]] = {}
_CACHE_SEGUNDOS = 25 * 60


def _decimal(valor) -> Decimal | None:
    try:
        return Decimal(str(valor).replace(".", "").replace(",", "."))
    except (InvalidOperation, ValueError, AttributeError):
        return None


class Cliente:
    def __init__(self, usuario: str, codigo_acesso: str, cartao_postagem: str, *,
                 contrato: str = "", dr: str = "", servicos: list[str] | None = None,
                 ambiente: str = "producao", abrir=None):
        self.usuario = (usuario or "").strip()
        self._codigo = (codigo_acesso or "").strip()
        self.cartao = (cartao_postagem or "").strip()
        self.contrato = (contrato or "").strip()
        self.dr = (dr or "").strip()
        self.servicos = [s.strip() for s in (servicos or ["03220", "03298"]) if s.strip()]
        self.base = BASES.get(ambiente, BASES["producao"])
        self._abrir = abrir or urllib.request.urlopen

    # --- transporte -----------------------------------------------------------------------------------------------
    def _pedir(self, req: urllib.request.Request) -> tuple[int, object]:
        try:
            with self._abrir(req, timeout=20) as r:
                status, bruto = r.status, r.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 401:
                raise CotacaoErro("Os Correios recusaram o acesso (401). Confira o usuário idCorreios, o código "
                                  "de acesso do CWS e o cartão de postagem.") from None
            raise CotacaoErro(f"Os Correios recusaram a cotação (código HTTP {exc.code}). Confira se os serviços "
                              "38202 (API Preços) e 38210 (API Prazos) estão liberados no contrato.") from None
        except (urllib.error.URLError, TimeoutError, OSError):
            raise CotacaoErro("Sem conexão com os Correios. Tente de novo em instantes.") from None
        try:
            return status, json.loads(bruto.decode() or "null")
        except ValueError:
            raise CotacaoErro("Os Correios devolveram uma resposta que não entendemos.") from None

    def _token(self, *, renovar: bool = False) -> str:
        chave = (self.usuario, self.cartao)
        guardado = _TOKENS.get(chave)
        if guardado and not renovar and guardado[1] > time.monotonic():
            return guardado[0]
        corpo: dict = {"numero": self.cartao}
        if self.contrato:
            corpo["contrato"] = self.contrato
        if self.dr.isdigit():
            corpo["dr"] = int(self.dr)
        req = urllib.request.Request(f"{self.base}/token/v1/autentica/cartaopostagem", method="POST",
                                     data=json.dumps(corpo).encode())
        basico = base64.b64encode(f"{self.usuario}:{self._codigo}".encode()).decode()
        req.add_header("Authorization", f"Basic {basico}")
        req.add_header("Content-Type", "application/json")
        req.add_header("Accept", "application/json")
        _status, resposta = self._pedir(req)
        token = resposta.get("token") if isinstance(resposta, dict) else None
        if not token:
            raise CotacaoErro("Os Correios não devolveram o token de acesso. Confira as credenciais do CWS.")
        _TOKENS[chave] = (token, time.monotonic() + _CACHE_SEGUNDOS)
        return token

    def testar_conexao(self) -> None:
        """Chamada leve e segura para conferir as credenciais: pede um token novo (sem cotar nada)."""
        self._token(renovar=True)

    def _lote(self, caminho: str, corpo: dict) -> list[dict]:
        for tentativa in (1, 2):
            req = urllib.request.Request(f"{self.base}{caminho}", method="POST",
                                         data=json.dumps(corpo).encode())
            req.add_header("Authorization", f"Bearer {self._token(renovar=tentativa == 2)}")
            req.add_header("Content-Type", "application/json")
            req.add_header("Accept", "application/json")
            try:
                _status, resposta = self._pedir(req)
                break
            except CotacaoErro as exc:
                if tentativa == 1 and "(401)" in str(exc):
                    continue
                raise
        if isinstance(resposta, dict):            # alguns retornos embrulham a lista
            for chave in ("parametrosProduto", "parametrosPrazo", "itens", "resultado"):
                if isinstance(resposta.get(chave), list):
                    return resposta[chave]
            return [resposta]
        return resposta if isinstance(resposta, list) else []

    # --- cotação --------------------------------------------------------------------------------------------------
    def cotar(self, pedido: PedidoCotacao) -> list[OpcaoFrete]:
        pacote = pedido.pacote
        itens_preco, itens_prazo = [], []
        for i, servico in enumerate(self.servicos, start=1):
            item = {"coProduto": servico, "nuRequisicao": f"{i:04d}",
                    "cepOrigem": pedido.origem.cep_limpo, "cepDestino": pedido.destino.cep_limpo}
            itens_prazo.append(dict(item))
            item.update({
                "psObjeto": str(int((pacote.peso_kg * 1000).to_integral_value())),
                "tpObjeto": "2",
                "comprimento": str(int(pacote.comprimento_cm)),
                "largura": str(int(pacote.largura_cm)),
                "altura": str(int(pacote.altura_cm)),
            })
            if pacote.valor_declarado > 0:
                item["vlDeclarado"] = f"{pacote.valor_declarado:.2f}".replace(".", ",")
            if self.contrato and self.dr.isdigit():
                item["nuContrato"] = self.contrato
                item["nuDR"] = int(self.dr)
            itens_preco.append(item)

        precos = {str(r.get("coProduto")): r for r in self._lote(
            "/preco/v1/nacional", {"idLote": "mooduo", "parametrosProduto": itens_preco})}
        prazos = {str(r.get("coProduto")): r for r in self._lote(
            "/prazo/v1/nacional", {"idLote": "mooduo", "parametrosPrazo": itens_prazo})}

        opcoes, erros = [], []
        for servico in self.servicos:
            preco_r = precos.get(servico) or {}
            if preco_r.get("txErro"):
                erros.append(str(preco_r["txErro"]))
                continue
            preco = _decimal(preco_r.get("pcFinal"))
            if preco is None:
                continue
            prazo_r = prazos.get(servico) or {}
            prazo = ""
            if prazo_r.get("prazoEntrega") is not None:
                dias = prazo_r["prazoEntrega"]
                prazo = f"{dias} dia" + ("s" if str(dias) != "1" else "")
                data_maxima = str(prazo_r.get("dataMaxima") or "")[:10]
                if len(data_maxima) == 10:
                    ano, mes, dia = data_maxima.split("-")
                    prazo += f" (entrega até {dia}/{mes}/{ano})"
            opcoes.append(OpcaoFrete(transportadora="correios",
                                     servico=NOMES_SERVICO.get(servico, f"Correios {servico}"),
                                     preco=preco, prazo=prazo))
        if not opcoes:
            raise CotacaoErro(erros[0] if erros else
                              "Os Correios não devolveram preço para este CEP e pacote.")
        return opcoes
