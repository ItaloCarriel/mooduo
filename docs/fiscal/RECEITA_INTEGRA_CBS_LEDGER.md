# Apuração Assistida CBS: controle persistente no laboratório

Complementa o PR #436. O módulo opcional `mooduo_rtc_cbs` não tem telas,
rotas, modelos ORM, exportação, sync, MCP, cron nem serviço de pagamento.
Só pode operar com `MOODUO_RTC_CBS_LAB=1`, banco cujo nome começa com
`mooduo_test` e transporte HTTP MockTransport. A migração cria tabelas
privadas; não chama a Receita ou modifica tributos.

## Segurança e fluxo

- O settings genérico do Mooduo reconhece tipo secret, mas seu valor
  persistido não é necessariamente cifrado em repouso. Seguimos os
  mecanismos já utilizados nas credenciais do WhatsApp/InfinitePay e foto
  do Ponto: tabela SQL privada, Fernet e chave derivada da chave de segurança
  do servidor. Em uma futura tela, somente estado "Definido"/"Não definido":
  inserir Client ID, Client Secret, NI do titular da credencial e selecionar
  ambiente, sem devolver valor gravado. Rotação e revogação são ações explícitas.
  Não salvar o access_token de uma hora em configurações.
- Autorização nativa: administrador humano não-portal, ativo, vínculo
  explícito com matriz ativa e CNPJ base correspondente; não herdar
  credencial da matriz para filial, nem aceitar empresa em parâmetro livre.
  As tabelas aplicam FORCE RLS com o contexto da empresa ativa, lista de
  empresas autorizadas e ator nativo. Auditoria só de metadados/ações, sem
  segredo, texto do provedor ou URL assinada. A chave da cifra nunca é
  armazenada na tabela. Não é defesa contra o dono do banco ou comprometimento
  do próprio processo (superusuário e DDL podem contornar políticas).
- Identificador da credencial estável ao renovar o Client Secret do mesmo
  Client ID; impressão HMAC impede duplicata global no banco e mantém a cota.
  Por prudência, o mesmo Client ID não é usado em diferentes CNPJs ou
  ambientes enquanto não confirmada a política da Receita sobre cota e
  procurações. Não há cota global entre instalações/nós independentes.
  A mudança da chave mestra exige revisão e recadastramento controlados.
- A intenção UUID é fornecida pelo servidor; armazenamento e chamadas
  internas não aceitam o tíquete externo informado pela página. A reserva
  usa conexão PostgreSQL dedicada/autocommit, transação real, lock da
  credencial e commit antes do POST. A cota inclui toda tentativa reservada,
  inclusive retornos não conclusivos e recusas. No máximo quatro por credencial
  e tipo no dia do relógio do servidor em Brasília, mais limite conservador
  das últimas 24h (o horário/fuso oficial de reinício requer confirmação).
  Troca de client secret não renova a cota. Recusa ou token não autorizam
  abertura alternativa em outra credencial, ambiente ou empresa.
- Estado inicial incerto e bloqueio de outra abertura do tipo até resolver
  requisição anterior. Só erro HTTP determinístico documentado encerra uma
  intenção como rejeitada; timeout, erro 500, falha de parse, interrupção,
  tíquete duplicado e falha de persistência mantêm a intenção incerta.
  Nenhum método apaga ou reabre esse estado; reconciliação humana/serviço
  específico deverá ser implementado quando houver contrato oficial.
- Polling e download utilizam leases de cinco minutos e checagem CAS do
  dono ativo; falha libera a lease com atraso de cinco minutos, não abre
  nova consulta. Não redireciona a URL assinada nem a guarda. Após download
  validado pelo cliente, guarda bytes UTF-8 originais cifrados, hash SHA-256
  e tamanho do retorno para reconciliação futura. Apenas confirma ID local;
  nenhum dado retornado em tela. Download repetido após a gravação é negado.
  Lease vencida pode permitir novo GET, nunca novo POST; processo antigo
  não pode gravar o resultado. Não afirmar que esta proteção é inviolável
  caso um mantenedor do banco altere o esquema/roles.
- O status mais recente é persistido, mas nenhuma rotina contábil ou
  lançamento automático usa esses dados. Depois de recuperar a consulta
  anterior, schemas específicos e reconciliação ainda devem ser provados.
  O armazenamento atual exige política de retenção, backup/restauração e
  capacidade antes de ativação (arquivos grandes/cifragem em memória).

## Interface futura (aguardar prévia/aprovação)

Em Fiscal > Configurações > Receita Federal / Apuração CBS, formulário
nativo com quatro campos no máximo: Ambiente (select com restrito padrão),
NI titular/procurador (CPF/CNPJ, não o CNPJ da empresa), Client ID e Client
Secret (campo protegido). CNPJ base derivado da matriz ativa, somente
leitura. Estado de credencial e horário da última conferência, sem token.
Dicas no ícone "?" com foco/toque; erros visíveis. A futura tela de consultas
deve exibir tipo, situação, horário, cota e próxima verificação, não dados
sigilosos. Botões "Consultar", "Acompanhar", "Baixar" conforme estado e
permissão; estado incerto bloqueia consulta nova e explica o motivo.
Sem DARF ou execução de pagamento nessa fase.

## Testes e liberação

50 testes puros/com HTTPX MockTransport executados localmente (incluem os
48 do PR #436 e duas provas do novo módulo), lint nativo aprovado. Teste
PostgreSQL integrado lançado para CI nativo com dados de demonstração:
admin matrizes A/C, filial B e usuário comum; reserva testemunhada por
outra conexão antes do POST fictício, cota, rotação, cifragem, RLS, lease,
transições, incerteza, concorrência e revogação. **Teste PostgreSQL real
não executado localmente** (cloud sem serviço PostgreSQL). Não declarar
aceite integrado até CI verde.

Próximos bloqueios: documentação de cota/timezone e configuração real
dos hosts de armazenamento, habilitação de um único nó consumidor por
credencial, permissões granulares além do administrador, política de
retenção, reconciliação idempotente com validação integral do JSON Schema,
credencial em ambiente piloto/restrito e teste ponta a ponta com dados
fictícios, prévia visual aprovada; somente depois discutir ativação.
PCONT/RAD emissão DARF, IBS CGIBS, split payment e pagamentos são etapas
separadas, sem implementação aqui.


## Exclusão deliberada do MCP
O módulo `mooduo_rtc_cbs` não publica ferramentas, visões, metadados, credenciais, saldos, tíquetes, arquivos ou auditorias via MCP. O cadastro e as consultas ficam restritos ao serviço de laboratório e ao cofre com ACL/RLS; a instalação do addon não constitui autorização MCP. A lista de módulos revisados reconhece nominalmente esta exceção e testa a ausência de contratos de leitura/escrita e a recusa de concessões legadas/injetadas. O ícone do catálogo Apps é o fiscal nativo.
