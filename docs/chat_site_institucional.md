# Atendimento do site institucional

O visitante abre **Conversar agora** sem criar conta. A primeira mensagem cria a conversa e entra em
**Mensagens → Chat → Atendimento do site**, marcada como **Site** e não lida. A caixa acompanha a chegada
de mensagens enquanto o Chat está aberto. A resposta aparece na mesma janela do visitante (consulta
periódica). Abrir o botão sem enviar não cria uma conversa. Não envia WhatsApp nem pede telefone.

## Homologação e ativação

Desligado por padrão. Antes de ativar o site, verifique a edição da política de privacidade que
descreve o atendimento, o cookie essencial, a retenção e o contato de privacidade.

- No ERP e no servidor institucional: defina `MOODUO_CHAT_SITE_EMPRESA` como o UUID da empresa do site
  e `MOODUO_CHAT_SITE_DIR` como caminho absoluto para o mesmo volume local privado com permissão de leitura
  e escrita aos dois processos. Use volume em disco local compatível com bloqueios POSIX, não NFS/SMB
  ou hosts separados. O caminho não deve estar no snapshot público nem no volume de documentos expostos.
  Use usuários/grupo de serviço dedicados; não autorize outros usuários do host a ler o diretório.
- No ERP: defina `MOODUO_CHAT_SITE_OPERADOR` como o UUID da conta interna responsável pelo atendimento,
  com acesso a Mensagens e à empresa. Só essa conta, com a empresa ativa e o Chat habilitado, vê a fila.
- No servidor institucional: `MOODUO_SITE_URL_PUBLICA` deve ser a origem exata que atende o domínio
  (por exemplo, `https://mooduo.com.br`, sem rota). Loopback HTTP é apenas para desenvolvimento.
- Crie backup do volume privado usando mecanismo compatível com SQLite. Valide as duas aplicações
  completas em homologação com o mesmo volume, dois navegadores e dois usuários antes de ativar.
  Para desativar, retire `MOODUO_CHAT_SITE_DIR` nos dois serviços; as mensagens já gravadas não são apagadas.

A ponte guarda as mensagens em SQLite, isolada do banco do ERP. Guarda somente o hash da sessão anônima,
texto, direção e horários; sem IP, anexos, CPF ou número de telefone obrigatório. A sessão aceita mensagens
por até sete dias de inatividade, e o operador pode consultar até 30 dias. Registros antigos são removidos
na próxima entrada do site; adote limpeza programada e política de backups compatível para garantir remoção
mesmo na ausência de tráfego. Mensagens duplicadas após retransmissão têm chave de idempotência.
Limites básicos já são persistentes por conversa e novas sessões; em produção configure também
limites de tráfego no proxy de borda. A primeira versão não atende múltiplas instâncias do ERP em hosts
diferentes nem lojas de terceiros.
