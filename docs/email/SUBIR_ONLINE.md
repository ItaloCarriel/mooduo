# Publicar o servidor de e-mail próprio do Mooduo

Hoje o servidor próprio (serviço `mail` do `docker-compose.yml`, Postfix) roda no computador do balcão em **modo de
teste**: recebe os e-mails do Mooduo, assina com DKIM e entrega tudo na caixa de teste (Mailpit,
http://localhost:8025). Nenhum cliente recebe nada. Este guia é o passo a passo para colocá-lo na internet.

> **Resumo em uma frase:** para o e-mail chegar na caixa de entrada (e não no spam), o servidor precisa de um
> domínio seu, de um IP fixo "limpo" com o nome reverso certo e de quatro registros no DNS (MX, SPF, DKIM e DMARC).
> Se o provedor de internet bloquear a porta 25 ou o IP for residencial, o servidor próprio entrega por um relay
> (Amazon SES ou Brevo), que é o caminho mais simples e confiável.

## 0. Onde rodar

- **Não** publique a partir do computador do balcão com internet residencial/comercial comum: o IP muda, costuma
  estar em listas de bloqueio e a porta 25 de saída quase sempre é bloqueada pela operadora.
- Use um servidor na nuvem (VPS) com **IP fixo**, ou mantenha o servidor no balcão entregando por **relay** (passo 7).

## 1. Domínio

Use um domínio da empresa (ex.: `minhaempresa.com.br`) ou um subdomínio só para envio (ex.: `mail.minhaempresa.com.br`
como nome do servidor e `envio.minhaempresa.com.br` como domínio do remetente, para não misturar com o e-mail do dia a
dia). No `.env`:

```
MOODUO_MAIL_DOMINIO=minhaempresa.com.br
MOODUO_MAIL_HOSTNAME=mail.minhaempresa.com.br
MOODUO_SMTP_REMETENTE=Minha Empresa <nao-responda@minhaempresa.com.br>
MOODUO_MAIL_SENHA=<senha forte gerada, só no .env>
```

## 2. Registro A e MX

No painel do DNS (Registro.br, Cloudflare…):

| Tipo | Nome | Valor |
|---|---|---|
| A | `mail` | IP fixo do servidor |
| MX | `@` (ou o subdomínio de envio) | `10 mail.minhaempresa.com.br` — só se o servidor também for **receber** e-mail; para só enviar, o MX pode continuar no Google/Microsoft |

## 3. SPF (quem pode enviar pelo domínio)

TXT em `@`: `v=spf1 ip4:<IP do servidor> include:_spf.google.com ~all`
(tire o `include:` que você não usa; com relay, troque pelo do relay, ex.: `include:amazonses.com` ou
`include:spf.brevo.com`). Só pode existir **um** registro SPF por domínio.

## 4. DKIM (assinatura)

O servidor já gera a chave sozinho (volume `mail_dkim`). Para ver o registro a publicar:

```
docker compose exec mail sh -c "cat /var/lib/rspamd/dkim/*.txt"
```

Publique um TXT em `mooduo._domainkey` com o valor mostrado (`v=DKIM1; k=rsa; p=...`). O seletor é `mooduo`
(`MOODUO_MAIL_DKIM_SELETOR`). Não apague o volume `mail_dkim`: uma chave nova exige publicar de novo.

## 5. DMARC (política)

TXT em `_dmarc`: `v=DMARC1; p=none; rua=mailto:dmarc@minhaempresa.com.br`
Comece com `p=none` (só relatório); depois de 2–4 semanas sem falhas, passe para `p=quarantine` e, por fim,
`p=reject`.

## 6. PTR / rDNS (nome reverso do IP)

Peça ao provedor do servidor (VPS) que o IP responda com `mail.minhaempresa.com.br` (o mesmo `MOODUO_MAIL_HOSTNAME`).
Sem isso, Gmail e Outlook rejeitam ou mandam para o spam. Só quem é dono do IP faz essa configuração.

## 7. Porta 25 ou relay

- **Entrega direta:** o servidor precisa sair pela porta 25. Teste no servidor:
  `docker compose exec mail sh -c "nc -vz -w5 gmail-smtp-in.l.google.com 25"`. Se conectar (e o PTR do passo 6
  estiver certo), use `MOODUO_MAIL_RELAYHOST=direto`. Se não conectar, a porta está bloqueada: use um relay.
- **Relay (recomendado no começo):** crie a conta e a credencial SMTP no provedor e verifique o domínio lá
  (eles mostram os registros DKIM/SPF próprios):
  - Amazon SES: `MOODUO_MAIL_RELAYHOST=[email-smtp.us-east-1.amazonaws.com]:587` (troque a região); saia do
    "sandbox" pedindo aumento de cota.
  - Brevo: `MOODUO_MAIL_RELAYHOST=[smtp-relay.brevo.com]:587`.
  - Em ambos: `MOODUO_MAIL_RELAY_USUARIO` e `MOODUO_MAIL_RELAY_SENHA` no `.env` (nunca no código ou no chat).

O servidor **se recusa a subir** fora do modo de teste enquanto a senha de envio for a de exemplo.

## 8. Certificado TLS

Hoje o servidor usa um certificado autoassinado (gerado em `mail_tls`). Ao publicar, coloque o certificado do nome
`mail.minhaempresa.com.br` (Let's Encrypt, por exemplo com o Caddy/certbot que já atende o site) como
`fullchain.pem` e `privkey.pem` no volume `mail_tls` (`/etc/mooduo-tls`) e reinicie o serviço `mail`.
Depois, `MOODUO_SMTP_VERIFICAR_TLS=1` no `.env` se o Mooduo falar com o servidor pelo nome público.

## 9. Portas

- 587 (STARTTLS) e 465 (SMTPS): login obrigatório. Hoje ficam só em `127.0.0.1` (`MOODUO_MAIL_BIND`).
  Abra para a rede local com `MOODUO_MAIL_BIND=0.0.0.0`; para a internet, libere no firewall só se outro
  sistema precisar enviar por ele.
- 25 de entrada: só se o servidor for receber e-mail (MX). Não é necessário para enviar.

## 10. Ligar o envio real no Mooduo

1. Faça os passos acima e confira em https://www.mail-tester.com (nota 9/10 ou mais) mandando um e-mail de teste
   para o endereço que o site mostra, ainda com o relay/entrega configurado.
2. No `.env`: `MOODUO_EMAIL_ENVIO_REAL=1` e `MOODUO_URL_PUBLICA=https://erp.minhaempresa.com.br`.
3. `docker compose up -d mail app` e, em Configurações › Comunicação, **Enviar e-mail de teste** para você mesmo.
4. Cada empresa pode continuar no servidor próprio ou cadastrar o dela (Gmail/Workspace com senha de app,
   Outlook/M365, SES, Brevo, Locaweb) em Configurações › Comunicação › Servidor de e-mail.

## Voltar para o modo de teste

`MOODUO_EMAIL_ENVIO_REAL=0` e `MOODUO_MAIL_RELAYHOST=[mailpit]:1025`, depois `docker compose up -d mail app`.
