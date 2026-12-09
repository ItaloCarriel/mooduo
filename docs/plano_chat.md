# Plano do chat interno (Discuss do Mooduo)

Pedido, em ordem: (1) canais entre equipes; (2) conversa e anotações dentro de todos os formulários, como o chatter do
Odoo. Este plano cobre a **fase 1 (canais)** e deixa a fase 2 (chatter em todos os formulários) pronta para entrar sem
migração destrutiva. Chamadas de voz e vídeo ao vivo são a **fase 3** (seção 7).

Decisões do Italo sobre a PR #253 (já aplicadas): ninguém lê canal alheio, nem o administrador; qualquer usuário cria
canal; qualquer empresa usa o chat, ligado em Módulos por empresa; contador de não lidas por canal; mensagem apagada
mostra "Mensagem apagada"; arquivar canal e anexos (imagem, vídeo, áudio, documento, áudio gravado no navegador) entram
nesta PR; chamadas ficam para a fase 3.

## 1. Decisão de lugar: dentro do `mooduo_mensagens`, sem módulo novo

A primeira ideia era um módulo `mooduo_chat` separado. Ela foi trocada antes de qualquer código: o `mooduo_mensagens`
já é o `mail` do Odoo, com fio genérico por registro (`msg_fio`: `modelo + registro_id`), mensagens (`msg_mensagem`,
cujo CHECK de `tipo` já aceita `'chat'`), notas internas (flag `interno`), anexos, seguidores (`msg_seguidor`),
notificações (`msg_notificacao`), atividades e planos, com o acesso vindo do registro pai (`acesso.registro`). Um módulo
à parte repetiria tudo isso numa tabela paralela.

Por isso o canal é **só mais um registro com chatter**, como o `discuss.channel` herda o `mail.thread` no Odoo.

## 2. O que já existia (estudo)

| Peça | Onde | Uso no chat |
|---|---|---|
| `msg_modelo` | 0001 | registra `msg.canal` como modelo com mensagens |
| `msg_fio` | 0001 | um fio por canal (`modelo='msg.canal'`) |
| `msg_mensagem` (`tipo='chat'`, `apagada_em`, `editada_em`) | 0001 | as mensagens do canal; apagar = marcar `apagada_em` |
| `msg_seguidor` | 0001 | **membros do canal** = seguidores do fio; `lido_ate` (novo) = até onde o membro leu |
| `msg_notificacao` | 0001 | aviso no sistema para quem foi mencionado |
| `acesso.registro` + `registrar_verificador` | acesso.py | a regra "só membro vê o privado" e "só quem criou altera" |
| `servico.fio`, `criar_mensagem`, `_incluir_seguidor`, `_contar` | servico.py | reaproveitados sem mudança |
| `msg_anexo`, `msg_arquivo`, `armazenamento.py`, `servico._anexar` | 0001, armazenamento.py | anexos do canal (ver 4.5) |
| Conversa da O.S. (`/servicos/{id}/conversa`) | conversa_web.py, conversa.css | o visual da linha do tempo (`.o-thread`, `cv-*`) |
| Módulos opcionais por empresa | mooduo_core/segmentos.py | ver 4.1 (o chat liga em Módulos por empresa) |

## 3. Modelo de dados (migrações `0005_canais.sql` e `0006_chat_nao_lidas.sql`, só acréscimos)

* `msg_canal` (`msg.canal`): `id`, `company_id`, `nome` (único por empresa entre os ativos, sem diferença de
  maiúsculas), `descricao`, `privado`, `criado_por`, `criado_em`, `ativo`. RLS FORCE por empresa (padrão do módulo).
* `msg_mensagem.mencionados uuid[]` (padrão `'{}'`): quem foi citado com `@nome`. Índice GIN para "minhas menções".
* Linha `('msg.canal', 'Canal de equipe')` em `msg_modelo`.
* 0006: `msg_seguidor.lido_ate timestamptz`, até que mensagem o membro leu (contador de não lidas; serve também ao
  chatter da fase 2). A 0005 já tinha sido enviada na branch, então a coluna veio numa migração nova, sem editar a antiga.
