# Plano do chat interno (Discuss do Mooduo)

Pedido, em ordem: (1) canais entre equipes; (2) conversa e anotações dentro de todos os formulários, como o chatter do
Odoo. Este plano cobre a **fase 1 (canais)** e deixa a fase 2 (chatter em todos os formulários) pronta para entrar sem
migração destrutiva.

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
| `msg_seguidor` | 0001 | **membros do canal** = seguidores do fio |
| `msg_notificacao` | 0001 | aviso no sistema para quem foi mencionado |
| `acesso.registro` + `registrar_verificador` | acesso.py | a regra "só membro vê o privado" e "só quem criou altera" |
| `servico.fio`, `criar_mensagem`, `_incluir_seguidor`, `_contar` | servico.py | reaproveitados sem mudança |
| Conversa da O.S. (`/servicos/{id}/conversa`) | conversa_web.py, conversa.css | o visual da linha do tempo (`.o-thread`, `cv-*`) |
| Módulos opcionais por empresa | mooduo_core/segmentos.py | ver 4.1 (o chat liga por configuração da empresa) |

## 3. Modelo de dados (migração `0005_canais.sql`, só acréscimos)

* `msg_canal` (`msg.canal`): `id`, `company_id`, `nome` (único por empresa entre os ativos, sem diferença de
  maiúsculas), `descricao`, `privado`, `criado_por`, `criado_em`, `ativo`. RLS FORCE por empresa (padrão do módulo).
* `msg_mensagem.mencionados uuid[]` (padrão `'{}'`): quem foi citado com `@nome`. Índice GIN para "minhas menções".
* Índice `msg_mensagem (fio_id, criada_em DESC, id DESC) WHERE apagada_em IS NULL` para a paginação.
* Linha `('msg.canal', 'Canal de equipe')` em `msg_modelo`.
* Reverso em `migrations_reverso/0005_reverso.sql`.

Regra de registro do `msg.canal` (no ORM, `Canal._rule_domain`): canal privado só aparece para quem é membro (inclusive
o administrador; só o sistema, sem usuário, vê todos). Junto com o verificador de `acesso.py`, é a segunda barreira.

## 4. Regras

### 4.1 Ligado por empresa

`mensagens.chat_canais` (Configurações › Mensagens e atividades › Chat interno), escopo empresa, **desligado por
padrão**, vale para todos os ramos. Desligado: o app Chat some da tela inicial e da barra, `/chat…` responde 404 e o
serviço recusa (`AccessError`). As mensagens gravadas ficam.

Motivo de não usar `segmentos.OPCIONAIS`: aquele mapa é por **módulo** (`core_company_module`), e o `mooduo_mensagens`
vem por padrão em toda instalação. Uma chave falsa no mapa faria o `ajustar` tentar instalar um módulo que não existe e,
na empresa ainda não configurada, mostraria o chat ligado. A configuração por empresa dá o mesmo efeito (ligado ou
desligado por empresa, desligado por padrão) sem mexer no mecanismo dos módulos.

### 4.2 Permissões

| Ação | Quem |
|---|---|
| Ver a lista de canais | público: todos da empresa; privado: só membros |
| Ler as mensagens | público: todos da empresa (sem entrar, como o Discuss); privado: só membros |
| Entrar no canal | público: qualquer um da empresa; privado: só sendo incluído |
| Escrever | só membro (no público, entre primeiro) |
| Criar canal | qualquer usuário interno da empresa (quem cria entra como membro) |
| Editar nome, descrição, privado e membros | quem criou o canal ou o administrador; quem criou e ainda está no canal continua membro; canal privado não fica sem membro |
| Sair do canal | qualquer membro; no privado, quem criou não sai e o último membro não sai (o canal ficaria invisível) |
| Editar e apagar mensagem | só o autor, e só mensagem `chat` ou `nota` (e-mail e WhatsApp já saíram); a rota do canal só aceita mensagem daquele canal; quem saiu do canal não mexe mais nas suas |
| Apagar | marca `apagada_em` (a linha fica no banco) e cancela os avisos pendentes da mensagem |

Empresa: o chat é o da **empresa ativa** (a configuração também é por empresa). Quem vê várias empresas só lista e
usa os canais da ativa; canal de outra empresa é recusado.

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

Mensagens comuns do canal **não** geram notificação para todos os membros (seria um aviso por mensagem por pessoa).

## 5. Rotas e telas

Rotas em `mooduo/web/chat_web.py`, ligadas como rotas sob demanda do `mooduo_mensagens` (`ROTAS_SOB_DEMANDA`).

