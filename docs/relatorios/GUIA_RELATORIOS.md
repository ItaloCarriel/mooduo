# Relatórios

Os documentos comerciais usam visões `type="report"`: o corpo fica no XML da
visão e o cabeçalho, as cores e o rodapé vêm de **Configurações › Layout de
documentos**.

## Assinatura do usuário

Quem monta um modelo pode usar a assinatura de quem gera o relatório —
definida na aba **Assinatura** do cadastro do usuário. São duas coisas
separadas, como no Odoo: a **rubrica** (imagem desenhada na tela ou importada
como PNG, para assinar documentos) e a **assinatura de e-mail** (texto/HTML,
a mesma dos modelos de e-mail):

| Variável | O que entra |
|---|---|
| `{{ assinatura_rubrica }}` | A rubrica do usuário (imagem embutida), com linha e nome abaixo. |
| `{{ assinatura }}` | A assinatura de e-mail em HTML, sem escapar. |
| `{{ assinatura_texto }}` | A assinatura de e-mail em texto puro, com as quebras de linha. |

O bloco padrão, já incluído no pedido de venda, no pedido de compra e na
ordem de serviço, é:

```xml
<div class="r-assinatura">{{ assinatura_rubrica }}{{ assinatura }}</div>
```

Se o usuário não tiver rubrica nem assinatura de e-mail definidas, as
variáveis ficam vazias e esse bloco não aparece no documento. Listagens, relatórios financeiros e
documentos fiscais oficiais não recebem a assinatura automaticamente.
