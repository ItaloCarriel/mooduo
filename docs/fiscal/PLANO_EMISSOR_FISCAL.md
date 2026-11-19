# Emissor fiscal unificado — plano, arquitetura e estado

Módulo: `mooduo/addons/mooduo_fiscal_br/emissor/` (hoje manifesto `installable: false`; vira instalável na fase 2,
quando ganha tabelas). Regra principal: **nenhum schema ou regra é inventado** — tudo vem dos pacotes oficiais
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
| 1 | Núcleo: assinatura+verificação, matriz de versões, validador XSD, roteamento, SOAP/REST com mTLS e retentativa, script de artefatos | **feita** (17 testes) |
| 2 | NF-e/NFC-e 4.00: persistência (documento, evento, tentativa/erro), montagem a partir da fatura, validar→assinar→enviar→consultar recibo, idempotência por chave, eventos (cancelamento, CC-e, inutilização), QR Code/CSC, contingência SVC/EPEC/offline, grupos IBS/CBS/IS (NT 2025.002-RTC) | pendente — **precisa dos XSD PL_009_V4/PL_010** |
| 3 | NFS-e Nacional: DPS assinada → GZip+Base64 → `{"dpsXmlGZipB64"}`; emissão, consulta, cancelamento, distribuição; adaptação ABRASF 2.03 | pendente — precisa XSD da DPS + swagger do ADN + credenciais |
| 4 | CT-e 4.00 (`cte`, `cteOS`, `GTVe`, modal rodoviário; cancelamento, CC-e, manifestação do tomador) | pendente — precisa PL_CTe_400 |
| 5 | MDF-e 3.00b (encerramento, cancelamento, inclusão de DF-e, passagem, CIOT NT 2026.001) | pendente — precisa PL_MDFe_300b |
| 6 | DANFE/DACTE/DAMDFE/DANFSe (reimpressão), telas, documentação final (fluxogramas, guia de certificado/CSC) | pendente |

Cada fase fecha com testes passando e commit no `main`. Fases 2–5 só entram em homologação real com certificado
de teste e, **para produção, só com confirmação explícita**.

## Riscos

1. **Artefatos oficiais ausentes.** Sem os XSD, o validador falha explicitamente; a montagem de XML pode ser
   escrita, mas não pode ser declarada “sem rejeição de schema” até validar contra o pacote.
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
