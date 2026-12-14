# Configurar a loja do Site

1. Em **Apps**, instale **E-commerce** (o módulo Site é uma dependência).
2. Em **Site → E-commerce**, publique apenas os produtos que devem entrar na loja; configure a vitrine da empresa ativa.
3. Em **Métodos de entrega**, cadastre retirada gratuita e/ou entrega com preço fixo. Para restringir entregas, cadastre prefixos de 1 a 8 dígitos em **Prefixo do CEP**. Sem regras, um método de entrega atende qualquer CEP brasileiro válido. Se o método tem regras mas todas foram desativadas, a modalidade fica indisponível.
4. Em **Formas de pagamento**, cadastre os meios que a equipe vai combinar manualmente com o cliente. Eles não confirmam pagamentos. A tela **Tokens de pagamentos** não armazena cartões e não oferece cadastro manual de tokens; depende de um futuro provedor habilitado a tokenizar.
5. Opcional: defina atributos e atribua valores por SKU. Variantes vendáveis são SKUs separados; descrever uma cor não troca automaticamente o produto. Em **Faixas de produtos**, crie selos visuais para a vitrine e vincule um selo por SKU. **Limites de quantidade** é uma opção separada para controlar unidades mínimas e máximas no carrinho.
6. Opcional: crie uma **Lista de preços**, informe seus preços por SKU e marque-a como padrão. Há no máximo uma lista padrão por empresa. O SKU sem regra mantém o preço de varejo do catálogo.

**Isolamento.** As configurações ficam na empresa ativa. O mesmo SKU pode existir em empresas diferentes; o cadastro não tenta resolver produtos de outra empresa. Formulários administrativos usam a sessão autenticada do Mooduo, confirmação de origem, token padrão do app e permissão de administrador. O pedido da loja não comprova recebimento.
