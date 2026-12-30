# Candidata: reserva tipada no ledger real, SEM despacho

Recorte dependente do PR #479, base b91314e27b7432c8f35cd3632d0c420d447c9986.
Draft separado. **Bloqueado para merge/deploy.** Não executa em homologação,
produção, Evolution, WhatsApp, MCP, nem altera a interface ou registros de
clientes. Migração candidata 0016, separada de 0015 (recepção #477).

## Garantia central e reversão

A tentativa de mídia usa a mesma wa_evo_item/chave/nonce única de texto, sem
duplicar fila, sem nova direção e sem alterar a chave existente. tipo_saida
tem default texto para linhas antigas (inclusive ecos e entradas). Rótulo
Imagem/Áudio/Documento só sinaliza reserva; não é payload enviável. A migração
adiciona tabela imutável wa_evo_saida_anexo com vínculo composto ao item,
tipo/digest/MIME/origem, identidade e destino, RLS/FORCE com empresa ativa e
permitida. Trigger de constraint deferred exige a linha do anexo no commit.
A associação do tipo e do destinatário/conta é validada no insert. Tipo,
nonce, escopo, autor e corpo de reserva de mídia não podem ser trocados.

**Veto no banco:** tipo diferente de texto não pode possuir disparada_em,
dispatch_token, dispatch_terminado_em, id_externo ou status aceito. Mesmo o
UPDATE de claim do binário antigo falha com 23514 ANTES de produzir corpo e
token, logo não há transporte nem falso aceite. Tipo não pode ser trocado
para texto para contornar o veto. Claim/finalização/terminalidade de texto
também filtram tipo explicitamente no código atualizado e reserva rejeita
nonce pertencente a outra mídia. Código histórico de cancelamento pré-claim
continua utilizável e mantém registro imutável. Não há claim de mídia, não
há reconciliação/terminalidade de mídia e não há POST.

O helper de reserva está somente em tests: exige banco mooduo_test*, papel
de teste, flag exclusiva do ensaio, ACL real de administrador, configuração
pinada, identidade sintética, consentimento de primeiro contato, seleção
explícita e limites. Reserva conta/conversa sob lock e insere item/anexo na
mesma transação. Quota de saída 128 MiB separada da recepção; definir orçamento
conjunto/retention futuro antes de liberar. A associação não é exposta por
API, UI ou MCP.

## Validação e riscos

Ensaio PostgreSQL WASM/PGlite executou 0006/0007/0008/0010/0014 reais e 0016
candidata, com papel não-superuser. Confirmou: texto histórico intacto;
item+anexo comitado; SQL antigo de claim de mídia rejeitado (23514);
nonce conflitante com texto (23505); mutações de tipo, nonce, bytes e
reserva sem anexo rejeitadas (P0001); cancelamento existente e RLS válidos.
Testes adicionais CI PostgreSQL real exercitam ACL, consentimento, rollback,
nonce cruzado concorrente em duas sessões, commit atômico e ausência de
chamada real, incluindo o SQL do binário antigo.

Antes de qualquer deploy revisar locks/tempo da validação da CHECK em
ledgers grandes, retenção/remoção de anexos (imutabilidade impede apagar),
backup e rollback sob volume. Não ativar o caminho antes de implementar
um dispatcher específico e alterar deliberadamente o veto em migração
posterior, com revisão de segurança, token claim/ACK único, RLS e ACL/CSRF,
verificação de identidade atual, quota/receipts/eco, limites de resposta,
saneamento mídia, HTTPS e integrações externas sem replicação não autorizada,
gesto de seleção explícito e UI aprovada. Versão anterior permanece incapaz
de enviar uma reserva de mídia; porém uma reversão do schema requer plano
de manutenção específico antes de criar registros reais. Testes não
representam disponibilidade operacional.
