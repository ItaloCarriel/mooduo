# Integração com a Delivery Much

Estado: **implementada e testada com respostas simuladas**. Falta o que só a Delivery Much pode dar: credenciais de
desenvolvimento, homologação e credenciais de produção. Fontes: especificação pública da API (`api-v2.yaml`, versão 2.0) e o
PDF de orientações gerais (atualizado em 06/2020), ambos em <https://developer.deliverymuch.com.br/>.

## Como a integração funciona

| Assunto | Como é |
|---|---|
| Autenticação | OAuth2, fluxo *password*: `client_id` e `client_secret` do aplicativo (nós) + usuário e senha da loja (o mesmo do gestor de pedidos da Delivery Much). O token é reaproveitado até perto de vencer. |
| Loja | O UUID da loja vem nas claims do token. Com mais de uma loja, o código da loja vai em Configurações. |
| Pedidos | **Polling** em `GET /orders?company.id=…` a cada 30 s (a API não tem webhook e pede no mínimo 30 s). Só olha as últimas 8 h, como a API. |
| Recebimento | Depois de criar a comanda, o sistema chama `PATCH /orders/{id}/receive`. Se falhar, repete no próximo ciclo. |
| Aceite | `PATCH …/accept` (botão "Confirmar e enviar à cozinha", ou automático). Os itens vão para a tela da cozinha. |
| Pronto | `PATCH …/ready`. A entrega é da logística da Delivery Much, por isso não há "Saiu para entrega". |
| Recusa | `PATCH …/cancel` com o motivo, **só antes do aceite**. Depois do aceite, quem cancela é o franqueado. |
| Prazo | Pedido não aceito em 15 min é cancelado pela plataforma e a loja vai para offline. A tela mostra os minutos que faltam. |
| Status | A cada busca o sistema confere o status: aceite feito no gestor da Delivery Much, pronto, entregue e cancelamento (por tempo, pela loja ou pelo painel) são refletidos na comanda. |
| CPF/CNPJ | A Delivery Much só entrega depois do aceite. O sistema coloca na comanda para sair na NFC-e. |
| Loja online/offline | Botões "Abrir loja" e "Fechar loja". **Sem abrir, a loja nunca aparece online no marketplace** (a homologação exige). |
| Tempos médios | Formulário de entrega e retirada em minutos (`PATCH /companies/{uuid}`). |

### Dados do pedido

- **Itens:** achados pelo campo **"Código na Delivery Much"** do item do cardápio, que deve ser o `id_erp` do produto. Quem
  cadastra o `id_erp` na Delivery Much é o **franqueado da cidade**. Item sem código entra pelo nome que a plataforma mandou,
  com aviso na tela.
- **Complementos e tamanho:** viram modificadores e o tamanho entra no nome do prato.
- **Preço:** a documentação chama o `total_price` de "unitário, considerando quantidade". O sistema confere com o subtotal do
  pedido e usa a leitura que bate; se nenhuma bater, usa o total da linha e avisa no pedido para conferir os valores.
- **Pagamento:** `ONLINE` entra como pagamento "online" na conta (até o total dos itens). `MONEY` e `MACHINE` ficam para
  cobrar na entrega, com o troco pedido. Taxa de entrega e cupom ficam só registrados no pedido (não entram na fatura).

## Passo a passo para colocar no ar

1. Preencher o formulário de interesse indicado no portal do desenvolvedor para receber as **credenciais de desenvolvimento**.
2. Em **Configurações › Restaurante › Delivery Much**, deixar o ambiente em **Teste**, informar Client ID, Client Secret,
   usuário e senha da loja de teste e ligar "Receber pedidos da Delivery Much".
3. Na tela **Delivery**, clicar em "Abrir loja". Criar pedidos de teste pela rota `POST /orders/create/fake` (Postman da
   Delivery Much) e conferir: o pedido aparece, aceitar, marcar pronto, recusar outro, cancelar por tempo.
4. Pedir o agendamento da **homologação** à engenharia da Delivery Much e assinar o contrato digital.
5. Receber as **credenciais de produção**, trocar o ambiente para **Produção** e informar as novas credenciais.
   As credenciais de teste **não funcionam** em produção.

## Eventos obrigatórios da homologação e onde estão

| Exigência da Delivery Much | No sistema |
|---|---|
| Deixar a loja online/offline | Botões "Abrir loja" / "Fechar loja" |
| Receber pedido | Polling + `receive` |
| Aceitar / cancelar pedido | "Confirmar e enviar à cozinha" / "Recusar" |
| Alterar tempos médios | Formulário de tempos |
| Exibir o campo `code` do pedido na interface | O número `#código` do cartão do pedido |
| Marcar pronto para retirada/entrega | "Pedido pronto" |

## Limites conhecidos

- Não foi exercitada contra a API real: o corpo exato do token (`grant_type`) e o formato de resposta da lista de pedidos
  são lidos com tolerância, mas só a homologação confirma.
- O bloqueio por tentativas de login seguidas é da Delivery Much: um usuário ou senha errados repetidamente bloqueiam o
  acesso e só eles desbloqueiam. Por isso o erro de acesso aparece claro e o sistema não insiste.
- Sem sincronização de cardápio nem cadastro de produtos pela API: a própria Delivery Much diz que fica para uma versão futura.
- Pedido offline (`/offline-orders`, para despachar à logística pedidos de outros canais) não foi implementado.
