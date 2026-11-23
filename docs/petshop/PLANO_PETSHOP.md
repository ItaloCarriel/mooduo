# Pet shop e banho e tosa — estudo do Loop Vet e plano para a Mooduo

> Fontes: página do Loop Vet para pet shop (loopvet.com.br/petshop, lida em 23/11/2026) e, para comparar, as páginas da
> Visual Software e da Fourpet. Você escreveu "Love Pets", mas o endereço é do **Loop Vet**; o estudo é dele.
> Não tive acesso ao sistema por dentro (só à página de vendas e à lista de funcionalidades), então o que descrevo das telas
> vem do que eles publicam, não de uso real.

## 1. O que o Loop Vet entrega

Um sistema em nuvem, vendido por número de usuários (Start 1, Plus 3, Pro 6, Ultra ilimitado; de R$ 97,90 a R$ 357,90 por mês),
para clínica veterinária **e** pet shop. Todos os planos têm todas as funções; o que muda é a quantidade de acessos. O Fiscal
(NFC-e e NFS-e), a assinatura digital de receitas, o WhatsApp automático e a maquininha Stone são extras.

| Área | O que tem |
|---|---|
| **Banho e tosa** | Grade de atendimentos com **checklist** e visão em **kanban**; **pacotes** de serviços vendidos e agendados com **saldo e uso**; comissão por serviço prestado |
| **Agenda** | Agendamento **por sala** (recurso), várias visualizações (dia, semana, por profissional), reagendar e cancelar |
| **Vendas** | **Ponto de venda**; **ordens** (vendas, serviços e orçamentos no mesmo histórico); **caixas** com abertura, fechamento, entradas e saídas |
| **Clientes e pets** | Cadastro do tutor com débitos em aberto e histórico de compras e serviços; **controle dos pacientes** (pets) |
| **Produtos e serviços** | Catálogo e configuração; **compras** com importação de NF-e por XML; **estoque** com vários locais, insumos, **vencimento** e movimentações |
| **Financeiro** | A pagar e a receber, extratos, **visão por competência**, fluxo de caixa; dashboard de indicadores |
| **Alertas** | Vacina a vencer, **validade de produto**, contas a vencer |
| **Relatórios** | Vendas, estoque, financeiro, clientes e pets, banho e tosa |
| **Impressões** | Receitas, exames, ordens e documentos |
| **Segurança** | **Permissões por usuário** e **restrição de acesso por IP** |
| **Clínica** (fora do pet shop) | Prontuário, receitas e exames, **internação**, **módulo de vacina** com alerta para atendente e tutor, que gera receita recorrente |
| **Serviço** | Importação de dados gratuita (planilha), treinamento de 2 h, suporte por WhatsApp, acesso por celular, tablet e computador, sem fidelidade |

O que os concorrentes acrescentam e vale olhar:

* **Visual Software**: OS de banho e tosa que já mostra histórico do animal, vacinas e observações; **fotos, comentários e comunicação
  dentro da OS**; aviso automático quando o pet fica pronto; pacote com qualquer número de sessões e **renovação automática**;
  **ração a granel** vendida por peso com estoque em pacote fechado; **lotes e PEPS** na saída; **lista de compras inteligente**
  pelo histórico de vendas; **revacinação automática**.
* **Fourpet**: **clubinho e mensalistas** com agendamentos automáticos (receita previsível); **hotel e creche** na mesma agenda;
  agenda e registros **por veterinário**; **painel online para o tutor**; lembretes por WhatsApp; PDV com NFC-e.

## 2. O que a Mooduo já tem (e quase não precisa refazer)

O módulo **Serviços** já nasceu genérico, com um *ramo* "petshop". Está pronto e testado:

| Peça do pet shop | Já existe |
|---|---|
| Pet como ativo do cliente | `svc.ativo` com tipo **Pet** (microchip, espécie, raça, porte, nascimento, alergias) |
| Banho e tosa | tipo de atendimento "Banho e tosa", fluxo Agendado → Chegou → Em atendimento → Pronto |
| Agenda por sala/profissional | `svc.agendamento` e recursos da agenda; padrão de 45 min para o ramo |
| Checklist e execução | `svc.checklist`, `svc.ordem_check`, apontamentos de horas |
| Aviso ao tutor | mensagens prontas de WhatsApp/e-mail ("pronto para buscar", "recebemos") |
| Comissão e baixa de estoque | flags por tipo de atendimento; lançamento de comissão na fatura |
| Recebimento | fatura de cliente, formas e condições de pagamento |
| Fiscal | NFC-e e NFS-e (módulos fiscais), emissão pela fatura |
| Estoque | pontos de estoque, movimento com **lote e validade**, entrada por NF-e (XML) |
| Catálogo | produto com foto, categoria com foto, tributação, preços de varejo/atacado/promoção |
| Financeiro | contas a pagar e receber, conciliação, relatórios |
| Acesso | grupos, permissões por cadastro, regras de registro e papéis (feito agora) |
| App do técnico | tokens e contrato do app de campo; telas por papel |
| Tela do tutor por QR | o restaurante já tem o padrão (cardápio e pedido pelo celular do cliente) |

