# Site self-service do Mooduo: plano de arquitetura

Objetivo: cada empresa cliente do Mooduo cria, personaliza e publica o próprio site, sem código, integrado aos dados do sistema. O modelo segue o módulo Website do Odoo 18, adaptado à arquitetura atual do Mooduo (FastAPI, Jinja, ORM próprio, módulos sob demanda, RLS por empresa).

## 1. O que tomamos do Odoo

Referências oficiais: [Building blocks (Odoo 18)](https://www.odoo.com/documentation/18.0/applications/websites/website/web_design/building_blocks.html), [Construir o site (tutorial Odoo 18)](https://www.odoo.com/documentation/18.0/developer/tutorials/website_theme/02_build_website.html), [Tutoriais Odoo 18](https://www.odoo.com/documentation/18.0/developer/tutorials.html).

| Conceito Odoo | O que faz | Adaptação no Mooduo |
|---|---|---|
| Blocos (snippets) arrastáveis | Montam a página em seções | Biblioteca fechada de blocos tipados, guardados como JSON (sem HTML livre) |
| Blocos de categoria e conteúdo interno | Um bloco contém outros | Seção (categoria) com colunas e blocos de conteúdo dentro |
| Modelos de página | Página pronta com um clique | Modelos próprios (salão, pet, oficina, varejo) como dados de `site.modelo` |
| Editar no lugar | Clicar e editar o texto na própria página | Edição em painel lateral com pré-visualização ao lado |
| SEO por página | Título, descrição, palavras-chave, URL amigável, sitemap | Campos de SEO por página, slug único, `sitemap.xml` e `robots.txt` gerados |
| Formulário de contato | Mensagem cai no sistema e o cliente recebe resposta | Formulário vira registro e dispara resposta automática pelo canal de notificação |

Os itens de SEO foram confirmados na documentação oficial (que lista SEO como tópico próprio). Detalhes finos (como JSON-LD automático) não foram confirmados e ficam fora do escopo da primeira versão.

## 2. Modelo de dados

Todos os modelos são `_company_scoped` (RLS por empresa), como o restante do Mooduo.

- **`site.site`**: um site por empresa. Campos: nome, cor principal e de apoio (vindas do layout de documentos da empresa), logo (herdada), idioma, estado (rascunho ou publicado), `publicado_em`.
- **`site.pagina`**: página do site. Campos: `site_id`, título, slug (único por site), `ordem`, estado, e SEO (`seo_titulo`, `seo_descricao`, `seo_palavras`, `seo_imagem`, `noindex`). Ver também `site.pagina_versao`.
- **`site.bloco`**: bloco de uma página. Campos: `pagina_id`, `ordem`, `tipo` (lista fechada), `conteudo` (JSON validado pelo tipo), `colunas` (1 a 4).
- **`site.pagina_versao`**: foto da página publicada (JSON completo) para desfazer e comparar. Só a versão publicada é servida ao público.
- **`site.modelo`**: modelo do sistema (global, sem empresa) com páginas e blocos prontos. Aplicar copia para o site da empresa.
- **`site.contato`**: envio do formulário (nome, contato, mensagem, origem, `criado_em`, `estado`, resposta automática enviada ou não).

## 3. Biblioteca de blocos (v1, fechada)

Cada tipo tem um esquema de campos validado no servidor. Não existe bloco com HTML livre.

1. **Cabeçalho**: título, subtítulo, botão (texto e página de destino), imagem de fundo.
2. **Texto**: título e texto simples (sem HTML).
3. **Imagem com texto**: imagem, texto, posição (esquerda ou direita).
4. **Galeria**: até 12 imagens com legenda.
5. **Cards**: 2 a 4 cards (ícone, título, texto).
6. **Produtos**: lista do catálogo da empresa (`core.produto`), filtro por categoria, preço público. Só produtos ativos e marcados para a vitrine.
7. **Contato**: formulário fixo (nome, contato, mensagem) com mensagem de sucesso configurável.
8. **Mapa e contato**: endereço, telefone, WhatsApp e horário (dados do cadastro da empresa).
9. **Rodapé**: logo, redes sociais, texto de direitos.

Imagens passam pela mesma rotina de foto que o cadastro já usa (redução e formato JPEG), e são servidas por `/imagem/...`.

## 4. Construtor (editor)

- Tela `/site/editar`: coluna da esquerda com as páginas, centro com a pré-visualização, direita com as propriedades do bloco selecionado.
- Adicionar bloco: botão "+" entre blocos, abre a biblioteca.
- Reordenar: setas de subir e descer na v1. Arrastar e soltar entra na v2, em JavaScript próprio, sem dependência nova.
- Desfazer: pilha de alterações na sessão da página (até 20 passos).
- Pré-visualização: a mesma renderização do público, com link de visualização que expira.
- Publicar: copia o estado atual para `site.pagina_versao` e torna o site público.

## 5. Renderização pública

- Rotas públicas (sem login): `/s/{slug_do_site}/` para a home e `/s/{slug_do_site}/{slug_da_pagina}` para as demais. Domínio próprio entra na v2.
- Só lê páginas publicadas, pela versão publicada. Nenhum dado interno (custos, estoque) aparece.
- Cabeçalhos de cache e `ETag` por versão publicada.
- Escape de todo texto no Jinja. Links só para páginas do próprio site e URLs http(s).

## 6. SEO

- Por página: `<title>`, meta description, meta keywords (opcional), canonical, `robots` (noindex quando marcado), Open Graph com a imagem de SEO.
- `/sitemap.xml` com páginas publicadas. `/robots.txt` apontando para o sitemap.
- URL amigável (slug) sem ID. Slugs duplicados são recusados no mesmo site.
- Nota de expectativa: resultados de busca dependem de indexação externa. O sistema entrega a marcação e o sitemap; não garante posição.

## 7. Resposta automática e contato

Equivalente à resposta automática do Odoo:
1. Envio do formulário cria `site.contato`.
2. A empresa recebe aviso (canal de notificação existente, `svc.notificacao` como referência de canal).
3. O visitante recebe confirmação automática pelo canal informado (e-mail ou WhatsApp, via link).
4. Limite de envios por IP e campo oculto contra robôs. CAPTCHA fica para a v2 se houver abuso.

## 8. Permissões e módulo

- Módulo novo `mooduo_site`, sob demanda (`on_demand: true`), como `mooduo_petshop`. Só aparece em Apps depois de instalado.
- Grupos: quem edita (`site.editar`) e quem publica (`site.publicar`), usando o controle de acesso já existente (`acesso.grupo`).
- Auditoria: publicação e alteração de página gravam em log (padrão do `pos.log`).

## 9. Fases

**v1 (entrega executável)**: modelos, biblioteca de 9 blocos, editor com setas, modelos do sistema (3), publicação com versão, rotas públicas, SEO por página, sitemap e robots, formulário com aviso e resposta automática. Testes: validação de bloco, slug único, publicação só com página completa, página não publicada não aparece no público, escape de HTML em todos os campos, permissões.

**v2**: domínio próprio, arrastar e soltar, blog, produtos com carrinho (sem pagamento online), mais modelos.

**v3**: integração com a vitrine do e-commerce (estoque e preço em tempo real), análise de visitas.

## 10. Riscos e decisões em aberto

- **Dependência de design**: a aparência final depende dos tokens do Mooduo (`tokens.css`) e das cores da empresa (layout de documentos). Não usamos temas de terceiros.
- **Carga pública**: páginas públicas precisam de cache. Sem cache, um site com muito tráfego pesa no banco.
- **Conteúdo do cliente**: a empresa responde pelo texto e pelas imagens publicados. Termos de uso e aviso de dados pessoais no formulário (LGPD) são necessários antes de publicar para clientes.
## 11. Escopo confirmado e integração com o sistema

É um recurso do cliente do Mooduo: cada empresa cria e publica o próprio site, integrado aos dados do sistema, como no Odoo.

- **Produtos e preços:** o bloco de produtos lê o catálogo da própria empresa, com preço de venda, promoção e disponibilidade. Mudou o preço no cadastro, muda no site.
- **Estoque:** opção por produto para mostrar "disponível" ou "sob consulta", a partir do saldo. Sem exibir a quantidade exata, por padrão.
- **Clientes:** o formulário de contato cria ou atualiza o cadastro de cliente (`core.parceiro`), sem duplicar pelo CPF/CNPJ ou telefone.
- **Agendamento:** bloco "Agende seu horário" para os serviços do módulo de Serviços (pet shop, oficina), que cria o agendamento na agenda da empresa.
- **Resposta automática:** a confirmação ao visitante sai pelo canal de notificação do sistema, com nome da empresa e assunto configurados no cadastro.
- **Pendências antes de publicar para clientes:** termos de uso e aviso de dados pessoais no formulário (LGPD). Cada empresa responde pelo próprio site. A aparência segue os tokens do Mooduo e as cores do layout de documentos da empresa.
