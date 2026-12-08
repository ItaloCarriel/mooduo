#!/bin/sh
# Mooduo — servidor de e-mail próprio (Postfix, imagem boky/postfix). Roda no fim da subida do container.
# 1) Certificado TLS: usa /etc/mooduo-tls/{fullchain,privkey}.pem; sem eles, gera um autoassinado (troque pelo do
#    domínio ao publicar — veja docs/email/SUBIR_ONLINE.md).
# 2) Porta 465 (SMTPS, TLS desde o início) além da 587 (STARTTLS); nas duas, só envia quem fez login.
# 3) Trava: com a senha de exemplo, o servidor só entrega na caixa de teste (Mailpit).
set -e
D=/etc/mooduo-tls
mkdir -p "$D"
if [ ! -s "$D/fullchain.pem" ] || [ ! -s "$D/privkey.pem" ]; then
  openssl req -x509 -newkey rsa:2048 -nodes -days 825 -subj "/CN=${POSTFIX_myhostname:-mail.mooduo.local}" \
    -keyout "$D/privkey.pem" -out "$D/fullchain.pem" >/dev/null 2>&1
  echo "mooduo: certificado TLS autoassinado gerado para ${POSTFIX_myhostname:-mail.mooduo.local}"
fi
chmod 600 "$D/privkey.pem"
postconf -e "smtpd_tls_cert_file=$D/fullchain.pem" "smtpd_tls_key_file=$D/privkey.pem" \
  "smtpd_tls_security_level=may" "smtpd_tls_auth_only=yes" "smtpd_tls_mandatory_protocols=>=TLSv1.2" \
  "smtpd_tls_protocols=>=TLSv1.2"
# só quem fez login envia (a imagem deixa o envio só para a rede local; aqui é o contrário)
postconf -e "smtpd_sender_restrictions=reject_non_fqdn_sender,permit_sasl_authenticated,reject" \
  "smtpd_relay_restrictions=permit_sasl_authenticated,reject"
postconf -M "465/inet=465 inet n - n - - smtpd"
postconf -P "465/inet/syslog_name=postfix/smtps" "465/inet/smtpd_tls_wrappermode=yes" \
  "465/inet/smtpd_sasl_auth_enable=yes" "465/inet/smtpd_relay_restrictions=permit_sasl_authenticated,reject" \
  "465/inet/smtpd_recipient_restrictions=permit_sasl_authenticated,reject"
case "${RELAYHOST:-}" in
  *mailpit*)
    # em teste aceita qualquer destinatário (ex.: fulano@teste.local), mesmo sem domínio real — nada sai daqui
    postconf -e "smtpd_recipient_restrictions=reject_non_fqdn_recipient,permit_sasl_authenticated,reject"
    echo "mooduo: modo de teste — todo e-mail vai para a caixa de teste (Mailpit), ninguém recebe." ;;
  *)
    case "${SMTPD_SASL_USERS:-}" in *:mooduo-senha-de-exemplo*|*:) EXEMPLO=sim ;; *) EXEMPLO=nao ;; esac
    if [ "$EXEMPLO" = "sim" ]; then
      echo "mooduo: RECUSADO — defina MOODUO_MAIL_SENHA no .env antes de entregar e-mail fora da caixa de teste." >&2
      exit 1
    fi
    if [ "${RELAYHOST:-}" = "direto" ]; then
      postconf -e "relayhost="
      echo "mooduo: entrega real ligada, direto para a internet (porta 25)."
    else
      echo "mooduo: entrega real ligada pelo relay ${RELAYHOST}."
    fi ;;
esac
