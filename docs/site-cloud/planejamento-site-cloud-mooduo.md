# Planejamento do site da Mooduo e do cloud.mooduo.com.br

**Especificação de telas, fluxos e textos para implementação pelo Claude**

| | |
|---|---|
| Versão | 1.0 de 14/12/2026 (horário de Manaus, UTC-4) |
| Para | Italo (entrega ao Claude, agente de código) |
| Repositório | `ItaloCarriel/mooduo` (Python/FastAPI, templates Jinja/HTML) |
| Produção atual | `https://app.mooduo.com.br` (ERP) |
| Referência funcional | Odoo 19 |

**Como ler as marcas deste documento**

- **[Decidido]**: decisão do Italo já registrada, com a fonte citada.
- **[Existe]**: já está no código (`main`) ou num PR já mesclado.
- **[Proposta, a confirmar]**: não há decisão registrada; é uma proposta baseada em boas práticas de SaaS ERP brasileiro. O Italo precisa confirmar antes de implementar.
- **[Protegido]**: mexe em arquivo base protegido (`mooduo/web/app.py`, `base.html`, `_ui.html`, `_arch.html`, CSS global ou `mooduo.js`) e **só pode ser feito com autorização do Italo**.

Todos os nomes de empresa, pessoa, CNPJ e e-mail que aparecem nos exemplos são fictícios (empresa **TESTE**, domínio `exemplo.com.br`). Este documento não traz senhas, tokens, IPs internos nem dados de clientes reais.

## Sumário

1. Visão geral e objetivos
2. Mapa do site (mooduo.com.br e cloud.mooduo.com.br)
3. Parte A: site da Mooduo (mooduo.com.br), tela por tela
4. Parte B: cloud.mooduo.com.br, tela por tela
    - B1 Login com 2FA
    - B2 Área do cliente
    - B3 Console interno da equipe
    - B4 Base central (ERP interno da Mooduo)
5. Fluxos principais
6. Planos e módulos (somente o que está registrado)
7. Identidade visual
8. Integração entre o site, o cloud e o app
9. Requisitos não funcionais: LGPD, segurança, SEO e desempenho
10. Fases de entrega sugeridas
11. Lista consolidada do que está "a confirmar"
12. Instruções para o Claude
13. Apêndice: Galeria do Design

---

## 1. Visão geral e objetivos

### 1.1 O que é a Mooduo

A Mooduo é um ERP/PDV modular brasileiro, híbrido (local-first com nuvem), multiempresa, em PostgreSQL, com a arquitetura do Odoo como referência (grade de apps na tela inicial, menu superior por app, listas e formulários). Cada **ramo de atividade** liga os apps que usa: varejo e mercado, restaurante, pet shop, oficina, refrigeração, salão de beleza, barbearia, loja de roupas, serviços em geral e outros. O fiscal brasileiro está no núcleo: NF-e, NFC-e (PDV), NCM/CEST e tributação no cadastro, além de financeiro e contabilidade.

### 1.2 As superfícies e quem usa cada uma

