# MCP: novas entradas WhatsApp por consulta incremental (laboratório)

Ferramenta **somente leitura** `mooduo_ler_entradas_whatsapp`. Não interfere na
leitura do Chat, não chama o provedor, não envia respostas, não traz mensagens
saídas, grupos, agenda, histórico externo, anexos, bytes, URLs ou credenciais.
Metadados normais de auditoria do MCP continuam existindo.

## Habilitação futura (não ativada neste PR)

- `MOODUO_MCP_WA_INCREMENTAL=1` é exigida; default desligada. Não é cadastrada pelo
  gerador automático do módulo. Um administrador deve registrar manualmente apenas
  a operação Ler de `Novas entradas WhatsApp`, selecionar o usuário autorizado e
  habilitar os campos de conteúdo e/ou número somente se necessário.
- Módulo WhatsApp instalado, modo MCP Leitura ou Todas, administrador ativo da
  empresa, conta individual vinculada/pin de origin/instância atual. Mantém RLS
  existing e o verificador de conta Evolution. Nova concessão OAuth explícita com
  escopo `mcp:read`; alteração de versão, campos ou revogação invalida concessão.
- O cliente passa **somente números E.164 exatamente autorizados**, de um a cinco,
  com `+` e DDI. O filtro é obrigatório em todas as consultas, SQL compara dígitos
  exatos, não há expansão de DDD, nono dígito, prefixo, agenda ou busca parcial.
  O cursor é vinculado também ao conjunto de contatos (ordem não importa); não
  permite mudar de números em meio ao monitoramento. Nova consulta sem cursor
  deve ser iniciada só para uma lista de números autorizada.

## Protocolo

```json
{"contatos":["+14155550123"],"limite":5}
```

Primeira chamada cobre os últimos 30 minutos de ingestão **local** (até 5s antes
agora). Retorna `entradas`, `cursor`, `mais`, `atrasado`, `sobreposicao_segundos`.
Cada entrada tem `id` interno estável (chave de deduplicação), `conversa_id`,
`quando` (evento), `tipo` e só inclui `corpo` (máx. 1.200 caracteres, com
`truncado`) e `numero` se liberados separadamente. Mídias retornam tipo e texto
já persistido, nunca bytes nem URLs. `limite` máximo 10 e respeita limite da
ferramenta. Não há totais nem consulta indiscriminada. A ferramenta não é uma
prova de recebimento externo e não substitui qualquer confirmação de cliente.

Na consulta seguinte reutilizar o cursor e **mesmos** contatos. Enquanto `mais`
for true, paginar em chamadas pequenas. Persistir o cursor _após_ processar os
IDs e deduplicar por `id` em armazenamento autorizado/limitado; nunca usar
corpo, número ou horário para identificar replays. Em falha repetir o último
cursor, não reiniciar automaticamente. Ao concluir uma janela, a próxima
começa dez minutos antes da fronteira anterior, nunca pelo timestamp WhatsApp.
Atraso superior a duas horas é sinalizado (`atrasado`) e recuperado em janelas
sucessivas de no máximo 60 minutos novos + sobreposição, até 24h. Após esse
limite ou cursor inválido, interromper e pedir revisão manual: não afirmar que
não há novas entradas nem descartar silenciosamente a lacuna. Cursores Fernet
cifrados/autenticados, limitados ao ambiente (chave), usuário, empresa, conta,
conexão OAuth, revisão de concessão e contatos exatos. Nova conexão/revisão/
chave ou conta exige revisão e nova consulta autorizada. Não compartilhar cursor.

## Limites de completude

Sem migração neste recorte, usa a ordem UUIDv7 gerada no recebimento local
(`uuid7()` é monotônica por processo, não por host/processos distintos). Não usa
a data do provedor para o watermark; uma antiga mensagem que chegue agora terá
UUID novo. A janela congelada usa horário PostgreSQL, pagina por UUID indexado,
SELECT limita a conta e filtros antes dos campos. A sobreposição recupera commits
atrasados e repetições **dentro de dez minutos**, não garante recuperação de um
commit mais antigo, clock skew maior ou uma ingestão que nunca chegou ao banco.
Não declarar sincronização exatamente-uma-vez nem ausência global de respostas.
Se for necessária garantia transacional mais forte, validar primeiro a sequência
local de ingestão por conversa/conta que está em laboratório em #471, então adotar
watermark compatível e reavaliar índice composto e plano de consulta em volume.
Não adicionar índice ou aplicar migração neste PR; PK UUID já existente permite
range scan, mas o custo deve ser medido para volume elevado. Gate continua off.

Testes: contrato e despachante do registro simulados; HTTP/OAuth/PostgreSQL com
empresa/conta/usuário, replays/backdate, limites, número semelhante excluído,
revogação, nova conexão, novos campos, conta substituída, mídia sem bytes.
Nenhum envio real, ativação, merge ou publicação faz parte desta entrega.