## 3. O que falta (lacunas em relação ao Loop Vet)

| # | Lacuna | Tamanho | Observação |
|---|---|---|---|
| 1 | **Pacotes de serviços** com saldo, uso por sessão, validade e renovação | médio | maior valor comercial: recorrência |
| 2 | **Ficha do pet completa**: vacinas (aplicação, lote, próxima dose), vermífugo, peso, foto, observações visíveis na OS | médio | base para os alertas |
| 3 | **Alertas e lembretes**: vacina a vencer, aniversário, retorno, validade de produto, conta a vencer, pacote acabando | médio | parte da regra é só consulta; o envio depende do item 8 |
| 4 | **Grade de atendimentos em kanban** com checklist (e fotos/comentários na OS) | pequeno a médio | a OS existe; falta a visão do dia por situação |
| 5 | **PDV de balcão** com código de barras e caixa (abertura, sangria, fechamento) | grande | hoje o PDV varejo está só planejado; o caixa existe só no restaurante |
| 6 | **Ração a granel** (venda por peso, estoque em pacote fechado) e **PEPS** na saída | médio | lote e validade já estão no movimento |
| 7 | **Matriz de comissão** (por vendedor/profissional, por produto ou serviço) e relatório | médio | hoje é um percentual por tipo |
| 8 | **WhatsApp automático** (lembretes, pronto, aniversário) | médio | hoje as mensagens são prontas para copiar/enviar |
| 9 | **Relatórios do ramo** (banho e tosa, clientes e pets, vendas por categoria, estoque a vencer) e **dashboard** | médio | |
| 10 | **Hotel e creche** (diárias, ocupação) | grande | só se o cliente usar; Fourpet e Visual têm |
| 11 | **Clínica**: prontuário, receita, exame, internação | muito grande | fora do escopo de "pet shop"; só planejar o gancho |
| 12 | **Restrição por IP** | pequeno | complementa os grupos de acesso |
| 13 | **Painel do tutor** (agenda, pacotes, vacinas pelo celular) | médio | reaproveita o padrão do QR do restaurante |
| 14 | **Importação de dados** (planilha) de clientes e pets | pequeno | a Mooduo já tem importação genérica de cadastros |
| 15 | **Lista de compras inteligente** (sugestão pela média de venda) | pequeno | sobre o histórico de vendas e o estoque |

## 4. Como encaixar na arquitetura

* **Não criar um sistema novo**: criar o módulo **`mooduo_petshop`**, aplicativo próprio, dependente de `mooduo_service`,
  `mooduo_catalogo`, `mooduo_clientes`, `mooduo_fatura`, `mooduo_entrada` (estoque) e `mooduo_fiscal_br`. Ele traz as telas e
  regras do ramo e deixa o motor de OS no módulo de Serviços.
* **Pet continua sendo `svc.ativo`** (tipo Pet). Dados clínicos e de cuidado entram em tabelas filhas do ativo (vacina, peso,
  observação, foto), sem mexer no motor de OS.
* **Tutor é o parceiro/cliente** que já existe. A ligação tutor ⇄ pets e o "pet principal" ficam na ficha do cliente.
* **Pacotes**: modelo do pacote (serviços incluídos, nº de sessões, validade, preço) + pacote vendido (saldo e histórico de
  uso). Vender gera fatura; agendar e concluir um atendimento baixa uma sessão; saldo zero ou validade perto cria alerta.
* **Alertas**: uma tabela de regras (vacina, validade, pacote, aniversário, retorno) que gera uma fila de "avisos do dia";
  o envio (WhatsApp/e-mail) é uma camada à parte, ligável por empresa.
* **Acesso**: grupos do módulo — *Recepção*, *Banhista/Tosador*, *Veterinário (futuro)*, *Gerente* — usando o controle de acesso novo;
  o gerente vê comissões e financeiro, o banhista só a própria grade.
* **Planos**: a Mooduo já separa por módulo e grupo; um plano por número de usuários pode ser aplicado sobre os grupos depois.

## 5. Fases (cada uma entregável e testável sozinha)

