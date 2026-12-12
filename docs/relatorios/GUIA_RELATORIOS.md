# Relatórios

Os documentos comerciais usam visões `type="report"`: o corpo fica no XML da
visão e o cabeçalho, as cores e o rodapé vêm de **Configurações › Layout de
documentos**.

## Assinatura do usuário

Quem monta um modelo pode usar a assinatura de quem gera o relatório — a
mesma definida na aba **Assinatura** do cadastro do usuário, como nos modelos
de e-mail:

| Variável | O que entra |
|---|---|
| `{{ assinatura }}` | A assinatura em HTML, sem escapar. |
| `{{ assinatura_texto }}` | A mesma assinatura em texto puro, com as quebras de linha. |

O bloco padrão, já incluído no pedido de venda, no pedido de compra e na
ordem de serviço, é:

```xml
<div class="r-assinatura">{{ assinatura }}</div>
```

Se o usuário não tiver assinatura definida, as variáveis ficam vazias e esse
bloco não aparece no documento. Listagens, relatórios financeiros e
documentos fiscais oficiais não recebem a assinatura automaticamente.
