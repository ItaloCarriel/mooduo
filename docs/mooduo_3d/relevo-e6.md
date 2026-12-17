# E6 — Imagem em relevo

Em um modelo cuja receita publicada declara um campo de imagem, o editor
interno exibe a opção em **Essencial**. Ao anexar a um projeto novo, o editor
salva primeiro o projeto. Trocar/remover não altera o modelo publicado.

- Formatos: PNG, JPEG e WebP estáticos, até 4 MB, 4096 px por lado e 8 milhões
  de pixels. O lado maior precisa ter pelo menos 400 px.
- Imagens transparentes usam a silhueta do alfa; nas opacas, o fundo deve ser
  claro e o desenho escuro. Sem SVG, animação, downloads remotos ou uploads
  de terceiros.
- O raster original é descartado. Somente os contornos canônicos, a versão,
  o hash e o nome simplificado ficam no array de ativos do projeto (sem
  migração). Prévia e exportação STL/3MF usam esse mesmo vetor.
- A imagem não vai para ajustes salvos, cópias, catálogo ou portal.
  Nenhum modelo de exemplo é alterado.

Os testes de rota e a fixture sintética estão em
`tests/test_mooduo_3d_e6.py`.
