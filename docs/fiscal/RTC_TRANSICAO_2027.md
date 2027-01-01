# RTC — transição de 2027 (recorte inicial)

Verificado em 27/12/2026:

- [Comunicado conjunto RFB/CGIBS de 24/12/2026](https://www.gov.br/receitafederal/pt-br/assuntos/noticias/2026/dezembro/comunicado-conjunto-receita-federal-do-brasil-2013-rfb-e-comite-gestor-do-ibs-2013-cgibs/): acordo judicial homologado com eficácia imediata, sujeito ao referendo do Plenário. A incidência e cobrança efetivas de CBS, IBS e IS ficam para 01/03/2027. Janeiro/fevereiro permanecem com PIS/Cofins, IPI e IOF-Seguros e respectivas escriturações. O destaque fiscal de CBS/IBS continua conforme cronograma, com alíquotas de referência indicadas no comunicado (10,4% CBS e 0,1% IBS, com redutores), ressalvado o Simples Nacional não optante pelo regime regular.
- [Cronograma documental RFB/CGIBS](https://www.gov.br/receitafederal/pt-br/acesso-a-informacao/acoes-e-programas/reforma-tributaria-do-consumo/orientacoes-da-reforma-tributaria/cronograma): Ato Conjunto 4/2026 e alterações 7 e 27/2026. A mudança de cobrança não adia automaticamente a emissão.
- [NT EFD-Contribuições 013/2026](https://www.gov.br/sped/pt-br/assuntos/comunicados/efd-contribuicoes/efd-contribuicoes-publicacao-da-nota-tecnica-13-2026): anterior ao acordo; prevê novas regras do PGE para a extinção das contribuições e créditos legados. A RFB anunciou ajustes posteriores ao acordo. Validar com PGE atualizado antes de entregar a escrituração real.

## Neste recorte

- EFD-Contribuições regular volta a aceitar janeiro e fevereiro no gerador existente, sem misturar competências anteriores e posteriores a 1º de março. A apuração usa as regras anteriores; o leiaute não ganha campos novos, nem tenta apurar a CBS. Retificadoras/saldos e demais regimes específicos continuam sujeitos às limitações atuais.
- Provisão de venda deixa de confundir destaque de teste de janeiro/fevereiro com dívida de IBS/CBS nesses dois meses. O XML e a competência original são mantidos. Gatilhos legados e estornos permanecem. Não corrige ou altera lançamentos históricos de 2026 automaticamente, nem finge revisar os requisitos condicionais do programa de conformidade de 2026.
- A emissão NF-e/NFC-e já seleciona pacote por data e nível RTC; apenas CRT 3 tem cálculo existente. A presença do destaque no XML não prova que a cobrança esteja correta.

## Próximos recortes, antes de produção

1. Confirmar regras do PGE e leiaute EFD ICMS/IPI de 2027, que o código ainda bloqueia; suportar regime de caixa, créditos de transição e demais exceções da EFD-Contribuições.
2. Rever as regras PIS/Cofins estimados e IPI após 01/03, antes de autorizar o período em produção. Não presumir extinção universal do IPI ou zerar indiscriminadamente tributos informados no XML. Conferir o tratamento contábil de destaques históricos de 2026, por revisão humana dos requisitos condicionais, sem regravar lançamentos.
3. Aplicar tabela de classificação e alíquotas por vigência/regime, produto, destino e operação real, com redutores, CST/cClassTrib, monofasia, Simples e hipóteses próprias. Não trocar todos os percentuais de cadastro globalmente.
4. Validar cálculo, total fiscal e comercial, crédito da aquisição, estorno e devolução; preparar integração oficial de apuração, PCONT, RAD e PSP, com credencial protegida, idempotência e conciliação de pagamentos.
5. Exercitar apenas dados sintéticos em CI e piloto autorizado, sem emissão real ou pagamentos. Prévia visual para qualquer tela nova. Nenhum deploy neste recorte.
