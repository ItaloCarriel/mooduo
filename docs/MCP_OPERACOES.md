# Operações de Produtos pelo MCP

O servidor segue o padrão do MCP do Odoo 19: cada operação é separada do modelo e precisa passar pela permissão da conexão e pela ACL do usuário responsável. A lista de ferramentas e a exportação apresentam somente o que foi liberado.

| Operação | Ferramenta | Efeito |
| --- | --- | --- |
| search | buscar_produtos | Consulta nomes e SKUs de produtos ativos. Padrão das conexões existentes. |
| read | ler_produto | Consulta os campos comerciais permitidos de um SKU da empresa da conexão. |
| create | propor_criacao_produto | Gera uma prévia; o produto é criado inativo após aprovação. |
| write | propor_edicao_produto | Gera uma prévia com antes/depois; o produto só muda após aprovação. |

Para uma conexão OAuth com mais operações, solicite os escopos `produtos.ler produtos.catalogo` na configuração avançada do cliente. Um administrador seleciona as permissões no novo consentimento; nenhuma opção adicional vem marcada. O recurso permanece limitado à empresa escolhida. Chaves anteriores não ganham novos privilégios.

O MCP devolve o link para revisão. A decisão exige a sessão de um administrador na mesma empresa. O servidor confere validade, ACL do responsável, versão do produto e eventual alteração entre a prévia e a aprovação. Edições de preço de compra ou venda exigem uma proposta separada das demais alterações. Não há exclusão, publicação, troca de SKU nem acesso a métodos genéricos. As referências de categoria, marca, linha e sublinha precisam existir e estar acessíveis. Descrição do site e upload de mídia não fazem parte deste fluxo de cadastro.
