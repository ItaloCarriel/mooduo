# Equivalência CST ↔ CSOSN

A Mooduo guarda um único campo `icms_cst_csosn` no produto, no grupo de tributação e na regra de NCM/CEST. O valor precisa ser CST (2 dígitos) no regime normal (CRT 3) e CSOSN (3 dígitos) no Simples Nacional e no MEI (CRT 1, 2 e 4). A tabela e a conversão ficam em `mooduo/addons/mooduo_catalogo/cst_csosn.py`.

A âncora, pedida pelo Italo, é **00 ↔ 102**: tributada integralmente no regime normal vira Simples Nacional sem permissão de crédito, e o contrário.

O restante segue o uso de mercado e o Manual de Orientação do Contribuinte (MOC) da NF-e. A conversão **não inventa crédito** do Simples (CSOSN 101 e 201). O padrão é o par sem crédito (102 e 202), coerente com 00 ↔ 102. Quem tiver direito a crédito pode pedir `credito=True` na função.

## Tabela

| CST (regime normal, CRT 3) | CSOSN (Simples / MEI) | Nota |
| --- | --- | --- |
| 00 tributada integralmente | 102 (101 se `credito=True`) | Âncora |
| 20 redução da base | 102 (101 se `credito=True`) | O SN não tem CSOSN próprio de redução |
| 40 isenta | 400 não tributada pelo SN | |
| 41 não tributada / imune | 300 imune | Usado em livros (CF/88 art. 150, VI, d) |
| 50 suspensão | 400 | O mais próximo no SN |
| 51 diferimento | 900 outras | |
| 60 ICMS cobrado antes por ST | 500 | |
| 61 monofásico cobrado anteriormente | 500 | |
| 10 tributada com ST | 202 (201 se `credito=True`) | |
| 70 redução da base e ST | 202 (201 se `credito=True`) | |
| 30 isenta ou não tributada, com ST | 203 | |
| 90 outras | 900 | |

No sentido inverso, 101, 102 e 103 voltam para 00; 201 e 202 voltam para 10; 203 para 30; 300 para 41; 400 para 40; 500 para 60; 900 para 90.

Não há par para os CST monofásicos de combustível 02, 15 e 53. Nesses casos a conversão devolve vazio e a gravação ou a emissão trava com mensagem pedindo correção no cadastro do produto.

## Onde a conversão roda

- Ao copiar a regra de NCM/CEST para o produto (`dados_fiscais` / `ajustar_ao_regime` / `reaplicar_em_produtos` e o gancho do cadastro).
- Ao mudar o regime tributário da empresa: produtos, grupos e regras de NCM/CEST **dessa empresa**. O cadastro compartilhado (sem empresa) permanece em CST; a conversão acontece na cópia.
- Ao gravar o produto, inclusive ao trocar a empresa.
- Ao emitir NF-e/NFC-e, se o código ainda não combinar com o CRT: converte e grava no produto; se não houver equivalência, trava com mensagem clara.

A regra-fonte em `fiscal_tributacao` compartilhada continua em CST (é a forma da legislação e da base de mercado). O produto da empresa do Simples recebe o CSOSN correspondente.

## Emissão (SM-15, rejeição 590)

O emitente CRT 1/2/4 só emite CSOSN e o CRT 3 só CST, qualquer que seja a origem do item (produto, nota de origem copiada na devolução, PDV). A trava fica em `builder.icms_do_regime` (usa esta tabela) e vale para toda NF-e/NFC-e. Devolução de COMPRA emitida por empresa do Simples com ICMS na nota de origem sai com CSOSN 900 (vBC, pICMS, vICMS e, se houver, vBCST/pICMSST/vICMSST proporcionais da origem) para o fornecedor estornar o crédito; ST já retida (CST 60) sai CSOSN 500; devolução de venda segue a conversão da tabela (00 → 102).
