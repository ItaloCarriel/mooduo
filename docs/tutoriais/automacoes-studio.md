# Ações de servidor, agendas e regras no Mooduo

O Mooduo já oferece os três recursos em **Configurações → Técnico**. O
[Odoo, Ações](https://www.odoo.com/documentation/19.0/developer/reference/backend/actions.html)
e as [Regras de automação](https://www.odoo.com/documentation/19.0/applications/studio/automated_actions.html)
servem de referência, mas os cadastros e o executor são nativos do Mooduo.

| No Mooduo | Para que serve |
| --- | --- |
| Ações do servidor | Define o que fazer no modelo. Pode ser manual ou chamada por cron ou regra. |
| Ações programadas | Executa uma ação na empresa escolhida, em um intervalo e horário. |
| Regras de automação | Dispara uma ou mais ações por evento ou data. Use filtros para limitar quais registros entram. |

## Preparar uma regra sem ativá-la

1. Em homologação, crie a ação do servidor e selecione um modelo e campos existentes.
2. Teste a ação manualmente em um registro sintético, com filtro estreito. Não use clientes, endereços ou números reais.
3. Crie o agendamento ou a regra como desativada. Confirme empresa, filtro, intervalo ou gatilho.
4. Teste o caso correto, outro registro que não pode mudar e uma falha. Confira **Última execução** para o cron e a auditoria do Studio.
5. Somente depois da revisão, ative a regra ou o cron no ambiente correspondente. **Executar agora** é execução real no ambiente aberto, não prévia.
6. Para regras temporais, a ativação começa uma janela nova. Para eventos na atualização, restrinja os campos e condições antes/depois. A proteção contra chamadas recursivas não equivale a executar uma única vez por toda a vida do registro.

Os exemplos de teste não instalam regras comerciais. A camada nativa usa
mooduo/addons/mooduo_studio para os modelos e execução,
mooduo/web/automacao_web.py para as telas e tests/test_automacao.py /
tests/test_qa_studio.py para testes. Não copie XML de ir.cron ou
base.automation diretamente para o Mooduo.

## Verificação em homologação

- Ação manual: um registro dentro do filtro muda; o registro fora do filtro não muda.
- Cron: dois ciclos com o mesmo horário não executam a mesma ocorrência duas vezes.
- Regra temporal: valide mais registros do que cabem em um lote e simule falha; o horário da última execução só deve avançar quando a janela terminar sem erro.
- Regra por alteração: edição de campo não monitorado não dispara; uma ação que escreve no próprio registro não volta a chamar a mesma regra dentro da execução.


## Exportar para revisão

Em **Studio → Módulos**, abra seu módulo e use **Exportar**. O YAML inclui a
definição das ações do servidor, os agendamentos e as regras, com as ações
vinculadas na ordem em que rodam. Agendamentos e regras saem desativados; o
arquivo não inclui empresa vinculada, próxima execução, última execução ou
erro operacional. Na revisão, escolha a empresa e o primeiro horário do cron,
e confira as referências às ações e os filtros. A exportação é para revisão
ou reprodução manual, não instala nem executa estas definições.
