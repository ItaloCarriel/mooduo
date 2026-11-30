# Telas do pet shop sem termo de oficina

Quando a empresa está no ramo **pet shop** (Configurações › Serviços › Tipo padrão = `petshop`), nenhuma tela mostra
Placa, Veículo, KM, Equipamento, Defeito, Laudo, Garantia, Técnico, "Ordem de serviço" ou "Cliente" (é Tutor). Oficina e
assistência técnica ficam exatamente como eram.

## Como funciona (um mecanismo só)

| Peça | Onde | Para quê |
|---|---|---|
| `<data ramo="petshop">` | visões de `mooduo_petshop/views/petshop_ramo_views.xml` | a extensão só vale no ramo (aceita `!petshop` e lista `petshop,assistencia`) |
| `views.resolve(..., ramo=)` / `views.ramo_do_env(env)` | `mooduo/views.py` | aplica ou ignora a extensão; sem ramo (Studio, prévia) a tela é a de sempre |
| `opcoes="valor:Rótulo, valor:"` no `<field>` | `renderer.aplicar_opcoes` | troca o rótulo ou esconde uma opção de seleção (ex.: tipo de item `peca` → "Produto", `garantia` some) |
| `dica="…"` no `<field>` | `renderer.ViewHelper.f` | troca o texto de ajuda (o `help` do modelo fala em placa/IMEI) |
| `RAMO_CFG` | `records.py` / `petshop_web._ligar_ramo` | título, botão Novo, texto de lista vazia e filtro extra por ramo |
| `DOMINIO_OPCOES_RAMO` | `renderer.py` / `petshop_web._ligar_ramo` | o que as listas de escolha oferecem (sem tipo "Oficina", sem tipo de ativo "Veículo") |
| `ramos_fora` | `records._admin_block` | cadastros que o ramo não usa (veículos, marcas, equipamentos) |
| `servico.termos_do_ramo` | textos que o sistema escreve | "OS" vira "atendimento" na linha do tempo, nos avisos e nas mensagens ao tutor |
| `ROTULOS_RAMO` | `relatorios_listas.py` | nomes dos relatórios do menu Imprimir |

Para um novo ramo (ex.: `assistencia`) basta criar outro arquivo de visões com `<data ramo="assistencia">` e registrar
`RAMO_CFG["assistencia"]`.

## O que fica de fora
- Dados de cadastro (tipos "Oficina" e "Assistência técnica", checklist padrão da oficina) não são apagados: só deixam
  de aparecer nas listas e nas escolhas do pet shop.
- O prefixo "OS/ano/" do número é uma sequência configurável da empresa.
- Exportar/importar usa a lista de campos do modelo.

## Como validar
1. Configurações › Serviços › Tipo padrão = Pet shop; abrir `/servicos`, `/servicos/novo`, `/servicos/ativos`, agenda,
   relatórios, uma ficha de cliente e o PDF do atendimento.
2. Trocar para Oficina: as telas voltam com Placa, Veículo, Equipamento etc.
3. `tests/test_petshop_ramo_telas.py` cobre as visões (pet sem termo, oficina intacta) e as rotas.


## Etapa 2 (header, configuração e dados)

No ramo pet shop, os botões do topo da ficha trocam só o texto (`Enviar OS` → `Enviar atendimento`, `Receber esta OS?` → `Receber este atendimento?`, `Peça e mão de obra` → `Produtos e serviços`). Quais botões aparecem, e em que estado, continua igual (PR #19).

Os breadcrumbs de anexos e mensagens usam "Atendimentos". As telas de configuração (acessos, tipos, situações, apontamentos, tipo de pet) trocam técnico/OS/Oficina pelos termos do pet; a ajuda do identificador vira "Ex.: Microchip."

O prefixo `OS/ano/` do número não muda.
