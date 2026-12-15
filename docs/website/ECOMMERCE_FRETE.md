# Cotação no carrinho

99 Entrega e Uber Direct calculam somente a estimativa. O Mooduo não chama entregadores nestes
endpoints, não pede dados de cartão e não cobra a transportadora. O checkout soma a cotação
selecionada, em reais, antes de reservar o pagamento. O pedido guarda fornecedor e referência.
Se a cotação expirar, o endereço ou o carrinho mudar, recalcule antes de finalizar. Retirada e
fretes manuais continuam disponíveis. Falha em uma transportadora não impede a outra.

Configuração opcional, pelo gerenciador de segredos do **servidor**, pela variável
`MOODUO_ECOMMERCE_FRETE_JSON`. Não guardar valores reais em Git nem em mensagens.
Depois de alterar a configuração, reinicie o processo web. Exemplo com campos fictícios:

```json
{
  "<uuid-da-empresa>": {
    "origem": {
      "cep": "76801-000", "logradouro": "Rua Exemplo", "numero": "10",
      "complemento": "", "bairro": "Centro", "cidade": "Porto Velho", "uf": "RO"
    },
    "99": {"ativo": true, "client_id": "<id>", "client_secret": "<segredo>", "veiculo": "entrega_moto"},
    "uber": {"ativo": true, "client_id": "<id>", "client_secret": "<segredo>", "customer_id": "<id da conta>"}
  }
}
```

- [99 Entrega: estimativa oficial](https://entrega-api.99app.com/doc/api_reference.html#i-estimativa).
  A 99 requer cadastro/credenciais e homologação. Use `entrega_car` quando o negócio exigir carro.
- [Uber Direct: cotação oficial](https://developer.uber.com/docs/deliveries/get-started).
  Use credenciais da conta Direct. Em regiões que exigem coordenadas adicionais, valide a cobertura antes de ativar.
- [Juma Entregas](https://www.jumaentregas.com.br/): a página pública não publica contrato de API de
  cotação. A integração depende da documentação oficial fornecida pelo parceiro; nenhum endpoint foi presumido.

A cotação é limitada por site, reutilizável só para os dados que a geraram e vence no menor
prazo entre 10 minutos e o que retornar o fornecedor. Não ativar credenciais reais sem testar
as ruas e a cobertura local em homologação.
