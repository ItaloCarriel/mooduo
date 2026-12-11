# Portal do Cliente no Mooduo

O acesso fica na moldura `site_publico.html`, independentemente do modelo do site. Em um site publicado, `/conta` aplica o tema do site, não expõe ferramentas internas e inclui as ações Entrar, Minha Conta e Sair. O endereço também funciona com prefixo `/s/<site>`.

## Administrar

1. Publique o site e configure o e-mail transacional da empresa.
2. Abra **Contatos → Ação → Portal do Cliente** no contato da empresa ativa, com e-mail preenchido, usando acesso administrativo.
3. Conceda acesso. O convite entra na fila do próprio Mooduo; sua emissão não transforma o contato em usuário do ERP. O link dura 48 horas e pode ser usado uma vez.
4. Selecione explicitamente os documentos visíveis. Para pedidos de compra, a pessoa precisa ser fornecedora e a autorização é explícita. Remover um documento não altera o ERP. Revogar a conta cancela as sessões e convites.

## Sessões e dados

- A equipe usa o login nativo do ERP, na origem canônica (`MOODUO_ERP_LOGIN_URL` opcional), com 2FA já existente. Não se deve pedir senha interna em um domínio de loja. O botão da equipe aponta para o login confiável.
- Clientes entram na Área do Cliente; quem já usa a loja pode entrar ali com a mesma senha. Para acessar documentos do ERP, confirme um convite e, se já estiver autenticado na loja, vincule a conta existente. Inferência por e-mail é proibida. Para sites sem loja, o convite pode criar a credencial externa do portal.
- A área mostra apenas resumos publicados por parceiro e empresa: cotações, pedidos, faturas e ordens de serviço dos módulos ativos. Pedidos feitos na própria loja usam a associação explícita à conta do checkout. Não mostra PDFs internos, outras empresas, notas, impostos técnicos ou dados sem autorização. Não simula projetos, tarefas, apontamentos compartilháveis nem assinaturas recorrentes onde o sistema não os possui.
- Links de redefinição duram 30 minutos e invalidam sessões anteriores. O código via fragmento não segue nos registros de acesso HTTP. A conta privada e os resumos não usam cache público.
- Tokens de sessão e de convite são validados com hashes; ações POST públicas exigem CSRF próprio ao site. Em produção, manter HTTPS e proxy confiável. A caixa de e-mail e a fila transacional devem ser acessíveis somente a pessoal autorizado, pois transportam os próprios convites.

## Verificação

Execute `tests/test_site_portal_contas.py`, `tests/test_site_portal_documentos.py` e `tests/test_site_portal_layout.py` em PostgreSQL descartável, mais regressões de loja e Site. Use e-mail simulado em todos os testes. A publicação não concede acesso nem envia convites por si só.
