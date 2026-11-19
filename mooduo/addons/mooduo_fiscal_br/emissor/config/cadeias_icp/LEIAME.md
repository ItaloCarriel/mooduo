# Cadeias ICP-Brasil confiadas nas conexões com a SEFAZ

O SVRS (e outros autorizadores) usam certificado de servidor emitido pela ICP-Brasil, cuja raiz NÃO vem nas lojas de
certificados do Linux/Docker (erro `CERTIFICATE_VERIFY_FAILED ... unable to get local issuer certificate`).
Estes certificados são adicionados SÓ às conexões do emissor fiscal (nada é instalado no sistema).

| Arquivo | Assunto | SHA-256 (DER) | Validade |
|---|---|---|---|
| ICP-Brasil_Raiz_v10.pem | Autoridade Certificadora Raiz Brasileira v10 (autoassinada) | `6e0bff069a26994c15de2c4888cc54af84882e5495b7fbf66be9ccffec7489f6` | 2032-07-01 |
| SERPRO_SSLv1.pem | AC SERPRO SSLv1 (assinada pela Raiz v10) | `08fc942d5176e568acbef9c595f36a20de6acf9ea30c6f5fcedd48216ed5b070` | 2032-07-01 |

Origem (conferida em 19/11/2026): a raiz foi baixada do repositório oficial do ITI
(https://acraiz.icpbrasil.gov.br/credenciadas/RAIZ/ICP-Brasilv10.crt, via https://www.gov.br/iti/pt-br/assuntos/repositorio/repositorio-ac-raiz)
e é idêntica à contida na cadeia do SERPRO (http://repositorio.serpro.gov.br/cadeias/serprossl.p7b); a raiz é
autoassinada com assinatura válida e assina a intermediária. Outras UFs podem exigir outras raízes/intermediárias da
ICP-Brasil: basta colocar o `.pem` nesta pasta (o carregador lê todos). Antes de confiar em um novo arquivo, confira o
SHA-256 com o publicado pelo ITI.
