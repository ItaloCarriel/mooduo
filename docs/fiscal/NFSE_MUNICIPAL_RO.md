# NFS-e municipal de Vilhena e Porto Velho (RO)

Pedido do responsável em 04/12/2026: além da NFS-e Nacional, o webservice municipal de Vilhena e de Porto Velho,
também para empresas do Simples Nacional. A NFS-e Nacional continua sendo o padrão.

> A Resolução CGSN nº 191/2026 orienta ME/EPP do Simples, a partir da competência 11/2026, ao Emissor Nacional. O canal
> municipal ficou disponível para o Simples nesses dois municípios porque o responsável pediu; a escolha é da empresa.

## Escolha do canal

Configurações › Fiscal › NFS-e municipal › **Canal da NFS-e** (`fiscal.nfse_canal`, por empresa):

| valor | efeito |
|---|---|
| `nacional` (padrão) | DPS para a Sefin Nacional, como antes |
| `municipal` | só se o IBGE da empresa do documento for 1100304 (Vilhena) ou 1100205 (Porto Velho); qualquer regime |

A empresa que vale é a DONA da fatura (`faturamento.env_do_documento`), não a ativa na sessão. Uma fatura nunca sai com
duas NFS-e (nacional + municipal). NFS-e nacional e municipal dividem a série/numeração.

## Vilhena: WebISS, ABRASF 2.02

* XSD oficial ABRASF 2.02 em `emissor/xsd/nfse_abrasf/ABRASF_2.02/` (sem IBS/CBS: o XSD WebISS atualizado não foi obtido).
* `GerarNfse` síncrono; assinatura do `InfDeclaracaoPrestacaoServico` com RSA-SHA1 (manual 3.2.3). SOAP 1.2 do WSDL do
  WebISS: `nfseCabecMsg` + `nfseDadosMsg` como texto. Nova tentativa consulta o RPS (`ConsultarNfsePorRps`) antes.
* Cancelamento `CancelarNfse` com código 1, 2 ou 4 (3 e 5 são da prefeitura).
* Item da lista: `fiscal.nfse_item_lista_servico` ou derivado do cTribNac (060101 → 06.01). Confirmar o formato com a prefeitura.

## Porto Velho: API municipal (E&L), DPS nacional 1.01

* Reaproveita o builder e o XSD da NFS-e Nacional; muda só o destino e o token.
* Token só no `.env`: `MOODUO_NFSE_PORTO_VELHO_TOKEN_<CNPJ>` ou `MOODUO_NFSE_PORTO_VELHO_TOKEN`.
* **Envio real bloqueado**: o manual oficial com o nome do cabeçalho HTTP do token e o contrato da API não foi obtido
  (zip E&L 403, swagger 401). Testes rodam contra serviço simulado.

## Produção

Bloqueada por `permitir_producao=False` e por `verificado: false` nas URLs de `config/autorizadores.yaml` (`nfse_municipal`).
