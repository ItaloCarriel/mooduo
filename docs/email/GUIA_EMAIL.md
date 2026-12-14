# E-mail no Mooduo (módulo `mooduo_email`)

Um serviço só para todo e-mail que o sistema manda a clientes: agenda (confirmação e lembrete), cobrança e boleto,
NF-e/NFS-e com DANFE e XML, recibo, orçamento, marketing e avisos.

## Como um módulo envia

```python
from mooduo.addons.mooduo_email import enviar_email

# com modelo (o texto fica em Configurações › Comunicação › Modelos de e-mail, editável por empresa)
enviar_email(env, cliente.email, "nfe",
             {"cliente": "Maria", "numero": "123", "serie": "1", "chave": chave, "valor": "R$ 150,00"},
             anexos=[("NFe123.xml", xml_bytes, "application/xml"), ("DANFE123.pdf", pdf_bytes, "application/pdf")],
             origem=("fat.fatura", fatura.id))

# sem modelo (texto livre)
enviar_email(env, "a@b.com, c@d.com", assunto="Seu pedido saiu", html="<p>Olá!</p>", cc="gerente@loja.com.br")
```

| Parâmetro | O que é |
|---|---|
| `para`, `cc`, `bcc` | texto (`"a@b.com, Fulano <c@d.com>"`) ou lista. CCO só vai no envelope. |
| `modelo` | código do modelo: `teste`, `agenda_confirmacao`, `agenda_lembrete`, `cobranca`, `boleto`, `nfe`, `recibo`, `orcamento`, `aviso`, `marketing` (ou um criado pela empresa) |
| `contexto` | variáveis do modelo (`{{ cliente }}`…). Sempre há `empresa.nome`, `empresa.email`, `empresa.telefone`, `hoje` e `assinatura` (a assinatura do usuário que envia, da aba Assinatura no cadastro do usuário; HTML no corpo, texto puro na versão texto). Os demais valores são escapados no HTML. |
| `anexos` | `[(nome, bytes, mimetype)]` ou `[{"nome", "conteudo", "mimetype"}]`; até 20 MB somados |
| `assunto`, `html`, `texto` | sem modelo, o conteúdo; com modelo, `assunto` substitui o do modelo |
| `responder_para` | para onde vai a resposta do cliente |
| `marketing` | força marketing (leva link de descadastro; quem se descadastrou não recebe) |
| `origem` | `(modelo, id)` do registro que gerou o e-mail |
| `imediato` | tenta enviar já (o padrão é a fila) |
| `rascunho` | só cria o rascunho, sem enviar |

Devolve o registro `email.mensagem` (marketing com vários destinatários: uma mensagem por pessoa, devolve a lista).
Erro de dado (e-mail inválido, modelo inexistente, anexo grande) levanta `EmailErro` (um `ValueError`).

## Fila e novas tentativas

`rascunho → fila → enviado`. Falha temporária (servidor fora, login recusado) volta para a fila com espera de
1, 5, 15, 60 e 240 minutos; na 6ª falha, ou numa recusa definitiva (destinatário inexistente), fica em `erro`.
O agendador do servidor (`tick_email`, a cada `MOODUO_SCHEDULER_INTERVAL_SECONDS`, 30 s) envia o que venceu,
respeitando o limite por minuto do servidor. Cada passo fica no histórico (`email.log`).
Em Configurações › Comunicação › E-mails enviados dá para reenviar (um ou vários) e cancelar.

## Por onde sai

1. `MOODUO_EMAIL_ENVIO_REAL` diferente de `1` (padrão): **tudo** sai pelo servidor padrão da instalação
   (o servidor próprio, serviço `mail` do compose), que em modo de teste entrega só na caixa de teste (Mailpit,
   http://localhost:8025). Nenhum cliente recebe.
2. Envio real ligado: o servidor ativo da empresa (Configurações › Comunicação › Servidor de e-mail: Gmail/Workspace,
   Outlook/M365, Amazon SES, Brevo, Locaweb ou outro SMTP); sem ele, o servidor próprio do Mooduo.

A senha do SMTP da empresa fica cifrada (Fernet, chave derivada de `MOODUO_SECRET_KEY`) e nunca aparece em tela,
log ou mensagem de erro. O botão **Testar conexão** entra no servidor e sai sem enviar nada.

## Serviços (OS, salão, petshop)

As mensagens de `svc.notificacao` no canal e-mail entram nesta fila quando Configurações › Serviços está com o SMTP
em branco (recomendado). O SMTP antigo preenchido lá continua funcionando, mas também respeita a trava do envio real.

## LGPD

E-mail de marketing exige o endereço público (Configurações › Comunicação ou `MOODUO_URL_PUBLICA`) e leva no rodapé e no
cabeçalho `List-Unsubscribe` um link assinado `/email/sair/<token>`. Quem confirma entra em Descadastros e não
recebe mais marketing daquela empresa; avisos do atendimento (horário, nota, cobrança) continuam.