| Rota | O quê |
|---|---|
| `GET /chat?q=` | app Chat: canais à esquerda (Meus canais, Canais públicos), busca pelo nome no painel de controle |
| `GET /chat/{id}?pagina=` | o canal à direita: cabeçalho (nome, público/privado, membros), mensagens, envio |
| `GET/POST /chat/novo` | formulário do canal (nome, descrição, privado, membros) |
| `GET/POST /chat/{id}/editar` | o mesmo formulário, para quem criou ou o administrador |
| `POST /chat/{id}/entrar`, `/sair` | entrar no público, sair |
| `POST /chat/{id}/mensagens` | enviar |
| `POST /chat/{id}/mensagens/{mid}/editar`, `/apagar` | só o autor |

Telas: `templates/chat.html` (duas colunas, como o Discuss; linha do tempo igual à conversa da O.S.) e
`templates/chat_canal_form.html` (formulário Odoo: trilha, Salvar/Descartar, folha). CSS próprio em `static/chat.css`
(não mexe no CSS comum). Paginação: as 50 mais recentes, em ordem cronológica, com "Mensagens anteriores" e "Mensagens mais novas". Atualização
por recarregar (botão Atualizar e o envio); sem websocket nesta fase.

App na tela inicial: entrada `chat` em `APPS` (`app.py`), escondida por `apps_visiveis` quando a configuração está
desligada, logo depois de Site e antes de Apps. Ícone: o pictograma de linha `users` (equipe) no bloco do Sistema
(uma entrada em `APP_LINHA` de `_ui.html`, como Entregas e E-mail; o teste dos ícones exige um ícone para todo app).
Pela regra 8 do AGENTS.md, essa linha no `_ui.html` e o CSS novo `static/chat.css` ficam para o Italo aprovar na PR.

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

## 7. Riscos

* **Volume:** canais movimentados crescem o `msg_mensagem`; a paginação usa o índice novo. `msg_fio.qtd` é recontado a
  cada mensagem (`_contar`, como no chatter): aceitável agora; trocar por incremento se pesar.
* **Privacidade do administrador:** pela regra do modelo, o administrador não vê canal privado de que não é membro
  (só o banco, por fora do sistema). Ver dúvida 1.
* **Nome único:** a checagem lê também os privados que a pessoa não vê, para não deixar duplicar; o aviso "já existe"
  revela que existe um canal com aquele nome (não o conteúdo).
* **Busca com `%` ou `_`:** o filtro `ilike` do ORM não escapa esses caracteres; o efeito é só uma busca mais larga.
* **Limite da lista:** a lista lateral carrega até 500 canais por empresa; acima disso precisa de paginação própria.
* **Sem tempo real:** quem está com a tela aberta só vê mensagens novas ao recarregar.

## 8. Dúvidas de produto (segui a opção conservadora)

1. **Administrador e canais privados.** Escolhido: o administrador só lê o privado se for membro (privacidade da
   equipe); ele pode editar o canal só se já o enxerga. Alternativa: administrador vê tudo.
2. **Quem cria canal.** Escolhido: qualquer usuário interno. Alternativa: só um grupo (ex.: gerente). Dá para restringir
   depois por permissão do modelo `msg.canal` em Configurações › Técnico › Direitos de acesso.
3. **Ligar o chat:** por configuração da empresa (4.1), e não na tela Módulos por empresa. Se o desejo é ver o Chat
   junto dos módulos opcionais, é preciso estender `segmentos.py` para aceitar "recursos" que não são módulos.
4. **Avisos:** só menção gera aviso. Não há contador de não lidas por canal nem sino próprio do chat nesta fase.
5. **Mensagem apagada:** some da conversa (como no chatter da O.S.). Alternativa: mostrar "mensagem apagada" no lugar.
6. **Arquivar canal:** a coluna `ativo` existe e o canal arquivado some, mas não há botão nesta fase.
7. **Anexos no canal:** o fio já aceita anexos (`msg_anexo`), mas a tela do canal não oferece envio de arquivo ainda.

## 9. Testes

`tests/test_chat_canais.py`: criação (nome normalizado, único, quem cria é membro), mensagem com menção (grava
`mencionados`, avisa só o mencionado), ordem e paginação, busca pelo nome, privado (membro vê, não membro não vê no
serviço nem na rota, menção a não membro não vale), entrar no público para escrever, só quem criou altera, editar e
apagar só pelo autor (apagar marca, não remove), isolamento entre empresas (RLS), chat desligado recusa no serviço, e o
app some da tela inicial e `/chat` responde 404 com o chat desligado.
