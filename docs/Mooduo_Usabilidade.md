# Prompt Complementar — Usabilidade do Mooduo (Simples e Direto)

## Instrução Principal

O Mooduo deve ser **fácil de usar antes de ser completo**. A interface prioriza a clareza sobre a densidade de informação. O usuário não deve precisar de treinamento para realizar as tarefas do dia a dia.

---

## Regras de Usabilidade (Obrigatórias)

1. **Uma tarefa por tela.** Cada tela tem um objetivo claro. Se houver mais de uma ação principal, a tela está errada.
2. **Pouca informação visível.** Mostre apenas o essencial para a tarefa. Informações secundárias ficam em abas, seções recolhidas ou telas de detalhe.
3. **Passo a passo didático.** Fluxos complexos (ex: fechar venda, emitir NFC-e) são divididos em etapas visíveis, com indicador de progresso.
4. **Feedback imediato e curto.** Toda ação tem resposta visual em menos de 1 segundo:
   - Sucesso: mensagem verde curta ("Venda finalizada").
   - Erro: mensagem vermelha clara, dizendo **o que fazer** (não apenas o que falhou).
   - Processando: spinner ou botão em estado de loading.
5. **Sem jargão técnico.** Use palavras do dia a dia do lojista/restaurante/prestador. "Salvar" em vez de "Persistir". "Sincronizar" em vez de "Replicar".
6. **Botões grandes e claros.** Ação principal sempre destacada (cor primária, tamanho grande). Ações secundárias discretas.
7. **Nunca esconda o status híbrido.** O usuário sempre sabe se está online, offline ou sincronizando — mas sem alarmismo.
8. **Confirmação só para ações destrutivas.** Não peça confirmação para salvar, avançar ou adicionar item.
9. **Máximo de 5 campos por seção visível.** Se precisar de mais, agrupe em blocos ou abas.
10. **Mensagens curtas e acionáveis.** Ex: "Internet caiu. O sistema continua funcionando e sincroniza depois." (não: "Erro de conexão com o servidor remoto.")

---

## Checklist de Validação (para a IA usar antes de entregar uma tela)

Antes de considerar uma tela pronta, responda:

- [ ] Qual é a **única tarefa principal** desta tela?
- [ ] Um usuário novo consegue realizar essa tarefa **sem treinamento**?
- [ ] Há **mais de 5 informações** competindo por atenção? Se sim, o que pode ser ocultado?
- [ ] Toda ação tem **feedback visual** claro e curto?
- [ ] As mensagens de erro dizem **o que fazer**, não apenas o que falhou?
- [ ] O **status híbrido** (online/offline/sincronizando) está visível sem precisar clicar?
- [ ] Os botões de ação principal estão **grandes e destacados**?
- [ ] A linguagem é **do dia a dia do cliente**, sem jargão técnico?

---

## Exemplos Práticos

| Situação | ❌ Errado | ✅ Certo |
|----------|----------|----------|
| Erro ao emitir NFC-e | "Falha na comunicação com SEFAZ. Código 539." | "Não foi possível emitir a nota agora. A venda foi salva e será enviada automaticamente quando a conexão voltar." |
| Tela de venda | 20 campos fiscais visíveis | Apenas produto, quantidade, total e botão "Finalizar". Dados fiscais em aba separada. |
| Sincronização | "Sync status: pending (3 items)" | "3 vendas aguardando envio. Sincronizando..." |
| Ação destrutiva | Botão "Excluir" sem confirmação | Modal: "Excluir esta venda? Essa ação não pode ser desfeita." [Cancelar] [Excluir] |
| Onboarding | Manual de 50 páginas | Tour guiado de 3 passos na primeira venda. |

---

## Resumo para a IA

> **Construa menos, com mais clareza.** Cada tela deve ser óbvia para um usuário de primeira viagem. Esconda o complexo, mostre o essencial, dê feedback curto e claro, e nunca deixe o usuário sem saber o que aconteceu ou o que fazer em seguida.
