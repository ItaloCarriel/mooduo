# PDV e crédito do cliente — auditoria parcial (laboratório)

Base: 2e6271db2ce7a1330d854dfc50aa3ca964732bac. O cadastro de crédito pertence a
`core.parceiro` e não apenas ao modelo visual Clientes. A projeção de consulta
para o PDV retornava uma credencial de autorização de venda a prazo, apesar de
`mooduo/segredos.py` e `_sync_segredos` já classificarem o campo como segredo.
O recorte remove a credencial das duas rotas de consulta, preserva o estado do
bloqueio, limite e autorização, e oferece apenas `tem_senha_venda_prazo` como
informação. Esta flag NÃO autoriza operação nem é uma verificação de senha.
Não há gravação, redefinição de credencial, ativação de crédito ou venda real.

A consulta por nome e código compartilha a mesma projeção; os testes HTTP
sintéticos conferem os dois caminhos. A confirmação de pedido continua
recusando cliente com `solicitar_autorizacao_venda`. O aviso de crédito atual é
informativo, não bloqueio automático. Não alterar essa regra comercial sem
uma especificação e cobertura das vendas online/offline. O cliente externo
do PDV, se usar o antigo campo para autenticação local, necessita de migração
para um fluxo de verificação no servidor, com bloqueio seguro offline; não
publicar este contrato sem confirmar compatibilidade. Nenhuma credencial
real foi lida e nenhuma tentativa de autorização foi feita.

Próxima fronteira: direito `clientes.credito` deve considerar criação e
alteração de `credito_autorizado`, `limite_credito`, remoção do bloqueio
`solicitar_autorizacao_venda`, `carencia_dias` e campos de condição de venda.
Não confundir com leitura de crédito ou saldo derivado de financeiro. O hook
`preparar_pessoa()` não é, por si só, uma guarda de autorização. Verificar
ACL, RLS, parceiro compartilhado, importador, MCP, formulários completos e
cadastro automático; campos de saldo e senha são recortes distintos e não
podem virar autorização ampla. A auditoria não está completa.
