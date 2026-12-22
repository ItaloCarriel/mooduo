# Estudo — Evolution API no Mooduo (22/12/2026)

Pedido do Italo: dentro do módulo de WhatsApp, opção de configuração **Meta API** e opção
**Evolution API**, para a empresa usar o número que já tem — normalmente no aplicativo e no
WhatsApp Web — com a API respondendo os clientes, sem criar uma conta "virgem".

## Como a Evolution API funciona

- É um servidor REST de código aberto (TypeScript/Node, licença Apache 2.0 com condições
  adicionais: manter logo/copyright do painel `/manager` e avisar no produto que ela é usada)
  que a gente hospeda. Versão estável atual: 2.3.8 (23/11/2026).
- Cada número conectado é uma **instância**. Na integração `WHATSAPP-BAILEYS`, a instância entra
  como **dispositivo vinculado**, do mesmo jeito que o WhatsApp Web: cria-se a instância
  (`POST /instance/create`), lê-se o QR Code (`GET /instance/connect/{instancia}`) em
  WhatsApp › Dispositivos conectados no celular, e o estado vira `open`
  (`GET /instance/connectionState/{instancia}`).
- O número **continua no celular e no WhatsApp Web**: nada é apagado, nenhuma conta nova é
  criada. Mensagens enviadas pela API aparecem na conversa do aparelho, e o que chega no
  aparelho chega à API por webhook (`POST /webhook/set/{instancia}`, eventos como
  `MESSAGES_UPSERT`, `CONNECTION_UPDATE`, `QRCODE_UPDATED`).
- Envio de texto: `POST /message/sendText/{instancia}` com `number` (DDI+DDD+número) e `text`.
  Toda chamada leva o cabeçalho `apikey` (chave global do servidor ou token da instância).
- Também existe a integração `WHATSAPP-BUSINESS` (Cloud API oficial) atrás dos mesmos
  endpoints — mas para o Mooduo isso duplicaria o que o módulo já faz direto com a Meta.

## O que isso resolve para o cliente

- Zero burocracia: sem verificação de empresa na Meta, sem modelo aprovado, sem janela de 24 h,
  sem custo por mensagem. Texto livre a qualquer hora, inclusive para quem nunca escreveu.
- O atendimento humano não muda: a equipe segue respondendo pelo celular/Web no mesmo número.

## Riscos (honesto)

1. **Não é oficial.** A conexão Baileys usa o protocolo do WhatsApp Web sem autorização da Meta.
   Os termos do WhatsApp vedam acesso automatizado não autorizado e envio em massa; o número
   **pode ser restringido ou banido**, e nenhuma configuração do servidor impede isso. O risco
   cresce com volume, mensagens para quem não consentiu, números novos e denúncias de spam.
   Banimento do número principal da empresa é o pior cenário — é o número que os clientes conhecem.
2. **Sessão frágil.** É um dispositivo vinculado: se o celular principal ficar ~14 dias sem abrir
   o WhatsApp, os dispositivos conectados são desconectados. Troca de aparelho, logout ou
   "desconectar" no celular derrubam a instância até ler um QR novo. Há limite de dispositivos
   vinculados por conta (o WhatsApp Web da equipe ocupa um deles).
3. **Operação nossa.** Precisa de um servidor Evolution no ar (Docker: Evolution + PostgreSQL +
   Redis), com HTTPS, backup das sessões e atualização acompanhando as mudanças do WhatsApp —
   quando o protocolo muda, a instância pode cair até sair versão nova da Evolution/Baileys.
   A chave global controla todas as instâncias: vazou, vazou tudo.
4. **Sem garantias de entrega.** Não há os estados oficiais (enviado/entregue/lido) com a mesma
   confiabilidade da Cloud API, nem selo de conta comercial verificada.

## Multi-empresa no Mooduo

- Um servidor Evolution central (na mesma infraestrutura da central do Mooduo) com **uma
  instância por empresa**, nomeada de forma previsível e isolada: a chave guardada por empresa
  é o token da instância (cifrado, fora da sincronização, como o token da Meta); a chave global
  fica só no servidor, nunca vai para a tela do cliente.
- Custo: o software é gratuito; o custo é a VPS/contêineres (Evolution + Postgres + Redis
  cabem numa VPS pequena para dezenas de instâncias; cada instância mantém uma conexão
  WebSocket permanente, então memória cresce com o número de empresas conectadas).
- Webhook de cada instância aponta para a central do Mooduo com um segredo por empresa; a
  central resolve a empresa pela instância e só aceita evento autenticado.

## Comparação com a Meta API (Cloud API oficial)

| Ponto | Evolution (Baileys) | Meta Cloud API |
|---|---|---|
| Número | O mesmo do celular/Web | Número registrado na API; coexistência oficial com o app Business existe, mas exige Embedded Signup via parceiro/provedor de tecnologia e tem limites próprios |
| Começo | Minutos (ler QR) | Verificação da empresa, app, token, modelos |
| Custo por mensagem | Zero | Cobrado por conversa/mensagem conforme categoria |
| Texto livre | Sempre | Só na janela de 24 h; fora, modelo aprovado |
| Risco de banimento | Real (não oficial) | Baixo se seguir as políticas; qualidade monitorada |
| Estabilidade | Depende da sessão do celular | Alta, sem depender do aparelho |
| Grupos/status | Acessíveis pela API | Não |

Observação: a **coexistência oficial** da Meta (app WhatsApp Business + Cloud API no mesmo
número) resolve o mesmo desejo do cliente pelo caminho oficial, mas o fluxo de conexão
(Embedded Signup) é disponibilizado para Solution Partners/Tech Providers — ou seja, depende
de a Mooduo virar provedora de tecnologia da Meta ou usar um parceiro. Vale como caminho de
médio prazo; a Evolution é o caminho imediato, com o risco acima assumido e avisado ao cliente.

## Recomendação

1. Oferecer as duas opções no módulo, com a escolha por empresa (padrão: Meta, como hoje).
2. Evolution com aviso claro na tela de configuração sobre o risco de restrição do número e a
   recomendação de uso só para mensagens a clientes que já têm relação com a empresa
   (avisos de OS, lembretes, respostas) — nada de disparo em massa/marketing por esse canal.
3. Subir um servidor Evolution central próprio (não depender de terceiro com a sessão dos
   clientes), com backup e monitoramento de instâncias caídas.
4. Em paralelo, avaliar virar Tech Provider da Meta para oferecer a coexistência oficial.

## Estado da implementação (22/12/2026)

Implementado no módulo `mooduo_whatsapp`: escolha do provedor em Configurações › WhatsApp
(Meta API ou Evolution API), campos da Evolution (endereço do servidor, instância, número e
chave cifrada reaproveitando a chave antiga guardada), página de conexão com QR Code e estado
da instância, envio de texto pela fila existente e webhook de recebimento autenticado por
empresa. O envio real continua atrás da trava `MOODUO_WHATSAPP_ENVIO_REAL=1` e depende de um
servidor Evolution no ar para conectar de verdade — sem ele, a configuração fica pronta e o
envio é simulado, como já acontece com a Meta.
