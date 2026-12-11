# Métodos opcionais de login da loja

Senha e e-mail permanecem disponíveis. Os provedores ficam ocultos sem configuração explícita
por empresa e site. Não integram usuários internos do ERP. O login via Google identifica pelo
`sub` verificado; nunca vincula uma conta existente pelo endereço de e-mail. Se já houver uma
conta com aquele e-mail, o cliente usa o método original. No login SMS, o e-mail da compra é
somente um contato para aquele pedido e não vincula contas.

Configure apenas no gerenciador de segredos/ambiente autorizado `MOODUO_LOJA_LOGIN_JSON`:
```json
{
  "<uuid empresa>": {"<uuid site>": {
    "google": {"ativo": true, "client_id": "<id>", "client_secret": "<segredo>",
               "redirect_uri": "https://loja.exemplo.com/loja-online/conta/google/retorno"},
    "sms": {"ativo": true, "service_sid": "<VA...>", "account_sid": "<AC...>", "auth_token": "<segredo>"}
  }}
}
```

- Google: registre exatamente a URI HTTPS da loja publicada no console do Google. Para
  uma loja em caminho, use o prefixo `/s/<chave>` também na URI. A documentação
  oficial é [OpenID Connect](https://developers.google.com/identity/openid-connect/openid-connect).
- SMS: configure [Twilio Verify](https://www.twilio.com/docs/verify/api) com fraude
  protegida e geo-permissions habilitadas somente para o Brasil, além dos limites de
  gasto da conta. Use um serviço Verify distinto por loja. O site aceita somente números brasileiros.
- Não registre a query string do callback no proxy reverso. O aplicativo remove
  `code` e `state` dos seus logs e não registra o corpo dos POSTs do checkout.
- Não habilite em produção sem validação de consentimento, domínio, proteção antifraude e limites de gastos.
  Configure um limite de no máximo 3 envios por número em 15 minutos também no provedor;
  o limite local de segurança é por processo, complementado pelo provedor.
