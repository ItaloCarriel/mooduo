# Emissor fiscal unificado — plano, arquitetura e estado

Módulo ÚNICO: `mooduo_fiscal_br` (menu **Fiscal**, em `/fiscal`): motor em `emissor/`, tabelas, telas e travas no mesmo módulo.
A empresa só emite o documento marcado na aba **Fiscal** do cadastro dela (e só com o certificado digital do cadastro válido). Regra principal: **nenhum schema ou regra é inventado** — tudo vem dos pacotes oficiais
(MOC, NT, XSD); se o artefato não está no ambiente, o código falha com a mensagem de onde colocá-lo.

## Por que Python (e quais bibliotecas)

Já é a linguagem do projeto e as peças difíceis já estão resolvidas e em produção aqui:
`lxml` (C14N, XSD), `cryptography` (PKCS#12, RSA, SHA-1/256), `httpx` (mTLS, já em `Certificado.sessao()`).
Assinatura XMLDSIG é implementada à mão sobre elas (não `signxml`, que não está nas dependências e é
generalista demais para os MOC) e foi **validada contra a assinatura da manifestação do `mooduo_dfe`**, que a
SEFAZ já aceita. `nfelib`, `erpbrasil.edoc`, `sped-nfe` ficam só como referência de padrões. A3: interface
`Assinador` + adaptador PKCS#11 opcional (`PyKCS11`), não exercitado sem token.

## Arquitetura

```
nucleo/   erros · assinatura (A1/A3, XMLDSIG enveloped+C14N, verificar) · matriz (leiaute x XSD x NT x vigência)
          xsd (validador por pacote oficial, escolha por <ds:Signature>) · roteamento (UF→autorizador→URL)
          transporte (SOAP 1.2 + REST, mTLS, retentativa com backoff só em falha transitória)
nfe/ nfce/ cte/ mdfe/ nfse_nacional/   cada um: builder · validator · transmitter · events   (fases 2–5)
config/   matriz_versoes.yaml · autorizadores.yaml          (dados, não código)
xsd/      pacotes oficiais                                  (baixados por scripts/fiscal_baixar_artefatos.py)
```

Reuso: certificado A1 (`core_company.cert_pfx`, senha cifrada em `mooduo_dfe/cripto.py`, `Certificado.sessao()`),
fatura de venda/compra e `_fiscal_da_linha` (origem dos dados dos itens), cadastro fiscal do `mooduo_catalogo`
(NCM, CEST, grupos, IBS por estado/cidade, CBS no NCM).

## Fases

| Fase | Entrega | Estado |
|---|---|---|
| 1 | Núcleo: assinatura+verificação, matriz de versões, validador XSD, roteamento, SOAP/REST com mTLS e retentativa, instalador de artefatos | **feita** |
| 1b | XSD OFICIAIS instalados e versionados (19/11/2026): NF-e/NFC-e PL_010h (RTC) e PL_009g, CT-e 4.00 (NT 2026.005), MDF-e 3.00b (NT 2025.001), NFS-e Nacional 1.01; 218 XSD compilam | **feita** |
| 2a | NF-e 55: builder (ICMS 00/40/60/SN, PIS/COFINS, IBS/CBS por item e IBSCBSTot), chave+DV (CNPJ alfanumérico), assinatura, validação no XSD oficial, envio SOAP, protocolo, procNFe, idempotência (204→consulta), rejeição registrada | **feita** (testes com SEFAZ simulada; não houve homologação real) |
| 2b | Eventos (cancelamento, CC-e, inutilização), QR Code e infNFeSupl da NFC-e, contingência (tpEmis/dhCont/xJust), persistência (módulo mooduo_fiscal_emissor: documentos, eventos, tentativas, RLS, idempotência por chave) | **feita** (SEFAZ simulada) |
| 2c | **Pedido de venda → NF-e** (`faturamento.py`): dados do cadastro (empresa, cliente, produto), IBS/CBS calculado com a alíquota do estado e do município de destino + CBS/reduções do produto (com fallback no NCM), obrigatório quando o pacote vigente é o da RTC e CRT=3, numeração por série, vínculo com o pedido, sem NF-e duplicada, venda interestadual (CFOP 6xxx, ICMS interestadual) | **feita** (SEFAZ simulada) |
| 2d | **Botão Emitir NF-e na FATURA de cliente** (rascunho ou lançada; empresa habilitada; confirmação mostra homologação/produção; erro capturado na transação para guardar a rejeição; vira Ver NF-e depois de autorizada) | **feita** |
| 2e | ICMS ST/DIFAL, EPEC/offline completos, URLs e CSC por UF, Simples Nacional na RTC | pendente |
| 3 | NFS-e Nacional: DPS 1.01 validada no XSD oficial, assinada, GZip+Base64 `{"dpsXmlGZipB64": ...}`, `POST /nfse`, idempotência pelo Id da DPS (`GET /dps/{id}`), rejeição com código do ADN, NFS-e validada no XSD, cancelamento (evento 101101) | **feita** (ADN simulado; swagger oficial exige certificado) — falta: ABRASF 2.03, IBSCBS da RTC, consulta/distribuição DF-e |
| 4 | CT-e 4.00 (builder/transmitter/eventos) | pendente — XSD instalados |
| 5 | MDF-e 3.00b (builder/transmitter/eventos, encerramento, CIOT) | pendente — XSD instalados |
| 6 | DANFE/DACTE/DAMDFE/DANFSe, telas, fluxogramas e guias | pendente |

Cada fase fecha com testes passando e commit no `main`. Fases 2–5 só entram em homologação real com certificado
de teste e, **para produção, só com confirmação explícita**.

## Riscos

1. **Homologação real não executada.** O XML da NF-e passa no XSD oficial e a assinatura é verificável, mas só a
   SEFAZ de homologação (com certificado de teste) prova a aceitação; o dublê dos testes não prova isso.
2. **Nomes/vigências na matriz** foram informados sem conferência (marcados `verificar: true`), em especial
   o pacote da NT 2025.002-RTC e a data 03/08/2026; `--conferir` lista o que sobrou.
3. **URLs de autorizadores**: `verificado: false`; o roteamento **bloqueia produção** até serem conferidas na
   Relação de Webservices oficial. Rondônia foi lançada como SVRS sem conferência.
4. **Algoritmo de assinatura** por documento (SHA-1 nos MOC de NF-e/CT-e/MDF-e; SHA-256 na DPS) por conferir no MOC.
5. **Homologação real** exige certificado A1 de teste e credenciamento (CSC na NFC-e; ADN na NFS-e Nacional).
6. Rondônia: NFS-e é municipal; só emite pelo padrão Nacional onde o município aderiu.

## Estado da Fase 1 (verificável)

`pytest tests/test_fiscal_nucleo.py` — 17 testes: assinatura SHA-1/SHA-256 com verificação, detecção de
adulteração, compatibilidade com a assinatura da manifestação, escolha do pacote pela vigência, XSD (ausente,
erro com linha, escolha por assinatura; **com schemas-fixture de teste, não oficiais**), roteamento (produção
bloqueada, UF sem autorizador), SOAP/REST (backoff 2s/4s, 4xx e SOAP Fault sem repetir, 422 do ADN devolvido).

`python scripts/fiscal_baixar_artefatos.py --conferir` lista o que falta instalar.

## Habilitação e telas

* Cadastro da empresa › aba **Fiscal**: `fiscal_emite_nfe/nfce/cte/mdfe/nfse` (padrão: desligado). `servico.exigir_habilitado`
  recusa a emissão de documento não habilitado; `servico.contexto_emissao` ainda exige certificado A1 válido (aba
  Certificado digital) e CNPJ de mesma raiz. O emitente/prestador vem do cadastro da empresa.
* O ambiente (homologação/produção) vem de `fiscal.ambiente` (Configurações › Fiscal); produção exige também `permitir_producao=True`.
* Menu **Fiscal** (`/fiscal`): documentos emitidos, eventos, tentativas/rejeições e a habilitação de cada empresa.
