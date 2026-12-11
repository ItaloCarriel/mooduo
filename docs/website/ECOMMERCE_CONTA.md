# Conta da loja e checkout

O catálogo e o carrinho são públicos. Para criar o pedido ou iniciar pagamento é obrigatória uma conta autenticada da mesma loja, distinta da conta interna do Mooduo. O cliente cria a conta em **Carrinho → Entre para finalizar**, com nome, e-mail e senha. A conta não libera menus internos e um cadastro de outra loja não vale aqui. Entrar preserva os itens; se houver cotação online anterior, calcule novamente após entrar.

A compra usa o nome e o e-mail da conta, não os valores que o navegador enviar. Não associamos pedidos antigos nem liberamos seu histórico só por coincidência de e-mail. O e-mail nesta versão é identificador de login e não é confirmado por uma mensagem externa. Google e SMS não são opções ativas nesta entrega; exigem integração e configuração próprias. Não há fluxo de recuperação automática nesta versão.

Operação: a migração 0009 cria contas e sessões e adiciona a referência de cliente aos novos pedidos. Pedidos antigos e links existentes não são anulados. Nenhum pedido novo pode ser criado com sessão ausente, vencida, revogada ou de outra loja.
