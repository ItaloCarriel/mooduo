# Padrão de formulário (Form)

Vale para toda visão `form` nova e para as que forem mexidas. Usa só o que o renderizador já tem
(`sheet`, `group`, `notebook`, `page`, `oe_title`, `oe_button_box`, `collapsible`/`collapsed`,
`invisible`, `required`, `readonly`). Não exige mudança em `_arch.html`, `_ui.html` nem CSS.

## A ordem da tela, de cima para baixo

1. **Cabeçalho: ações e situação.** Os botões do fluxo (Confirmar, Faturar, Cancelar…) e a barra de
   situação saem do código (`flow_buttons` e `cfg.stages` em `record_form.html`), não do XML. O `<header>`
   do XML não é desenhado. Ação principal: uma só, com `primary`. Ações raras ficam no menu **Ação**.
2. **Botões inteligentes** (`<div class="oe_button_box">`, `invisible="not id"`): números do registro que levam
   a outra tela (faturas, estoque, crédito). Só leitura.
3. **Título** (`<div class="oe_title"><h1>`): o nome ou o número do registro. Foto/imagem ao lado, se houver.
4. **Bloco principal** (`<group name="main">` com até dois ou três grupos **com título**): só o que se
   preenche em todo registro, com os obrigatórios primeiro. No máximo 5 campos por grupo.
5. **Abas** (`<notebook>`), na ordem do uso: primeiro a tarefa do dia a dia (itens, endereço, preços),
   depois as secundárias.
6. **Outras informações** (`<page name="outros" string="Outras informações">`) é sempre a **última aba**:
   gerencial (etiquetas, conta analítica), comissão, origem, observação e campos raros.

## Regras

- **Seções com título.** Todo grupo de campos tem `string` (Cliente, Data e pagamento, Gerencial). Grupo sem
  título só para colunas dentro de uma seção.
- **No máximo 5 campos por grupo visível.** Passou disso, divida em outro grupo ou mova para uma aba.
- **Pouco usado fica recolhido.** Bloco preenchido em menos de ~5% dos registros vai para
  `<group collapsible="1" collapsed="1" string="…">`. Ele abre sozinho quando o registro já tem algum valor
  ali (ou quando o salvamento deu erro), então nada some para quem usa.
- **Remover campo = tirar da vista principal**: recolher, mover para "Outras informações" ou `invisible`.
  Nunca apague coluna nem dado. Campo `invisible` não é gravado pelo formulário (o valor fica como está).
- **Obrigatório no topo.** Campo `required` (no modelo ou na visão) fica no bloco principal ou na primeira
  aba. Não marque `required="1"` na visão só para destacar: isso muda a validação.
- **Calculado e automático** (`readonly="1"`, como a conta analítica) não ocupa o topo: vai para a aba onde se
  confere o resultado ou para "Outras informações".
- **Observação** é um grupo `string="Observação"` com o campo `nolabel="1"` dentro de "Outras informações"
  (não uma aba só para ela).
- **Nomes estáveis.** `name` de `group` e `page` é o endereço das heranças (Studio, telas por ramo em
  `<data ramo="…">`, testes). Ao mover um bloco, mantenha o `name` ou ajuste junto todas as extensões que
  apontam para ele — extensão que não acha o alvo é ignorada em silêncio. Veja `docs/petshop/TELAS_POR_RAMO.md`.
- **Mesmo nome, mesmo lugar.** `main`, `quem`, `quando`, `outros`, `outros_g`, `gerencial`, `comissao`, `notas`
  significam a mesma coisa em todos os módulos.

## Exemplo

```xml
<form string="Pedido de venda">
  <sheet>
    <div class="oe_button_box" name="button_box" invisible="not id">
      <field name="faturas_qtd" widget="statinfo" string="Faturas" icon="wallet" href="/vendas/{id}/faturas"/>
    </div>
    <div class="oe_title"><h1><field name="nome" readonly="1" placeholder="Número ao confirmar"/></h1></div>
    <group name="main">
      <group name="quem" string="Cliente">
        <field name="parceiro_id"/>
        <field name="vendedor_id"/>
        <field name="ref"/>
      </group>
      <group name="quando" string="Data e pagamento">
        <field name="data"/>
        <field name="condicao_id"/>
        <field name="forma_pagamento_id"/>
      </group>
    </group>
    <notebook>
      <page name="linhas" string="Produtos e serviços">
        <field name="item_ids">…</field>
      </page>
      <page name="outros" string="Outras informações">
        <group name="outros_g">
          <group name="comissao" string="Comissão do vendedor"><field name="comissao_percentual"/></group>
          <group name="gerencial" string="Gerencial">
            <field name="etiqueta_ids" widget="many2many_tags"/>
            <field name="analitica_id" readonly="1"/>
          </group>
        </group>
        <group name="raros" string="Dados raros" collapsible="1" collapsed="1">
          <group name="raros_a"><field name="campo_pouco_usado"/></group>
        </group>
        <group name="notas" string="Observação"><field name="observacao" nolabel="1"/></group>
      </page>
    </notebook>
  </sheet>
</form>
```

## Lista, kanban e busca (resumo)

- **Lista:** primeira coluna com `widget="link"`; até 8 colunas; situação com `widget="badge"`.
- **Kanban:** título (`o-k-title`), até 2 linhas de apoio e rodapé com a situação.
- **Busca:** campos de texto mais procurados + filtros de situação (`domain`) + agrupamentos (`group_by`) pela
  situação, pelo parceiro e pela data. Separe os blocos com `<separator/>` (no mesmo bloco os filtros somam com
  "ou"; entre blocos, "e"). Período: `"$hoje"`, `"$amanha"`, `"$inicio_mes"`, `"$inicio_mes_passado"`,
  `"$inicio_ano"` (campo datetime: "De hoje" é `>= $hoje` e `< $amanha`). "Meus": `"$meu_parceiro"` (parceiro
  ligado ao usuário — vendedor, comprador, técnico) ou `"$usuario"`. Cadastro com `ativo`: filtro
  `name="arquivados"` (Inativos).

## Obrigatórios

O formulário genérico mostra `*` (classe `.o-req`) ao lado do rótulo de todo campo obrigatório — no modelo ou
por `required` na visão — e no rótulo do título. Por isso, de novo: não marque `required="1"` só para destacar.

## Exceções aceitas

- Formulário de um bloco só, com até 5 campos (banco, área, categoria, marca…), pode ficar sem título de seção.
- "Outras informações" só existe quando há o que pôr nela (observação, gerencial, códigos raros).