* Índice `msg_mensagem (fio_id, criada_em DESC, id DESC)` para a paginação e as não lidas (parcial na 0005; a 0006 o
  refaz sem o filtro de apagadas, porque a conversa agora mostra "Mensagem apagada").
* Reversos em `migrations_reverso/0005_reverso.sql` e `0006_reverso.sql`.

Regra de registro do `msg.canal` (no ORM, `Canal._rule_domain`): canal privado só aparece para quem é membro (inclusive
o administrador; só o sistema, sem usuário, vê todos). Junto com o verificador de `acesso.py`, é a segunda barreira.

## 4. Regras

### 4.1 Ligado por empresa (Módulos por empresa)

O chat liga e desliga em **Configurações › Módulos por empresa**, na linha "Chat interno", como os outros opcionais.
É a entrada `mooduo_mensagens` em `segmentos.OPCIONAIS` (o módulo de verdade, que já vem instalado em toda base: o
`ajustar` não tenta instalar nada). Qualquer empresa, de qualquer ramo, pode ligar.

* **Nenhum ramo liga sozinho** (`ATIVIDADES` não lista o chat): na empresa já configurada ele fica desligado até o
  administrador marcar. Trocar o ramo não mexe no chat ligado à mão.
* Empresa **ainda não configurada** (sem nenhuma linha em `core_company_module`) vê tudo que está instalado, menos o
  chat: a entrada tem `so_a_mao` no mapa (`segmentos.ligado_sem_configuracao`), e só o administrador liga. Assim o
  chat é desligado por padrão em qualquer empresa, configurada ou não.
* "Tem dados" (o aviso ao desligar) conta só os canais (`msg_canal`, chave nova `dados` no mapa), não as notas da O.S.
* Desligado: o app Chat some da tela inicial e da barra, `/chat…` responde 404 (pela guarda `guarda_modulos` e pela
  própria rota) e o serviço recusa (`AccessError`). As mensagens gravadas ficam. **A conversa e as atividades da O.S.
  continuam funcionando**: só o app Chat depende do opcional.
* A configuração `mensagens.chat_canais` da primeira versão desta PR saiu (nunca chegou ao `main`).

### 4.2 Permissões

| Ação | Quem |
|---|---|
| Ver a lista de canais | público: todos da empresa; privado: só membros, **inclusive o administrador** |
| Ler as mensagens e baixar anexos | público: todos da empresa (sem entrar, como o Discuss); privado: só membros, inclusive o administrador |
| Entrar no canal | público: qualquer um da empresa; privado: só sendo incluído |
| Escrever | só membro (no público, entre primeiro) |
| Criar canal | qualquer usuário interno da empresa (quem cria entra como membro) |
| Editar nome, descrição, privado e membros | quem criou o canal ou o administrador; quem criou e ainda está no canal continua membro; canal privado não fica sem membro |
| Sair do canal | qualquer membro; no privado, quem criou não sai e o último membro não sai (o canal ficaria invisível) |
| Editar e apagar mensagem | só o autor, e só mensagem `chat` ou `nota` (e-mail e WhatsApp já saíram); a rota do canal só aceita mensagem daquele canal; quem saiu do canal não mexe mais nas suas |
| Apagar | marca `apagada_em` (a linha fica no banco), cancela os avisos pendentes; na conversa fica "Mensagem apagada" com autor e hora, sem texto nem anexos, e os anexos deixam de ser baixados (também pela rota do chatter) |
| Arquivar canal | quem criou ou o administrador (que enxergue o canal); reabrir também |

