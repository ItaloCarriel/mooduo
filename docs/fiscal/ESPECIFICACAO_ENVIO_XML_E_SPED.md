# Envio de XML à contabilidade e geração de SPED

Especificação para o Mooduo. Não altera código. Fontes de leiaute: somente o Portal do SPED, consultado em 23/11/2026.

## Fontes oficiais pinadas

| Obrigação | Documento | Onde | O que vale para o código |
|---|---|---|---|
| EFD ICMS/IPI | Guia Prático **3.2.2**, vigência a partir de janeiro/2026 | [arquivo 8112](http://sped.rfb.gov.br/arquivo/show/8112), [notícia de 25/03/2026](http://sped.rfb.gov.br/pagina/show/8114) | Exceção 11 do C100: documento que só trate de IBS/CBS/IS, sem ICMS nem IPI, não entra. Documento com os tributos novos e também ICMS ou IPI entra só na parte de ICMS/IPI. |
| EFD ICMS/IPI | Nota Técnica **2025.001 v1.0**, leiaute **020** (versão 119), Ato COTEPE nº 79/2025 | [arquivo 7819](http://sped.rfb.gov.br/arquivo/show/7819) | `COD_VER = 020` para período de 01/01/2026 a 31/12/2026. Período de 2025 usa o código **019**. |
| EFD ICMS/IPI | Pasta de manuais | [pasta 1573](http://sped.rfb.gov.br/pasta/show/1573) | Blocos, nesta ordem, todos presentes: **0, B, C, D, E, G, H, K, 1, 9**. |
| EFD Contribuições | Guia Prático **1.35** (18/06/2021) | [pasta 1989](http://sped.rfb.gov.br/pasta/show/1989) | Último código de leiaute na tabela 3.1.1 desse guia: **006**, fatos geradores a partir de 01/01/2020. |
| EFD Contribuições | Nota Técnica **011/2026** | portal SPED | Em 2026 não há campo novo para CBS, IBS ou IS. Esses valores não entram nos registros atuais. A previsão inicial de encerramento da apuração em janeiro/2027 foi superada pelo comunicado conjunto RFB/CGIBS de 24/12/2026: a apuração e escrituração do regime anterior continuam até 28/02/2027; depois permanecem obrigações específicas de transição. Ver [RTC_TRANSICAO_2027.md](RTC_TRANSICAO_2027.md). |

O gerador recusa o período quando o pacote daquele `COD_VER` não estiver no código. Não se “usa o leiaute mais novo” para um mês antigo.

Regras de campo do Guia 3.2.2, seção 3: campo alfanumérico usa a tabela ASCII, sem o pipe (124) e sem os caracteres 00–31; sem espaço no início ou no fim; tamanho máximo 255, salvo indicação do registro. Número sem separador de milhar; decimal é vírgula. O guia de Contribuições 1.35 proíbe linha em branco. Cada registro é uma linha. Acentuação em português fica fora da frase “tabela ASCII”: o arquivo sai em Latin-1, caractere que não couber é trocado, e a primeira importação no PVA confirma se o validador daquele leiaute aceita.

A assinatura do TXT é etapa do PVA (certificado A1 ou A3, ICP-Brasil), descrita na seção 5 do Guia 3.2.2. A primeira entrega gera o TXT para o PVA validar e assinar. O A1 já guardado na empresa não assina o SPED nesta fase.

## O que o Mooduo já tem

- `fiscal.emitido` guarda `xml_assinado` e `xml_autorizado`. O XML autorizado não é apagado. Único por empresa, documento e chave. Situações: rascunho, assinada, autorizada, denegada, rejeitada, cancelada, inutilizada. Documentos: NF-e, NFC-e, CT-e, MDF-e, NFS-e Nacional. Não há coluna de data de emissão; o filtro de competência não pode usar `criado_em`.
- `fiscal.evento` guarda o XML de cancelamento e carta de correção.
- `dfe.documento` guarda o XML recebido (NF-e e CT-e), com chave, valor e data.
- `entrada.nota` guarda o XML da NF-e de compra já conferida.
- `fin.movimento_linha` tem CFOP, CST de ICMS, base e valor de ICMS, ICMS ST, IPI, PIS, COFINS e os créditos.
- `core.company.regime_tributario` mostra o regime no cadastro: Simples, Simples com excesso, Lucro Presumido (cumulativo), Lucro Real (não cumulativo), MEI, e o valor antigo `normal` até alguém escolher Presumido ou Real. Não tem perfil da EFD (A/B/C), atividade industrial e contabilista.
- Certificado A1 (`.pfx`) e senha cifrada ficam na empresa, pelo módulo de DF-e.
- E-mail com SMTP, TLS e autenticação existe em `mooduo_service` (`envio.py`), sem anexo e preso à configuração de serviços.
- O agendador do processo (`_scheduler_loop` em `mooduo/web/app.py`) já chama rotinas por módulo. `studio_cron` roda ação do servidor numa empresa.
- `mooduo_fiscal_br` é `node_only` e `sync.publish` está vazio. XML fiscal não vai para a nuvem simulada.

## Decisões

1. Módulo novo `mooduo_escrituracao`, dependente de `mooduo_fiscal_br`, `mooduo_dfe`, `mooduo_entrada`, `mooduo_fatura`, `mooduo_settings` e `mooduo_studio`. O emissor permanece como está.
2. Tabelas novas, migração nova. Nenhuma migração já aplicada é editada. A data do documento emitido entra em migração nova de `mooduo_fiscal_br` (`data_documento`), preenchida na gravação e no backfill lendo o XML. `0001_emissor.sql` não muda.
3. `runtime: node_only` e `sync.publish: []`. XML, ZIP, TXT e senha SMTP ficam no nó. Sem outbox.
4. Um arquivo por `company_id`. Cada CNPJ já é uma empresa; filial não se mistura com a matriz. Com “ver todas” a tela recusa gerar e enviar.
5. O e-mail da contabilidade leva emitidos e recebidos. O pedido cita o módulo de emissão; a contabilidade também precisa da entrada, e essa entrada já está em `dfe.documento` e `entrada.nota`. Não há reimportação. A mesma chave entra uma vez: vale o `xml_autorizado`; se não houver, o XML da entrada; se não houver, o XML do DF-e que não seja resumo. Resumo sem XML completo fica de fora e aparece no relatório.
6. MDF-e pode ir no ZIP, se o filtro pedir. Não entra em C100 nem em D100.
7. NFS-e alimenta o bloco A da EFD Contribuições. Não entra no bloco C da EFD ICMS/IPI. O bloco B (ISS) abre sem movimento até o pacote do leiaute trazer regra da UF.
8. Blocos sem fonte no Mooduo abrem e fecham com indicador de sem movimento. Não se inventa CIAP nem inventário.
9. A incidência do PIS/COFINS sai do cadastro da empresa: Lucro Presumido é cumulativo, Lucro Real é não cumulativo. `normal` (valor antigo) bloqueia a geração até a empresa escolher um dos dois. MEI não gera. Simples e Simples com excesso só geram se a empresa estiver marcada como obrigada.
10. IBS, CBS e IS ficam de fora do SPED enquanto o guia não tiver registro para eles. O pacote do leiaute já deixa o ponto de inclusão; o padrão é não escrever esses valores. Quando o guia publicar o registro, o mesmo pacote passa a escrevê-los, ainda com o padrão desligado até a empresa marcar.
11. A escrituração lê documento fiscal e linha de imposto. O estorno de pagamento reabre a parcela; o estorno da fatura paga estorna o pagamento antes. Isso não muda o TXT, que não usa a situação da baixa.

## 1. Envio de XML

### Seleção

Filtros, todos pela empresa ativa:

- competência: mês, pela data do documento (emissão no XML; no DF-e, `data_documento`);
- tipo: NF-e, NFC-e, CT-e, MDF-e, NFS-e Nacional, e recebidos NF-e/CT-e;
- situação do emitido: autorizada, cancelada, denegada. Rascunho, assinada, rejeitada e inutilizada não entram no padrão. Cancelada anexa o XML autorizado e o XML do evento de cancelamento (`tp_evento` 110111).

### Destinatários e texto

Por empresa: um ou mais e-mails (para e cópia), assunto e corpo com as variáveis `{periodo}`, `{empresa}`, `{cnpj}`, `{quantidade}`. SMTP próprio desta função (host, porta, usuário, senha cifrada com o mesmo mecanismo do certificado, segurança `starttls` ou `ssl`, remetente). A configuração de e-mail da ordem de serviço não é reutilizada.

### Disparo

- Manual, na tela, depois de uma prévia com a quantidade e o tamanho.
- Agendado: diário, semanal ou mensal, no dia de fechamento (1–28). A rotina entra no agendador que já existe, no mesmo estilo de `tick_envio`, com a empresa da agenda. Falha não apaga a seleção.
- Reenvio cria nova tentativa do mesmo lote. Os XMLs de origem não são copiados de novo.

### Anexo

ZIP com os XML e um CSV (chave, número, série, data, valor, situação, origem). Limite de tamanho do ZIP configurável (padrão 20 MB). Acima do limite, o lote parte em várias mensagens, cada uma com seu CSV e seu registro. PDF do resumo fica para depois; o financeiro já tem PDF, e esta entrega não abre outro gerador.

### Falha

SMTP fora, autenticação recusada ou anexo grande demais: a tentativa fica `erro`, com a mensagem, e os XMLs continuam nos registros de origem. Nova tentativa não depende de reemitir nota.

### Auditoria

Cada tentativa guarda data/hora, usuário (vazio no agendamento), destinatários, quantidade, tamanho, status (`enviado` ou `erro`) e o erro. A consulta fica na própria tela.

## 2. EFD ICMS/IPI

Pacote `leiautes/efd_icms_ipi/v020.py` para competência em 2026. Pacote `v019` só entra se for pedido mês de 2025; até lá o gerador recusa 2025 com mensagem clara.

Arquivo: registros na ordem do guia, campos completos do leiaute daquele código (campo vazio permanece no pipe), sem linha em branco, Latin-1.

| Bloco | Nesta entrega |
|---|---|
| 0 | Preenchido: 0000, 0001, 0005, 0100, 0150, 0190, 0200, 0400 e o que o documento exigir, mais 0990. Perfil A, B ou C e atividade (industrial ou outros) vêm da configuração. Contabilista vem do cadastro novo. Participante e item saem dos documentos do período. Código de item é o código do produto no Mooduo, estável entre entrada e saída. |
| B | Abertura e encerramento, sem movimento. |
| C | NF-e (55) e NFC-e (65), saída de `fiscal.emitido` autorizado/cancelado/denegado e entrada de `entrada.nota` / `dfe.documento`. C100 e filhos que o guia exige para o modelo (C170, C190, e o de imposto quando houver dado). Cancelada: situação de documento cancelado, sem item. Denegada conforme o guia. Documento só de IBS/CBS/IS, sem ICMS e sem IPI, fica de fora (exceção 11 do Guia 3.2.2). O valor de IBS/CBS/IS que conviva com ICMS ou IPI não entra no campo de ICMS/IPI. O ponto de escrita desses tributos existe no pacote e nasce desligado. |
| D | CT-e (57) emitido e tomado, D100 e filhos com dado. MDF-e não entra. |
| E | Apuração a partir de `fin.movimento_linha` dos documentos do período (ICMS, ST, IPI), conciliada com a soma dos itens escriturados. Diferença vira erro de validação, não um ajuste silencioso. |
| G | Sem movimento. Não há cadastro de bem do ativo nem ficha CIAP. |
| H | Sem movimento, salvo inventário informado pelo usuário (data e quantidades). O saldo de `entrada` é movimento de estoque, não contagem física. |
| K | Sem movimento. Não há produção industrial escriturável. |
| 1 | Abertura e encerramento. Registro interno só quando o dado já existir (não se cria ajuste fiscal). |
| 9 | 9001, 9900 e 9999 com a contagem real das linhas. |

Validação antes do TXT, com relatório na tela e sem arquivo se houver erro bloqueante:

- chave com dígito verificador inválido;
- CFOP ausente ou incompatível com entrada/saída;
- CST de ICMS vazio no item que o registro exige;
- soma dos itens diferente do total do documento;
- soma do bloco E diferente da soma dos documentos;
- participante sem documento (CNPJ/CPF) quando o registro exige;
- produto do período sem código único;
- empresa sem IE (exceto ISENTO), sem município IBGE, sem perfil ou sem contabilista.

Aviso, sem bloquear: NFC-e cancelada, documento recebido só como resumo, Simples marcado como obrigado.

## 3. EFD Contribuições

Pacote `leiautes/efd_contribuicoes/v006.py`. Vale para competência de 01/01/2020 em diante, enquanto o portal não publicar código novo. CBS, IBS e IS não são somados (NT 011/2026). A partir de 2027 o gerador só produz retificadora ou escrituração de saldo credor já existente; recusa fato gerador novo de PIS/COFINS.

Ordem obrigatória do Guia 1.35: **0, A, C, D, F, I, M, P, 1, 9**.

| Bloco | Nesta entrega |
|---|---|
| 0 | 0000, 0001, 0100, 0110, 0140, 0150, 0190, 0200 e 0990. No 0110, a incidência vem do regime da empresa: Presumido = cumulativo, Real = não cumulativo. `normal` recusa gerar até a escolha no cadastro. |
| A | NFS-e Nacional autorizada/cancelada. A100 e itens quando o XML tiver o detalhe. |
| C | NF-e e NFC-e do mesmo recorte da EFD ICMS, registros do guia 1.35 para o modelo. Devolução permanece no registro que o guia indica para aquele modelo. |
| D | CT-e de entrada e de saída. |
| F | Sem movimento, até existir operação sem documento fiscal já modelada. |
| I | Sem movimento. Instituição financeira, seguradora e congênere estão fora do segmento atual. |
| M | Apuração de PIS e COFINS a partir de `pis_valor`, `cofins_valor`, `pis_credito` e `cofins_credito` das linhas do período, no regime configurado. Crédito só no não cumulativo e no misto. |
| P | Sem movimento. CPRB não está modelada. |
| 1 | Abertura e encerramento, sem saldo de crédito de períodos anteriores nesta entrega (não há escrituração anterior importada). |
| 9 | Contagem real. |

A mesma validação da EFD ICMS, mais: alíquota e CST de PIS/COFINS ausentes no item, regime cumulativo com crédito lançado, e valor de CBS/IBS/IS parando no documento fiscal sem ser copiado para o TXT.

## Parametrização da empresa

Na aba Fiscal da empresa, grupo “Escrituração”, além do que já existe:

- obrigada à EFD ICMS/IPI (não para MEI; no Simples, só se marcada);
- obrigada à EFD Contribuições (não para MEI; no Simples, só se marcada);
- perfil do declarante: A, B ou C;
- atividade: industrial ou outros;
- indicador de apropriação de crédito, no conjunto do registro 0110 (o regime em si continua o do cadastro da empresa);
- incluir IBS/CBS/IS no arquivo, desligado por padrão, e só passa a ter efeito quando o guia do leiaute tiver o registro;
- dia de fechamento do envio de XML.

Contabilista, um por empresa: nome, CPF, CRC, e-mail, telefone. É cadastro próprio desta função. O parceiro do Mooduo não tem CRC.

## Modelo de dados

Não há uma tabela por registro oficial. O leiaute muda por nota técnica; a linha guardada com o código do registro e o texto gerado sobrevive à troca do pacote. O TXT oficial é o artefato. A linha gravada serve para auditoria e para remontar o arquivo.

```
core.company
    │
    ├── escrituracao.contabilista     1 por empresa
    ├── escrituracao.agenda           0..1 por empresa (periodicidade, dia, filtros)
    ├── escrituracao.destinatario     1..n e-mails (papel: para | copia)
    │
    ├── escrituracao.lote_xml         seleção: período, filtros, status
    │       ├── escrituracao.lote_xml_item    chave, origem, situacao, nome do arquivo
    │       └── escrituracao.envio            tentativa SMTP: quando, quem, status, erro, parte do ZIP
    │
    └── escrituracao.geracao          tipo (icms_ipi | contribuicoes), período, COD_VER,
                                      guia, finalidade (original | retificadora), hash da anterior,
                                      status, txt, sha256, usuário
            └── escrituracao.registro bloco, codigo, ordem, linha, campos (json)
```

Colunas comuns de documento: `id uuid`, `company_id` obrigatório, RLS `FORCE` com `mooduo_allowed_companies()`, como em `fiscal_emitido`.

Status do lote de XML: `rascunho`, `enviado`, `erro`, `parcial` (uma parte do ZIP saiu e outra não).

Status da geração: `validando`, `invalido`, `gerado`. Geração inválida guarda o relatório e não guarda TXT. Retificadora aponta para a geração original e exige o hash anterior no registro que o leiaute usar para isso.

Senha SMTP: coluna cifrada, no mesmo padrão de `cert_senha_enc`. Não entra em log.

Índices: lote por `(company_id, competencia)`, geração por `(company_id, tipo, dt_ini, dt_fin, finalidade)`, envio por `(lote_id, criado_em)`.

`fiscal_emitido.data_documento date` nasce em migração nova, nula até o backfill. O backfill lê `dhEmi` / data do XML já armazenado e não regrava o XML.

## Telas

Mesma casca das telas atuais: visão XML, Jinja, botão primário largo, palavras curtas, uma tarefa por tela. Sem biblioteca nova de interface.

1. **Empresa › Fiscal › Escrituração.** Perfil, atividade, marcas de obrigação, dia de fechamento, opção de incluir IBS/CBS/IS (desligada), contabilista, lista de e-mails, SMTP e o texto do e-mail. O regime tributário fica no cadastro da empresa, não nesta tela. Senha SMTP em campo de senha; ao salvar de novo em branco, a senha anterior permanece.
2. **Fiscal › XMLs da contabilidade.** Mês, tipos, situações, botão “Montar lote” (prévia: quantidade, valor total, tamanho). Botão “Enviar agora”. Abaixo, o histórico de envios com status e “Reenviar” na linha com erro ou na já enviada.
3. **Fiscal › SPED.** Tipo do arquivo, mês, original ou retificadora. “Validar” mostra o relatório. “Gerar arquivo” só habilita sem erro bloqueante e baixa o TXT. Histórico com versão do leiaute, usuário, período e hash.

O menu entra no aplicativo Fiscal já existente. Busca de contabilista, se um dia apontar para parceiro, usa o widget de busca. Nesta entrega o contabilista é ficha da própria tela, não um `<select>` de empresas.

## Pacote de leiaute

```
mooduo/addons/mooduo_escrituracao/leiautes/
    efd_icms_ipi/v020.py
    efd_contribuicoes/v006.py
    registro.py          # monta a linha: escapa pipe, tira controle, vírgula decimal
```

Cada pacote expõe: `cod_ver`, `guia`, `vigencia`, `blocos` na ordem, e uma função `montar(env, periodo) -> lista de registros`. Trocar o ano é acrescentar `v021.py` (ou o código que a nota técnica publicar) e registrar a vigência. O núcleo de arquivo, validação, tela e histórico não é reescrito.

Tabelas externas (CFOP, CST, NCM, município) continuam as que o Mooduo já usa no catálogo e no cadastro. Código que não estiver na tabela do PVA vira erro de validação, não um código inventado.

## Testes

Novos arquivos em `tests/`. O SMTP é falso, no mesmo estilo de `tests/test_servico_tipos.py`. Não há PVA dentro do pytest: o PVA é programa de desktop. A conformidade automática é estrutural; a conformidade do PVA é roteiro manual.

Automatizado:

- competência filtra pela data do documento, inclusive nota gravada no mês seguinte;
- cancelada leva os dois XML; rejeitada fica de fora; a mesma chave não duplica emitido e DF-e;
- ZIP acima do limite parte em duas mensagens; falha de SMTP grava `erro` e o XML original segue no `fiscal_emitido`;
- reenvio não cria outro `fiscal.emitido`;
- empresa A não vê lote nem TXT da empresa B (RLS);
- “ver todas” não gera;
- MEI recusado; Simples sem a marca de obrigação recusado;
- arquivo 2026 da EFD ICMS sai com `COD_VER` 020; mês de 2025 sem pacote 019 é recusado;
- blocos na ordem oficial, inclusive os sem movimento; 9900 e 9999 batem com as linhas;
- linha sem pipe interno, sem linha em branco, decimal com vírgula;
- documento só com IBS/CBS não entra no C100; PIS/COFINS do TXT de contribuições não soma CBS;
- retificadora guarda o hash da original;
- senha SMTP não aparece no log de erro.

Manual, com o PVA da versão do leiaute, numa empresa de homologação:

- importar o TXT de um mês com NF-e de saída, NF-e de entrada, CT-e e NFS-e;
- conferir o erro que o PVA apontar e só então ajustar o pacote daquele registro;
- assinar e não transmitir, se o ambiente for de teste.

BUG-001 e BUG-002 estão corrigidos no financeiro: o estorno do pagamento reabre a parcela; o estorno da fatura paga estorna o pagamento. A escrituração não depende dessa baixa.

## Fora desta entrega

- Transmissão ao ambiente do SPED (não há cliente desse webservice).
- Assinatura do TXT pelo Mooduo.
- Bloco G com bens, bloco H com contagem, bloco K com produção, bloco P com CPRB, bloco I.
- Importar escrituração anterior para saldo de crédito no bloco 1.
- PDF do resumo do e-mail.
- Leiaute 019 e anteriores, até alguém pedir competência de 2025.
