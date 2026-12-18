# Diagnóstico: o que o Claude fez e o que o plano pede

Branch lida: `origin/agente/claude/base-central-institucional` (inclui os commits de `base-central-crm` e `base-central-planos`). Último commit: `3420f01a` — "Site da Mooduo: aparência da página inicial, imagens e tema verde".

O plano de referência é `docs/site-cloud/planejamento-site-cloud-mooduo.md` (seções 2, 7, 10, 11 e 12 e as Partes A e B). As imagens em `docs/site-cloud/imagens/` são a referência visual.

## O que dá para aproveitar

- **`mooduo_crm`** (`dff413cf`, `05a9c8f0`): lead, consentimento imutável, Anonimizar, RLS, testes. Cabe em B4.2. A lista tinha 9 colunas; o padrão de formulário pede no máximo 8 (o telefone saiu da lista e ficou na ficha).
- **`mooduo_planos`** (`a64d09cf`, `bcdc36df`): plano com código estável, versão imutável, preços em centavos, vigência sem sobreposição, fiscal da NFS-e, testes. Cabe em B4.1. As views seguem o padrão de formulário.
- A ideia de **app público separado** que só lê um snapshot, com CSP e páginas 404, sitemap e robots. O gerador de HTML não serve: é um montador de blocos, não o site do Design.

Não entra o que está em "a confirmar" (seção 11): área do cliente `/conta`, mover o console, páginas por ramo, consulta de CNPJ, faixa do teste no ERP.

## Desvios

| Onde | O que o plano pede | O que o Claude fez | Diferença |
|---|---|---|---|
| Arquivo protegido | Não alterar `mooduo/web/app.py` (12.3; a liberação de 14/12 vale só para o MCP) | `app.py`: entradas em `APPS` e `ROTAS_SOB_DEMANDA` para CRM, planos e institucional (`dff413cf`, `a64d09cf`, `b8add55c`) | Fora da regra. As telas passam a se ligar pelo próprio módulo, sem editar `app.py`. |
| Cor da marca (7.1) | Verde `#0B6B57`. Proibido roxo, creme, gradiente, sombra, serifa editorial | Tema padrão roxo `#7A3E9D` / `#F4EFFA` / texto `#1F1B24` (`paginas.py`). Ícones do CRM e do Site no `app.py` com `#7A3E9D`. Commit seguinte troca o padrão para `#0E6B5A`, que também não é o token | Fora dos tokens. O site novo usa só os tokens da seção 7. |
| Raio e sombra (7.2) | Card 8px, controle 4px, sem sombra | `border-radius: var(--raio)` com opções 0, 8, 12 e 16px; card com sombra; hero em gradiente | Fora do padrão. |
| Mapa da seção 2 | Home, Planos, Contato, Teste, Entrar, Privacidade, Termos, 404 | Montador: Modelos, Páginas por blocos, Tema, Imagens, Prévia, "Soluções" no menu (`d84ed2d7`, `3420f01a`) | Telas que não estão no mapa. O módulo Site do cliente (`mooduo_website`) é que monta páginas; o plano manda não usá-lo para o site da Mooduo. |
| Home (A.1) | Textos e seções do Design, topo 64px, menu Soluções · Diferenciais · Planos · Contato, fundo branco, CTA verde | Hero com gradiente, fonte e cores do tema livre, cartões com sombra (`site.css`) | Não reproduz as imagens `site-home-*` nem `site-planos-*`. |
| Preço | "[preço a definir]" enquanto não houver número decidido (6.1 e o pedido desta tarefa) | `centavos_txt` formata real (`R$ 99,90`) e a vitrine mostra esse texto | No site público o preço fica sempre "[preço a definir]". O valor em centavos continua no ERP para quando for decidido. |
| Contato (A.4) | Grava `crm_lead` e o consentimento **antes** de qualquer e-mail | Grava um arquivo de entrada e um importador depois leva ao CRM (`d84ed2d7`) | O envio do site grava o lead e o consentimento na hora. Nenhum e-mail é enviado. |
| Institucional (B4.3) | Dados públicos, ramos, documentos imutáveis, rodapé, publicar e reverter | Isso existe em `7dcae9c6` e `b8add55c`, e depois some atrás do editor de blocos, do tema e das imagens (`0002`, `0003`) | Fica só o que B4.3 lista. |
| Console (B3) e `/conta` (B2) | Não refazer o console; não mover de caminho (AC-01) | Não mexeu no console nem criou `/conta` | Alinhado. Esta entrega também não mexe nisso. |
| `modulos.html` | Não é arquivo protegido; o teste de ícones exige um ícone por módulo instalado | Acrescentou três chaves no `MOD_ICON` e mudou a contagem de 32 para 35 | Aproveitado: sem isso o `/modulos` cai no ícone genérico. |

## Fora desta entrega (e por quê)

- Área do cliente e login do cloud (fases 4 e 6; AC-01 e AC-15 abertos).
- Qualquer mudança no console (fase 3).
- Criar a base do cliente, e-mail real, faixa do teste no ERP (fase 5; AC-21 mexe em arquivo protegido).
- Páginas `/ramos/<ramo>` (AC-28).
- Consulta pública de CNPJ (AC-11): o passo 1 do teste pede o CNPJ e os dados à mão, no estado "consulta indisponível" do Design.
- Tabela comparativa, FAQ e nota do Simples na página de planos (marcados a confirmar em A.3). Os dois links "Área do cliente" e "Equipe Mooduo" em Entrar também (A.6).
