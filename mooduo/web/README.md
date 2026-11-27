# Sites por segmento — patch para o Mooduo

Copie a pasta `mooduo_patch/` por cima da raiz do repositório (os caminhos são os mesmos do projeto).
Não precisa de migração: tema e blocos ficam em jsonb.

## O que muda

**Cores da empresa**
- Sites novos nascem com a paleta `empresa`. A primária e a secundária vêm de
  Configurações › Layout de documentos (`report_cor_primaria` / `report_cor_secundaria`, com herança da matriz).
- Mudou a cor da empresa → o site muda junto, sem republicar (a cor é lida na hora de mostrar).
- Daí saem as variáveis `--site-primaria`, `--site-secundaria`, `--site-tinta` (texto legível sobre a primária),
  `--site-superficie` (6% da primária sobre o fundo), `--site-linha`, `--site-suave` etc.
- As paletas Mata/Noite/Barro continuam disponíveis para quem quer cores só do site.
- Novo campo **WhatsApp** no Visual (se vazio, usa o telefone da empresa quando é celular).

**10 modelos** (`modelos.py`): Varejo, Restaurante, Serviços, Pet shop, Salão e estética, Clínica e saúde,
Oficina e auto, Academia, Construção e materiais, Indústria e B2B.
Cada um cria Início + as páginas do segmento (Produtos/Cardápio, Serviços/Planos/Especialidades,
Agendamento/Reservas/Orçamento/Cotação, Galeria, Sobre, Depoimentos, Contato).
Serviços e Indústria seguem o formato B2B: landing com "como funciona", prova social e formulário de orçamento na própria página.

**Blocos novos** (`blocos.py`, `site_publico.html`, `site-editor.js`):
`destaques`, `servicos` (lista com preço e duração), `depoimentos`, `galeria`, `contato` (dados do cadastro da empresa),
`whatsapp` (faixa ou botão). Extensões: `banner` (estilos cheio/dividido/centro, selo, dois botões),
`texto` (parágrafo/título/destaque), `vitrine` (cartões ou lista de cardápio), `formulario`
(contato/agendamento/reserva/orçamento com opções), `secao` (fundo `secundaria`).

**Galeria de modelos na tela do site**: em Site › Meu site, cada modelo aparece como um cartão com a miniatura
ao vivo (nome, cores, produtos e contatos da própria empresa), as páginas que ele cria, "Ver prévia" (tela cheia,
navegável) e "Usar este modelo". Sem site ainda, o botão vira "Criar site com este modelo".
Rota nova: `GET /site/modelos/{codigo}/previa?p={slug}` — mostra o modelo sem gravar nada.

**Layout automático**: cabeçalho fixo com logo/menu/WhatsApp, menu de celular, rodapé com endereço e contatos,
botão flutuante de WhatsApp. Na prévia aparecem caixas listradas onde falta foto; no site público elas somem.

**Formulários**: os campos extras (serviço, data, período, telefone, empresa) entram no texto da mensagem
em `site.envio` — nada muda na caixa de mensagens.

**Trocar modelo**: agora não mexe no visual (é da empresa) e exclui as páginas do modelo anterior que o novo não tem
(as criadas pela pessoa ficam).

## Arquivos

| Arquivo | |
|---|---|
| `mooduo/addons/mooduo_website/cores.py` | novo |
| `mooduo/addons/mooduo_website/blocos.py` | substitui |
| `mooduo/addons/mooduo_website/modelos.py` | substitui |
| `mooduo/addons/mooduo_website/servico.py` | substitui (criar_site / reaplicar_modelo) |
| `mooduo/web/site_web.py` | substitui |
| `mooduo/web/templates/site_publico.html` | substitui |
| `mooduo/web/templates/site_inicio.html` | substitui |
| `mooduo/web/static/site.css` | substitui |
| `mooduo/web/static/site-editor.js` | substitui |
| `tests/test_site.py` | substitui (caminhos novos + testes de cores e modelos) |

Rode `pytest tests/test_site.py tests/test_site_robustez.py`.
