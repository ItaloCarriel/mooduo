# Terminal de confiança para cotas offline — laboratório isolado

O candidato Ed25519 existente continua explicitamente sem autorização de cobrança.
O módulo `promocoes_terminal_lab.py` não é importado por rota/PDV/worker e não
recebe pagamento. O ensaio usa três chaves sintéticas, banco SQLite em arquivo
com WAL e synchronous FULL, e uma âncora assinada após desafio fresco.

O emissor central vincula cada candidato a um desafio e terminal cadastrado,
uma única vez; reenvio do mesmo pedido devolve os bytes anteriores, outro
terminal/desafio não recebe autorização. Na borda, o processo separado verifica
assinatura e hash do candidato, a assinatura da âncora, o desafio, a identidade
da chave e o intervalo de vigência. O relógio monotônico Linux CLOCK_BOOTTIME
inclui suspensão; após reinício não existe âncora para novo consumo. A duração
estimada pela diferença monotônica é limitada pela janela assinada e pelo RTT.
O recibo sai somente depois de commit SQLite, com unicidade por uso e UUID local.
O mesmo recibo pode ser recuperado após reinício; a triagem central confirma
assinaturas, vínculo e janela e é idempotente. Não registra pagamento, venda,
estoque, documento fiscal nem baixa da cota.

## Pré-requisitos restantes de produção

- Serviço instalado e controlado pelo operador em conta de SO dedicada, diretório
  e banco inacessíveis ao navegador, chaves não exportáveis (TPM/keystore),
  anti-rollback/anti-clonagem do armazenamento e identidade autenticada da
  máquina. O laboratório usa chaves Python, não atesta o hardware.
- Medir e especificar limite de deriva da fonte de tempo e margem conservadora
  para o relógio monotônico; CLOCK_BOOTTIME é só Linux, não prova relógio nem
  suspensão do Windows. Reiniciar sem âncora não autoriza novo consumo.
- Substituir o SQLite central por um worker autenticado com cadastro e revogação
  de terminal, vinculado à empresa/caixa/sessão e ao ledger PostgreSQL já
  existente; chave e hora vêm do servidor, não de payload do navegador.
- A interface protegida de IPC/serviço local, autenticação do operador, política
  de atualização e instalação, e prova de pagamento (inclusive falha entre
  cobrança e gravação) precisam de laboratório físico e testes de ponta a ponta.
  Não conectar o navegador diretamente ao SQLite nem usar o recibo para liberar
  o pagamento. Ausência/expiração/incerteza deve recusar promoção offline.
- Testes: `tests/test_promocoes_terminal_lab.py` cobre arquivos SQLite
  descartáveis, reinício, replay/triagem, terminal incorreto e expiração.