**Fase 1 — Núcleo do banho e tosa** *(reaproveita o que existe)*
Ficha do pet completa (foto, peso, vacinas, observações), observações do pet visíveis na OS, grade de atendimentos em kanban
por situação com checklist, fotos e comentários na OS, aviso "pronto" já ligado ao fluxo. Papéis e menus do ramo.
*Pronto quando*: recepção abre a OS pelo pet, vê o histórico e as vacinas, o banhista conclui pelo kanban e o tutor recebe a mensagem.

**Fase 2 — Pacotes e recorrência**
Modelos de pacote, venda com fatura, saldo por sessão, baixa ao concluir o atendimento, renovação, relatório de pacotes ativos.
*Pronto quando*: vendo "10 banhos", agendo 3, concluo 2 e o saldo mostra 8 restantes; no último, o sistema avisa para renovar.

**Fase 3 — Alertas e lembretes**
Regras de vacina, aniversário, retorno, pacote acabando, validade de produto e conta a vencer; tela "Avisos do dia"; painel de
indicadores. WhatsApp automático ligável por empresa (modelos editáveis).
*Pronto quando*: a vacina de um pet vence em 7 dias e o aviso aparece para a recepção e (se ligado) sai para o tutor.

**Fase 4 — Loja: balcão, caixa e ração a granel**
PDV de balcão (código de barras, busca, desconto, formas de pagamento, NFC-e), caixa com abertura/sangria/fechamento, PEPS
na saída, venda por peso com estoque em pacote fechado, lista de compras sugerida.
*Pronto quando*: uma venda de balcão com ração a granel baixa o lote que vence primeiro e fecha o caixa do dia batendo.

**Fase 5 — Gestão**
Matriz de comissão (profissional × produto/serviço), relatórios do ramo (banho e tosa, clientes e pets, vendas, estoque a
vencer), restrição por IP, importação de planilha de clientes e pets.

**Fase 6 — Opcional, conforme a demanda**
Painel do tutor (agenda, pacotes, vacinas), hotel e creche (diárias e ocupação), gancho para clínica (prontuário, receita,
internação) — este último só com decisão sua, porque é outro produto.

Ordem sugerida pelo retorno: **1 → 2 → 3** já entregam o que mais pesa na venda do Loop Vet e dos concorrentes (agenda organizada,
pacotes que fidelizam, avisos que trazem o cliente de volta). A Fase 4 é a mais pesada e depende do PDV que hoje só está planejado.

## 6. Riscos e cuidados

* **Fotos e anexos na OS** pesam: usar a mesma regra do restaurante (imagem reduzida, tabela à parte, consulta da lista nunca carrega imagem).
* **Vacina e dado de saúde do animal** não é dado pessoal do tutor, mas o cadastro do tutor é; manter a regra de acesso por grupo e o histórico de quem mexeu.
* **Mensagem automática** precisa de consentimento e de um jeito de parar de receber; começar com modelos fixos e opção por empresa.
* **PDV e NFC-e** têm contingência e sincronização offline: não prometer prazo da Fase 4 sem decidir antes o desenho do PDV.
* **Importação de dados** de outros sistemas é diferencial comercial deles; planejar um modelo de planilha desde a Fase 1.

## 7. Decisões (23/11/2026)

1. **Escopo**: pet shop **e** clínica veterinária. A clínica vira um módulo à parte (`mooduo_vet`), instalável separado, depois do banho e tosa.
2. **Hotel e creche**: ficam de fora por enquanto.
3. **Motor**: o módulo de **Serviços** (ordens, agenda, checklist, mensagens). O pet shop é um módulo em cima dele.
4. **WhatsApp**: já existe. O módulo de Serviços envia por **Evolution API** (URL, instância e chave em Configurações › Serviços) e por e-mail
   (SMTP), com fila, até 3 tentativas e o último erro gravado. A Fase 3 só liga os avisos novos (vacina, pacote, aniversário) nessa fila.
   Há uma instância da Evolution rodando neste computador, útil para testar.
5. **Começar só pelo serviço** (banho e tosa): Fases 1, 2 e 3. PDV de balcão e caixa ficam para depois.
6. **Planos por número de usuários**: o Loop Vet cobra pelo número de pessoas que podem entrar no sistema (1, 3, 6 ou ilimitado).
   Por enquanto não vamos limitar: o controle por **grupo de acesso** e por **aplicativo instalado** já separa quem faz o quê.
   Dá para pôr um limite de usuários depois, se vocês forem vender assim.

## 8. Como o cliente ativa (como no Odoo)

O pet shop **não vem ligado**. Em **Apps** o cliente pesquisa "banho e tosa", clica em **Instalar** e o sistema instala também o que ele
precisa (Serviços e o que Serviços usa). Só então as tabelas, telas, menus, configurações e rotas do módulo passam a existir. Quem não
instala não carrega nada. Ver `docs/petshop/APPS_INSTALAR.md`.