Empresa: o chat é o da **empresa ativa** (o liga/desliga também é por empresa). Quem vê várias empresas só lista e
usa os canais da ativa; canal de outra empresa é recusado. Canal público não vaza para fora da empresa: além da regra,
a RLS do banco esconde canal, mensagens e anexos de quem não está na empresa, e quem não tem acesso à empresa não
entra como membro nem é mencionado.

**Administrador:** não lê canal privado de que não é membro, sem exceção. A regra de registro (`Canal._rule_domain`)
só deixa passar o sistema (sem usuário, ex.: semente); o verificador de `acesso.py` repete a barreira. O administrador
também não edita, não arquiva, não entra nem baixa anexo desse canal; a rota responde 404.

Salvar o formulário só tira quem estava na lista e foi desmarcado: membro desativado ou sem acesso no momento (que o
formulário não mostra) continua no canal. Quem edita um canal privado continua membro dele (senão a própria regra do modelo esconderia o canal no meio da
gravação).

Não membro de canal privado: a rota do canal (`/chat/{id}`, `/editar`) responde 404, como se o canal não existisse;
postar, entrar e listar membros recusam.

### 4.3 Menções

Nesta fase as menções valem só nos canais. `@Nome Completo` ou `@login`, sem diferença de maiúsculas, nomes maiores primeiro ("@Ana Souza" não conta também a
"Ana"); pontuação depois do nome ("@Ana.") não atrapalha; duas pessoas com o mesmo nome são mencionadas as duas (o
login desfaz a dúvida). Só valem pessoas que podem ler o canal: no privado, os membros; no público, os usuários da empresa. Cada
mencionado (menos o autor) recebe uma `msg_notificacao` no sistema. Ao editar, só as menções novas avisam e o aviso pendente de quem saiu da mensagem é cancelado.

Mensagens comuns do canal **não** geram notificação para todos os membros (seria um aviso por mensagem por pessoa);
para isso existe o contador de não lidas (4.4).

### 4.4 Não lidas

Cada membro tem `msg_seguidor.lido_ate`. Abrir o canal (a página das mais recentes) marca até a última mensagem. O
número ao lado do canal, em "Meus canais", conta as mensagens dos **outros**, não apagadas, depois do `lido_ate`; quem
nunca abriu conta a partir de quando entrou (não herda o histórico como não lido). Quem não é membro não tem contador.

### 4.5 Anexos (decisões de armazenamento, opção conservadora)

* **Mesmo armazenamento do chatter**, sem nada novo: `msg_anexo` (um por arquivo, ligado à mensagem) e `msg_arquivo`
  (conteúdo por sha256, por empresa, `armazenamento.py`). Onde fica é o que a instalação já usa
  (`MOODUO_ANEXOS_ARMAZENAMENTO`: `banco` por padrão, entra no backup; ou `disco`).
* **Limite de tamanho:** o do chatter, `mensagens.limite_anexo_mb` (padrão e teto 20 MB por arquivo); até 10 arquivos
  por mensagem. Vídeo longo passa do limite: é de propósito (o banco não é lugar de vídeo grande).
* **Tipos:** detectados pelo conteúdo, não pelo nome. O canal aceita os do chatter (imagem PNG/JPG/WEBP/GIF, PDF, texto,
  CSV, ZIP, XML, Office) e mais áudio e vídeo (`TIPOS_MIDIA`: WebM, Ogg, MP3, MP4/M4A, WAV, AAC, MOV). O chatter da O.S.
  continua sem áudio e vídeo (`guardar(..., midia=False)`). HTML, SVG, scripts e executáveis seguem recusados.
* **Download:** `GET /chat/{id}/anexos/{aid}`, só para quem vê o canal e só de mensagem não apagada; `nosniff`,
  `Content-Security-Policy` com `sandbox`, `Content-Disposition` com o nome limpo (só ASCII no `filename=`, o nome
  completo no `filename*`); imagem, vídeo e áudio abrem na tela, PDF e o resto baixam (com o `sandbox` o leitor de PDF
  do navegador não abre). `Cache-Control: no-cache`: apagada a mensagem, o navegador não serve mais a cópia guardada.
  Atende `Range` (o Safari só toca vídeo e áudio assim). A rota confere chat ligado e membro antes de ler os arquivos.
