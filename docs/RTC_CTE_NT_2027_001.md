# CT-e: referência documental 2027.001 v1.00

Em 29/12/2026, foi conferida a NT publicada em 23/12 no
[Portal CT-e SVRS](https://dfe-portal.svrs.rs.gov.br/Cte/Documentos),
com o respectivo pacote XSD. PDF SHA256
`6a2cb506b3b7ab553d44b7b4861ba5d229a7e7ff3b426679cede10a1cf34b9a9`,
ZIP SHA256
`954aaab3be6c996ff0986bede80c35a485f2800db9a27623f6c40e6b749f4d8b`.
A [orientação conjunta RFB/CGIBS de 24/12](https://cgibs.gov.br/comite-gestor-do-ibs-e-receita-federal-emitem-comunicado-conjunto-sobre-adiamento-da-reforma-tributaria)
mantém a transição até 28/02, sem cobrança efetiva do IBS/CBS destacado para testes.

- P.3/7: cronograma de campos em 08/02 homologação e 01/03 produção.
  No período de transição, em produção, RV 365 confere `vTotDFe` com
  o bruto da prestação, sem adicionar IBS/CBS de teste. A partir de março,
  confere a soma bruto + valores documentais IBS/CBS. O destaque de teste
  não pode compor recebível ou cobrança. A homologação simula ambos.
- P.4–5: líquido não inclui tributos; bruto inclui os tributos que compõem
  o preço; final evidencia os valores IBS/CBS pertinentes ao serviço.
  As hipóteses CRT 1–4 e indicador de regime regular são diferentes.
  Não deduzir incidência, imposto devido ou crédito a partir do CRT
  isolado, nem somar CBS já embutida no Simples.
- P.5–6: campos opcionais normal/OS `vTPrestFinal`, `vRecLiq/Final`,
  `Comp/vCompLiq/Final`; o schema os define como TDec_1302.
  O CT-e Simplificado tem divergência entre a NT e o ZIP: no XSD
  `det/vTPrestFinal` (NT usa vPrestFinal) e
  `total/vRecLiq, vRecFinal` (NT descreve vTRecLiq, vTRecFinal).
  Não emitir nem aplicar RV 1113–1118 desse modelo antes da confirmação.
- P.6: RV 1119 limita complemento a uma referência nos modelos 57/67.
  O schema ainda permite até dez ocorrências; o controle é regra de negócio
  por vigência, não alteração arbitrária no XSD. RV 907 e 909 deixam de
  ser necessárias nesse cenário depois da mudança.
- P.7: compras governamentais têm regras de alíquota zero por ente a
  partir de março/2027 e nova etapa 2033; não aplicadas neste recorte.

## Implementação candidata

`mooduo/rtc_cte_valor_final.py` faz conferência pura de dados explícitos,
cronograma, formatos monetários, composição do total e limite de referências.
Não vincula o emissor, apuração, DACTE ou pagamento. A validação é interna,
mais conservadora quando faltam valores; não declara aceitação pela SEFAZ.
Não calcula NCM, alíquotas, rateio, tributos devidos ou validade de cada chave.

Na main 654fa4a, o builder CT-e permite somente modelo 57 normal rodoviário,
gera o valor bruto e o grupo IBSCBS opcional, mas não gera vTotDFe nem
os campos novos. O XSD existente é anterior. O próximo passo é versionar
o pacote oficial por ambiente e data sem substituir esquemas históricos,
obter o valor líquido/final e a apuração por regime com origem auditável,
integrar em laboratório e validar os documentos e seus recebíveis.
Não oferecer emissão complementar/OS/Simplificado como implementada.
