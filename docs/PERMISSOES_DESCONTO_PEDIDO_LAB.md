# Desconto manual no pedido: cabeçalho, recorte parcial

A auditoria da árvore exata `626fc3eb72b594c114549eb6c09f0d7761613560`
constatou o limite individual existente em `mooduo_core/desconto.py` e
os hooks de pedido/item/fatura/serviço. O limite não exige um grupo de
liberação por si só. O direito `vendas.desconto` já existe no catálogo
proposto; não alterar sua disponibilidade na UI ainda.

Neste recorte, apenas o campo `venda.pedido.desconto_percentual`:
- aumento exige ator real, empresa ativa e direito nativo (grupo efetivo
  ou administrador ativo); contexto de sistema não concede direito;
- manter/reduzir não concede novo desconto, respeitando o comportamento
  anterior; mudança de empresa com desconto não adquire autorização;
- verificação antes e depois de hooks e releitura sob trava nativa do
  cabeçalho, inclusive lote; não muda o cálculo ou limite do usuário;
- o limite individual considera o desconto efetivo combinado com os
  itens, também na escrita direta do cabeçalho; grupo não eleva limite.
  Não se alega trava concorrente de mutações do item.
- flag exclusiva de laboratório mooduo_test*, sem migração ou UI.

Encaminhamento do e-commerce, PDV e serviço criam pedido sem desconto
explícito de cabeçalho; serviço transmite desconto dos itens, PDV usa
preços líquidos, e cupom do portal é snapshot separado. Nenhum desses
fluxos é considerado nova concessão pelo cabeçalho. Antes de oferecer
o direito completo, proteger item, vínculo/reparenting, fatura manual
e origem de descontos copiados; separar cupom/promoção, limite de
preço, reduções de quantidade, sincronização e concorrência, com prova
integrada. Não bloquear os fluxos legítimos de serviço ou fiscal.

Condições comerciais do parceiro: pesquisa de usos literais não
demonstrou cálculo por acréscimo, dia ou tipo de preço (apenas campos,
views/projeção), nem regra operacional de placa/requisição. Não
inventar bloqueios sem consumidor. Vinculação de conta de recebimento/
pagamento é sensível separadamente: `fatura.servico.conta_do_parceiro`
usa a conta cadastrada; `studio.regras_contas` abre e vincula contas
via ação automatizada. Uma guarda humana requer origem automática
restrita e validação real de conta/empresa/tipo, não bypass sistema.

## Canais de entrada (teste integrado)

O novo teste usa cadastro sintético isolado, usuário vinculado ao
vendedor, forma de pagamento válida e grupo nativo Vendas. Valida
CSRF, negativa explícita de criação/edição HTTP, escrita pelo
importador, ação Studio SafeModel, concessão/revogação na mesma
sessão e limite individual mesmo após concessão. Não confirma
pedido, gera fatura, cobra, emite documento ou registra mensagens.
Os contratos MCP registrados não incluem `venda.pedido` / `venda.item`;
isso não é prova global das APIs ou de sincronização.

Inventário adicional: `cupom_desconto_valor` e `cupom_codigo` são
campos graváveis distintos do desconto de cabeçalho; é preciso
proteger sua origem no serviço de cupom, revalidação e remoção do
portal antes de ativar o direito. `venda.item.pedido_id` também deve
ser revisado quanto à mudança de pedido e desconto efetivo; o serviço
de OS cria itens já com desconto derivado. A validação do cabeçalho
não libera esses canais como seguros.

## Snapshot de cupom (recorte distinto)

O serviço nativo `mooduo_entregas/cupom.py` tem quatro gravações de
snapshot: aplicação, remoção, recálculo e revogação por indisponibilidade.
Em laboratório, o ORM de pedido exige uma origem privada restrita ao
ambiente, empresa ativa, ID do pedido em rascunho e par exato de valores
calculados pelo serviço; bloqueia edição arbitrária por formulário,
importação, ORM, hook ou grupo de desconto, e inserção de snapshot
positivo na criação. A aceitação não substitui ACL/RLS ou o limite
individual verificado no serviço existente. Valores idênticos são
compatíveis com o formulário. Não muda políticas de validade, consumo
de cupom ou cupom promocional #422. Ainda não comprova atomicidade de
cálculo concorrente, reservas, alterações de preço/itens após cupom ou
sincronização; antes de ativação decidir essa transição e conciliar
origem com a promoção. Não chama finalização, fatura, pagamento ou fiscal.

## Edição de item existente (parcial)

A árvore fd9ba67 confirma que a OS copia descontos derivados para itens
novos ao faturar; PDV usa preço líquido, restaurante zero, e-commerce
não envia desconto explícito. A criação ainda não é coberta; preservamos
esses fluxos até comprovar a origem legítima da cópia de OS e da fatura.
A edição de item existente, inclusive escrita direta e injeção por hook,
exige a mesma autorização e limite individual combinado quando aumenta
o percentual. Mantém/reduz valores anteriores conforme regra nativa.
Troca de pedido/empresa com desconto de item ou cabeçalho é recusada.
ACL e regras de registro de item/pais conferidas, pais travados antes
da linha e origem relida; não alegamos concorrência completa (criação,
exclusão e operações múltiplas de grade ainda devem ser testadas).
A política está restrita ao laboratório, sem liberação global na UI.

## Teste adicional dos canais de item

O cenário integrado usa a grade do formulário HTTP, comandos one2many,
importador e SafeModel com ator real e grupo nativo de vendas, concessão/
revogação, e preserva alterações quando o lote falha por desconto.
Testa troca entre dois pedidos sem desconto, e duas transações concorrentes
(item e cabeçalho, ambas propondo 6% com teto de 10%). O teste verifica que
uma passa e a outra é recusada pelo limite, sem fatura. Não estende a
cobertura a criação, exclusão, preço, cópia de OS ou concorrência geral.

### Criação de linha com desconto (recorte parcial)

No laboratório, uma linha nova sem desconto explícito mantém o comportamento nativo.
Uma linha nova com desconto positivo exige a mesma concessão de desconto do usuário,
ACL de criação da linha e de alteração do pedido, empresa ativa e limite efetivo
item + cabeçalho. A validação ocorre antes e depois dos hooks, com savepoint e locks
dos pais em ordem estável. Não aceita a identidade de sistema como concessão.
Uma referência textual em pedido não demonstra origem autorizada.

**Limitação que impede ativação:** `mooduo_service/servico.py::receber` lê uma OS
persistida e copia o desconto efetivo de cada peça/serviço para os itens novos do
pedido, depois confirma, fatura e lança. O recorte atual não concede exceção a
esse fluxo: se o operador não tiver o direito de desconto de vendas, a cópia positiva
será recusada no laboratório. Não aplicar esta política em produção antes de
proteger descontos na OS de origem, provar vínculo empresa/ordem/linha, autoridade
original e locks, e testar recebimento por operador que não concede novos descontos.
Não inferir autorização de `ref`, nem liberar via contexto sistema, nem alterar
desconto ou preço da OS para contornar o bloqueio. O fluxo existente com a flag
desligada permanece intacto. Fatura, preço, quantidade, exclusão e sincronização
continuam fora do recorte.