* **Na conversa:** imagem em miniatura (abre em outra aba), `<video controls>`, `<audio controls>`, e o nome com o
  tamanho para baixar.
* **Áudio gravado no navegador:** botão "Gravar áudio" (`static/chat.js`, `MediaRecorder`), que grava WebM/Opus (Chrome,
  Firefox) ou MP4 (Safari) e manda junto com a mensagem como um anexo comum. Sem `MediaRecorder`, sem microfone ou fora
  de HTTPS (o navegador só libera o microfone em conexão segura ou `localhost`), o botão some e fica o aviso para anexar
  um arquivo de áudio.

### 4.6 Arquivar

Quem criou ou o administrador arquiva (`ativo = false`). O canal some da lista, fecha (ler, escrever, entrar e baixar
anexo recusam) e as mensagens ficam guardadas. Em "Canais arquivados" (rodapé da lista) quem pode reabrir vê os seus
e reabre; o nome não pode estar em uso por outro canal ativo (o nome do arquivado fica livre enquanto ele está
arquivado).

## 5. Rotas e telas

Rotas em `mooduo/web/chat_web.py`, ligadas como rotas sob demanda do `mooduo_mensagens` (`ROTAS_SOB_DEMANDA`).

| Rota | O quê |
|---|---|
| `GET /chat?q=&arquivados=1` | app Chat: canais à esquerda (Meus canais com não lidas, Canais públicos, Arquivados), busca pelo nome no painel de controle |
| `GET /chat/{id}?pagina=` | o canal à direita: cabeçalho (nome, público/privado, membros), mensagens, envio; marca como lido |
| `GET/POST /chat/novo` | formulário do canal (nome, descrição, privado, membros) |
| `GET/POST /chat/{id}/editar` | o mesmo formulário, para quem criou ou o administrador |
| `POST /chat/{id}/entrar`, `/sair` | entrar no público, sair |
| `POST /chat/{id}/mensagens` | enviar (texto e/ou anexos, `multipart/form-data`) |
| `GET /chat/{id}/anexos/{aid}` | o arquivo do anexo (com `Range`) |
| `POST /chat/{id}/arquivar`, `/desarquivar` | quem criou ou o administrador |
| `POST /chat/{id}/mensagens/{mid}/editar`, `/apagar` | só o autor |

Telas: `templates/chat.html` (duas colunas, como o Discuss; linha do tempo igual à conversa da O.S.) e
`templates/chat_canal_form.html` (formulário Odoo: trilha, Salvar/Descartar, folha). CSS próprio em `static/chat.css`
(não mexe no CSS comum) e script próprio `static/chat.js` (gravação de áudio). Paginação: as 50 mais recentes, em ordem cronológica, com "Mensagens anteriores" e "Mensagens mais novas". Atualização
por recarregar (botão Atualizar e o envio); sem websocket nesta fase.

App na tela inicial: entrada `chat` em `APPS` (`app.py`, módulo `mooduo_mensagens`), escondida pelo mecanismo de
Módulos por empresa quando o "Chat interno" está desligado, logo depois de Site e antes de Apps. Ícone: o pictograma de linha `users` (equipe) no bloco do Sistema
(uma entrada em `APP_LINHA` de `_ui.html`, como Entregas e E-mail; o teste dos ícones exige um ícone para todo app).
Pela regra 8 do AGENTS.md, essa linha no `_ui.html`, o CSS novo `static/chat.css` e o `static/chat.js` ficam para o
Italo aprovar na PR.

## 6. Fase 2 (chatter em todos os formulários) sem reescrever

