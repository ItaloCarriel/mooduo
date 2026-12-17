# Ponto eletrônico: captura, registros e cadastros

- **Bater ponto**: escolher Entrada ou Saída, tirar foto e registrar. O relógio oficial é o do servidor. A operação usa um identificador único para que uma resposta interrompida possa ser consultada ou repetida sem consumir outro NSR.
- **Registros de ponto**: Lista com busca, filtros, ordenação e seleção; Kanban por tipo; Painel; detalhe somente leitura. Marcações antigas sem tipo continuam como “Não informado”. A consulta usa apenas a empresa ativa. Administradores consultam a empresa; gestores veem somente os vínculos ativos explicitamente atribuídos; funcionários veem os próprios registros. A foto continua restrita ao titular.
- **Configuração → Jornadas / Vínculos**: cadastros com Lista, Busca, Kanban, Painel e Formulário. Gestor, filial, centro de custo e departamento podem ser preenchidos no vínculo. Os filtros usam esses cadastros atuais; não são um histórico organizacional.
- **Imprimir → Registros por origem**: em Lista, marque os registros e abra o PDF em outra aba; no Formulário, imprime só o registro aberto. Se a seleção contiver um registro fora do escopo, o relatório inteiro é recusado. Não envia ou anexa fotos.

## Limites da primeira entrega

Este pacote não constitui um PTRP validado. Os cadastros existentes registram carga em minutos, regime e tolerâncias, mas ainda não fornecem escala diária completa, classificação de pausas, ausências aprovadas, ajustes tratados, banco de horas ou integração. Os indicadores dependentes mostram “Sem dados para calcular”, e não zero. Horas trabalhadas aparecem apenas para recorte limitado e sem sequência ambígua de entradas/saídas. Dados originais não são regravados nesta atualização.

Permanecem pendentes: Espelho de Ponto Eletrônico, AEJ, Inconsistências/Ocorrências, Faltas/Dias sem Registro, Horas Extras/Faltas/Atrasos, Ajustes/Inclusões, Inter/Intra­jornada, Absenteísmo, Totais/Saldos, Presença/Status, Auditoria, Vínculos/Cadastros e Múltiplas Matrículas. Antes da emissão oficial, implementar tratamento da jornada e validar os artefatos com o leiaute oficial e com casos reais de homologação. O AEJ é um arquivo de exportação assinado, não um PDF para impressão. Fonte: [Portaria MTP nº 671 compilada](https://www.gov.br/trabalho-e-emprego/pt-br/assuntos/legislacao/portarias-1/portarias-vigentes-3/WORDPortarian671de8denovembrode2021compilada08.12.20261.pdf#page=25).

## Aceite em homologação

1. Bater Entrada/Saída, negar câmera e localização, e perder a resposta da gravação. Conferir um único NSR e o horário confirmado pelo servidor.
2. Conferir uma marcação anterior à migração e executar a checagem da cadeia. O tipo legado não deve ser inferido.
3. Abrir Lista/Kanban/Painel/Form com funcionário, gestor da equipe, terceiro não autorizado e segunda empresa. Conferir filtros, limites, paginação e bloqueio da foto fora do titular.
4. Imprimir NSRs selecionados e checar que qualquer NSR não autorizado invalida a seleção inteira. Testar desktop e celular.
5. Abrir Jornadas e Vínculos pelo próprio menu, testar Busca e abrir os registros a partir de cada indicador.

## Base de apuração em desenvolvimento

O cálculo diário recebe um recorte explícito e uma escala efetiva por dia: `None`
significa escala desconhecida; uma escala conhecida sem intervalos significa folga.
Ele não deriva horários do regime ou da carga diária, nem classifica automaticamente
a ausência de registros como falta. Janelas noturnas podem atravessar a meia-noite.
As durações comparam instantes com fuso, sem adotar o horário do servidor por padrão.

Ajustes previamente aprovados entram em uma sequência tratada separada: desconsiderações
referenciam o NSR original e inclusões têm referência própria. O cálculo não grava no
banco, não altera o registro original, não autoriza ajustes e não conta batidas antigas
sem tipo como entrada ou saída. A camada que integrar o cálculo deverá verificar empresa,
vínculo, permissões, aprovação dos ajustes e o recorte da jornada.

Esta base não gera saldo, abono, falta oficial ou arquivos regulatórios. Persistência
versionada, integração aos indicadores e aos relatórios permanecem pendentes.

A persistência grava revisões em separado, com ator, recorte, escala efetiva e
referências das batidas e dos ajustes. Não altera marcações originais ou revisões
anteriores. Uma requisição repetida com a mesma entrada retorna a revisão existente;
recortes sobrepostos de dias diferentes são recusados. A operação é um serviço
interno para o fluxo de RH, ainda sem formulário de configuração ou aprovação.

O card **Horas previstas** só mostra número quando há escalas apuradas para todo
o conjunto de vínculos e dias do filtro. Sem cobertura integral, mantém “Sem
dados para calcular”. Filtros que recortam marcações (tipo, origem e busca) não
são usados para somar escalas. Isso não classifica faltas nem gera banco de horas.

### Auditoria do tratamento

O serviço de apuração exige motivo vinculado a cada inclusão, desconsideração
ou ausência integral aprovada. Registre a razão operacional sem diagnóstico,
atestado ou outro dado pessoal desnecessário. Motivos e marcações tratadas
ficam na mesma revisão imutável, com o administrador que a gravou. Uma correção
posterior cria revisão nova e preserva a anterior. Isso não substitui um fluxo
de solicitação/validação do RH: somente ações previamente aprovadas devem
chegar a esse serviço interno.

Na homologação, verificar separadamente ausência de escala, folga explícita,
jornada noturna com data de referência definida e batidas sem tipo. Para o
Espelho, mostrar separadamente originais e tratamentos, e bloquear a saída
oficial enquanto o recorte estiver incompleto. Para o AEJ, validar o leiaute
do Anexo VI e a assinatura CAdES destacada, antes de rotular qualquer arquivo
como oficial. O AEJ não é PDF; não gerar a partir de uma seleção de batidas
que não represente o período completo. Referências: [Portaria MTP 671, arts.
82 a 84](https://www.gov.br/trabalho-e-emprego/pt-br/assuntos/legislacao/portarias-1/portarias-vigentes-3/WORDPortarian671de8denovembrode2021compilada08.12.20261.pdf#page=25)
e [Perguntas e Respostas do MTE, REP](https://www.gov.br/trabalho-e-emprego/pt-br/assuntos/inspecao-do-trabalho/fiscalizacao-do-trabalho/Perguntas%20e%20Respostas%20REP).