| Endereço | O que é | Quem usa | Situação |
|---|---|---|---|
| `mooduo.com.br` (com `www` redirecionando 301 para a raiz) | **Site institucional e comercial** | Visitantes, prospects, clientes | Protótipo do Design pronto, **aguardando aprovação**; nada no repositório. [Proposta, a confirmar] quanto ao endereço da raiz |
| `cloud.mooduo.com.br` | **Nuvem da Mooduo**: login, **área do cliente** e **console interno da equipe** | Clientes (área do cliente) e equipe Mooduo (console) | Console da equipe **[Existe]** (PRs #182, #196, #212, #226). Área do cliente: **[Proposta, a confirmar]** (ver 1.6) |
| Base central (ERP interno da Mooduo) | A Mooduo usando a Mooduo: leads, clientes, planos, chamados, financeiro, NFS-e; alimenta o site e o console | Equipe Mooduo | Perfil `mooduo_interno` **[Existe]** (PRs #195 e #221); endereço **[Proposta, a confirmar]** (`interno.mooduo.com.br`) |
| `app.mooduo.com.br` | **ERP** (o sistema que o cliente usa) | Usuários das empresas clientes | **[Existe]**, em produção na nuvem (Cloudflare Tunnel, fiscal forçado em homologação) |
| `<cliente>.mooduo.com.br` | ERP de cada cliente, uma pilha por cliente | Usuários de cada cliente | **[Decidido]** como destino (07/12/2026); ainda não implementado |

**Regra de navegação [Decidido]** (Design, aprovado pelo Italo em 07/12/2026): *barra lateral = console da equipe; barra superior + grade de apps = ERP*. A lateral nunca entra no ERP.

### 1.3 Objetivos

1. **Site:** apresentar a Mooduo, os ramos e os módulos, os planos e os preços (vindos da base central), captar contato e iniciar o **teste grátis** e o **login**. Nada de dado fixo no HTML: razão social, CNPJ, contato, planos, rodapé e política de privacidade vêm da base central **[Decidido]** (Italo, 07/12/2026 15:29).
2. **Cloud, área do cliente:** o cliente assina, gerencia a empresa, liga e desliga módulos, vê a cobrança, libera o acesso do suporte e abre o sistema.
3. **Cloud, console da equipe:** vendas, implantação, suporte, agenda e demos da equipe Mooduo, lendo a base central.
4. **Base central:** cadastro único da Mooduo (planos versionados, leads, clientes, dados públicos do site, documentos legais) e publicação do site.
5. **Separar com clareza o que é do cliente e o que é da equipe**: hosts, rotas, logins, papéis de banco e telas diferentes.

### 1.4 Fora do escopo deste documento

- Infraestrutura (VPS, DNS, Cloudflare, compose de produção): está em `/workspace/plano-cloud-mooduo.md` (rev 6.1). Aqui só se cita o que afeta as telas.
- O módulo **Site do cliente** (`mooduo_website`, SM-60): é o site que **cada cliente** monta para a própria empresa. **Não** é o site da Mooduo e **não** deve ser alterado para servir a Mooduo **[Decidido]** (plano da base central, 4.3). Serve só de referência de padrões (versões publicadas, honeypot, limite por IP, SEO por página).
- Texto jurídico da política de privacidade e dos termos (quem redige é o contador ou um advogado).

### 1.5 Fontes usadas

- `/workspace/plano-cloud-mooduo.md` (rev 6.1, 07/12/2026) e `/workspace/plano-base-central-planos-site.md` (rev 1.2, 07/12/2026).
- Design: `/workspace/mooduo-visual/cloud-dashboard/MONTAGEM_CLOUD_DASHBOARD.md` (aprovado), `.../telas-lateral/MONTAGEM_TELAS_LATERAL.md`, `/workspace/mooduo-visual/site-institucional/MONTAGEM_SITE_INSTITUCIONAL.md` (v2 + revisão "teste grátis", aguardando aprovação), `/workspace/mooduo-visual/login-2fa/` (prints e revisões), `/workspace/mooduo-visual/IDENTIDADE.md`.
- Integrações e contador: `/workspace/mooduo-planos/orientacao-cobranca-recorrente-saas.md`, parecer citado no plano da base central.
- Repositório (`main` de 14/12/2026, somente leitura): `AGENTS.md`, `CLAUDE.md`, `docs/CONTRIBUINDO-AGENTES.md`, `docs/ui/PADRAO_FORMS.md`, `mooduo_console/`, `mooduo/web/doisfatores.py`, `mooduo/web/templates/login*.html`, `mooduo/addons/mooduo_core/segmentos.py`, `deploy/README.md`.
- PRs: #196, #212, #226 (console), #230, #231 (2FA), #195, #221 (base central).
- Imagens do Design Mooduo (prints, protótipos renderizados e prints da implementação), em `/workspace/mooduo-visual/site-institucional/`, `.../login-2fa/ajustes/`, `.../login-2fa/ajustes-r/` e `.../cloud-dashboard/`. Cada imagem aparece junto da sua tela, com legenda de aparelho, origem e situação (aprovada ou proposta); as cópias ficam em `imagens/`. Onde não há imagem do Design, fica o wireframe.

### 1.6 O que já existe e o que falta

| Item | Situação | Onde |
|---|---|---|
| Console da equipe: painel por papel (Vendedor, Implantador, Técnico, Suporte) | [Existe] | PR #182 (painel v2) |
| Console: 7 telas da lateral (Clientes, Vendas, Implantação, Suporte, Agenda, Demos, Configurações), decisões D1 a D9 | [Existe] | PR #196; acabamento #212; ajuste #226 (aprovados pelo Design) |
| Console: identidade pelo Cloudflare Access (JWT validado, falha fechada: 401 sem JWT, 403 fora da equipe) | [Existe] | `mooduo_console/access.py`, `identidade.py` |
| Console: "Abrir o login" do cliente (registra quem e quando; 303 para `https://<sub>.mooduo.com.br/login`; vendedor só demo) | [Existe] (log estruturado; tabela `acesso_base_log` ainda não) | PR #196 |
| 2FA (TOTP) no ERP: ativação com QR, 10 códigos de recuperação, 2º passo no login, obrigatório para admin por variável | [Existe] | PRs #179, #224, #227, #230, #231 |
| Fundo do login liso `#F5F5F7` (sem os brilhos radiais) | [Existe] | `mooduo.css` (bloco do login) |
| Base central: perfil `mooduo_interno` (só o que a Mooduo usa), `criar-empresa --perfil`, rotas de varejo com 404 | [Existe] | PRs #195 e #221 |
| Módulos `mooduo_crm`, `mooduo_planos`, `mooduo_institucional` | **Não existem** (previstos em `modulos_previstos` do perfil) | Plano da base central 5.2 |
| App público do site e fluxo de teste | **Não existe** (só protótipo do Design fora do repo) | `mooduo-visual/site-institucional/` |
| Área do cliente no cloud (assinatura, módulos, cobrança) | **Não existe e não há desenho** | Este documento propõe |
| Ocultar Vendas/Compras na base central (etapa 1b) | Não feito: [Protegido], sem autorização | PR #195, nota final |

### 1.7 Ponto de atenção: "cloud" para a equipe e para o cliente

A decisão registrada em 07/12/2026 15:32 diz que `cloud.mooduo.com.br` é o **console interno da equipe**, inteiro atrás do Cloudflare Access. Este pedido coloca também a **área do cliente** e o **login com 2FA** no mesmo endereço. As duas coisas convivem se o host for dividido por caminho:

| Caminho | Serviço | Quem entra | Proteção |
|---|---|---|---|
| `cloud.mooduo.com.br/` | Página de entrada (escolhe "Sou cliente" ou "Sou da equipe Mooduo") | Todos | Pública |
| `cloud.mooduo.com.br/conta/...` | **Área do cliente** (serviço novo `mooduo_cloud`) | Clientes | Login próprio + 2FA (B1) |
| `cloud.mooduo.com.br/equipe/...` | **Console da equipe** (`mooduo_console`, já existente) | Equipe Mooduo | Cloudflare Access aplicado só a esse caminho + JWT validado no app |

**[Proposta, a confirmar] (AC-01).** O console de hoje responde na raiz (`/`, `/clientes`, `/vendas`...). Mudar para `/equipe` exige: prefixo nas rotas do `mooduo_console`, links internos, a aplicação do Access por caminho e uma regra de ingress no Tunnel por caminho. **Alternativa B:** manter o console na raiz de `cloud.` (como decidido) e pôr a área do cliente em `conta.mooduo.com.br`. A alternativa B não muda nada do que existe, mas contraria o escopo deste pedido. O Claude **não deve** mover o console antes da resposta do Italo. Até lá, toda rota do console neste documento aparece **sem** o prefixo.


---

## 2. Mapa do site

### 2.1 Site público (mooduo.com.br)

```text
mooduo.com.br  (público, sem login, servido de um snapshot publicado)
│
├── /                      Home (uma página com âncoras)
│   ├── #solucoes          Soluções por ramo + "Em todos os ramos" (módulos)
│   ├── #diferenciais      Diferenciais (some sem dados)
│   ├── #planos            Planos (some sem planos publicados)
│   └── #contato           CTA final + contatos
├── /ramos/<ramo>          Página de cada ramo ............. [Proposta, a confirmar]
├── /planos                Planos e preços (página própria, mesmo conteúdo de #planos)
├── /contato               Formulário de contato (grava lead na base central)
├── /teste                 Teste grátis: 1 Empresa > 2 Apps > 3 Acesso
│   └── /teste/confira-seu-email
├── /entrar                Entrar: "Endereço ou e-mail" (leva ao login certo)
│   └── /entrar/email-enviado
├── /privacidade           Política de privacidade (versão vigente) + encarregado
├── /termos                Termos de uso (versão vigente)
├── /sitemap.xml  /robots.txt
└── 404 · erro · manutenção
```

### 2.2 Nuvem (cloud.mooduo.com.br), separada por público

```text
cloud.mooduo.com.br
│
├── /                         Entrada: "Sou cliente" | "Sou da equipe Mooduo"
│
├── ÁREA DO CLIENTE  (/conta)  login próprio + 2FA ......... [Proposta, a confirmar]
│   ├── /conta/entrar               Login (e-mail + senha)
│   ├── /conta/entrar/codigo        2º passo (código do app ou de recuperação)
│   ├── /conta/entrar/ativar-2fa    Ativação obrigatória (QR + códigos)
│   ├── /conta/esqueci-senha        Redefinir senha por e-mail
│   ├── /conta                      Início (assinatura, sistema, avisos)
│   ├── /conta/assinar              Escolher plano e pagar
│   ├── /conta/empresa              Dados da empresa e filiais
│   ├── /conta/modulos              Ligar e desligar módulos
│   ├── /conta/cobranca             Faturas, forma de pagamento, notas da Mooduo
│   ├── /conta/usuarios             Quem acessa a área do cliente
│   ├── /conta/seguranca            Senha, 2FA, sessões
│   ├── /conta/suporte              Chamados e acesso do suporte Mooduo
│   ├── /conta/privacidade          Exportar dados, encerrar, pedidos LGPD
│   └── /conta/abrir-sistema        Leva ao ERP (app. ou <cliente>.)
│
└── CONSOLE DA EQUIPE  (Cloudflare Access + JWT)  ........... [Existe]
    ├── /                      Painel (Visão: Vendedor | Implantador | Técnico | Suporte)
    ├── /clientes  /clientes/{id}
    ├── /vendas    /vendas/{id}
    ├── /implantacao  /implantacao/{id}
    ├── /suporte   /suporte/{id}
    ├── /agenda
    ├── /demos     /demos/{id}
    ├── /configuracoes          (só gerente/admin)
    ├── /assinaturas            Assinaturas e cobrança ......... [Proposta, a confirmar]
    ├── POST /acesso/{alvo}     "Abrir o login" (registra quem e quando)
    └── /health  /parte/{bloco}
```

### 2.3 Base central (ERP interno da Mooduo)

```text
interno.mooduo.com.br  (nome [Proposta, a confirmar]; ERP com login próprio + 2FA; Access na frente)
│   Perfil mooduo_interno: grade de apps só com o que a Mooduo usa (sem Estoque, PDV, varejo)
├── Clientes (core.parceiro)          ├── Serviços (O.S. = chamados; agenda = visitas e demos)
├── Financeiro e Faturas              ├── Fiscal (só NFS-e)
├── CRM (leads e oportunidades) ......... módulo novo mooduo_crm
├── Planos (catálogo versionado) ........ módulo novo mooduo_planos
└── Site da Mooduo ...................... módulo novo mooduo_institucional
    ├── Dados públicos (WhatsApp, e-mail, encarregado, links)
    ├── Ramos do site (rótulo comercial e 3 linhas "já vem com")
    ├── Documentos legais (privacidade, termos; versões imutáveis)
    ├── Rodapé
    └── Publicar site (histórico, reverter)
```

### 2.4 O que é do cliente e o que é da equipe

| Assunto | Cliente vê e faz | Equipe vê e faz |
|---|---|---|
| Onde | `cloud.mooduo.com.br/conta` e o próprio ERP | Console (`cloud.`) e base central |
| Login | E-mail + senha + 2FA da área do cliente | Cloudflare Access (e-mail na lista da equipe) + papéis do console |
| Assinatura e plano | Escolhe, troca e cancela o próprio plano | Vê todas, aplica desconto ou condição, estende teste |
| Módulos | Liga e desliga dentro do que o plano permite | Vê o que cada cliente usa, ajuda a implantar |
| Cobrança | Vê e paga as próprias faturas, troca forma de pagamento | Vê inadimplência, régua de cobrança, reemite |
| Base do cliente (ERP) | Usa normalmente; **libera o acesso do suporte** | Entra **só** quando o cliente libera (temporário, 2FA, registrado) [Decidido] 8.25 |
| Chamados | Abre e acompanha os próprios | Fila, SLA, nota interna (o cliente não vê) |
| Dados da Mooduo (planos, site) | Só lê o que está publicado | Edita e publica na base central |


---

## 3. Parte A: site da Mooduo (mooduo.com.br)

### A.0 Regras comuns a todas as páginas do site

- **Como é servido [Proposta registrada no plano da base central, a confirmar pelo Italo (8.4)]:** módulo novo `mooduo_institucional` na base central + **app público mínimo** separado, que só lê o **snapshot publicado** (arquivos num volume somente leitura). Sem sessão, sem login, sem rotas do ERP. A única escrita é o lead do formulário e o pedido de teste (papel de banco `mooduo_site` com `INSERT` só nessas tabelas).
- **Dados vêm da base central [Decidido]:** razão social, CNPJ, nome fantasia, endereço, logo e slogan vêm de `core.company`; WhatsApp, e-mail público, encarregado (DPO), links e redes vêm de `inst_dados_publicos`; planos de `plano_*`; ramos de `inst_ramo` + `segmentos.ATIVIDADES`; módulos de `load_manifests()`.
- **Se um dado falta, o bloco some** (nunca mostrar "[A DEFINIR]" em produção). A publicação é bloqueada se houver marcador `[...]` (validação 5.5 do plano da base central).
- **Topo fixo** (64px no computador, 56px no celular): símbolo + "Mooduo", menu Soluções · Planos · Contato, link "Entrar", botão principal. A borda inferior aparece depois de 8px de rolagem. No celular, botão "Menu" abre uma gaveta feita com `<details>` (funciona sem JS).
- **Rodapé:** marca + slogan · Contato (WhatsApp, e-mail, cidade/UF) · Links (Planos, Teste grátis, Entrar, Política de privacidade, Termos de uso) · Encarregado de dados (nome e e-mail) · Redes · `© <ano> <razão social> · CNPJ <cnpj>`. Endereço completo só se `mostrar_endereco` for verdadeiro (pode ser residencial).
- **Sem pop-up, sem carrossel automático, sem banner de cookies** (o site não usa cookie que não seja essencial nem analytics/pixel sem decisão do Italo).
- **Animação:** revelar no scroll (sobe 14px, opacidade 0 para 1 em 480ms, uma vez); desligada com `prefers-reduced-motion` e sem JS.
- **O site não promete** venda sem internet, contingência de NFC-e, NFS-e, MDF-e nem CT-e **[Decidido no briefing do Design]**. Frete aparece só como "Cotação e controle de frete". Reavaliar quando a NFS-e estiver em produção (AC-30).

### A.1 Home (`/`)

**Objetivo:** explicar em 10 segundos o que é a Mooduo e levar ao teste grátis, ao contato ou ao login.

**Imagens do Design (5)**

<div class="figs">
<figure class="fig d"><img src="imagens/site-home-1440-dobra.png" alt="Home, primeira dobra"><figcaption><b>Home, primeira dobra</b> · Computador (1440 px)<br><i>Proposta do Design (site v2), aguarda aprovação do Italo.</i><br><span class="orig">Origem: /workspace/mooduo-visual/site-institucional/png/site-1440-dobra.png · cópia: imagens/site-home-1440-dobra.png</span></figcaption></figure>
<figure class="fig m"><img src="imagens/site-home-390-dobra.png" alt="Home, primeira dobra"><figcaption><b>Home, primeira dobra</b> · Celular (390 px)<br><i>Proposta do Design (site v2), aguarda aprovação do Italo.</i><br><span class="orig">Origem: /workspace/mooduo-visual/site-institucional/png/site-390-dobra.png · cópia: imagens/site-home-390-dobra.png</span></figcaption></figure>
<figure class="fig m"><img src="imagens/site-home-390-menu-aberto.png" alt="Home, menu aberto"><figcaption><b>Home, menu aberto</b> · Celular (390 px)<br><i>Proposta do Design (site v2), aguarda aprovação do Italo.</i><br><span class="orig">Origem: /workspace/mooduo-visual/site-institucional/png/site-390-menu-aberto.png · cópia: imagens/site-home-390-menu-aberto.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/site-home-1440-solucoes.png" alt="Home, seção Soluções (telas por ramo)"><figcaption><b>Home, seção Soluções (telas por ramo)</b> · Computador (1440 px)<br><i>Proposta do Design (site v2), aguarda aprovação do Italo.</i><br><span class="orig">Origem: /workspace/mooduo-visual/site-institucional/png/site-1440-secao-solucoes.png · cópia: imagens/site-home-1440-solucoes.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/site-home-1440-sem-dados.png" alt="Home sem dados publicados (estado vazio: some planos e números)"><figcaption><b>Home sem dados publicados (estado vazio: some planos e números)</b> · Computador (1440 px)<br><i>Proposta do Design (site v2), aguarda aprovação do Italo.</i> Recorte do topo; a tela inteira está no arquivo.<br><span class="orig">Origem: /workspace/mooduo-visual/site-institucional/png/sem-dados-1440-pagina.png · cópia: imagens/site-home-1440-sem-dados.png</span></figcaption></figure>
</div>


**Seções e componentes (na ordem)**

| # | Seção | Conteúdo | Some quando |
|---|---|---|---|
| 1 | Topo | Marca, menu, "Entrar", botão **Testar grátis por 3 dias** | nunca |
| 2 | Hero | Rótulo, título (h1), subtítulo, botão principal, botão secundário "Fale com a Mooduo", link "Ver a demonstração →", tela T1 do sistema numa moldura fina | nunca |
| 3 | Proposta | Frase de posicionamento + 3 pilares numerados (01 a 03) | nunca |
| 4 | Soluções (fundo `#F5F5F7`) | 3 cards com tela: Restaurante (T2), Serviços (T3), Varejo e loja de roupas (T4); linha "Também para..."; lista "Em todos os ramos" com os módulos e ícones de linha | cards vêm de `solucoes[]`, a lista de `modulos[]` |
| 5 | Diferenciais | Indicadores verificáveis, 4 diferenciais, tela do DRE no celular (T5); depoimentos só com autorização escrita | some sem dados |
| 6 | Planos (fundo `#F5F5F7`) | Cards de plano (A.3), destaque por borda escura, não por cor | some sem plano publicado |
| 7 | CTA final | "Teste a Mooduo com a sua empresa." + botões | sem teste ativo, vira "Fale com a Mooduo." |
| 8 | Rodapé | Ver A.0 | colunas somem sem dados |

**Textos principais [Design v2, aguardando aprovação]**

- Rótulo do hero: *Sistema de gestão para empresas brasileiras*
- Título: **Gestão completa, do caixa ao contábil.**
- Subtítulo: *Vendas, estoque, fiscal e financeiro em um só sistema, com apps para o seu ramo.*
- Nota do hero: *Três passos: empresa, apps e acesso. O acesso chega no seu e-mail.*
- Proposta: **Um sistema só, organizado como a sua empresa.** / *Para quem precisa vender, emitir nota e fechar o mês no mesmo lugar. Cada ramo liga os apps que usa, e todos compartilham o mesmo cadastro.*
- Pilares: **01 Apps por ramo** · **02 Fiscal brasileiro** (NF-e e NFC-e, NCM, CEST e tributação no cadastro) · **03 Do caixa ao contábil**
- Soluções: **Telas pensadas para cada ramo.** / *Comece pelo app do seu negócio. Vendas, fiscal e financeiro já vêm junto.*
- Diferenciais: **Feito para a rotina brasileira.** / *O que a Mooduo já entrega hoje, sem promessa para depois.*
- CTA final: **Teste a Mooduo com a sua empresa.** / *Em três passos você cria a sua base e recebe o acesso por e-mail. São 3 dias para usar com os seus dados.*
- Módulos "Em todos os ramos": Vendas (pedidos, entregas e devoluções) · Compras (pedidos, recebimentos e notas de entrada) · Catálogo e estoque (produtos com NCM, CEST e tributação) · Clientes (cadastro único) · Financeiro (faturas, extrato e conciliação) · Fiscal (NF-e e NFC-e, eventos e rejeições) · Frete (cotação e controle de frete) · Site (o site da sua empresa, sem código).

**Ações e botões**

| Botão | Destino | Regra |
|---|---|---|
| Testar grátis por 3 dias | `/teste` | O número de dias vem de `teste.dias`. Com `teste.ativo = false`, o botão principal vira **Fale com a Mooduo** |
| Fale com a Mooduo | WhatsApp (`wa.me/<número>` com texto pronto) ou `/contato` | Ordem de `cta_principal.ordem` |
| Ver a demonstração → | `demo.url` | Some se `demo.url` estiver vazio ou for igual a `teste.url` |
| Entrar | `/entrar` | Some se `demo.mostrar_entrar = false` |
| Card de ramo | `/ramos/<ramo>` (se A.2 for aprovada) ou âncora do teste com o ramo pré-escolhido | |
| Card de plano | `/teste?plano=<codigo>` ou "Falar sobre este plano" (WhatsApp) | Conforme `cta_url` da versão do plano |

**Estados**

- **Carregando:** não se aplica (HTML pronto, servido do cache). Imagens com largura e altura fixas para não pular.
- **Sem dados (base vazia):** fica só marca, hero, proposta, soluções sem tela e "© ano Mooduo" (estado `estado-sem-dados.html` do protótipo).
- **Erro da origem:** o Cloudflare serve a cópia anterior por até 24 h (`stale-if-error`).

**Celular (390px)**

- Grade de 1 coluna; margem lateral 20px; h1 40px, h2 30px, corpo 16px.
- Topo: marca + botão "Menu"; a gaveta tem **Testar grátis por 3 dias** e "Entrar no sistema →".
- Botões do hero empilhados, largura total, alvo de toque ≥ 44px.
- Telas do sistema em versão de celular (prints de 390px), nunca o print do computador reduzido.
- Sem rolagem horizontal.

**Wireframe: Home no computador (1440px)**

```text
┌──────────────────────────────────────────────────────────────────────────────────────┐
│ [■□] Mooduo      Soluções   Planos   Contato              Entrar  [Testar grátis 3d] │
├──────────────────────────────────────────────────────────────────────────────────────┤
│                                                                                      │
│  SISTEMA DE GESTÃO PARA EMPRESAS BRASILEIRAS        ┌──────────────────────────────┐ │
│                                                     │ ┌──────────────────────────┐ │ │
│  Gestão completa,                                   │ │  Tela T1 (sistema)       │ │ │
│  do caixa ao contábil.                              │ │  grade de apps / lista   │ │ │
│                                                     │ │                          │ │ │
│  Vendas, estoque, fiscal e financeiro em um só      │ └──────────────────────────┘ │ │
│  sistema, com apps para o seu ramo.                 └──────────────────────────────┘ │
│                                                                                      │
│  [Testar grátis por 3 dias]  (Fale com a Mooduo)   Ver a demonstração →              │
│  Três passos: empresa, apps e acesso. O acesso chega no seu e-mail.                  │
├──────────────────────────────────────────────────────────────────────────────────────┤
│  Um sistema só, organizado como a sua empresa.                                       │
│  01 Apps por ramo        02 Fiscal brasileiro        03 Do caixa ao contábil         │
├──────────────────────────────────────────────────────────────────────────────────────┤
│  Telas pensadas para cada ramo.                                     (fundo #F5F5F7)  │
│  ┌──────────────────┐  ┌──────────────────┐  ┌──────────────────┐                    │
│  │ [tela T2]        │  │ [tela T3]        │  │ [tela T4]        │                    │
│  │ Restaurante      │  │ Serviços         │  │ Varejo e roupas  │                    │
│  │ Mapa do salão... │  │ Agenda e O.S...  │  │ Caixa, grade...  │                    │
│  └──────────────────┘  └──────────────────┘  └──────────────────┘                    │
│  Também para: pet shop · oficina · refrigeração · salão · barbearia                  │
│  Em todos os ramos: ◇Vendas ◇Compras ◇Catálogo ◇Clientes ◇Financeiro ◇Fiscal ◇Frete  │
├──────────────────────────────────────────────────────────────────────────────────────┤
│  Planos                                                                              │
│  ┌──────────────┐  ┏━━━━━━━━━━━━━━┓  ┌──────────────┐                                │
│  │ [Plano 1]    │  ┃ [Plano 2]    ┃  │ [Plano 3]    │                                │
│  │ [preço a     │  ┃ [preço a     ┃  │ [preço a     │                                │
│  │  definir]    │  ┃  definir]    ┃  │  definir]    │                                │
│  │ ✓ item       │  ┃ ✓ item       ┃  │ ✓ item       │                                │
│  │ [Começar]    │  ┃ [Começar]    ┃  │ [Começar]    │                                │
│  └──────────────┘  ┗━━━━━━━━━━━━━━┛  └──────────────┘                                │
├──────────────────────────────────────────────────────────────────────────────────────┤
│  [■□] Teste a Mooduo com a sua empresa.   [Testar grátis 3 dias] (WhatsApp) Demo →   │
├──────────────────────────────────────────────────────────────────────────────────────┤
│  Mooduo · slogan │ Contato │ Links │ Encarregado de dados │ Redes                    │
│  © 2026 <razão social> · CNPJ <cnpj>                                                 │
└──────────────────────────────────────────────────────────────────────────────────────┘
```

**Wireframe: Home no celular (390px)**

```text
┌──────────────────────────────┐   ┌──────────────────────────────┐
│ [■□] Mooduo          [Menu]  │   │ [■□] Mooduo          [✕]     │
├──────────────────────────────┤   ├──────────────────────────────┤
│ SISTEMA DE GESTÃO PARA       │   │ Soluções                     │
│ EMPRESAS BRASILEIRAS         │   │ Planos                       │
│                              │   │ Contato                      │
│ Gestão completa,             │   │                              │
│ do caixa ao contábil.        │   │ [Testar grátis por 3 dias]   │
│                              │   │ Entrar no sistema →          │
│ Vendas, estoque, fiscal e    │   └──────────────────────────────┘
│ financeiro em um só sistema. │          (gaveta aberta)
│                                                                 │
│ [Testar grátis por 3 dias]                                      │
│ (Fale com a Mooduo)                                             │
│ Ver a demonstração →                                            │
│ ┌──────────────────────────┐                                    │
│ │ tela T1 (versão celular) │                                    │
│ └──────────────────────────┘                                    │
│ ...seções em 1 coluna...                                        │
└──────────────────────────────                                   ┘
```

### A.2 Página do ramo (`/ramos/<ramo>`) [Proposta, a confirmar] (AC-28)

O Design fez o site como **uma página só**. Para SEO ("sistema para pet shop", "sistema para oficina"), proponho uma página por ramo visível, gerada do mesmo snapshot.

- **Objetivo:** mostrar ao dono de um ramo que a Mooduo tem as telas dele.
- **Seções:** hero do ramo (rótulo comercial de `inst_ramo`, ex.: "Pet shop"; título "A Mooduo para pet shop"); as 3 linhas "já vem com" (de `inst_ramo.linhas`); grade dos **apps do ramo** (de `segmentos.modulos_da_atividade()` + `BASE`, com o ícone real do app e o resumo do manifesto); 2 ou 3 telas do ramo (empresa TESTE); planos que incluem o ramo; CTA "Testar grátis por 3 dias" com o ramo pré-selecionado (`/teste?ramo=<codigo>`).
- **Campos/opções:** nenhum formulário.
- **Estados:** ramo marcado como invisível ou inexistente → 404 do site.
- **Celular:** 1 coluna; grade de apps em 2 colunas de ícones.
- **SEO:** `<title>Sistema para <ramo> | Mooduo</title>`, descrição própria, canônica própria, entrada no `sitemap.xml`.

### A.3 Planos e preços (`/planos` e seção `#planos`)

**Objetivo:** mostrar os planos publicados, o que cada um inclui e levar ao teste ou à assinatura.

**Imagens do Design (2)**

<div class="figs">
<figure class="fig d"><img src="imagens/site-planos-1440.png" alt="Planos (seção da Home), preços como [preço a definir]"><figcaption><b>Planos (seção da Home), preços como [preço a definir]</b> · Computador (1440 px)<br><i>Proposta do Design (site v2), aguarda aprovação do Italo.</i><br><span class="orig">Origem: /workspace/mooduo-visual/site-institucional/png/site-1440-secao-planos.png · cópia: imagens/site-planos-1440.png</span></figcaption></figure>
<figure class="fig m"><img src="imagens/site-planos-390.png" alt="Planos (seção da Home)"><figcaption><b>Planos (seção da Home)</b> · Celular (390 px)<br><i>Proposta do Design (site v2), aguarda aprovação do Italo.</i> Recorte do topo; a tela inteira está no arquivo.<br><span class="orig">Origem: /workspace/mooduo-visual/site-institucional/png/site-390-secao-planos.png · cópia: imagens/site-planos-390.png</span></figcaption></figure>
</div>


**Seções e componentes**

- Título: **Planos** / subtítulo *[texto a definir pelo Italo]*.
- Alternador **Mensal | Anual** (segmento com canto de 4px). Aparece só se algum plano tiver preço anual. O preço anual é **um preço próprio**, não um "desconto %" **[Registrado: orientação do Integrações e parecer do Contador]**.
- Filtro opcional **"Seu ramo"** (chips), que destaca os módulos do ramo em cada plano **[Proposta, a confirmar]** (o preço não muda por ramo; ver AC-07).
- **Cards de plano** (raio 8px, borda 1px `#E1E1E6`; o destacado tem borda `#1D1D1F` e um selo em pílula, ex.: "Mais escolhido"):
    - nome (`plano_plano.nome`), resumo;
    - preço em reais com `tabular-nums` e periodicidade ("/mês"); sem preço publicado aparece **[preço a definir]** e o card não vai ao ar (a publicação bloqueia);
    - limites com rótulo (`plano_limite.rotulo_site`: usuários, empresas, PDVs, notas por mês, armazenamento);
    - módulos incluídos (`plano_item` tipo `modulo`) com ✓; add-ons pagos à parte com o valor;
    - dias de teste (`trial_dias`), se houver;
    - botão (`cta_rotulo`, ex.: "Começar teste" ou "Falar sobre este plano").
- **Tabela comparativa** abaixo dos cards (linhas = módulos e limites; colunas = planos) **[Proposta, a confirmar]**.
- **Perguntas frequentes** curtas: como funciona o teste, como cancelar, forma de pagamento, nota fiscal (NFS-e da Mooduo), fidelidade. Textos **[a definir]**.
- Nota legal: *"Valores em reais. A Mooduo é optante pelo Simples Nacional."* **[Proposta, a confirmar com o Contador]**.

**Ações:** "Começar teste" → `/teste?plano=<codigo>`; "Assinar" → `cloud.mooduo.com.br/conta/assinar?plano=<codigo>&periodo=<mensal|anual>` (fase de cobrança; antes disso, WhatsApp); "Falar sobre este plano" → WhatsApp com o nome do plano no texto.

**Estados:** nenhum plano publicado → a seção e o item "Planos" do menu somem; `/planos` mostra "Fale com a Mooduo para conhecer os planos." com os botões de contato.

**Celular:** cards empilhados, o destacado primeiro; a tabela comparativa vira um acordeão por plano.

**Wireframe: Planos**

```text
┌──────────────────────────────────────────────────────────────────────────────────────┐
│  Planos                                                   [ Mensal | Anual ]         │
│  Seu ramo: (Restaurante) (Varejo) (Pet shop) (Oficina) (Salão) (Outro)               │
│                                                                                      │
│  ┌──────────────────────┐  ┏━━━━━━━━━━━━━━━━━━━━━━┓  ┌──────────────────────┐        │
│  │ [Plano 1]            │  ┃ [Plano 2] (Mais esc.)┃  │ [Plano 3]            │        │
│  │ resumo do plano      │  ┃ resumo do plano      ┃  │ resumo do plano      │        │
│  │ R$ [preço a definir] │  ┃ R$ [preço a definir] ┃  │ R$ [preço a definir] │        │
│  │ /mês                 │  ┃ /mês                 ┃  │ /mês                 │        │
│  │ 3 usuários · 1 emp.  │  ┃ [limites]            ┃  │ [limites]            │        │
│  │ ✓ Vendas  ✓ Fiscal   │  ┃ ✓ ...                ┃  │ ✓ ...                │        │
│  │ ✓ Financeiro         │  ┃                      ┃  │                      │        │
│  │ 3 dias grátis        │  ┃ 3 dias grátis        ┃  │                      │        │
│  │ [Começar teste]      │  ┃ [Começar teste]      ┃  │ (Falar sobre o plano)│        │
│  └──────────────────────┘  ┗━━━━━━━━━━━━━━━━━━━━━━┛  └──────────────────────┘        │
│                                                                                      │
│  Comparar          │ Plano 1 │ Plano 2 │ Plano 3 │                                   │
│  Usuários          │   [n]   │   [n]   │   [n]   │                                   │
│  PDV (caixas)      │   [n]   │   [n]   │   [n]   │                                   │
│  Fiscal NF-e/NFC-e │    ✓    │    ✓    │    ✓    │                                   │
│  Perguntas frequentes  ▸ Como funciona o teste?  ▸ Como cancelo?  ▸ Recebo nota?     │
└──────────────────────────────────────────────────────────────────────────────────────┘
```
(os limites e os valores do wireframe são marcadores; não há números decididos)

### A.4 Contato (`/contato`)

**Objetivo:** captar o lead com consentimento registrado e cair na base central (CRM), visível no console (Vendas).

**Campos**

| Campo | Tipo | Regra |
|---|---|---|
| Nome* | texto | 2 a 120 caracteres |
| E-mail* | e-mail | validação de formato |
| WhatsApp* | telefone com máscara `(00) 00000-0000` | 10 ou 11 dígitos |
| Empresa | texto | opcional |
| Ramo | lista (ramos visíveis) | opcional; vai para `crm_lead.ramo` |
| Plano de interesse | lista (planos publicados) | opcional; preenchido por `?plano=` |
| Mensagem | texto longo | até 2.000 caracteres |
| Consentimento* | caixa de seleção | *"Concordo que a Mooduo use estes dados para falar comigo sobre a Mooduo. Ver a [Política de privacidade]."* (texto a confirmar) |
| (oculto) honeypot, carimbo de tempo, origem | | anti-robô |

**Ações:** **Enviar** (desabilitado até o consentimento). Abaixo: "Prefere conversar agora? Falar pelo WhatsApp".

**Comportamento:** grava `crm_lead` (origem `site`) e `crm_lead_consentimento` (finalidade, versão do texto vigente, data/hora, IP, navegador) **antes** de enfileirar os e-mails (aviso interno + confirmação ao contato). Falha de e-mail não perde o lead. O e-mail real só liga quando o relay de e-mail existir; até lá o lead aparece só no console e na base central.

**Estados:** enviando ("Enviando…", botão desabilitado); sucesso (*"Recebemos sua mensagem. Respondemos em até [prazo a definir] em horário comercial."*); erro de campo (mensagem junto do campo, `aria-invalid`); limite atingido (*"Muitas tentativas. Tente de novo em alguns minutos ou fale pelo WhatsApp."*); base fora do ar (*"Não conseguimos enviar agora. Fale pelo WhatsApp ou e-mail."*, com os contatos do snapshot).

**Celular:** um campo por linha, rótulo acima, teclado certo (`inputmode="email"`, `inputmode="tel"`), botão de largura total.

### A.5 Teste grátis (`/teste`) [Design, aguardando aprovação; backend a confirmar]

**Objetivo:** o cliente cria a própria base em 3 passos e recebe o acesso por e-mail, com **3 dias** de uso (pedido do Italo, 07/12/2026 16:20).

**Imagens do Design (13)**

<div class="figs">
<figure class="fig w"><img src="imagens/teste-00-folha-resumo-fluxo.png" alt="Teste grátis, resumo do fluxo inteiro"><figcaption><b>Teste grátis, resumo do fluxo inteiro</b> · Folha-resumo<br><i>Proposta do Design (teste grátis de 3 dias), aguarda aprovação do Italo.</i><br><span class="orig">Origem: /workspace/mooduo-visual/site-institucional/png/teste/00-folha-resumo-fluxo.png · cópia: imagens/teste-00-folha-resumo-fluxo.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/teste-02-passo1-cnpj-1440.png" alt="Teste, passo 1: CNPJ"><figcaption><b>Teste, passo 1: CNPJ</b> · Computador (1440 px)<br><i>Proposta do Design (teste grátis de 3 dias), aguarda aprovação do Italo.</i><br><span class="orig">Origem: /workspace/mooduo-visual/site-institucional/png/teste/1440/02-passo1-cnpj.png · cópia: imagens/teste-02-passo1-cnpj-1440.png</span></figcaption></figure>
<figure class="fig m"><img src="imagens/teste-02-passo1-cnpj-390.png" alt="Teste, passo 1: CNPJ"><figcaption><b>Teste, passo 1: CNPJ</b> · Celular (390 px)<br><i>Proposta do Design (teste grátis de 3 dias), aguarda aprovação do Italo.</i><br><span class="orig">Origem: /workspace/mooduo-visual/site-institucional/png/teste/390/02-passo1-cnpj.png · cópia: imagens/teste-02-passo1-cnpj-390.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/teste-03-passo1-consultando-1440.png" alt="Teste, passo 1: consultando o CNPJ (carregando)"><figcaption><b>Teste, passo 1: consultando o CNPJ (carregando)</b> · Computador (1440 px)<br><i>Proposta do Design (teste grátis de 3 dias), aguarda aprovação do Italo.</i><br><span class="orig">Origem: /workspace/mooduo-visual/site-institucional/png/teste/1440/03-passo1-consultando.png · cópia: imagens/teste-03-passo1-consultando-1440.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/teste-04-passo1-preenchido-1440.png" alt="Teste, passo 1: dados preenchidos pela consulta"><figcaption><b>Teste, passo 1: dados preenchidos pela consulta</b> · Computador (1440 px)<br><i>Proposta do Design (teste grátis de 3 dias), aguarda aprovação do Italo.</i><br><span class="orig">Origem: /workspace/mooduo-visual/site-institucional/png/teste/1440/04-passo1-preenchido.png · cópia: imagens/teste-04-passo1-preenchido-1440.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/teste-05-passo1-cnpj-invalido-1440.png" alt="Teste, passo 1: CNPJ inválido (erro)"><figcaption><b>Teste, passo 1: CNPJ inválido (erro)</b> · Computador (1440 px)<br><i>Proposta do Design (teste grátis de 3 dias), aguarda aprovação do Italo.</i><br><span class="orig">Origem: /workspace/mooduo-visual/site-institucional/png/teste/1440/05-passo1-cnpj-invalido.png · cópia: imagens/teste-05-passo1-cnpj-invalido-1440.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/teste-06-passo1-cnpj-ja-tem-conta-1440.png" alt="Teste, passo 1: CNPJ que já tem conta"><figcaption><b>Teste, passo 1: CNPJ que já tem conta</b> · Computador (1440 px)<br><i>Proposta do Design (teste grátis de 3 dias), aguarda aprovação do Italo.</i><br><span class="orig">Origem: /workspace/mooduo-visual/site-institucional/png/teste/1440/06-passo1-cnpj-ja-tem-conta.png · cópia: imagens/teste-06-passo1-cnpj-ja-tem-conta-1440.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/teste-07-passo1-consulta-indisponivel-1440.png" alt="Teste, passo 1: consulta indisponível (preenche à mão)"><figcaption><b>Teste, passo 1: consulta indisponível (preenche à mão)</b> · Computador (1440 px)<br><i>Proposta do Design (teste grátis de 3 dias), aguarda aprovação do Italo.</i><br><span class="orig">Origem: /workspace/mooduo-visual/site-institucional/png/teste/1440/07-passo1-consulta-indisponivel.png · cópia: imagens/teste-07-passo1-consulta-indisponivel-1440.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/teste-08-passo2-apps-1440.png" alt="Teste, passo 2: ramo e apps"><figcaption><b>Teste, passo 2: ramo e apps</b> · Computador (1440 px)<br><i>Proposta do Design (teste grátis de 3 dias), aguarda aprovação do Italo.</i><br><span class="orig">Origem: /workspace/mooduo-visual/site-institucional/png/teste/1440/08-passo2-apps.png · cópia: imagens/teste-08-passo2-apps-1440.png</span></figcaption></figure>
<figure class="fig m"><img src="imagens/teste-08-passo2-apps-390.png" alt="Teste, passo 2: ramo e apps"><figcaption><b>Teste, passo 2: ramo e apps</b> · Celular (390 px)<br><i>Proposta do Design (teste grátis de 3 dias), aguarda aprovação do Italo.</i> Recorte do topo; a tela inteira está no arquivo.<br><span class="orig">Origem: /workspace/mooduo-visual/site-institucional/png/teste/390/08-passo2-apps.png · cópia: imagens/teste-08-passo2-apps-390.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/teste-09-passo3-acesso-1440.png" alt="Teste, passo 3: acesso e consentimento"><figcaption><b>Teste, passo 3: acesso e consentimento</b> · Computador (1440 px)<br><i>Proposta do Design (teste grátis de 3 dias), aguarda aprovação do Italo.</i><br><span class="orig">Origem: /workspace/mooduo-visual/site-institucional/png/teste/1440/09-passo3-acesso.png · cópia: imagens/teste-09-passo3-acesso-1440.png</span></figcaption></figure>
<figure class="fig m"><img src="imagens/teste-09-passo3-acesso-390.png" alt="Teste, passo 3: acesso e consentimento"><figcaption><b>Teste, passo 3: acesso e consentimento</b> · Celular (390 px)<br><i>Proposta do Design (teste grátis de 3 dias), aguarda aprovação do Italo.</i> Recorte do topo; a tela inteira está no arquivo.<br><span class="orig">Origem: /workspace/mooduo-visual/site-institucional/png/teste/390/09-passo3-acesso.png · cópia: imagens/teste-09-passo3-acesso-390.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/teste-10-passo3-endereco-em-uso-1440.png" alt="Teste, passo 3: endereço já em uso (erro)"><figcaption><b>Teste, passo 3: endereço já em uso (erro)</b> · Computador (1440 px)<br><i>Proposta do Design (teste grátis de 3 dias), aguarda aprovação do Italo.</i><br><span class="orig">Origem: /workspace/mooduo-visual/site-institucional/png/teste/1440/10-passo3-endereco-em-uso.png · cópia: imagens/teste-10-passo3-endereco-em-uso-1440.png</span></figcaption></figure>
</div>


**Layout:** página própria, sem pop-up. Topo enxuto (marca + "Já tem conta? Entrar"). À esquerda, resumo fixo: "Teste a Mooduo por 3 dias" e o que vem depois (confirmar no e-mail, criar senha, usar). À direita, o formulário. Progresso em 3 réguas: **1 Empresa · 2 Apps · 3 Acesso** (`aria-current="step"`, ✓ nos feitos, texto oculto "Passo N de 3").

**Passo 1, Empresa**

| Campo | Regra |
|---|---|
| CNPJ* | máscara `00.000.000/0000-00`; dígitos verificadores conferidos no navegador e no servidor |
| Razão social*, nome fantasia, cidade, UF, CNAE principal | preenchidos pela consulta pública do CNPJ e **editáveis**; nota: *"Os dados da empresa vêm da consulta pública do CNPJ. Confira antes de continuar."* |

Estados do passo 1: **consultando** (roda no campo, esqueletos nos campos); **inválido** (*"CNPJ inválido. Confira os 14 números."*); **já tem conta ou teste** (aviso com "Entrar →" e "fale com a Mooduo", sem mostrar o endereço da base existente); **consulta indisponível** (*"Não conseguimos consultar o CNPJ agora. Preencha os dados abaixo para continuar."*, campos manuais).

**Passo 2, Apps**

- Chips de ramo (de `ramos[]`); o ramo vem pré-selecionado pelo CNAE (mapa CNAE → ramo: AC-06).
- Grade de apps com os **ícones reais** do sistema: ligado = ícone colorido com ✓ e "sugerido"; desligado = contorno cinza com "+". Um clique liga ou desliga. Contador "N apps ligados". Trocar de ramo reaplica as sugestões.
- Linha fixa: *"Sempre incluídos: Catálogo, Clientes e Configurações."*

**Passo 3, Acesso**

| Campo | Regra |
|---|---|
| Seu nome* | texto |
| E-mail* | vira o login do administrador da base |
| WhatsApp* | máscara |
| Endereço da base* | `‹nome›.mooduo.com.br`, sugerido pelo nome fantasia; só minúsculas, números e hífen (`^[a-z0-9]([a-z0-9-]{0,30}[a-z0-9])?$`); recusa nomes reservados (`www, cloud, interno, demo, teste, api, sync, envio, mail, ssh-cloud, status, admin, app, erp, site, sites, s, static, cdn, mooduo, bounce`); checagem ao vivo "✓ Disponível" ou "Em uso" com 3 sugestões |
| Aceite* | *"Li e aceito os [Termos de uso] e a [Política de privacidade]."* |

Aviso: *"Usamos estes dados para criar o seu teste e falar com você sobre ele."* Botão **Criar meu teste** (desabilitado até o aceite).

**Confira seu e-mail (`/teste/confira-seu-email`):** e-mail mascarado (`a*******e@e******.com.br`), "Reenviar em 0:45" (contagem de `teste.reenviar_apos_segundos`), "Trocar e-mail" (volta ao passo 3), dica do spam, endereço da base e "3 dias, até dd/mm/aaaa".

**Celular:** o resumo da esquerda some; os botões **Continuar** / **Voltar** ficam presos no rodapé da tela; um campo por linha.

**Wireframe: teste, passo 2 (computador)**

```text
┌──────────────────────────────────────────────────────────────────────────────────────┐
│ [■□] Mooduo                                                  Já tem conta? Entrar    │
├────────────────────────────┬─────────────────────────────────────────────────────────┤
│ Teste a Mooduo por 3 dias  │  ✓ 1 Empresa ─────  ● 2 Apps ─────  ○ 3 Acesso          │
│                            │                                                         │
│ Depois deste passo:        │  Qual é o seu ramo?                                     │
│ 1. confirme no e-mail      │  (Restaurante) (Varejo) (Loja de roupas) (Salão)        │
│ 2. crie a sua senha        │  (Barbearia) [Pet shop✓] (Oficina) (Refriger.) (Outro)  │
│ 3. use com os seus dados   │                                                         │
│                            │  ┌─────┐ ┌─────┐ ┌─────┐ ┌─────┐ ┌─────┐ ┌─────┐        │
│                            │  │ ✓Pt │ │ ✓▣  │ │ ✓▤  │ │ ✓$  │ │ ✓▦  │ │ +◇  │        │
│                            │  │ Pet │ │ PDV │ │Estoq│ │Finan│ │Fisc.│ │Compr│        │
│                            │  │sug. │ │sug. │ │sug. │ │sug. │ │sug. │ │     │        │
│                            │  └─────┘ └─────┘ └─────┘ └─────┘ └─────┘ └─────┘        │
│                            │  5 apps ligados                                         │
│                            │  Sempre incluídos: Catálogo, Clientes e Configurações.  │
│                            │                                                         │
│                            │  (Voltar)                                   [Continuar] │
└────────────────────────────┴─────────────────────────────────────────────────────────┘
```

**Wireframe: teste, passo 3 (celular 390px)**

```text
┌──────────────────────────────┐
│ [■□] Mooduo   Já tem conta?  │
│ ✓1 ── ✓2 ── ●3 Acesso        │
│ Passo 3 de 3                 │
│ Seu nome*                    │
│ [__________________________] │
│ E-mail*                      │
│ [__________________________] │
│ WhatsApp*                    │
│ [(00) 00000-0000___________] │
│ Endereço da base*            │
│ [teste-pet____].mooduo.com.br│
│ ✓ Disponível                 │
│ ☐ Li e aceito os Termos de   │
│   uso e a Política de priv.  │
│ Usamos estes dados para      │
│ criar o seu teste...         │
├──────────────────────────────┤
│ (Voltar)   [Criar meu teste] │  ← presos no rodapé
└──────────────────────────────┘
```

### A.6 Entrar (`/entrar`)

**Objetivo:** levar cada pessoa ao login certo sem revelar quem tem conta.

**Imagens do Design (3)**

<div class="figs">
<figure class="fig d"><img src="imagens/teste-19-entrar-1440.png" alt="Entrar (achar a base pelo e-mail)"><figcaption><b>Entrar (achar a base pelo e-mail)</b> · Computador (1440 px)<br><i>Proposta do Design (teste grátis de 3 dias), aguarda aprovação do Italo.</i><br><span class="orig">Origem: /workspace/mooduo-visual/site-institucional/png/teste/1440/19-entrar.png · cópia: imagens/teste-19-entrar-1440.png</span></figcaption></figure>
<figure class="fig m"><img src="imagens/teste-19-entrar-390.png" alt="Entrar"><figcaption><b>Entrar</b> · Celular (390 px)<br><i>Proposta do Design (teste grátis de 3 dias), aguarda aprovação do Italo.</i><br><span class="orig">Origem: /workspace/mooduo-visual/site-institucional/png/teste/390/19-entrar.png · cópia: imagens/teste-19-entrar-390.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/teste-20-entrar-email-enviado-1440.png" alt="Entrar: e-mail enviado"><figcaption><b>Entrar: e-mail enviado</b> · Computador (1440 px)<br><i>Proposta do Design (teste grátis de 3 dias), aguarda aprovação do Italo.</i><br><span class="orig">Origem: /workspace/mooduo-visual/site-institucional/png/teste/1440/20-entrar-email-enviado.png · cópia: imagens/teste-20-entrar-email-enviado-1440.png</span></figcaption></figure>
</div>


- Um campo só: **"Endereço ou e-mail"**.
- Se a pessoa digita um endereço, aparece o sufixo `.mooduo.com.br` e a frase *"Você vai para teste-restaurante.mooduo.com.br"*. **Continuar** redireciona para `https://‹cliente›.mooduo.com.br/login`.
- Se digita um e-mail, a resposta é sempre neutra: *"Se ‹e-mail› tiver acesso a alguma empresa na Mooduo, enviamos o link de entrada de cada uma."* (a mesma pessoa pode estar em mais de uma base). Limite de envios por e-mail e por IP.
- Dois links fixos abaixo **[Proposta, a confirmar]**: **"Área do cliente (assinatura e cobrança)"** → `cloud.mooduo.com.br/conta/entrar`; **"Equipe Mooduo"** → console.
- Enquanto só existir `app.mooduo.com.br` (antes das bases por cliente), o botão leva direto a `https://app.mooduo.com.br/login` (AC-04).
- Rodapé: *"Ainda não usa a Mooduo? Testar grátis por 3 dias"*.
- Estados: endereço inexistente → *"Não encontramos esse endereço. Confira ou entre com o seu e-mail."*; enviando; limite atingido.
- Celular: cartão de largura total, botão de largura total.

### A.7 Política de privacidade (`/privacidade`) e Termos de uso (`/termos`)

- **Objetivo:** cumprir a LGPD (art. 9º, transparência; art. 41, §1º, encarregado publicado) e registrar a versão aceita pelo lead e pelo teste.
- **Conteúdo:** texto da versão vigente de `inst_documento` (formatação restrita: títulos, parágrafos, listas, links; sem HTML livre), "Versão N, vigente desde dd/mm/aaaa", índice lateral no computador, bloco **Encarregado de dados** (nome, e-mail, canal) e **Controlador** (razão social, CNPJ, cidade/UF).
- **Conteúdo mínimo a pedir ao redator (lista, não o texto):** controlador; finalidades (contato comercial, demonstração, teste, prestação do serviço); base legal; retenção do lead (proposta: 12 meses ou até o pedido de exclusão; AC-18); compartilhamento (provedor de e-mail, Cloudflare como operador, transferência internacional pelo TLS); direitos do titular e canal; logs de acesso; cookies (só os essenciais).
- **Estados:** sem documento vigente → a publicação do site é bloqueada (não existe "página vazia" em produção).
- **Celular:** índice vira um "Nesta página ▾" no topo.

### A.8 Páginas de sistema

- **404:** *"Página não encontrada."* + links para Home, Planos e Contato.
- **Erro / manutenção:** página estática no mesmo visual, servida pelo proxy, que recarrega sozinha a cada 10 s (mesmo padrão do `deploy/erro/502.html` do ERP).

### A.9 E-mails e telas da base ligados ao teste

| Peça | Onde vive | Texto principal |
|---|---|---|
| E-mail de validação | caixa de entrada | Assunto *"Confirme seu e-mail para acessar o teste da Mooduo"*; botão **Confirmar e acessar**; endereço da base; *"Termina em dd/mm/aaaa, hh:mm"*; *"Este link vale até dd/mm/aaaa, hh:mm"*; *"Não pediu este teste? Ignore este e-mail. Sem a confirmação, o acesso não é liberado."* |
| E-mail do último dia | caixa de entrada | Assunto *"Seu teste da Mooduo termina hoje"*; botão **Contratar a Mooduo**; link "Falar com a Mooduo"; *"os dados ficam guardados por [N] dias depois do fim do teste"* |
| Criar senha (primeiro acesso) | `‹cliente›.mooduo.com.br/primeiro-acesso` | Marca + nome da empresa; "Crie sua senha"; e-mail só leitura; senha e confirmação com "Mostrar"; regras "Pelo menos 8 caracteres" e "As duas senhas são iguais"; **Criar senha e entrar** |
| Link expirado | `‹cliente›.mooduo.com.br` | *"Este link expirou. Os links de acesso valem 24 horas. Mandamos um novo para ‹e-mail mascarado›."* **Enviar novo link** |
| Faixa do teste no ERP | todas as telas da base em teste | Linha de 40px abaixo da barra: **"Teste: faltam 2 dias"** · termina em dd/mm/aaaa, hh:mm · "Falar com a Mooduo" · **Contratar**; no último dia em âmbar `#8A5300`; não fecha; `role="status"`. **[Protegido]**: exige bloco no `base.html` e CSS global (AC-21) |
| Teste encerrado | `‹cliente›.mooduo.com.br` | *"Seu teste terminou."* período, *"Dados guardados até [data]"*, **Contratar a Mooduo**, **Falar com a Mooduo**, "Quer apagar os dados antes? Pedir exclusão" |

**Imagens do Design (9)**

<div class="figs">
<figure class="fig d"><img src="imagens/teste-11-confira-seu-email-1440.png" alt="&quot;Confira seu e-mail&quot;"><figcaption><b>&quot;Confira seu e-mail&quot;</b> · Computador (1440 px)<br><i>Proposta do Design (teste grátis de 3 dias), aguarda aprovação do Italo.</i><br><span class="orig">Origem: /workspace/mooduo-visual/site-institucional/png/teste/1440/11-confira-seu-email.png · cópia: imagens/teste-11-confira-seu-email-1440.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/teste-12-email-validacao-1440.png" alt="E-mail de validação"><figcaption><b>E-mail de validação</b> · Computador (1440 px)<br><i>Proposta do Design (teste grátis de 3 dias), aguarda aprovação do Italo.</i><br><span class="orig">Origem: /workspace/mooduo-visual/site-institucional/png/teste/1440/12-email-validacao.png · cópia: imagens/teste-12-email-validacao-1440.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/teste-13-primeiro-acesso-criar-senha-1440.png" alt="Primeiro acesso: criar a senha"><figcaption><b>Primeiro acesso: criar a senha</b> · Computador (1440 px)<br><i>Proposta do Design (teste grátis de 3 dias), aguarda aprovação do Italo.</i><br><span class="orig">Origem: /workspace/mooduo-visual/site-institucional/png/teste/1440/13-primeiro-acesso-criar-senha.png · cópia: imagens/teste-13-primeiro-acesso-criar-senha-1440.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/teste-14-link-expirado-1440.png" alt="Link expirado"><figcaption><b>Link expirado</b> · Computador (1440 px)<br><i>Proposta do Design (teste grátis de 3 dias), aguarda aprovação do Italo.</i><br><span class="orig">Origem: /workspace/mooduo-visual/site-institucional/png/teste/1440/14-link-expirado.png · cópia: imagens/teste-14-link-expirado-1440.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/teste-15-erp-faixa-teste-1440.png" alt="ERP com a faixa &quot;Teste: faltam N dias&quot;"><figcaption><b>ERP com a faixa &quot;Teste: faltam N dias&quot;</b> · Computador (1440 px)<br><i>Proposta do Design, aguarda aprovação; mexe em arquivo protegido (AC-21).</i><br><span class="orig">Origem: /workspace/mooduo-visual/site-institucional/png/teste/1440/15-erp-faixa-teste.png · cópia: imagens/teste-15-erp-faixa-teste-1440.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/teste-16-erp-faixa-ultimo-dia-1440.png" alt="ERP com a faixa do último dia"><figcaption><b>ERP com a faixa do último dia</b> · Computador (1440 px)<br><i>Proposta do Design, aguarda aprovação; mexe em arquivo protegido (AC-21).</i><br><span class="orig">Origem: /workspace/mooduo-visual/site-institucional/png/teste/1440/16-erp-faixa-ultimo-dia.png · cópia: imagens/teste-16-erp-faixa-ultimo-dia-1440.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/teste-17-email-ultimo-dia-1440.png" alt="E-mail &quot;Seu teste termina hoje&quot;"><figcaption><b>E-mail &quot;Seu teste termina hoje&quot;</b> · Computador (1440 px)<br><i>Proposta do Design (teste grátis de 3 dias), aguarda aprovação do Italo.</i><br><span class="orig">Origem: /workspace/mooduo-visual/site-institucional/png/teste/1440/17-email-ultimo-dia.png · cópia: imagens/teste-17-email-ultimo-dia-1440.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/teste-18-teste-encerrado-1440.png" alt="Teste encerrado"><figcaption><b>Teste encerrado</b> · Computador (1440 px)<br><i>Proposta do Design (teste grátis de 3 dias), aguarda aprovação do Italo.</i><br><span class="orig">Origem: /workspace/mooduo-visual/site-institucional/png/teste/1440/18-teste-encerrado.png · cópia: imagens/teste-18-teste-encerrado-1440.png</span></figcaption></figure>
<figure class="fig m"><img src="imagens/teste-18-teste-encerrado-390.png" alt="Teste encerrado"><figcaption><b>Teste encerrado</b> · Celular (390 px)<br><i>Proposta do Design (teste grátis de 3 dias), aguarda aprovação do Italo.</i><br><span class="orig">Origem: /workspace/mooduo-visual/site-institucional/png/teste/390/18-teste-encerrado.png · cópia: imagens/teste-18-teste-encerrado-390.png</span></figcaption></figure>
</div>


Formato dos e-mails: tabelas, estilos em linha, 600px fluido, fontes do sistema, sem imagem obrigatória, botão com reserva em texto, preheader, rodapé com razão social e CNPJ vindos dos dados; remetente `[remetente a definir]` (AC-26).


---

## 4. Parte B: cloud.mooduo.com.br

### B.0 Arquitetura das telas do cloud

| Peça | Serviço | Base de dados | Visual |
|---|---|---|---|
| Entrada `/` e área do cliente `/conta` | **`mooduo_cloud`** (serviço FastAPI novo, no estilo do `mooduo_console`: templates e CSS próprios, **não** estende `base.html`) [Proposta, a confirmar] | Base central, papel de banco próprio `mooduo_portal` (lê e grava só assinatura, empresa do cliente, pedidos de módulo, chamados do próprio cliente) | Tokens de 7.1; layout de **barra superior** (não usa lateral, porque a lateral é marca do console) [Proposta] |
| Console | `mooduo_console` [Existe] | Mesma base central, papel `mooduo_console` (só leitura + 4 tabelas próprias) [Decidido] 8.23/8.24 | Lateral verde 232px [Existe] |
| Base central | ERP Mooduo com perfil `mooduo_interno` [Existe] | Base central | ERP padrão (barra + grade de apps) |

Regras:

- **Nenhum** dos dois serviços do cloud toca nos arquivos protegidos do ERP.
- O cliente nunca vê telas do console; a equipe entra no console só pelo Access.
- A área do cliente **não abre a base do cliente**: o botão "Abrir o sistema" leva ao login do ERP (sem passar sessão, senha ou token entre hosts).

### B1. Login com 2FA

#### B1.1 Entrada do cloud (`/`)

- **Objetivo:** separar os públicos sem expor o console.
- **Componentes:** marca Mooduo; título *"Mooduo Cloud"*; dois cartões grandes: **"Sou cliente"** (*"Assinatura, módulos, cobrança e acesso ao sistema"*) → `/conta/entrar`; **"Sou da equipe Mooduo"** (*"Console interno"*) → console (o Access pede a identificação). Link "Quero usar o sistema" → `https://app.mooduo.com.br/login` (ou `/entrar` do site quando houver bases por cliente).
- **Estados:** nenhum dado dinâmico.
- **Celular:** cartões empilhados, largura total.

#### B1.2 Login do cliente (`/conta/entrar`) [Proposta, a confirmar] (AC-15)

Segue o padrão visual e de segurança do login do ERP que **já existe** (`login.html`, `login_2fa.html`, `doisfatores.py`): cartão de 400px centralizado, marca (quadrado cheio + quadrado vazado) + wordmark "Mooduo", fundo liso `#F5F5F7`, sem sombra.

| Campo / elemento | Regra |
|---|---|
| E-mail* | `autocomplete="username"`, `inputmode="email"` |
| Senha* | `autocomplete="current-password"`, botão "Mostrar" |
| Entrar | botão verde de largura total, texto de carregamento "Entrando…" |
| Esqueci minha senha | `/conta/esqueci-senha` (resposta sempre neutra) |
| Entrar com o Google | [Proposta, a confirmar] (o ERP já tem como opção) |
| Rodapé | *"Ainda não é cliente? Testar grátis por 3 dias"* (link para o site) |

**Estados:** erro genérico *"E-mail ou senha incorretos."* (não diz qual); bloqueio por tentativas (*"Muitas tentativas. Tente de novo em N minutos."*, mesmo limite do `limite_login`); conta suspensa por falta de pagamento → entra mesmo assim, mas cai em Cobrança com aviso (o cliente precisa conseguir pagar).

#### B1.3 Segundo passo: código (`/conta/entrar/codigo`)

- Depois da senha certa, a sessão guarda só um estado "pendente de 2FA" que expira em 10 minutos; nada da área abre sem o código **[mesma regra do ERP, Existe]**.
- Campo **Código** (6 dígitos do app autenticador **ou** um código de recuperação): `inputmode="text"` (aceita o código de recuperação), fonte mono com `tabular-nums`, canto 4px.
- Caixa **"Confiar neste navegador por 30 dias"** [Proposta, a confirmar].
- Botões **Confirmar** e "Voltar".
- Erro no campo com `aria-invalid` e resposta 400: *"Código inválido ou já usado. Confira o horário do celular."*; os erros contam no limite de tentativas (chave `2fa:<usuário>`); um código TOTP não vale duas vezes.

**Imagens do Design (4)**

<div class="figs">
<figure class="fig d"><img src="imagens/login-2fa-05-codigo-1440.png" alt="Login, 2º passo: código do aplicativo"><figcaption><b>Login, 2º passo: código do aplicativo</b> · Computador (1440 px)<br><i>Tela que já existe no ERP, com os ajustes do Design (PRs #224 e #227); revisada e aprovada pelo Design em 07/12. O fundo com brilhos já virou fundo liso (PRs #230 e #231).</i><br><span class="orig">Origem: /workspace/mooduo-visual/login-2fa/ajustes/05-login-codigo-1440.png · cópia: imagens/login-2fa-05-codigo-1440.png</span></figcaption></figure>
<figure class="fig m"><img src="imagens/login-2fa-05-codigo-390.png" alt="Login, 2º passo: código"><figcaption><b>Login, 2º passo: código</b> · Celular (390 px)<br><i>Tela que já existe no ERP, com os ajustes do Design (PRs #224 e #227); revisada e aprovada pelo Design em 07/12. O fundo com brilhos já virou fundo liso (PRs #230 e #231).</i><br><span class="orig">Origem: /workspace/mooduo-visual/login-2fa/ajustes/05-login-codigo-390.png · cópia: imagens/login-2fa-05-codigo-390.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/login-2fa-06-codigo-invalido-1440.png" alt="Login, 2º passo: código inválido (erro no campo)"><figcaption><b>Login, 2º passo: código inválido (erro no campo)</b> · Computador (1440 px)<br><i>Tela que já existe no ERP, com os ajustes do Design (PRs #224 e #227); revisada e aprovada pelo Design em 07/12. O fundo com brilhos já virou fundo liso (PRs #230 e #231).</i><br><span class="orig">Origem: /workspace/mooduo-visual/login-2fa/ajustes/06-login-codigo-invalido-1440.png · cópia: imagens/login-2fa-06-codigo-invalido-1440.png</span></figcaption></figure>
<figure class="fig m"><img src="imagens/login-2fa-06-codigo-invalido-390.png" alt="Login, 2º passo: código inválido"><figcaption><b>Login, 2º passo: código inválido</b> · Celular (390 px)<br><i>Tela que já existe no ERP, com os ajustes do Design (PRs #224 e #227); revisada e aprovada pelo Design em 07/12. O fundo com brilhos já virou fundo liso (PRs #230 e #231).</i><br><span class="orig">Origem: /workspace/mooduo-visual/login-2fa/ajustes/06-login-codigo-invalido-390.png · cópia: imagens/login-2fa-06-codigo-invalido-390.png</span></figcaption></figure>
</div>


#### B1.4 Ativação obrigatória (`/conta/entrar/ativar-2fa`)

**[Proposta, a confirmar]: 2FA obrigatório para o Titular da conta e para quem vê Cobrança**, porque a área controla pagamento e o acesso do suporte à base. Fluxo igual à tela 07 já aprovada no ERP:

**Imagens do Design (3)**

<div class="figs">
<figure class="fig d"><img src="imagens/login-2fa-07-ativar-obrigatoria-1440.png" alt="Ativação obrigatória da 2FA dentro do login"><figcaption><b>Ativação obrigatória da 2FA dentro do login</b> · Computador (1440 px)<br><i>Tela que já existe no ERP (PRs #224 e #227); aprovada pelo Design em 07/12 com os ajustes R2 e R4.</i><br><span class="orig">Origem: /workspace/mooduo-visual/login-2fa/ajustes/07-ativar-obrigatoria-no-login-1440.png · cópia: imagens/login-2fa-07-ativar-obrigatoria-1440.png</span></figcaption></figure>
<figure class="fig m"><img src="imagens/login-2fa-07-ativar-obrigatoria-390.png" alt="Ativação obrigatória dentro do login (revisão R)"><figcaption><b>Ativação obrigatória dentro do login (revisão R)</b> · Celular (390 px)<br><i>Tela que já existe no ERP (PRs #224 e #227); aprovada pelo Design em 07/12 com os ajustes R2 e R4.</i> Recorte do topo; a tela inteira está no arquivo.<br><span class="orig">Origem: /workspace/mooduo-visual/login-2fa/ajustes-r/07-ativar-obrigatoria-no-login-390.png · cópia: imagens/login-2fa-07-ativar-obrigatoria-390.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/login-2fa-07b-ativar-obrigatoria-invalido-1440.png" alt="Ativação obrigatória: código inválido"><figcaption><b>Ativação obrigatória: código inválido</b> · Computador (1440 px)<br><i>Tela que já existe no ERP (PRs #224 e #227); aprovada pelo Design em 07/12 com os ajustes R2 e R4.</i><br><span class="orig">Origem: /workspace/mooduo-visual/login-2fa/ajustes/07b-ativar-obrigatoria-codigo-invalido-1440.png · cópia: imagens/login-2fa-07b-ativar-obrigatoria-invalido-1440.png</span></figcaption></figure>
</div>


1. Aviso: *"Para proteger a sua empresa, a área do cliente exige a verificação em duas etapas."*
2. QR code + chave manual em grupos de 4 (mono 14px) + **Copiar chave**.
3. Campo do código de conferência → **Ativar**.
4. **Códigos de recuperação**: 10 códigos de uso único, mostrados uma única vez, com **Copiar**, **Baixar .txt**, **Imprimir** e o botão **Já guardei** (só depois continua).

Celular (390px): cartão com gutter de 14px (correção R1 já aplicada no ERP), botões de largura total abaixo de 560px, a chave quebra só entre grupos.

**Wireframe: login do cliente e 2º passo**

```text
┌─────────────────────────────────────┐     ┌─────────────────────────────────────┐
│            [■□] Mooduo              │     │            [■□] Mooduo              │
│      Área do cliente · Cloud        │     │   Verificação em duas etapas        │
│                                     │     │                                     │
│  E-mail                             │     │  Digite o código de 6 dígitos do    │
│  [_______________________________]  │     │  seu aplicativo autenticador ou um  │
│  Senha                    Mostrar   │     │  código de recuperação.             │
│  [_______________________________]  │     │                                     │
│                                     │     │  Código                             │
│  [            Entrar             ]  │     │  [ 1 2 3  4 5 6 ]  ← mono, 4px      │
│                                     │     │  ⚠ Código inválido ou já usado.     │
│  Esqueci minha senha                │     │  ☐ Confiar neste navegador 30 dias  │
│  ─────────────── ou ──────────────  │     │                                     │
│  (     Entrar com o Google      )   │     │  [           Confirmar           ]  │
│                                     │     │  Voltar                             │
│  Ainda não é cliente?               │     │                                     │
│  Testar grátis por 3 dias           │     └─────────────────────────────────────┘
└─────────────────────────────────────                                            ┘
        fundo liso #F5F5F7, cartão 400px, borda 1px, sem sombra
```

#### B1.5 Login da equipe

- **[Existe]:** o console exige o JWT do Cloudflare Access (`Cf-Access-Jwt-Assertion`), validado no app (assinatura RS256, `iss`, `aud`, `exp`); sem JWT válido = 401; e-mail fora da equipe = 403. Sem login próprio.
- **[Proposta, a confirmar] (AC-16):** o segundo fator da equipe vem do **Access** (código de uso único por e-mail, ou um provedor de identidade com MFA obrigatório). O console não terá TOTP próprio, para não ter dois logins. Sessão do Access curta (8 h).
- **Base central (ERP interno):** login do ERP com `MOODUO_2FA_OBRIGATORIO_ADMIN=1` e **2FA obrigatório para todos os usuários da equipe** [Proposta, a confirmar], com o Access na frente.
- **Acesso de suporte à base do cliente [Decidido] 8.25:** usuário nominal **temporário**, com **2FA**, revogável, criado quando o cliente libera; o console registra **quem e quando**; vendedor só abre a demo.

### B2. Área do cliente (`/conta`) [Proposta, a confirmar em todo o bloco, salvo onde indicado]

**Padrão comum das telas da área do cliente**

- **Barra superior de 56px** (branca, borda inferior 1px): marca Mooduo + "Cloud"; menu **Início · Assinatura · Empresa · Módulos · Cobrança · Suporte**; à direita, seletor de empresa (se a pessoa tem mais de uma conta) e avatar (Meus dados, Segurança, Usuários, Privacidade, Sair).
- Botão fixo à direita da barra: **Abrir o sistema ↗** (verde).
- Conteúdo em até 1120px, fundo `#F5F5F7`, cards brancos de **8px** com borda 1px, sem sombra.
- Situação sempre em **pílula**: Em teste (info), Ativa (sucesso), Pagamento pendente (aviso), Suspensa (perigo), Cancelada (neutro).
- **Papéis da conta [Proposta, a confirmar] (AC-33):** **Titular** (tudo, inclusive cancelar e liberar suporte), **Financeiro** (Cobrança e faturas), **Técnico** (Módulos, Suporte, liberar acesso do suporte). Uma pessoa pode ter mais de um.
- **Celular:** o menu vira uma barra inferior com 5 ícones (Início, Assinatura, Módulos, Cobrança, Mais); "Abrir o sistema" vira botão no topo do Início.

#### B2.1 Início (`/conta`)

- **Objetivo:** em uma tela, saber se está tudo em dia e chegar ao sistema.
- **Seções e componentes:**
    1. Faixa de boas-vindas: *"Olá, ‹nome›."* + nome da empresa + pílula da situação.
    2. **Card Assinatura:** plano atual, periodicidade, valor **[preço a definir]**, próxima cobrança (data), botão "Gerenciar assinatura". Em teste: *"Teste: faltam N dias · termina em dd/mm/aaaa"* + **Contratar**.
    3. **Card Sistema:** endereço (`app.mooduo.com.br` hoje; `‹cliente›.mooduo.com.br` depois), situação do serviço (No ar / Em manutenção), **Abrir o sistema ↗**.
    4. **Card Módulos:** "N módulos ligados" com os ícones, link "Gerenciar módulos".
    5. **Card Cobrança:** última fatura (situação em pílula), "Ver faturas"; se houver atraso, card em âmbar no topo com **Pagar agora**.
    6. **Card Acesso do suporte Mooduo:** "Não liberado" ou "Liberado até hh:mm para ‹pessoa da equipe›", link para B2.7.
    7. **Avisos:** certificado A1 vence em N dias (se a telemetria trouxer), manutenção programada, mudança de termos.
- **Ações:** Abrir o sistema; Contratar (em teste); Pagar agora (em atraso); Gerenciar.
- **Estados:** carregando (esqueletos `#EDEDF0` do tamanho final, `aria-busy`); sem assinatura (*"Você ainda não tem um plano."* + **Escolher plano**); erro de um card (só o card, borda esquerda vermelha 3px, "Tentar de novo"); dado inexistente → pílula neutra "Sem informação", nunca zero.
- **Celular:** cards em 1 coluna na ordem: aviso de atraso, Sistema, Assinatura, Cobrança, Módulos, Suporte.

**Wireframe: Início da área do cliente (computador)**

```text
┌──────────────────────────────────────────────────────────────────────────────────────┐
│ [■□] Mooduo Cloud  Início  Assinatura  Empresa  Módulos  Cobrança  Suporte           │
│                                           [TESTE ▾]  [Abrir o sistema ↗]  (AT)       │
├──────────────────────────────────────────────────────────────────────────────────────┤
│ ┌──────────────────────────────────────────────────────────────────────────────────┐ │
│ │ ⚠ Fatura de dd/mm em aberto.                                     [Pagar agora]   │ │
│ └──────────────────────────────────────────────────────────────────────────────────┘ │
│  Olá, Ana.  TESTE · Restaurante   (Ativa)                                            │
│ ┌────────────────────────────────────┐ ┌────────────────────────────────────┐        │
│ │ Assinatura                         │ │ Sistema                            │        │
│ │ [Plano 2] · mensal                 │ │ loja-teste.mooduo.com.br (No ar)   │        │
│ │ R$ [preço a definir] /mês          │ │                                    │        │
│ │ Próxima cobrança: dd/mm/aaaa       │ │ [      Abrir o sistema ↗       ]   │        │
│ │ Gerenciar assinatura →             │ │                                    │        │
│ └────────────────────────────────────┘ └────────────────────────────────────┘        │
│ ┌──────────────────────┐ ┌──────────────────────┐ ┌──────────────────────┐           │
│ │ Módulos              │ │ Cobrança             │ │ Acesso do suporte    │           │
│ │ ▣ ▤ $ ▦ ◇  7 ligados │ │ Fatura dd/mm (Paga)  │ │ (Não liberado)       │           │
│ │ Gerenciar módulos →  │ │ Ver faturas →        │ │ Liberar acesso →     │           │
│ └──────────────────────┘ └──────────────────────┘ └──────────────────────┘           │
│  Avisos: Certificado A1 da TESTE vence em 21 dias.                                   │
└──────────────────────────────────────────────────────────────────────────────────────┘
```

#### B2.2 Assinatura e Assinar (`/conta/assinatura`, `/conta/assinar`)

- **Objetivo:** contratar, trocar de plano, mudar periodicidade e cancelar.
- **Componentes de `/conta/assinatura`:** plano atual (nome, versão contratada, valor **[preço a definir]**, periodicidade, desde quando, próxima renovação); add-ons contratados; limites e uso (usuários 3 de [n], empresas, PDVs, notas no mês) em barras finas; histórico de mudanças; botões **Trocar de plano**, **Mudar para anual/mensal**, **Cancelar assinatura** (zona de risco, contorno em perigo).
- **Assinar / trocar (`/conta/assinar`):** 3 passos em régua: **1 Plano · 2 Pagamento · 3 Confirmar**.
    1. **Plano:** os mesmos cards do site (A.3), alternador Mensal | Anual, o atual marcado "Seu plano".
    2. **Pagamento:** dados de cobrança (razão social e CNPJ já preenchidos da empresa, e-mail financeiro*, endereço de cobrança*); forma de pagamento: **Pix Automático**, **boleto** ou **cartão** [Registrado como recomendação do Integrações; gateway a decidir, AC-08]. O cartão é digitado no campo do gateway (tokenização); **o número do cartão nunca passa pela Mooduo**.
    3. **Confirmar:** resumo (plano, valor **[preço a definir]**, periodicidade, primeira cobrança, prorrata se for troca [regra a confirmar, AC-09]), aceite dos Termos de uso (versão), botão **Assinar** / **Confirmar troca**.
- **Cancelar:** pergunta o motivo (lista + texto livre, opcional), mostra o que acontece (*"o acesso continua até dd/mm/aaaa; depois os dados ficam guardados por 90 dias para exportação"*; a saída em 90 dias é **[Decidido]**, plano do cloud 10.1a), pede a senha e o código 2FA, botão **Cancelar assinatura** em perigo.
- **Estados:** processando pagamento ("Confirmando com o banco…", sem permitir clique duplo); pagamento recusado (mensagem do gateway em linguagem simples + "Tentar outra forma"); aguardando Pix (QR + "Copiar código" + contagem; a tela atualiza sozinha quando o webhook confirmar); limite excedido ao rebaixar plano (*"O [Plano 1] permite [n] usuários e você tem 5. Desative 2 usuários antes de trocar."*).
- **Celular:** régua de passos vira "Passo 2 de 3"; botões presos no rodapé.

#### B2.3 Empresa (`/conta/empresa`)

- **Objetivo:** manter os dados da empresa contratante (que saem na NFS-e da Mooduo) e ver as empresas/filiais da base.
- **Grupos (padrão `PADRAO_FORMS.md`, máx. 5 campos por grupo, obrigatórios primeiro):**
    - **Empresa:** CNPJ* (só leitura depois da assinatura; troca só pelo suporte), razão social*, nome fantasia*, inscrição municipal, regime tributário.
    - **Endereço:** CEP* (preenche o resto), logradouro*, número*, bairro*, cidade/UF*.
    - **Contatos:** e-mail financeiro*, e-mail técnico, WhatsApp*.
    - **Filiais na base:** lista só leitura (nome, CNPJ, cidade) com a nota *"Filiais e matriz são cadastradas dentro do sistema, em Configurações."*
- **Ações:** Salvar / Descartar.
- **Estados:** salvando; erro de validação no campo; CEP não encontrado (campos manuais).
- **Celular:** grupos em 1 coluna, rótulo acima do campo.

#### B2.4 Módulos (`/conta/modulos`)

- **Objetivo:** o cliente liga e desliga apps da própria base, dentro do plano.
- **Componentes:**
    - Filtro por categoria (Vendas e PDV · Serviços · Fiscal · Financeiro · Ramos · Integrações) e busca.
    - **Grade de cartões de módulo**: ícone real do app (mesma arte do ERP), nome (`display_name` do manifesto), resumo (`summary`), pílula de situação (**Ligado** sucesso · **Incluído no plano** info · **Add-on R$ [preço a definir]/mês** neutro · **Não disponível no seu plano** neutro · **Em breve** neutro) e o interruptor.
    - Sempre ligados, sem interruptor: **Catálogo, Clientes, Configurações** (`BASE`).
    - Painel lateral ao abrir um módulo: o que faz, de quais depende ("Liga junto: Estoque"), o que muda no sistema, preço, botão **Ligar** / **Desligar**.
- **Regras:**
    - Dependências saem dos manifestos (`depends`); ligar um módulo mostra o que vem junto antes de confirmar.
    - Desligar: avisa *"Os dados ficam guardados; o app some da tela inicial."* Desligar nunca apaga dado.
    - Módulo fora do plano: botão **Ver planos que incluem** ou **Contratar add-on** (cobrança proporcional: AC-09).
    - A ativação é um **pedido** gravado na base central e executado por uma tarefa na pilha do cliente (instala/desliga o módulo); a tela mostra "Aplicando…" e atualiza ao concluir.
    - **Fonte da verdade (AC-27):** proposta: em base de cliente SaaS, o app **Apps › Instalar** do ERP mostra *"Os módulos desta empresa são gerenciados na área do cliente"* com link para cá. [Protegido] se exigir mudança em `app.py`.
- **Estados:** aplicando (cartão com roda e "Aplicando…"); falhou (*"Não conseguimos ligar o módulo agora. Nada foi alterado. Tentar de novo"* + abre chamado automático); sem permissão (papel Financeiro vê só leitura).
- **Celular:** cartões em 1 coluna; o painel lateral vira folha inferior.

**Wireframe: Módulos**

```text
┌──────────────────────────────────────────────────────────────────────────────────────┐
│ Módulos                                         [Buscar módulo__________] ⌕          │
│ (Todos) (Vendas e PDV) (Serviços) (Fiscal) (Financeiro) (Ramos) (Integrações)        │
│ Sempre incluídos: Catálogo · Clientes · Configurações                                │
│ ┌──────────────────────┐ ┌──────────────────────┐ ┌──────────────────────┐           │
│ │ [▣] PDV Varejo  [●━] │ │ [▤] Estoque     [●━] │ │ [⚒] Oficina     [━○] │           │
│ │ Caixa, leitor de     │ │ Saldos, inventário   │ │ O.S. de veículos     │           │
│ │ código de barras     │ │ e movimentos         │ │                      │           │
│ │ (Ligado)             │ │ (Incluído no plano)  │ │ (Add-on R$ [a def.]) │           │
│ └──────────────────────┘ └──────────────────────┘ └──────────────────────┘           │
│ ┌──────────────────────┐ ┌──────────────────────┐ ┌──────────────────────┐           │
│ │ [◇] Frete       [━○] │ │ [▦] Fiscal      [●━] │ │ [✂] Salão       ---- │           │
│ │ Cotação e controle   │ │ NF-e e NFC-e         │ │ Agenda e comandas    │           │
│ │ (Não disponível no   │ │ (Ligado)             │ │ (Em breve)           │           │
│ │  seu plano)          │ │                      │ │                      │           │
│ └──────────────────────┘ └──────────────────────┘ └──────────────────────┘           │
└──────────────────────────────────────────────────────────────────────────────────────┘
```

#### B2.5 Cobrança (`/conta/cobranca`)

- **Objetivo:** ver e pagar faturas, trocar a forma de pagamento e baixar as notas da Mooduo.
- **Componentes:**
    - Resumo: próxima cobrança (data, valor **[preço a definir]**), forma de pagamento atual (Pix Automático autorizado / boleto / cartão final 1234), botão **Trocar forma de pagamento**.
    - **Lista de faturas** (linha 40px, até 8 colunas): Número · Competência · Vencimento · Valor · Forma · Situação (pílula: Paga, Em aberto, Vencida, Cancelada, Estornada) · **NFS-e** (baixar PDF/XML) · Ações (Pagar, 2ª via, Recibo).
    - Filtros: Em aberto, Vencidas, Este ano.
    - Nota: *"A Mooduo emite NFS-e por mês de serviço, também no plano anual."* [Registrado no parecer do Contador; regra de emissão a confirmar com o Fiscal].
- **Regras registradas:** suspensão por inadimplência **só bloqueia o acesso** (não apaga nada); rescisão abre a saída em 90 dias; a régua de dias é **[a definir]** (AC-10).
- **Estados:** sem faturas (*"Nenhuma fatura ainda. A primeira chega em dd/mm/aaaa."*); vencida (linha com valor em perigo e botão **Pagar agora**); webhook atrasado (pílula "Confirmando pagamento").
- **Celular:** cada fatura vira um cartão de 2 linhas (competência + situação; valor + vencimento) com ação "Pagar".

**Wireframe: Cobrança (celular 390px)**

```text
┌──────────────────────────────┐
│ ← Cobrança                   │
├──────────────────────────────┤
│ Próxima cobrança             │
│ dd/mm/aaaa · R$ [a definir]  │
│ Pix Automático (Autorizado)  │
│ (Trocar forma de pagamento)  │
├──────────────────────────────┤
│ (Em aberto) (Vencidas) (Ano) │
│ ┌──────────────────────────┐ │
│ │ Nov/2026        (Vencida)│ │
│ │ R$ [a def.] · venc dd/mm │ │
│ │ [Pagar agora]   NFS-e ⤓  │ │
│ └──────────────────────────┘ │
│ ┌──────────────────────────┐ │
│ │ Out/2026          (Paga) │ │
│ │ R$ [a def.] · venc dd/mm │ │
│ │ Recibo ⤓        NFS-e ⤓  │ │
│ └──────────────────────────┘ │
├──────────────────────────────┤
│  ⌂     ▤      ▦     $    ⋯   │
│ Início Assin. Mód. Cobr. Mais│
└──────────────────────────────┘
```

#### B2.6 Usuários e Segurança (`/conta/usuarios`, `/conta/seguranca`)

- **Usuários da área do cliente** (não são os usuários do ERP): nome, e-mail, papéis (pílulas), 2FA (Ativa/Desativada), último acesso; **Convidar pessoa** (e-mail + papéis; convite vale 24 h); remover; o Titular não pode se remover sem transferir a titularidade.
- **Segurança:** trocar senha (senha atual + nova, mín. 8 caracteres, recomendado 12); **Verificação em duas etapas** igual a "Minha segurança" do ERP (pílula Ativa/Desativada, gerar novos códigos, desativar em zona de risco); **Sessões ativas** (navegador, cidade aproximada, último uso, "Encerrar") [Proposta]; histórico de acessos dos últimos 90 dias.
- **Estados e celular:** como no ERP (prints de `login-2fa/ajustes`).

**Imagens do Design (8)**

<div class="figs">
<figure class="fig d"><img src="imagens/seguranca-01-2fa-desligada-1440.png" alt="Minha segurança, 2FA desligada"><figcaption><b>Minha segurança, 2FA desligada</b> · Computador (1440 px)<br><i>Tela que já existe no ERP, com os ajustes do Design (PRs #224 e #227); revisada e aprovada pelo Design em 07/12. Serve de referência para /conta/seguranca (proposta).</i><br><span class="orig">Origem: /workspace/mooduo-visual/login-2fa/ajustes/01-minha-seguranca-desligado-1440.png · cópia: imagens/seguranca-01-2fa-desligada-1440.png</span></figcaption></figure>
<figure class="fig m"><img src="imagens/seguranca-01-2fa-desligada-390.png" alt="Minha segurança, 2FA desligada"><figcaption><b>Minha segurança, 2FA desligada</b> · Celular (390 px)<br><i>Tela que já existe no ERP, com os ajustes do Design (PRs #224 e #227); revisada e aprovada pelo Design em 07/12. Serve de referência para /conta/seguranca (proposta).</i><br><span class="orig">Origem: /workspace/mooduo-visual/login-2fa/ajustes-r/01-minha-seguranca-desligado-390.png · cópia: imagens/seguranca-01-2fa-desligada-390.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/seguranca-02-ativar-qr-1440.png" alt="Ativar: QR (de exemplo) e chave mascarada"><figcaption><b>Ativar: QR (de exemplo) e chave mascarada</b> · Computador (1440 px)<br><i>Tela que já existe no ERP, com os ajustes do Design (PRs #224 e #227); revisada e aprovada pelo Design em 07/12. Serve de referência para /conta/seguranca (proposta).</i><br><span class="orig">Origem: /workspace/mooduo-visual/login-2fa/ajustes/02-ativar-qr-1440.png · cópia: imagens/seguranca-02-ativar-qr-1440.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/seguranca-02b-ativar-codigo-invalido-1440.png" alt="Ativar: código inválido"><figcaption><b>Ativar: código inválido</b> · Computador (1440 px)<br><i>Tela que já existe no ERP, com os ajustes do Design (PRs #224 e #227); revisada e aprovada pelo Design em 07/12. Serve de referência para /conta/seguranca (proposta).</i><br><span class="orig">Origem: /workspace/mooduo-visual/login-2fa/ajustes/02b-ativar-codigo-invalido-1440.png · cópia: imagens/seguranca-02b-ativar-codigo-invalido-1440.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/seguranca-03-codigos-recuperacao-1440.png" alt="Códigos de recuperação (mascarados no print)"><figcaption><b>Códigos de recuperação (mascarados no print)</b> · Computador (1440 px)<br><i>Tela que já existe no ERP, com os ajustes do Design (PRs #224 e #227); revisada e aprovada pelo Design em 07/12. Serve de referência para /conta/seguranca (proposta).</i><br><span class="orig">Origem: /workspace/mooduo-visual/login-2fa/ajustes/03-codigos-de-recuperacao-1440.png · cópia: imagens/seguranca-03-codigos-recuperacao-1440.png</span></figcaption></figure>
<figure class="fig m"><img src="imagens/seguranca-03-codigos-recuperacao-390.png" alt="Códigos de recuperação"><figcaption><b>Códigos de recuperação</b> · Celular (390 px)<br><i>Tela que já existe no ERP, com os ajustes do Design (PRs #224 e #227); revisada e aprovada pelo Design em 07/12. Serve de referência para /conta/seguranca (proposta).</i><br><span class="orig">Origem: /workspace/mooduo-visual/login-2fa/ajustes-r/03-codigos-de-recuperacao-390.png · cópia: imagens/seguranca-03-codigos-recuperacao-390.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/seguranca-04-2fa-ligada-1440.png" alt="Minha segurança, 2FA ligada (zona de risco)"><figcaption><b>Minha segurança, 2FA ligada (zona de risco)</b> · Computador (1440 px)<br><i>Tela que já existe no ERP, com os ajustes do Design (PRs #224 e #227); revisada e aprovada pelo Design em 07/12. Serve de referência para /conta/seguranca (proposta).</i><br><span class="orig">Origem: /workspace/mooduo-visual/login-2fa/ajustes/04-minha-seguranca-ligado-1440.png · cópia: imagens/seguranca-04-2fa-ligada-1440.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/seguranca-04b-erro-1440.png" alt="Minha segurança: erro ao confirmar"><figcaption><b>Minha segurança: erro ao confirmar</b> · Computador (1440 px)<br><i>Tela que já existe no ERP, com os ajustes do Design (PRs #224 e #227); revisada e aprovada pelo Design em 07/12. Serve de referência para /conta/seguranca (proposta).</i><br><span class="orig">Origem: /workspace/mooduo-visual/login-2fa/ajustes/04b-minha-seguranca-erro-1440.png · cópia: imagens/seguranca-04b-erro-1440.png</span></figcaption></figure>
</div>


#### B2.7 Suporte e acesso do suporte Mooduo (`/conta/suporte`)

- **Chamados do cliente:** lista (nº, assunto, situação em pílula, última atualização) e **Abrir chamado** (assunto*, categoria*, descrição*, anexo, prioridade sugerida). O cliente vê as mensagens trocadas com a equipe; **não vê** as notas internas. (Os chamados são `svc.ordem` da base central [Decidido] 8.23.)
- **Acesso do suporte Mooduo [Decidido no conceito, 8.25; tela a confirmar]:** o cliente libera o acesso **dentro do próprio ERP** (Configurações › Acesso do suporte Mooduo). Aqui a área do cliente **mostra** a situação ("Não liberado" / "Liberado até hh:mm para ‹pessoa›"), o histórico de quem entrou e quando, e um atalho "Liberar no sistema ↗". Opção [Proposta, a confirmar]: liberar também por aqui (duração 1 h, 4 h, 24 h; ligado a um chamado).
- **Estados:** sem chamados (*"Nenhum chamado aberto. Precisa de ajuda? Abrir chamado"*).

#### B2.8 Privacidade e dados (`/conta/privacidade`)

- **Exportar dados** da base (pedido; aviso por e-mail quando o arquivo estiver pronto; link vale 24 h).
- **Pedidos do titular (LGPD):** acesso, correção, exclusão de dados pessoais da conta, com prazo e situação.
- **Encerrar conta:** só depois de cancelar a assinatura; explica a guarda legal de 5 anos dos documentos fiscais **[Decidido]** e a saída em 90 dias.
- Termos aceitos: versão e data.

### B3. Console interno da equipe [Existe; ajustes marcados]

As telas abaixo **já foram implementadas** (PRs #182, #196, #212, #226) e aprovadas pelo Design. Esta seção resume o que existe, para o Claude **não refazer** e saber onde ligar as fontes reais.

**Padrão comum [Existe]:** lateral verde de 232px (trilho de 64px entre 1024 e 1279px; gaveta de 288px até 1023px), barra de 48px com título, busca "Ctrl K" e avatar; painel de controle estilo Odoo (Novo, título, busca com facetas em pílula, Filtros | Agrupar por | Favoritos, paginador, troca de vista); lista de 40px com cabeçalho fixo; kanban com cartões de 8px; ficha com barra de fluxo, sheet branco de 8px, botões inteligentes e Histórico à direita (340px); navegação parcial (`?parcial=1` + `history.pushState`).

**Papéis e permissões [Existe] (`telas/areas.py`):**

| Área | Vendedor | Implantador | Técnico | Suporte | Gerente/admin |
|---|---|---|---|---|---|
| Painel | sim | sim | sim | sim | sim (com "Todos") |
| Clientes | sim | sim | sim | sim | sim |
| Vendas | sim | não | não | não | sim |
| Implantação | sim | sim | sim | sim | sim |
| Suporte | não | sim | sim | sim | sim |
| Agenda / Demos | sim | sim | sim | sim | sim |
| Configurações | não | não | não | não | sim (403 para os demais) |
| Ver plano e mensalidade (D7) | sim | sim | não | não | sim |
| Abrir o login da base do cliente | **só demo** | sim | sim | sim | sim |

**Telas [Existe]:**

| Tela | Vista padrão | Conteúdo principal | Fonte de dados hoje |
|---|---|---|---|
| **Painel** `/` | por papel | Faixa de boas-vindas (meta em estado vazio), 4 KPIs, funil, negociações, demos e visitas, implantação em passos, fila, saúde dos clientes, acesso rápido | base central (parcial) / "Fonte não ligada" |
| **Clientes** `/clientes` | lista | Cliente, endereço `<sub>.mooduo.com.br`, plano, mensalidade, saúde, última sinc., responsável, situação; ficha com faixa de saúde, caixa "Base do cliente" com **Abrir o login ↗**, abas Contatos, Chamados, Implantação, Acessos à base | `core_parceiro` |
| **Vendas** `/vendas` | kanban | Lead → Demo → Proposta → Fechado (Perdido dobrado); ficha com **Marcar como ganha** (cria cliente "Em implantação" + implantação com 5 etapas) | "Fonte não ligada" (falta `mooduo_crm`) |
| **Implantação** `/implantacao` | lista agrupada | 5 etapas (D6): Certificado A1, Importação, Homologação, Treinamento, Produção; checklist por etapa | "Fonte não ligada" |
| **Suporte** `/suporte` | fila por SLA | Nº, cliente, assunto, prioridade, prazo, responsável, canal, situação; ficha com conversa (só registro, D5) e nota interna | `svc_ordem` |
| **Agenda** `/agenda` | semana | Visita (azul), Demo (verde), Treinamento (âmbar), linha do "agora" | `svc_agendamento` |
| **Demos** `/demos` | cartões | Ambientes de demonstração em homologação forçada; Abrir o login, Reiniciar (ainda não ligado) | "Fonte não ligada" |
| **Configurações** `/configuracoes` | página única | Equipe e papéis, matriz de papéis, etapas do funil, etapas da implantação, SLA e metas (vazios, D9) | variável de ambiente (tabela `equipe` na etapa C3) |


**Imagens do Design (18)**

<div class="figs">
<figure class="fig d"><img src="imagens/console-painel-suporte-1440.png" alt="Console, Painel (visão Suporte)"><figcaption><b>Console, Painel (visão Suporte)</b> · Computador (1440 px)<br><i>Protótipo do Design, aprovado pelo Italo em 07/12 e implementado no PR #182.</i> Recorte do topo; a tela inteira está no arquivo.<br><span class="orig">Origem: /workspace/mooduo-visual/cloud-dashboard/png/v2-suporte-1440.png · cópia: imagens/console-painel-suporte-1440.png</span></figcaption></figure>
<figure class="fig m"><img src="imagens/console-painel-vendedor-390.png" alt="Console, Painel (visão Vendedor)"><figcaption><b>Console, Painel (visão Vendedor)</b> · Celular (390 px)<br><i>Protótipo do Design, aprovado pelo Italo em 07/12 e implementado no PR #182.</i> Recorte do topo; a tela inteira está no arquivo.<br><span class="orig">Origem: /workspace/mooduo-visual/cloud-dashboard/png/v2-vendedor-390.png · cópia: imagens/console-painel-vendedor-390.png</span></figcaption></figure>
<figure class="fig m"><img src="imagens/console-gaveta-390.png" alt="Console, lateral em gaveta"><figcaption><b>Console, lateral em gaveta</b> · Celular (390 px)<br><i>Protótipo do Design, aprovado pelo Italo em 07/12 e implementado no PR #182.</i><br><span class="orig">Origem: /workspace/mooduo-visual/cloud-dashboard/png/v2-390-gaveta.png · cópia: imagens/console-gaveta-390.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/console-painel-estados-1440.png" alt="Console, Painel: estados vazio, carregando e erro"><figcaption><b>Console, Painel: estados vazio, carregando e erro</b> · Computador (1440 px)<br><i>Protótipo do Design, aprovado pelo Italo em 07/12 e implementado no PR #182.</i><br><span class="orig">Origem: /workspace/mooduo-visual/cloud-dashboard/png/v2-estados-1440.png · cópia: imagens/console-painel-estados-1440.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/console-painel-suporte-1440-implementado.png" alt="Console, Painel (Suporte) como ficou"><figcaption><b>Console, Painel (Suporte) como ficou</b> · Computador (1440 px)<br><i>Print da implementação (PR #182).</i> Recorte do topo; a tela inteira está no arquivo.<br><span class="orig">Origem: /workspace/mooduo-visual/cloud-dashboard/implementado/exemplo-suporte-1440.png · cópia: imagens/console-painel-suporte-1440-implementado.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/console-clientes-1440.png" alt="Clientes (lista)"><figcaption><b>Clientes (lista)</b> · Computador (1440 px)<br><i>Protótipo do Design, implementado no PR #196.</i><br><span class="orig">Origem: /workspace/mooduo-visual/cloud-dashboard/telas-lateral/png/clientes-1440.png · cópia: imagens/console-clientes-1440.png</span></figcaption></figure>
<figure class="fig m"><img src="imagens/console-clientes-390-implementado.png" alt="Clientes (lista)"><figcaption><b>Clientes (lista)</b> · Celular (390 px)<br><i>Print da implementação, com o acabamento do PR #212.</i> Recorte do topo; a tela inteira está no arquivo.<br><span class="orig">Origem: /workspace/mooduo-visual/cloud-dashboard/implementado/telas-lateral-acabamento/clientes-390.png · cópia: imagens/console-clientes-390-implementado.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/console-cliente-ficha-1440.png" alt="Ficha do cliente, com &quot;Abrir o login&quot;"><figcaption><b>Ficha do cliente, com &quot;Abrir o login&quot;</b> · Computador (1440 px)<br><i>Protótipo do Design, implementado no PR #196.</i><br><span class="orig">Origem: /workspace/mooduo-visual/cloud-dashboard/telas-lateral/png/cliente-ficha-1440.png · cópia: imagens/console-cliente-ficha-1440.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/console-vendas-1440.png" alt="Vendas (kanban do funil)"><figcaption><b>Vendas (kanban do funil)</b> · Computador (1440 px)<br><i>Protótipo do Design, implementado no PR #196.</i><br><span class="orig">Origem: /workspace/mooduo-visual/cloud-dashboard/telas-lateral/png/vendas-1440.png · cópia: imagens/console-vendas-1440.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/console-negociacao-ficha-1440.png" alt="Ficha da negociação"><figcaption><b>Ficha da negociação</b> · Computador (1440 px)<br><i>Protótipo do Design, implementado no PR #196.</i><br><span class="orig">Origem: /workspace/mooduo-visual/cloud-dashboard/telas-lateral/png/negociacao-ficha-1440.png · cópia: imagens/console-negociacao-ficha-1440.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/console-implantacao-1440.png" alt="Implantação (lista agrupada por etapa)"><figcaption><b>Implantação (lista agrupada por etapa)</b> · Computador (1440 px)<br><i>Protótipo do Design, implementado no PR #196.</i><br><span class="orig">Origem: /workspace/mooduo-visual/cloud-dashboard/telas-lateral/png/implantacao-1440.png · cópia: imagens/console-implantacao-1440.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/console-implantacao-ficha-1440.png" alt="Ficha da implantação"><figcaption><b>Ficha da implantação</b> · Computador (1440 px)<br><i>Protótipo do Design, implementado no PR #196.</i><br><span class="orig">Origem: /workspace/mooduo-visual/cloud-dashboard/telas-lateral/png/implantacao-ficha-1440.png · cópia: imagens/console-implantacao-ficha-1440.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/console-suporte-1440.png" alt="Suporte (fila por SLA)"><figcaption><b>Suporte (fila por SLA)</b> · Computador (1440 px)<br><i>Protótipo do Design, implementado no PR #196.</i><br><span class="orig">Origem: /workspace/mooduo-visual/cloud-dashboard/telas-lateral/png/suporte-1440.png · cópia: imagens/console-suporte-1440.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/console-chamado-ficha-1440.png" alt="Ficha do chamado"><figcaption><b>Ficha do chamado</b> · Computador (1440 px)<br><i>Protótipo do Design, implementado no PR #196.</i><br><span class="orig">Origem: /workspace/mooduo-visual/cloud-dashboard/telas-lateral/png/chamado-ficha-1440.png · cópia: imagens/console-chamado-ficha-1440.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/console-agenda-1440.png" alt="Agenda (semana)"><figcaption><b>Agenda (semana)</b> · Computador (1440 px)<br><i>Protótipo do Design, implementado no PR #196.</i><br><span class="orig">Origem: /workspace/mooduo-visual/cloud-dashboard/telas-lateral/png/agenda-1440.png · cópia: imagens/console-agenda-1440.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/console-demos-1440.png" alt="Demos"><figcaption><b>Demos</b> · Computador (1440 px)<br><i>Protótipo do Design, implementado no PR #196.</i><br><span class="orig">Origem: /workspace/mooduo-visual/cloud-dashboard/telas-lateral/png/demos-1440.png · cópia: imagens/console-demos-1440.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/console-configuracoes-1440.png" alt="Configurações (equipe e papéis)"><figcaption><b>Configurações (equipe e papéis)</b> · Computador (1440 px)<br><i>Protótipo do Design, implementado no PR #196.</i> Recorte do topo; a tela inteira está no arquivo.<br><span class="orig">Origem: /workspace/mooduo-visual/cloud-dashboard/telas-lateral/png/configuracoes-1440.png · cópia: imagens/console-configuracoes-1440.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/console-estados-1440.png" alt="Estados das telas (vazio, carregando, erro, sem permissão)"><figcaption><b>Estados das telas (vazio, carregando, erro, sem permissão)</b> · Computador (1440 px)<br><i>Protótipo do Design, implementado no PR #196.</i><br><span class="orig">Origem: /workspace/mooduo-visual/cloud-dashboard/telas-lateral/png/estados-1440.png · cópia: imagens/console-estados-1440.png</span></figcaption></figure>
</div>

**O que falta no console (para o Claude implementar em fases):**

1. Tabelas próprias da etapa C3 [Decidido, só 4]: `equipe`, `acesso_base_log`, `telemetria_instancia`, vínculo cliente ↔ tenant (`crm_cliente_tenant`: parceiro, subdomínio, ramo, versão do plano contratada, situação, pilha, contratado em, saída prevista).
2. Ligar Vendas ao `mooduo_crm` e os planos ao `mooduo_planos` (quando existirem).
3. **Nova área "Assinaturas" [Proposta, a confirmar] (AC-34):** lista de assinaturas (cliente, plano, versão, valor, periodicidade, situação, próxima cobrança, dias em atraso), com ações **Estender teste**, **Aplicar condição especial** (com motivo e registro), **Suspender/Reativar** (pede confirmação), **Converter teste em cliente**. Visível para gerente/admin e vendedor; técnico e suporte não veem valores (D7).
4. Mostrar na ficha do cliente os **teste em andamento** vindos do site (D7 do Design do site): pedido, confirmado, ativo, último dia, encerrado, contratado.
5. Saúde dos clientes pela telemetria (batimento central → console, só metadados) quando aprovada (AC-24).
6. Métricas reais (metas, SLA, prioridades, etapas do funil): continuam em **estado vazio** até o Italo definir (AC-23). **Não inventar números.**

**Wireframe: Painel do console (visão Suporte, computador) [Existe, referência]**

```text
┌────────────┬─────────────────────────────────────────────────────────────────────────┐
│ [■□] Mooduo│ Painel                       [Buscar...  Ctrl K]                 (CM)   │
│Cloud·Equipe├─────────────────────────────────────────────────────────────────────────┤
│            │ ┌─────────────────────────────────────────────────────────────────────┐ │
│ TRABALHO   │ │ Bom dia, Carla. 12 chamados abertos.       (meta: estado vazio)     │ │
│ ▸ Painel   │ └─────────────────────────────────────────────────────────────────────┘ │
│ ▸ Clientes │ Visão [Vendedor|Implantador|Técnico|Suporte]   [Meus|Todos]             │
│ ▸ Vendas   │ ┌────────┐ ┌────────┐ ┌────────┐ ┌────────┐                             │
│ ▸ Implant. │ │Abertos │ │Atrasad.│ │Atenção │ │Visitas │                             │
│ ▸ Suporte  │ │  12    │ │   2    │ │   3    │ │ hoje 4 │                             │
│ ▸ Agenda   │ └────────┘ └────────┘ └────────┘ └────────┘                             │
│ ▸ Demos    │ ┌───────────────────────────────────────┐ ┌─────────────────────┐       │
│            │ │ Fila: cliente · assunto · SLA · (sit.)│ │ Chamados por sit.   │       │
│ Configur.  │ │ ...                                   │ │ (rosca)             │       │
│ Sair       │ └───────────────────────────────────────┘ └─────────────────────┘       │
│ (CM) Carla │ ┌───────────────────────────────────────┐ ┌─────────────────────┐       │
│ Suporte    │ │ Saúde dos clientes (Sem sincronização)│ │ Visitas e demos     │       │
│            │ └───────────────────────────────────────┘ └─────────────────────┘       │
└────────────┴─────────────────────────────────────────────────────────────────────────┘
   lateral verde #0B6B57 232px · cards 8px · controles 4px · situação em pílula
```

### B4. Base central (ERP interno da Mooduo)

**[Existe]:** perfil `mooduo_interno` (ramo `servicos`, só NFS-e, Simples Nacional, Porto Velho/RO), com módulos core, settings, studio, clientes, catálogo, serviços, financeiro, fatura, fiscal_br, e-mail e mensagens; varejo, PDV, estoque, entrada, escrituração, frete, ramos e o Site do cliente **proibidos**; rotas de varejo com 404; `criar-empresa --perfil mooduo_interno` sem demo. **Não feito:** ocultar Vendas e Compras na grade (etapa 1b, [Protegido], AC-22).

**O que falta: três módulos novos** (todos `on_demand: true`, para não entrar nas bases dos clientes), com telas no padrão do ERP (XML estilo Odoo, `docs/ui/PADRAO_FORMS.md`):

#### B4.1 Planos (`mooduo_planos`)

- **Lista de planos:** código, nome, versão publicada vigente, preço mensal, preço anual, visível no site, ordem, situação (pílula: Rascunho, Publicada, Encerrada, Arquivado).
- **Ficha do plano** (título = nome; botões inteligentes: Versões, Assinaturas):
    - Grupo **Identidade:** código* (estável, `^[a-z0-9-]+$`, imutável), nome*, resumo.
    - Aba **Versões:** sub-lista (número, estado, válido de, válido até, trial dias). Botões de fluxo da versão: **Publicar** (verde), **Nova versão**, **Encerrar**.
- **Ficha da versão** (depois de publicada, preço, limites, itens e campos fiscais **não mudam**; mudar = nova versão) [Registrado no plano da base central]:
    - Grupo **Vigência:** válido de*, válido até, trial (dias).
    - Grupo **Site:** visível no site, ordem, destaque, selo, rótulo do botão, link do botão.
    - Aba **Preços:** periodicidade (mensal/anual), valor (centavos, ≥ 0; 0 = grátis), moeda BRL; um por periodicidade.
    - Aba **Limites:** chave (usuários, empresas, PDVs, notas por mês, armazenamento em GB...), tipo, valor ou "ilimitado", rótulo no site.
    - Aba **Módulos e add-ons:** tipo (módulo/add-on), módulo (validado contra os manifestos), rótulo, incluído, valor do add-on, periodicidade do add-on, ramo (vazio = todos), ordem.
    - Aba **Fiscal:** item LC 116 (01.05), código de tributação nacional (010501), NBS (1.1506.21.00), descrição fiscal ("optante pelo Simples Nacional"), conta de receita, conta de receita diferida, taxa de implantação, reajuste (índice, data-base), desconto (tipo, prazo). [Campos do parecer do Contador; valores a confirmar com o Fiscal]
    - Aba **Gateways:** id externo por gateway (Stripe exige; Asaas não tem objeto de plano).
- **Validações ao publicar:** preço presente, ao menos 1 módulo, módulos existentes e instaláveis, sem sobreposição de vigência.

**Wireframe: ficha da versão do plano (ERP interno)**

```text
┌──────────────────────────────────────────────────────────────────────────────────────┐
│ ⊞ Planos   Planos  Assinaturas  Configuração                     (Tudo sincronizado) │
├──────────────────────────────────────────────────────────────────────────────────────┤
│ Planos / [Plano 2] / Versão 3                                      ‹ 3 / 3 ›         │
│ [Publicar] (Nova versão) (Encerrar)              ( Rascunho > Publicada > Encerrada )│
│ ┌──────────────────────────────────────────────────────────────────────────────────┐ │
│ │ [Plano 2] · Versão 3                                    [Assinaturas 0]          │ │
│ │ VIGÊNCIA                          SITE                                           │ │
│ │ Válido de*   [01/01/2027]         Visível no site  [●━]                          │ │
│ │ Válido até   [__________]         Ordem [2]  Destaque [●━]  Selo [Mais escolhido]│ │
│ │ Trial (dias) [3]                  Botão [Começar teste]                          │ │
│ │ ┌ Preços ┬ Limites ┬ Módulos e add-ons ┬ Fiscal ┬ Gateways ┬ Outras inform. ┐    │ │
│ │ │ Periodicidade │ Valor             │ Moeda │                               │    │ │
│ │ │ Mensal        │ [preço a definir] │ BRL   │                               │    │ │
│ │ │ Anual         │ [preço a definir] │ BRL   │                               │    │ │
│ │ │ + Adicionar linha                                                         │    │ │
│ │ └───────────────────────────────────────────────────────────────────────────┘    │ │
│ └──────────────────────────────────────────────────────────────────────────────────┘ │
└──────────────────────────────────────────────────────────────────────────────────────┘
```

#### B4.2 CRM mínimo (`mooduo_crm`)

- **Leads:** nome, e-mail, telefone, empresa, ramo, mensagem, origem (site, indicação, teste), plano de interesse, estado (novo, demo, proposta, fechado, perdido), responsável, parceiro (quando vira cliente), anonimizado em.
- **Consentimentos** (só leitura): finalidade, versão do texto, data/hora, IP, navegador.
- Ação **Anonimizar** (pedido do titular): apaga nome, e-mail e telefone, mantém a linha e as datas.
- O console usa estes dados no kanban de Vendas.

#### B4.3 Site da Mooduo (`mooduo_institucional`)

| Tela | Campos | Observação |
|---|---|---|
| **Dados públicos** (1 por empresa) | WhatsApp, e-mail público, telefone público, mostrar endereço, encarregado (nome*, e-mail*, canal, designado em), link da demo, link de entrar, redes | Razão social, CNPJ, endereço, logo e slogan **vêm da empresa** (não se repetem aqui) |
| **Ramos do site** | ramo (de `ATIVIDADES`), rótulo comercial, 3 linhas "já vem com", ordem, visível | Texto de marketing editável |
| **Documentos legais** | tipo (privacidade/termos), número, texto (formatação restrita), vigente de, publicado em, sha256 | Imutável depois de publicado |
| **Rodapé** | colunas, links, texto legal | Definido dentro da Mooduo [Decidido] |
| **Publicar site** | número, criado em, criado por, vigente, situação do purge (pendente/ok/falhou) | Botão **Publicar site** (valida e grava o snapshot); **Reverter** para uma publicação anterior; aviso "Dados da empresa mudaram desde a última publicação" com **Republicar** |

**Validações que bloqueiam a publicação [Registrado]:** razão social e CNPJ válidos; regime, UF e município preenchidos; encarregado preenchido; política de privacidade vigente; WhatsApp ou e-mail público; nenhum texto com marcador `[...]`; todo plano exibido com versão publicada vigente, preço e ao menos 1 módulo; módulos existentes; ramos existentes; nenhuma imagem com nome de cliente real.

**Wireframe: Publicar site (ERP interno)**

```text
┌──────────────────────────────────────────────────────────────────────────────────────┐
│ ⊞ Site da Mooduo  Dados públicos  Ramos  Documentos  Rodapé  Publicações             │
├──────────────────────────────────────────────────────────────────────────────────────┤
│ Publicações                                     [Publicar site]                      │
│ ┌──────────────────────────────────────────────────────────────────────────────────┐ │
│ │ ⚠ Os dados da empresa mudaram desde a publicação 12.          (Republicar)       │ │
│ └──────────────────────────────────────────────────────────────────────────────────┘ │
│ Nº │ Criada em        │ Por     │ Vigente │ Cache        │                           │
│ 12 │ dd/mm/aaaa hh:mm │ Ana T.  │ (Sim)   │ (Ok)         │ Ver · Reverter            │
│ 11 │ dd/mm/aaaa hh:mm │ Ana T.  │         │ (Ok)         │ Ver · Reverter            │
│                                                                                      │
│ Ao publicar com pendência:                                                           │
│ ┌──────────────────────────────────────────────────────────────────────────────────┐ │
│ │ ✕ Não publicado. Falta: encarregado de dados · [Plano 3] sem preço ·             │ │
│ │   texto com marcador "[A DEFINIR]" no Ramo "Oficina".                            │ │
│ └──────────────────────────────────────────────────────────────────────────────────┘ │
└──────────────────────────────────────────────────────────────────────────────────────┘
```


---

## 5. Fluxos principais

### F1. Visitante → teste → assinatura

```text
 VISITANTE (mooduo.com.br)            SITE / BASE CENTRAL                PILHA DO CLIENTE
 ─────────────────────────            ───────────────────                ────────────────
 1 Abre a Home, vê ramos e planos
 2 [Testar grátis por 3 dias] ───────► /teste passo 1: CNPJ
                                       consulta pública do CNPJ (AC-11)
                                       já tem conta? ── sim ──► "Entrar →"
 3 Escolhe ramo e apps (passo 2)
 4 Nome, e-mail, WhatsApp, endereço ─► grava pedido de teste + lead (origem "teste")
   e aceite (passo 3)                  + consentimento (versão dos termos)
                                       envia e-mail de validação (link 24 h, uso único)
 5 "Confira seu e-mail"
 6 Clica "Confirmar e acessar" ──────► confirma o e-mail ─────────────► cria a base
                                       (momento exato: AC-12)            <cliente>.mooduo.com.br
                                                                         com os apps escolhidos,
                                                                         fiscal em homologação (AC-13)
 7 Cria a senha (primeiro acesso) ◄─────────────────────────────────────  /primeiro-acesso
 8 Usa o sistema com a faixa "Teste: faltam N dias" (AC-21)
   Console: o teste aparece na ficha/lead de Vendas (pedido, confirmado, ativo, último dia)
 9 Último dia: e-mail "Seu teste termina hoje" + faixa em âmbar
10 [Contratar] ──────────────────────► cloud.mooduo.com.br/conta/assinar (AC-14)
                                       cria a conta da área do cliente (Titular = e-mail do teste)
                                       exige ativar 2FA → escolhe plano → paga
                                       webhook do gateway confirma ──────► base vira "Ativa",
                                                                          faixa some, dados mantidos
11 Não contratou: "Teste encerrado"; dados guardados [N] dias; depois exclusão ou anonimização
```

Regras: um teste por CNPJ (proposta: também por e-mail; AC-12); a base do teste **vira** a base do cliente sem perder dados; nenhum dado do teste vai para outro cliente.

### F2. Login com 2FA

```text
 CLIENTE (cloud.mooduo.com.br/conta)                    EQUIPE (console e base central)
 ───────────────────────────────────                    ───────────────────────────────
 1 /conta/entrar: e-mail + senha                        1 Abre o console
   errado → "E-mail ou senha incorretos." (conta          Cloudflare Access pede o e-mail
   no limite de tentativas)                               e o código de uso único (ou IdP+MFA)
 2 senha certa → sessão "pendente de 2FA" (10 min)      2 O console valida o JWT do Access
   2FA não ativo e obrigatório? → /ativar-2fa             sem JWT → 401; fora da equipe → 403
     QR + chave → código → 10 códigos de recuperação    3 Papéis da tabela "equipe" definem
     → [Já guardei]                                       a lateral e as permissões
 3 /conta/entrar/codigo: código do app ou de            4 Base central (ERP interno): login do
   recuperação → confere (TOTP de 30 s, não reusa)        ERP + 2FA obrigatório
   inválido → erro no campo (400, aria-invalid)         5 Base de um cliente: só com o acesso
 4 Sessão completa (cookie Secure, HttpOnly,              de suporte que o cliente liberou
   SameSite=Lax), redireciona ao Início                   (usuário temporário + 2FA); o console
 5 Perdeu o celular: código de recuperação;               registra quem e quando ao clicar
   sem códigos → suporte confere identidade e             "Abrir o login"
   zera o 2FA (registro no histórico)
```

### F3. Cliente ativando módulos

```text
 1 Área do cliente › Módulos (papel Titular ou Técnico)
 2 Abre o cartão "Oficina mecânica" → painel: o que faz, "Liga junto: Serviços", preço
      ├─ incluído no plano ──────────────► [Ligar]
      ├─ add-on ─────────────────────────► mostra o valor e a cobrança proporcional (AC-09)
      │                                    → confirma (senha ou 2FA se gerar cobrança)
      └─ fora do plano ──────────────────► [Ver planos que incluem] → F1 passo 10 (troca)
 3 Grava "pedido de módulo" na base central (quem, quando, módulo, valor)
 4 Tarefa na pilha do cliente instala/liga o módulo (dependências pelos manifestos)
      ├─ ok ─► cartão "Ligado"; o app aparece na grade do ERP; histórico na conta
      └─ falha ─► "Nada foi alterado. Tentar de novo" + chamado automático no console
 5 Desligar: confirma, o app some da grade, os dados ficam guardados
```

### F4. Equipe gerenciando clientes

```text
 VENDEDOR                         IMPLANTADOR                     SUPORTE / TÉCNICO
 ────────                         ───────────                     ─────────────────
 Lead (site/teste/indicação)
  → Demo (abre só a DEMO)
  → Proposta
  → [Marcar como ganha] ────────► Cliente "Em implantação"
                                  + implantação com 5 etapas:
                                  1 Certificado A1
                                  2 Importação
                                  3 Homologação
                                  4 Treinamento
                                  5 Produção ──────────────────► Cliente "Ativo"
                                                                 Fila de chamados (SLA a definir)
                                                                 Cliente libera o acesso no ERP
                                                                 → "Abrir o login" (registro de
                                                                   quem e quando) → atende
                                                                 Saúde: versão, última sinc.,
                                                                 validade do A1, NF-e rejeitadas
 Gerente/admin: Configurações (equipe, papéis), Assinaturas (estender teste, suspender) [AC-34]
```

### F5. Equipe publicando o site

```text
 1 Base central: edita planos (nova versão), dados públicos, ramos, documentos, rodapé
 2 [Publicar site] → valida (bloqueia com a lista do que falta)
 3 Grava a publicação (número, sha256, conteúdo) → troca atômica dos arquivos do snapshot
 4 Pede ao Cloudflare a limpeza do cache pela etiqueta "inst" (se falhar, tenta de novo
   a cada minuto até 10 vezes; a defasagem máxima é de 60 s)
 5 Se algo der errado: [Reverter] para a publicação anterior
```

---

## 6. Planos e módulos (somente o que está registrado)

### 6.1 Planos

- **Não há planos, preços nem limites decididos.** O protótipo do site tem três cards com marcadores: **[Plano 1]**, **[Plano 2]** (destacado) e **[Plano 3]**, todos com **[preço a definir]** e "Falar sobre este plano" pelo WhatsApp. Ids de exemplo no protótipo: `essencial`, `completo`, `filiais` (só ids de rascunho, não nomes aprovados).
- **Registrado sobre o modelo** (plano da base central, rev 1.1 com revisão do Integrações):
    - plano com **código estável** + **versões**; a assinatura aponta para a **versão contratada**; reajuste é versão nova e não muda assinaturas existentes;
    - **preço anual é preço próprio**, não desconto (no Asaas, assinatura com desconto não recebe a oferta de Pix Automático);
    - valores em **centavos inteiros**; 0 = grátis; o teste fica em `trial_dias`;
    - limites tipados e abertos (`usuarios`, `empresas`, `pdvs`, `notas_mes`, `armazenamento_gb`...);
    - módulos do plano pelo **código do módulo** (receita separável), com ramo opcional;
    - campos fiscais da NFS-e da Mooduo: item LC 116 1.05, código nacional 010501, NBS 1.1506.21.00, texto "optante pelo Simples Nacional", contas de receita e de receita diferida;
    - plano anual: **NFS-e mensal** e receita apropriada 1/12 por mês (parecer do Contador; Fiscal confirma).
- **Teste grátis:** 3 dias (pedido do Italo, 07/12/2026 16:20), configurável em `teste.dias`.
- **Saída do cliente:** 90 dias; guarda legal de 5 anos dos documentos fiscais [Decidido].
- **Em aberto (AC-07 a AC-10):** nomes, preços, limites, itens, se o preço varia por ramo (recomendação registrada: **não**, só os módulos mostrados), taxa de implantação, fidelidade, periodicidade do add-on, régua de inadimplência, gateway.

### 6.2 Ramos

**Ramos do site (8 + "Outro") [Design, a confirmar]:** Restaurante · Varejo · Loja de roupas · Salão de beleza · Barbearia · Pet shop · Oficina · Refrigeração · Outro ramo.

**Ramos do cadastro (`segmentos.ATIVIDADES`) [Existe]:**

| Grupo | Ramos |
|---|---|
| Varejo | Loja em geral · Mercado, mercearia e conveniência · Pet shop · Oficina mecânica e autopeças · Refrigeração (peças e assistência) · Assistência técnica (celular e eletrônicos) · Loja de roupas e vestuário · Farmácia e drogaria · Materiais de construção · Atacado e distribuição |
| Restaurante | Restaurante · Lanchonete e fast food · Pizzaria e delivery · Bar e choperia · Padaria e confeitaria |
| Serviços | Serviços em geral · Salão de beleza e estética · Barbearia · Clínica e consultório · Academia e estúdio · Escritório, contabilidade e consultoria · Transportadora e logística |

**Sugestão de apps por ramo (passo 2 do teste) [Proposta do Design, a confirmar] (AC-06):**

| Ramo | Apps sugeridos |
|---|---|
| Restaurante | Restaurante, Estoque, Compras, Financeiro, Fiscal |
| Varejo | PDV Varejo, Estoque, Compras, Entrada de mercadoria, Financeiro, Fiscal |
| Loja de roupas | Loja de roupas, PDV, Estoque, Financeiro, Fiscal |
| Salão / Barbearia | o app do ramo, Financeiro, Fiscal |
| Pet shop | Pet shop, PDV, Estoque, Financeiro, Fiscal |
| Oficina | Oficina, Estoque, Compras, Financeiro, Fiscal |
| Refrigeração | Refrigeração, Estoque, Financeiro, Fiscal |
| Outro | Vendas, Compras, Estoque, Financeiro, Fiscal |

Sempre incluídos: **Catálogo, Clientes e Configurações**.

### 6.3 Módulos existentes (nomes dos manifestos)

| Grupo | Módulos (`display_name`) |
|---|---|
| Núcleo (sempre) | Núcleo, Configurações, Sincronização, Studio, Cadastro de Produto (Catálogo), Clientes, Financeiro, Faturas, Mensagens e atividades |
| Vendas e PDV | PDV (base), PDV Varejo, PDV Restaurante, Entregas, Loja de roupas, Locação |
| Compras e estoque | Entrada de mercadoria, Estoque, Notas recebidas (DF-e) |
| Fiscal | Fiscal (NF-e, NFC-e, CT-e, MDF-e, NFS-e Nacional), Escrituração SPED |
| Serviços e ramos | Serviços (O.S. e agenda), Salão de beleza, Barbearia, Pet shop e banho e tosa, Oficina mecânica, Refrigeração |
| Logística | Frete (o site fala só de "cotação e controle de frete") |
| Integrações | E-mail, WhatsApp (API oficial da Meta), InfinitePay, 99Food, 99 Entrega, Correios, Uber Direct |
| Site do cliente | Site (`mooduo_website`) |

Na área do cliente, a lista vem dos manifestos (`load_manifests()`), nunca de uma lista escrita à mão. Quais módulos são vendáveis, incluídos ou add-on é decisão do Italo (AC-07).


---

## 7. Identidade visual

### 7.1 Tokens (iguais no site, no cloud e no console)

| Token | Valor | Uso |
|---|---|---|
| Verde Mooduo (primária) | `#0B6B57` | botão principal, item ativo, interruptor, marca; no site, **só CTAs e links** |
| Verde hover / pressionado | `#08513F` / `#063F31` | estados do botão |
| Verde suave | `#E2F0EC` / `#EEF5F2` | seleção, hover de linha |
| Link (ERP e console) | `#0062CC` | links; no site o link usa o verde (decisão do Design: uma cor de destaque só) |
| Foco | `#0A7AFF` | anel de foco de 2px, afastado 3px |
| Fundo | `#F5F5F7` | página, seções alternadas |
| Superfície | `#FFFFFF` | cards, barra, sheet |
| Texto / texto secundário | `#1D1D1F` / `#636366` | |
| Borda / borda forte | `#E1E1E6` / `#8A8A8E` (site: `#C7C7CC` no botão secundário) | |
| Sucesso | `#14703F` sobre `#E3F2E8` | Ativa, Paga, Feito, No ar |
| Aviso | `#8A5300` sobre `#FCEFD6` | Pendente, Em teste último dia, Atenção |
| Perigo | `#B42318` sobre `#FDECEA` | Vencida, Suspensa, erro |
| Info | `#0062CC` sobre `#E5F0FC` | Em teste, Demo |

**Proibido em tela nova** (regra "sem Claude", Italo 07/12/2026): fundo creme `#F6F5F1`, borda `#E3E1DA`, bege, terracota, serifa editorial, gradiente, sombra difusa, ilustração orgânica.

### 7.2 Raios, etiquetas e sombra (padrão deste projeto)

| Elemento | Raio |
|---|---|
| **Cards, sheets, telas do sistema, kanban, modais** | **8px** |
| **Controles**: botões, campos, busca, segmentos, itens de menu, quadrados de ícone | **4px** |
| **Etiquetas de situação** (status, facetas da busca, contadores) | **pílula** (`border-radius: 999px`) |

- Pílula **só** para situação e etiqueta; nunca em botão.
- **Sem sombra**: a separação é borda de 1px `#E1E1E6`.
- Divergência resolvida: o protótipo do site usa card de 6px e "sem pílula"; **este documento adota 8px e pílula nas etiquetas**, como pedido (AC-29). O login do ERP ainda tem raio grande e sombra no cartão (`--mooduo-radius-lg`, `--mooduo-shadow-lg`); as telas novas do cloud **não** copiam isso, e trocar o login do ERP é [Protegido].

### 7.3 Tipografia e medidas

- Fonte: `-apple-system, "SF Pro Text", Inter, system-ui, sans-serif` (Inter variável **local**, sem Google Fonts). Pesos 400, 500, 600 (wordmark 700, `letter-spacing: -0.045em`).
- **ERP, cloud e console:** corpo 13px; títulos 24/18/15px peso 600; apoio 12px; números `tabular-nums`; barra 48px (cloud cliente 56px [Proposta]); linha de lista 40px; toque ≥ 36px (≥ 44px no celular).
- **Site:** h1 60/1.04 (−0.038em), h2 40/1.1, h3 18, corpo 17/1.6, lead 20, rótulo 13; no celular h1 40, h2 30, corpo 16. Grade de 12 colunas, máx. 1200px, gutter 32px, margem 32px (20px no celular); seção 128px (104px até 1080px, 80px no celular); topo 64px (56px no celular).
- Datas `dd/mm/aaaa`, hora 24 h, moeda `R$ 1.234,56`, fuso de Porto Velho/Manaus (UTC-4) nas telas da Mooduo.

### 7.4 Marca

- Símbolo: quadrado cheio + quadrado vazado (verde `#0B6B57`); wordmark "Mooduo". O **vetor oficial ainda não chegou**; o atual é reconstrução (AC-20).
- Ícones dos apps: os mesmos do ERP (`APP_ART`/macro `app_icon` de `_ui.html`, importados sem editar).
- Imagens do site e do cloud só com a empresa **TESTE** (refazer qualquer print com dado real antes de publicar).

### 7.5 Componentes que se repetem

| Componente | Regra |
|---|---|
| Botão principal | verde, texto branco, 4px, altura 34px (44px "lg"); um por tela |
| Botão secundário | branco, borda forte, 4px |
| Botão de risco | contorno e texto em perigo, numa "zona de risco" separada; confirmação |
| Campo | rótulo acima (celular) ou ao lado, `*` vermelho no obrigatório, dica embaixo, erro no campo com `aria-invalid` |
| Card KPI | quadrado de ícone 36px (normal, aviso, perigo), número `tabular-nums`; o card inteiro é link |
| Estado vazio | centralizado, ícone em círculo de 56px, título 15/600, uma frase, uma ação; pode ser boa notícia |
| Carregando | blocos `#EDEDF0` do tamanho final, `aria-busy`, sem pulso com `prefers-reduced-motion` |
| Erro de bloco | só o bloco, borda esquerda vermelha de 3px, motivo simples, "Tentar de novo" |
| Dado inexistente | pílula neutra "Sem sincronização"/"Sem informação", nunca zero |

---

## 8. Integração entre o site, o cloud e o app

### 8.1 Endereços

| Host | Serviço | Proteção | Situação |
|---|---|---|---|
| `mooduo.com.br` | app público do site (snapshot) | pública; cache Cloudflare | [Proposta, a confirmar] (AC-02 lista os nomes) |
| `www.mooduo.com.br` | redireciona 301 para a raiz | regra do Cloudflare | proposta |
| `cloud.mooduo.com.br` | `mooduo_cloud` (cliente) + `mooduo_console` (equipe) | login + 2FA / Access | console [Existe]; divisão por caminho AC-01 |
| `interno.mooduo.com.br` | base central (ERP interno) | Access + login do ERP + 2FA | nome AC-02 |
| `app.mooduo.com.br` | ERP em produção hoje | login do ERP (2FA obrigatório para admin) | [Existe] |
| `<cliente>.mooduo.com.br` | ERP de cada cliente | login do ERP do cliente | [Decidido] como destino; futuro |
| `demo.` ou `teste.mooduo.com.br` | demonstração | login do ERP | AC-03 |

Um nível só de subdomínio (o certificado gratuito cobre o primeiro nível); nunca `<cliente>.cloud.mooduo.com.br`. Nomes reservados não viram cliente.

### 8.2 Como os dados passam

```text
┌──────────────────────────────── BASE CENTRAL (Postgres) ─────────────────────────────────┐
│ core.company · plano_* · crm_lead · inst_* · svc_ordem · svc_agendamento                 │
│ assinatura e cobrança (futuro) · equipe · acesso_base_log · vínculo cliente ↔ base       │
└──────▲───────────────────▲────────────────────▲────────────────────▲─────────────────────┘
       │ snapshot (leitura) │ lê/grava            │ lê + 4 tabelas     │ edita
       │ + INSERT lead/teste│ (mooduo_portal)     │ (mooduo_console)   │ (ERP interno)
┌──────┴───────────┐ ┌──────┴───────────┐ ┌───────┴──────────┐ ┌───────┴──────────┐
│ mooduo.com.br    │ │ cloud /conta     │ │ cloud console    │ │ interno.mooduo   │
│ site público     │ │ área do cliente  │ │ equipe (Access)  │ │ ERP da Mooduo    │
└──────┬───────────┘ └──────┬───────────┘ └───────┬──────────┘ └──────────────────┘
       │ /entrar            │ Abrir o sistema     │ Abrir o login (303; registra quem/quando)
       ▼                    ▼                     ▼
┌──────────────────────────────────────────────────────────────────────────────────────────┐
│ ERP: app.mooduo.com.br hoje · <cliente>.mooduo.com.br no futuro                          │
│ o cliente libera o "Acesso do suporte Mooduo" · pedidos de módulo são aplicados aqui     │
│ batimento só com metadados → console · webhooks do gateway → base central                │
└──────────────────────────────────────────────────────────────────────────────────────────┘
```

### 8.3 Regras de integração

1. **Sem sessão compartilhada entre hosts.** Cada host tem o próprio login. Links entre eles levam à tela de login de destino; nunca passam senha, token ou cookie na URL.
2. **Site → base central:** só leitura do snapshot publicado; escrita apenas de lead, consentimento e pedido de teste, pelo papel `mooduo_site` (`INSERT` e nada mais).
3. **Área do cliente → base central:** papel `mooduo_portal`, sempre filtrado pela conta do cliente (RLS por conta); nunca lê dado de outro cliente nem da equipe.
4. **Área do cliente → ERP do cliente:** só por **pedidos** (módulo, exportação) executados por uma tarefa na pilha do cliente, com registro; nunca por acesso direto ao banco do cliente.
5. **Console → ERP do cliente:** só "Abrir o login" (303 para `/login`), com registro de quem e quando; a entrada depende do acesso liberado pelo cliente [Decidido].
6. **ERP do cliente → console:** batimento a cada 15 min, **só metadados** (versão, última sincronização, validade do A1 por CNPJ, contagem de NF-e rejeitadas por código, backlog, último backup); nunca chave de acesso, valor de nota, nome ou CPF (AC-24).
7. **Gateway → base central:** webhooks com segredo verificado em tempo constante, idempotência pelo id do evento, fila durável, reconciliação diária, sem confiar na ordem; o id externo é só referência.
8. **Situação da assinatura → ERP:** "Suspensa" bloqueia o acesso (tela "Assinatura suspensa" com link para Cobrança); nada é apagado.
9. **Enquanto só existir `app.mooduo.com.br`:** o vínculo cliente ↔ base aponta para ele (campo `url_sistema`), e a área do cliente mostra esse endereço (AC-04).

---

## 9. Requisitos não funcionais

### 9.1 LGPD

- **Papéis:** a Mooduo é **controladora** dos leads, dos contatos dos clientes e das contas da área do cliente; é **operadora** dos dados dentro das bases dos clientes.
- **Encarregado (DPO):** o administrador da Mooduo [Decidido]; nome e e-mail publicados no rodapé e na política (faltam os dados, AC-17).
- **Consentimento** do lead e do teste: caixa não marcada por padrão; grava finalidade, versão do texto, data/hora, IP e navegador; versão imutável do documento.
- **Minimização:** o formulário pede só o necessário; a telemetria leva só metadados; prints só com TESTE.
- **Retenção:** lead 12 meses ou até o pedido de exclusão (proposta, AC-18); teste encerrado: [N] dias (AC-12); cliente que sai: 90 dias para exportar; documentos fiscais: 5 anos [Decidido].
- **Direitos do titular:** canal no site e na área do cliente; exclusão = anonimização da linha (não apagar o registro).
- **Logs de acesso:** 6 meses quando valer o Marco Civil (art. 15) para o serviço (AC-18); trilha de quem abriu a base de cada cliente visível ao próprio cliente.
- **Sem analytics, pixel ou cookie não essencial** sem decisão do Italo; assim não há banner de cookies.
- **Contrato/DPA e termo de consentimento do A1** antes do primeiro cliente real (pendente com advogado).

### 9.2 Segurança

- Console inteiro atrás do **Cloudflare Access** + JWT validado no app (falha fechada) [Existe].
- **2FA TOTP** na área do cliente (obrigatório para Titular e Financeiro, proposta) e na base central; códigos de recuperação com hash; segredo cifrado; código não reutilizável; limite de tentativas por usuário e por IP.
- Cookies `Secure`, `HttpOnly`, `SameSite=Lax`; sessão da área do cliente com expiração por inatividade (proposta: 30 min) e absoluta (12 h).
- **CSRF** em todo POST (o ERP já usa `MOODUO_CSRF=bloquear`); checagem de origem no formulário do site; honeypot, tempo mínimo de preenchimento, limite por IP e por e-mail; captcha discreto (Turnstile) só se houver abuso.
- Cabeçalhos: `Content-Security-Policy` restrita (`default-src 'self'`, `frame-ancestors 'none'`), `X-Content-Type-Options`, `Referrer-Policy`, `Permissions-Policy`; HSTS só depois de uma semana estável.
- **Papéis de banco mínimos** por serviço (`mooduo_site`, `mooduo_portal`, `mooduo_console`), RLS com `FORCE ROW LEVEL SECURITY`, sem `DELETE` em dado fiscal/contábil.
- **Segredos só no `.env`** do servidor; nunca em código, banco, log, commit ou chat. Token do Cloudflare só com permissão de limpar cache da zona.
- Cartão tokenizado pelo gateway; o número nunca passa pela Mooduo.
- Toda ação sensível (cancelar, trocar titular, liberar suporte, zerar 2FA, suspender) fica no histórico com quem e quando.
- Nenhuma porta publicada; entrada só pelo Tunnel [Existe no compose de produção].

### 9.3 SEO (site)

- Canônica na raiz `https://mooduo.com.br/`; `www` → raiz (301); `lang="pt-BR"`.
- `<title>` e `meta description` próprios por página; Open Graph e Twitter Card com imagem 1200×630 (tela TESTE).
- JSON-LD `Organization` (razão social, CNPJ, contato vindos dos dados) e `SoftwareApplication` (categoria BusinessApplication, sistema "Web"); preço só quando publicado.
- `sitemap.xml` gerado na publicação (Home, Planos, Contato, Teste, Privacidade, Termos e páginas de ramo, se aprovadas); `robots.txt` liberando o site e bloqueando `/teste/confira-seu-email`.
- `cloud.`, `interno.`, `app.`, demos e bases de clientes com `noindex` (cabeçalho `X-Robots-Tag`) e fora do sitemap.
- URLs curtas em português (`/planos`, `/contato`, `/teste`, `/ramos/pet-shop`); um h1 por página; imagens com `alt` descritivo.

### 9.4 Desempenho

- **Site:** Lighthouse ≥ 95 no celular nos quatro itens; HTML ~48 KB (~10 KB com gzip); CSS ~15 KB; JS ~1 KB; **zero requisição externa**; LCP é o título; imagens WebP com largura e altura; fonte local com `font-display: swap`.
- **Cache:** HTML `public, max-age=60, stale-while-revalidate=600, stale-if-error=86400` + ETag do sha256 da publicação + `Cache-Tag: inst`; `/assets/*` com hash no nome e `max-age=31536000, immutable`; `POST /contato` e `/saude` com `no-store`; não ligar o Always Online.
- **Cloud e console:** HTML do servidor com navegação parcial; JS próprio pequeno (console ~2 KB); gráficos em SVG gerado no servidor, sem biblioteca; meta de resposta do servidor < 500 ms no p95 [Proposta].
- **Responsividade:** sem rolagem horizontal em 390, 1024 e 1440px (conferir com prints).

### 9.5 Acessibilidade (alvo WCAG 2.1 AA)

Contraste ≥ 4,5:1 (branco sobre `#0B6B57` = 6,45:1); foco visível; navegação por teclado; gaveta prende o foco e devolve ao botão; erros ligados ao campo (`aria-describedby`, `aria-invalid`); progresso com `aria-current="step"`; status com `role="status"`; respeitar `prefers-reduced-motion`.

---

## 10. Fases de entrega sugeridas

Cada fase é um conjunto de **PRs pequenos**; nenhuma fase faz deploy, DNS ou conta externa (isso é do Italo).

| Fase | Entregas | Depende de | Critério de aceite |
|---|---|---|---|
| **0. Decisões** | Respostas da seção 11 (no mínimo AC-01, 02, 05, 07, 15, 17) | Italo | Decisões por escrito |
| **1. Base central: dados do site** | `mooduo_planos`, `mooduo_crm` (mínimo), `mooduo_institucional` com as telas de B4, validações e a publicação do snapshot; `python -m mooduo site-catalogo` | Fase 0 parcial | Testes de modelo, versão imutável, publicação bloqueada com placeholder, módulos fora das bases de clientes (`on_demand`) |
| **2. Site público** | App público mínimo: Home, Planos, Contato (lead + consentimento), Privacidade, Termos, Entrar, 404, sitemap, robots, cabeçalhos de cache e segurança | Fase 1, AC-05 | Lighthouse ≥ 95 no celular; zero requisição externa; sem rolagem horizontal; lead gravado com consentimento |
| **3. Console com fontes reais** | Tabelas C3 (`equipe`, `acesso_base_log`, `telemetria_instancia`, vínculo cliente ↔ base); Vendas ligado ao CRM; planos e mensalidade na ficha do cliente | Fase 1 | `tests/test_console.py` verde; "Fonte não ligada" só onde ainda não há fonte |
| **4. Cloud: entrada, login e área do cliente (leitura)** | `mooduo_cloud`: entrada, login + 2FA, Início, Empresa, Segurança, Usuários, Suporte (chamados), Abrir o sistema | AC-01, AC-15 | Testes de login, 2FA, limite de tentativas, isolamento por conta; prints 390/1024/1440 |
| **5. Teste grátis** | `/teste` com 3 passos, e-mail de validação, criação da base, primeiro acesso, faixa do teste ([Protegido], AC-21), teste encerrado, aviso do último dia | Etapa de bases por cliente do plano do cloud; relay de e-mail; AC-11 a 14 | Um teste por CNPJ; link de uso único; homologação forçada |
| **6. Assinatura, cobrança e módulos** | Adaptador de cobrança começando **simulado** → gateway em sandbox; Assinar, Cobrança, Módulos, Assinaturas no console, suspensão | AC-07 a AC-10, AC-27 | Webhook idempotente; reconciliação; suspensão só bloqueia o acesso |
| **7. Portão do SaaS** | Log de acesso de 6 meses, contrato/DPA, PITR e cofre testados, exportação e saída em 90 dias, telemetria | Plano do cloud seção 10 | Checklist do portão cumprido antes do primeiro cliente real |


---

## 11. Lista consolidada do que está "a confirmar"

| Código | Assunto | Proposta deste documento | Quem decide |
|---|---|---|---|
| AC-01 | Área do cliente dentro de `cloud.mooduo.com.br` (a decisão de 07/12 diz que o cloud é só o console da equipe) | Dividir por caminho: `/conta` (cliente) e `/equipe` (console com Access por caminho); alternativa: `conta.mooduo.com.br` | Italo |
| AC-02 | Endereços: site na raiz; ERP interno da Mooduo | Raiz `mooduo.com.br` + `www` 301; base central em `interno.mooduo.com.br` | Italo |
| AC-03 | Endereço da demonstração | `demo.` se prospects usarem; `teste.` se for só do Italo | Italo |
| AC-04 | Papel do `app.mooduo.com.br` quando houver bases por cliente | Continua como produção atual; vínculo `url_sistema` aponta para ele até a migração | Italo + Arquiteto |
| AC-05 | Aprovar o site v2 e o fluxo "Testar grátis por 3 dias" | Usar o Design v2 + revisão do teste | Italo |
| AC-06 | Mapa ramo → apps sugeridos e mapa CNAE → ramo | Tabela de 6.2 | Italo |
| AC-07 | Planos: nomes, preços, limites, itens, trial, preço por ramo | Preço não varia por ramo; só os módulos mostrados mudam; **sem números até o Italo definir** | Italo |
| AC-08 | Gateway e formas de pagamento | Começar com adaptador simulado; Asaas (Pix Automático, boleto, cartão) como principal recomendado, Stripe BR alternativa | Italo |
| AC-09 | Periodicidade do add-on e cobrança proporcional na troca de plano ou módulo | Add-on com periodicidade explícita; prorrata por dias | Italo + Contador |
| AC-10 | Régua de inadimplência, taxa de implantação, fidelidade | Suspender só o acesso depois de [N] dias; sem fidelidade até decisão | Italo + Contador |
| AC-11 | Fonte da consulta de CNPJ | Serviço público com cache e queda para preenchimento manual | Integrações |
| AC-12 | Teste: quando a base é criada, contagem dos 3 dias, validade do link, retenção depois do fim, antiabuso | Criar na confirmação do e-mail; 72 h a partir da confirmação; link 24 h, uso único; um por CNPJ e por e-mail; retenção [N] dias | Italo + Arquiteto |
| AC-13 | Fiscal no teste | Só homologação, aviso claro na tela | Italo |
| AC-14 | Destino do "Contratar" | `cloud.mooduo.com.br/conta/assinar` | Italo |
| AC-15 | Login da área do cliente: 2FA obrigatório para quem; Entrar com Google; "confiar neste navegador" | Obrigatório para Titular e Financeiro; Google opcional depois; confiar 30 dias | Italo |
| AC-16 | Segundo fator da equipe | Pelo Cloudflare Access (código por e-mail ou IdP com MFA); 2FA obrigatório na base central | Italo |
| AC-17 | Textos legais e dados do encarregado | Política, termos, texto de aceite e DPA por contador/advogado; nome e e-mail do administrador | Italo + Contador |
| AC-18 | Retenção do lead e log de acesso de 6 meses do site | Lead 12 meses; log conforme parecer | Contador |
| AC-19 | Endereço da sede, WhatsApp e e-mail públicos | Só cidade/UF; WhatsApp e e-mail comerciais | Italo |
| AC-20 | Vetor oficial do logo | Publicar só com o vetor oficial | Italo |
| AC-21 | Faixa do teste no ERP ([Protegido]: `base.html` e CSS global) | Autorizar exceção pontual | Italo |
| AC-22 | Etapa 1b ([Protegido]: `app.py`) para ocultar Vendas e Compras na base central | Autorizar 2 recortes | Italo |
| AC-23 | Metas, SLA, prioridades e etapas do funil do console | Estado vazio até definir | Italo |
| AC-24 | Telemetria (batimento só com metadados, retenção de 90 dias) | Aprovar | Italo |
| AC-25 | Regra única de limite de requisições do Cloudflare Free: login ou contato | Login; contato fica com limite no app | Italo |
| AC-26 | E-mail transacional: provedor e remetente | `nao-responda@envio.mooduo.com.br` com resposta para `contato@` | Italo + Integrações |
| AC-27 | Fonte da verdade dos módulos (área do cliente × Apps do ERP) | Área do cliente manda; Apps do ERP mostra aviso nas bases SaaS | Italo |
| AC-28 | Páginas por ramo e SEO | Uma página por ramo visível | Italo |
| AC-29 | Raio dos cards do site (6px no protótipo) e pílula nas etiquetas | 8px e pílula, como neste documento | Italo + Design |
| AC-30 | O site não promete NFS-e, venda sem internet, MDF-e e CT-e | Manter até o Italo liberar cada item | Italo |
| AC-31 | Pedido de exclusão no fim do teste e exportação | Exclusão por pedido na tela "Teste encerrado"; exportação na área do cliente | Italo + Contador |
| AC-32 | Espelho estático de contingência (Cloudflare Pages) | Só se a origem puder ficar fora mais de 24 h | Italo |
| AC-33 | Papéis da área do cliente | Titular, Financeiro, Técnico | Italo |
| AC-34 | Área "Assinaturas" no console e quem vê | Gerente/admin e vendedor; técnico e suporte sem valores | Italo |

---

## 12. Instruções para o Claude

### 12.1 Repositório e leitura obrigatória

- Repositório: **`ItaloCarriel/mooduo`** (GitHub). Leia antes de começar: `AGENTS.md`, `CLAUDE.md`, `docs/CONTRIBUINDO-AGENTES.md`, `docs/PADROES.md`, `docs/ui/PADRAO_FORMS.md`, `docs/ui/NAVEGACAO_INTERNA.md`, `docs/Mooduo_Design_System.md` e este documento.
- Código de referência: `mooduo_console/` (padrão de app separado, Access, componentes, estados), `mooduo/web/doisfatores.py` e `mooduo/web/templates/login*.html` / `doisfatores_*.html` / `conta_seguranca.html` (2FA), `mooduo/addons/mooduo_core/segmentos.py` (ramos, `BASE`, perfil `mooduo_interno`), `mooduo/addons/mooduo_website/` (só como referência de versão publicada, honeypot e limite por IP; **não altere**), `cloud_stub/`, `deploy/`.
- Referência funcional: **Odoo 19** (CRM, assinaturas, portal do cliente, website), adaptado à arquitetura da Mooduo (FastAPI, Jinja, ORM próprio, módulos sob demanda, RLS por empresa).

### 12.2 Branch, worktree e PR

1. **Uma branch e um worktree por tarefa:** `agente/claude/<tema>` (ex.: `agente/claude/site-planos`), criada a partir de `origin/main`:
   `git fetch origin && git worktree add -b agente/claude/<tema> <pasta-wt>/claude-<tema> origin/main`

2. **Nunca edite a `main` diretamente** e nunca edite a pasta de execução (a que fica em `main` e de onde o Docker de produção é construído).
3. **Tudo entra por PR** para `main`, com resumo do que muda para o usuário, decisões aplicadas, testes rodados e prints (390/1024/1440) quando houver tela.
4. **Nunca `push --force`** (nem `--force-with-lease`) em `main` ou em branch compartilhada. `git pull --rebase origin main` só na sua branch ainda não publicada; depois de publicada, use `git merge origin/main`.
5. Proibido `reset --hard`, `git clean`, `checkout -- .` ou `stash` no worktree de outro agente.
6. Commits pequenos, mensagens em **pt-BR**, push da branch no fim de cada etapa.
7. Antes de cada commit e antes de abrir o PR, rode a skill **`code-review`** sobre o diff (nível padrão) e corrija o que ela apontar.
8. Um PR por etapa da seção 10 (ou menor). Não misture site, cloud e base central no mesmo PR.

### 12.3 Arquivos base protegidos

Não altere sem autorização explícita do Italo, registrada no pedido da tarefa:

- `mooduo/web/app.py`
- `mooduo/web/templates/base.html`
- `mooduo/web/templates/_ui.html` e `_arch.html`
- CSS global: `mooduo/web/static/tokens.css`, `apple.css`, `mooduo.css` (e `mooduo_design/tokens/*`)
- `mooduo/web/static/mooduo.js`

Obs.: a liberação do Italo de 14/12/2026 para mexer em `app.py` e `_ui.html` vale **só** para a tarefa do MCP (PR #338), não para este projeto.

Como trabalhar sem tocar neles: serviços separados (`mooduo_cloud/`, app público do site) com templates e CSS próprios (prefixos `.mo-` no site, `.cl-` no cloud do cliente [proposta], `.cd-` no console), copiando os valores dos tokens com o comentário "manter em sincronia com tokens.css". Telas da base central como **views XML** dos módulos novos, sem mexer no renderizador. Quando algo exigir um arquivo protegido (faixa do teste, etapa 1b, aviso no Apps), **pare, descreva a mudança mínima no PR e peça autorização**.

### 12.4 Migrações e dados

- Sempre um **arquivo novo** `NNNN_descricao.sql`; nunca edite migração que já está na `main`. Confira o número com `python scripts/proxima_migracao.py <modulo>`.
- Dinheiro em **centavos inteiros**; vigências como `date`; **nunca `DELETE`** em plano, versão publicada, documento legal ou dado fiscal: arquivar.
- Toda tabela nova com `company_id` (ou conta) e RLS (`FORCE ROW LEVEL SECURITY`), como as demais.
- Módulos novos da base central com `on_demand: true` e dependências mínimas (`mooduo_crm` → core, settings, clientes; `mooduo_planos` → core, settings; `mooduo_institucional` → core, settings, crm, planos).
- Dados de exemplo e prints só com a empresa **TESTE** e domínios `exemplo`/`.invalid`. Nada de cliente real nem de empresa de teste da produção, nenhuma senha de demonstração em texto.

### 12.5 Testes

- Rode em **banco isolado** `MOODUO_TEST_DB_NAME=mooduo_test_claude` e imagem própria `MOODUO_IMAGEM=mooduo:teste-<tema>` (os `scripts/test.ps1` / `scripts/test.sh` já definem). Nunca no banco de produção. Segredos só pelo `--env-file`; não escreva senha em lugar nenhum.
- Testes que já existem e devem continuar verdes: `tests/test_console.py`, `tests/test_perfil_mooduo_interno.py` e `tests/perfil_interno/`, `tests/test_doisfatores.py`, `tests/test_limite_login.py`, `tests/test_cookie_seguro.py`, `tests/test_compose_cloud.py`.
- Para cada fase, testes novos: modelos (versão imutável, vigência sem sobreposição, CHECKs), permissões por papel (cliente só vê a própria conta; equipe por papel; 401/403 sem identidade), 2FA (código reutilizado recusado, limite de tentativas, sessão pendente expira), formulário (consentimento gravado antes do e-mail, honeypot, limite), publicação (bloqueio com placeholder, reverter), webhooks (idempotência, assinatura inválida recusada), e **ausência de rolagem horizontal** em 390/1024/1440.
- `ruff check` limpo nos arquivos tocados. O CI do GitHub ainda é informativo: **seu PR não pode piorar** a lista de falhas da `main`. Proibido `skip`/`xfail`, tirar teste do CI ou afrouxar o `ruff.toml`.

### 12.6 O que o Claude não faz

- Deploy, rebuild de produção, DNS, Cloudflare (Access, Tunnel, cache), contas de gateway ou de e-mail: **só o Italo**.
- Emitir NF-e/NFC-e/NFS-e em produção ou mexer no banco de produção.
- Inventar preço, limite, meta ou SLA: use **[preço a definir]** e estados vazios.
- Implementar item marcado **[Proposta, a confirmar]** sem a resposta do Italo; se a tarefa pedir, implemente atrás de uma configuração desligada por padrão e diga isso no PR.
- Mover o console de caminho (AC-01) antes da decisão.

### 12.7 Ordem sugerida das primeiras tarefas

1. `agente/claude/base-central-planos`: módulo `mooduo_planos` (modelos, views, versão imutável, testes).
2. `agente/claude/base-central-crm`: `mooduo_crm` mínimo (lead + consentimento + anonimizar).
3. `agente/claude/base-central-institucional`: dados públicos, ramos, documentos, rodapé, publicação do snapshot.
4. `agente/claude/site-publico`: app público mínimo (Home, Planos, Contato, legais, Entrar).
5. `agente/claude/console-c3`: tabelas próprias do console e ligação com CRM e planos.
6. `agente/claude/cloud-conta`: `mooduo_cloud` (entrada, login + 2FA, Início, Empresa, Segurança), depois da AC-01.


## Apêndice. Galeria do Design

Outras imagens do Design Mooduo ligadas ao site, ao cloud e ao console, que não couberam junto das telas. Todas usam dados fictícios (empresa TESTE, CNPJ de exemplo, e-mails `exemplo`/`example.com`). Os arquivos originais, em tamanho cheio, estão na pasta `imagens/` ao lado deste documento.

<div class="figs">
<figure class="fig d"><img src="imagens/galeria-site-1440-hero.png" alt="Site, seção Hero"><figcaption><b>Site, seção Hero</b> · Computador (1440 px)<br><i>Proposta do Design (site v2), aguarda aprovação do Italo.</i><br><span class="orig">Origem: /workspace/mooduo-visual/site-institucional/png/site-1440-secao-hero.png · cópia: imagens/galeria-site-1440-hero.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/galeria-site-1440-proposta.png" alt="Site, seção Proposta"><figcaption><b>Site, seção Proposta</b> · Computador (1440 px)<br><i>Proposta do Design (site v2), aguarda aprovação do Italo.</i><br><span class="orig">Origem: /workspace/mooduo-visual/site-institucional/png/site-1440-secao-proposta.png · cópia: imagens/galeria-site-1440-proposta.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/galeria-site-1440-diferenciais.png" alt="Site, seção Diferenciais"><figcaption><b>Site, seção Diferenciais</b> · Computador (1440 px)<br><i>Proposta do Design (site v2), aguarda aprovação do Italo.</i><br><span class="orig">Origem: /workspace/mooduo-visual/site-institucional/png/site-1440-secao-diferenciais.png · cópia: imagens/galeria-site-1440-diferenciais.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/galeria-site-1440-cta.png" alt="Site, chamada final"><figcaption><b>Site, chamada final</b> · Computador (1440 px)<br><i>Proposta do Design (site v2), aguarda aprovação do Italo.</i><br><span class="orig">Origem: /workspace/mooduo-visual/site-institucional/png/site-1440-secao-cta.png · cópia: imagens/galeria-site-1440-cta.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/galeria-site-1440-rodape.png" alt="Site, rodapé"><figcaption><b>Site, rodapé</b> · Computador (1440 px)<br><i>Proposta do Design (site v2), aguarda aprovação do Italo.</i><br><span class="orig">Origem: /workspace/mooduo-visual/site-institucional/png/site-1440-secao-rodape.png · cópia: imagens/galeria-site-1440-rodape.png</span></figcaption></figure>
<figure class="fig m"><img src="imagens/galeria-site-390-solucoes.png" alt="Site, seção Soluções"><figcaption><b>Site, seção Soluções</b> · Celular (390 px)<br><i>Proposta do Design (site v2), aguarda aprovação do Italo.</i> Recorte do topo; a tela inteira está no arquivo.<br><span class="orig">Origem: /workspace/mooduo-visual/site-institucional/png/site-390-secao-solucoes.png · cópia: imagens/galeria-site-390-solucoes.png</span></figcaption></figure>
<figure class="fig m"><img src="imagens/galeria-teste-04-passo1-preenchido-390.png" alt="Teste, passo 1 preenchido"><figcaption><b>Teste, passo 1 preenchido</b> · Celular (390 px)<br><i>Proposta do Design (teste grátis de 3 dias), aguarda aprovação do Italo.</i> Recorte do topo; a tela inteira está no arquivo.<br><span class="orig">Origem: /workspace/mooduo-visual/site-institucional/png/teste/390/04-passo1-preenchido.png · cópia: imagens/galeria-teste-04-passo1-preenchido-390.png</span></figcaption></figure>
<figure class="fig m"><img src="imagens/galeria-teste-11-confira-seu-email-390.png" alt="&quot;Confira seu e-mail&quot;"><figcaption><b>&quot;Confira seu e-mail&quot;</b> · Celular (390 px)<br><i>Proposta do Design (teste grátis de 3 dias), aguarda aprovação do Italo.</i><br><span class="orig">Origem: /workspace/mooduo-visual/site-institucional/png/teste/390/11-confira-seu-email.png · cópia: imagens/galeria-teste-11-confira-seu-email-390.png</span></figcaption></figure>
<figure class="fig m"><img src="imagens/galeria-teste-13-criar-senha-390.png" alt="Primeiro acesso: criar a senha"><figcaption><b>Primeiro acesso: criar a senha</b> · Celular (390 px)<br><i>Proposta do Design (teste grátis de 3 dias), aguarda aprovação do Italo.</i><br><span class="orig">Origem: /workspace/mooduo-visual/site-institucional/png/teste/390/13-primeiro-acesso-criar-senha.png · cópia: imagens/galeria-teste-13-criar-senha-390.png</span></figcaption></figure>
<figure class="fig m"><img src="imagens/galeria-teste-15-erp-faixa-390.png" alt="ERP com a faixa do teste"><figcaption><b>ERP com a faixa do teste</b> · Celular (390 px)<br><i>Proposta do Design, aguarda aprovação; mexe em arquivo protegido (AC-21).</i><br><span class="orig">Origem: /workspace/mooduo-visual/site-institucional/png/teste/390/15-erp-faixa-teste.png · cópia: imagens/galeria-teste-15-erp-faixa-390.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/galeria-teste-21-site-cta-final-1440.png" alt="Site, chamada final do teste"><figcaption><b>Site, chamada final do teste</b> · Computador (1440 px)<br><i>Proposta do Design (teste grátis de 3 dias), aguarda aprovação do Italo.</i><br><span class="orig">Origem: /workspace/mooduo-visual/site-institucional/png/teste/1440/21-site-cta-final.png · cópia: imagens/galeria-teste-21-site-cta-final-1440.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/galeria-console-painel-vendedor-1440.png" alt="Console, Painel (visão Vendedor)"><figcaption><b>Console, Painel (visão Vendedor)</b> · Computador (1440 px)<br><i>Protótipo do Design, aprovado pelo Italo em 07/12 e implementado no PR #182.</i><br><span class="orig">Origem: /workspace/mooduo-visual/cloud-dashboard/png/v2-vendedor-1440.png · cópia: imagens/galeria-console-painel-vendedor-1440.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/galeria-console-painel-1024-trilho.png" alt="Console, Painel com lateral em trilho"><figcaption><b>Console, Painel com lateral em trilho</b> · Computador (1024 px)<br><i>Protótipo do Design, aprovado pelo Italo em 07/12 e implementado no PR #182.</i><br><span class="orig">Origem: /workspace/mooduo-visual/cloud-dashboard/png/v2-suporte-1024-trilho.png · cópia: imagens/galeria-console-painel-1024-trilho.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/galeria-console-clientes-filtros-1440.png" alt="Clientes, painel de filtros"><figcaption><b>Clientes, painel de filtros</b> · Computador (1440 px)<br><i>Protótipo do Design, implementado no PR #196.</i><br><span class="orig">Origem: /workspace/mooduo-visual/cloud-dashboard/telas-lateral/png/clientes-filtros-1440.png · cópia: imagens/galeria-console-clientes-filtros-1440.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/galeria-console-clientes-vazio-1440.png" alt="Clientes, estado vazio"><figcaption><b>Clientes, estado vazio</b> · Computador (1440 px)<br><i>Protótipo do Design, implementado no PR #196.</i><br><span class="orig">Origem: /workspace/mooduo-visual/cloud-dashboard/telas-lateral/png/clientes-vazio-1440.png · cópia: imagens/galeria-console-clientes-vazio-1440.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/galeria-console-implantacao-kanban-1440.png" alt="Implantação em kanban"><figcaption><b>Implantação em kanban</b> · Computador (1440 px)<br><i>Protótipo do Design, implementado no PR #196.</i><br><span class="orig">Origem: /workspace/mooduo-visual/cloud-dashboard/telas-lateral/png/implantacao-kanban-1440.png · cópia: imagens/galeria-console-implantacao-kanban-1440.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/galeria-console-suporte-kanban-1440.png" alt="Suporte em kanban"><figcaption><b>Suporte em kanban</b> · Computador (1440 px)<br><i>Protótipo do Design, implementado no PR #196.</i><br><span class="orig">Origem: /workspace/mooduo-visual/cloud-dashboard/telas-lateral/png/suporte-kanban-1440.png · cópia: imagens/galeria-console-suporte-kanban-1440.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/galeria-console-demo-ficha-1440.png" alt="Ficha da demo"><figcaption><b>Ficha da demo</b> · Computador (1440 px)<br><i>Protótipo do Design, implementado no PR #196.</i><br><span class="orig">Origem: /workspace/mooduo-visual/cloud-dashboard/telas-lateral/png/demo-ficha-1440.png · cópia: imagens/galeria-console-demo-ficha-1440.png</span></figcaption></figure>
<figure class="fig m"><img src="imagens/galeria-console-suporte-390.png" alt="Suporte (fila)"><figcaption><b>Suporte (fila)</b> · Celular (390 px)<br><i>Protótipo do Design, implementado no PR #196.</i> Recorte do topo; a tela inteira está no arquivo.<br><span class="orig">Origem: /workspace/mooduo-visual/cloud-dashboard/telas-lateral/png/suporte-390.png · cópia: imagens/galeria-console-suporte-390.png</span></figcaption></figure>
<figure class="fig m"><img src="imagens/galeria-console-demos-ficha-390-implementado.png" alt="Ficha da demo"><figcaption><b>Ficha da demo</b> · Celular (390 px)<br><i>Print da implementação, com o acabamento do PR #212.</i> Recorte do topo; a tela inteira está no arquivo.<br><span class="orig">Origem: /workspace/mooduo-visual/cloud-dashboard/implementado/telas-lateral-acabamento/demos-ficha-390.png · cópia: imagens/galeria-console-demos-ficha-390-implementado.png</span></figcaption></figure>
<figure class="fig m"><img src="imagens/galeria-console-implantacao-ficha-390-implementado.png" alt="Ficha da implantação"><figcaption><b>Ficha da implantação</b> · Celular (390 px)<br><i>Print da implementação, com o acabamento do PR #212.</i> Recorte do topo; a tela inteira está no arquivo.<br><span class="orig">Origem: /workspace/mooduo-visual/cloud-dashboard/implementado/telas-lateral-acabamento/implantacao-ficha-390.png · cópia: imagens/galeria-console-implantacao-ficha-390-implementado.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/galeria-console-painel-vazio-1440-implementado.png" alt="Console, Painel sem dados"><figcaption><b>Console, Painel sem dados</b> · Computador (1440 px)<br><i>Print da implementação (PR #182).</i><br><span class="orig">Origem: /workspace/mooduo-visual/cloud-dashboard/implementado/vazio-suporte-1440.png · cópia: imagens/galeria-console-painel-vazio-1440-implementado.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/galeria-v1-cloud-painel-loja-1440.png" alt="Cloud v1, &quot;painel da loja&quot;"><figcaption><b>Cloud v1, &quot;painel da loja&quot;</b> · Computador (1440 px)<br><i>Versão antiga do Design, trocada pela atual (só histórico).</i><br><span class="orig">Origem: /workspace/mooduo-visual/cloud-dashboard/v1-painel-loja/png/cloud-painel-1440.png · cópia: imagens/galeria-v1-cloud-painel-loja-1440.png</span></figcaption></figure>
<figure class="fig d"><img src="imagens/galeria-v1-site-montador-hero-1440.png" alt="Site v1 (&quot;montador&quot;), hero"><figcaption><b>Site v1 (&quot;montador&quot;), hero</b> · Computador (1440 px)<br><i>Versão antiga do Design, trocada pela atual (só histórico).</i><br><span class="orig">Origem: /workspace/mooduo-visual/site-institucional/v1-montador/png/dobra-01-hero-1440.png · cópia: imagens/galeria-v1-site-montador-hero-1440.png</span></figcaption></figure>
</div>