Nada da fase 1 é específico de canal além da tabela `msg_canal` e do verificador:

* Um formulário ganha chatter registrando o modelo em `msg_modelo` (uma linha) e marcando `_mensagens = True` no
  modelo; o fio, as notas, os anexos e os seguidores já existem e o acesso continua vindo do registro pai.
* `canais.editar_mensagem`, `canais.apagar_mensagem` e `resolver_mencoes` trabalham pelo **fio**, não pelo canal:
  valem para as notas do chatter de qualquer registro. A coluna `mencionados` já está em `msg_mensagem`.
* Para editar ou apagar fora do canal, `_minha_mensagem` já exige a mesma permissão da nota (`perm_nota`).
* Falta na fase 2: as menções no chatter (hoje `_candidatos` devolve vazio fora do canal, porque lá é preciso conferir
  quem lê o registro antes de avisar), um bloco de chatter genérico para a ficha (hoje a O.S. tem uma página própria), a chamada das menções
  em `servico.nota` e as views herdadas por modelo. Tudo acréscimo; nenhuma coluna existente muda.

## 7. Fase 3: chamadas de voz e vídeo ao vivo (fora desta PR)

Uma chamada não é um anexo: precisa de mídia em tempo real entre os navegadores, o que o sistema não tem hoje. O
caminho padrão é **WebRTC**, e ele exige infraestrutura nova:

* **Sinalização (servidor):** um canal em tempo real (WebSocket) para os navegadores trocarem a oferta e a resposta
  SDP e os candidatos ICE, e para tocar "chamando…", aceitar e desligar. O Mooduo hoje responde só a requisições
  comuns; seria preciso um endpoint WebSocket no FastAPI, com a mesma sessão e a mesma checagem de "é membro do canal",
  e, com mais de um processo do servidor, um barramento entre eles (ex.: `LISTEN/NOTIFY` do PostgreSQL ou Redis).
* **STUN/TURN:** para atravessar NAT e firewall. STUN descobre o endereço público; quando a conexão direta falha (redes
  de empresa e 4G, com frequência), a mídia passa por um servidor **TURN** (ex.: **coturn**). Ele precisa de IP público
  fixo, portas abertas (3478 UDP/TCP, 5349 TLS e uma faixa UDP para a mídia, ex. 49152-65535), certificado TLS e
  credenciais temporárias geradas pelo Mooduo (segredo compartilhado; nunca no código).
* **Banda:** pelo TURN passa a mídia inteira: cerca de 50-100 kbit/s por pessoa em voz e 0,5-2,5 Mbit/s em vídeo, nos
  dois sentidos. Chamada em grupo de verdade (mais de 3-4 pessoas) pede um **SFU** (ex.: LiveKit, Janus, mediasoup),
  outro serviço com CPU e banda próprias.
* **Navegador:** HTTPS obrigatório (microfone e câmera) e permissão do usuário.
* **Testes:** dois navegadores reais e redes diferentes; não dá para cobrir só com o pytest.

Proposta para a fase 3: começar por chamada 1 a 1 de voz dentro do canal privado, com WebSocket de sinalização e
coturn em contêiner próprio no `docker-compose`, e só depois vídeo e grupo.

## 8. Riscos

* **Volume:** canais movimentados crescem o `msg_mensagem`; a paginação usa o índice novo. `msg_fio.qtd` é recontado a
  cada mensagem (`_contar`, como no chatter): aceitável agora; trocar por incremento se pesar.
* **Privacidade do administrador:** pela regra do modelo, o administrador não vê canal privado de que não é membro
  (só o banco, por fora do sistema). Ver dúvida 1.
* **Nome único:** a checagem lê também os privados que a pessoa não vê, para não deixar duplicar; o aviso "já existe"
  revela que existe um canal com aquele nome (não o conteúdo).
* **Busca com `%` ou `_`:** o filtro `ilike` do ORM não escapa esses caracteres; o efeito é só uma busca mais larga.
* **Limite da lista:** a lista lateral carrega até 500 canais por empresa; acima disso precisa de paginação própria.
* **Sem tempo real:** quem está com a tela aberta só vê mensagens novas (e o contador) ao recarregar.
* **Anexo no banco:** com o armazenamento padrão (`banco`), vídeos e áudios engordam o banco e o backup; o limite de
  20 MB por arquivo segura o pior caso. Instalação com muita mídia deve usar `MOODUO_ANEXOS_ARMAZENAMENTO=disco` (e
  incluir a pasta no backup).
* **Arquivo do disco carregado inteiro:** o download lê o arquivo todo para a memória (como no chatter), também nos
  pedidos com `Range`. Aceitável com o teto de 20 MB.
* **Não lidas com envio simultâneo:** `lido_ate` guarda a hora da última mensagem vista; uma mensagem cuja gravação
  termina logo depois de alguém abrir o canal, com hora um pouco anterior, pode não contar como não lida. Raro (dois
  envios no mesmo instante) e só afeta o número, não a conversa.
* **Detecção de mídia:** pelo cabeçalho do contêiner (WebM pela trilha antes do 1º Cluster; MP4 pela marca e pelas
  trilhas; HEIC/AVIF, que também usam `ftyp`, ficam de fora como antes). Um MP4 só de áudio com o índice no fim do arquivo aparece como vídeo; o `<video>` toca o áudio do mesmo
  jeito.

## 9. Dúvidas de produto

Decididas pelo Italo: (1) administrador não lê privado alheio; (2) qualquer usuário cria canal; (3) chat em Módulos
por empresa, para qualquer empresa; (4) contador de não lidas; (5) "Mensagem apagada" no lugar; (6) arquivar e anexos
nesta PR; (7) chamadas na fase 3.

Ainda em aberto (segui a opção conservadora):

1. **Ligado por ramo:** nenhum ramo liga o chat sozinho. Alternativa: incluir em todos os ramos de `ATIVIDADES`, e o
   chat viria ligado em toda empresa nova.
2. **Canal arquivado fica fechado** (nem leitura do histórico) até ser reaberto. Alternativa: deixar os membros lerem
   o histórico do arquivado sem escrever.
3. **Limite de anexos:** o mesmo do chatter (20 MB por arquivo, 10 por mensagem). Alternativa: um limite próprio para o
   chat (vídeo), o que pede armazenamento em disco ou objeto (S3) antes.

## 10. Testes

`tests/test_chat_canais.py`: criação (nome normalizado, único, quem cria é membro), mensagem com menção (grava
`mencionados`, avisa só o mencionado), ordem e paginação, busca pelo nome, privado (membro vê, não membro não vê no
serviço nem na rota, menção a não membro não vale), **administrador não membro não lista, não lê, não edita, não
arquiva, não entra e não baixa anexo do privado (serviço e rota 404)**, entrar no público para escrever, só quem criou
altera, editar e apagar só pelo autor (apagada fica como "Mensagem apagada", sem texto nem anexos), **canal público e
anexo não vazam para usuário de outra empresa**, isolamento entre empresas (RLS), **não lidas** (só dos outros, apagada
não conta, abrir zera), **arquivar e reabrir** (quem pode, canal fechado, nome em uso), **anexos** (imagem, áudio,
vídeo, PDF; tipos recusados; limite de tamanho e de quantidade; chatter da O.S. continua sem mídia; download só para
quem vê o canal; `Range`; cabeçalhos de segurança), detecção de áudio e vídeo pelo conteúdo, chat desligado em Módulos
por empresa recusa no serviço e some da tela inicial com `/chat` em 404.

Fica sem teste automático: a gravação de áudio no navegador (`chat.js`, depende de microfone e permissão) e a
reprodução real de vídeo e áudio; precisam de teste manual em Chrome, Firefox e Safari.
