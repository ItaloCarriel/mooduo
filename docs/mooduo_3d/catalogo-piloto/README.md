# Piloto privado — 12 modelos originais

Quatro pacotes JSON de 3 modelos cada. Códigos exclusivos `studio-piloto-*`. O piloto não altera os 60 modelos já publicados, não depende de E6 ou de STL externos e não instala conteúdo global.

- **Personagens:** Robô jardineiro chibi, Alquimista da lua, Piloto de nuvens.
- **Veículos:** Cupê retrô de mesa, Furgão urbano em miniatura, Buggy de dunas estilizado. As rodas são parte do corpo; não giram.
- **Animais:** Coruja geométrica de mesa, Gato sentado estilizado, Tartaruga de casco hexagonal.
- **Molduras:** retrato retangular, quadrada arredondada e octogonal com janela circular, com rebaixo traseiro de 3 mm. As faixas mantêm pelo menos 8 mm ao redor do rebaixo, a aba interna tem pelo menos 2 mm; ajuste as dimensões úteis pelo editor. Não incluem vidro, presilhas nem suporte vertical. No fatiamento, mantenha a peça com o centro do rebaixo aberto ou use suporte conforme o perfil de impressão.

Os modelos decorativos são sólidos paramétricos estilizados em uma peça; a escala de 85% a 125% não é a mesma coisa que editar a anatomia/forma. Confira os detalhes e determine o suporte pelo fatiador, especialmente chapéus, queixos e partes elevadas. Não são brinquedos certificados, peças estruturais ou modelos de franquias.

## Importação em ambiente autorizado

No **Personalizador 3D → Catálogo de modelos → Administração**, importe só os quatro arquivos iniciados por **01 a 04** usando **Importar pacote**. Não selecione **Como cópia**; o sistema recusa códigos repetidos. Entram como rascunhos na empresa ativa. Confira e publique apenas na empresa autorizada. Nada neste arquivo executa ações automaticamente.

As miniaturas WebP e os arquivos STL/3MF nos anexos não são embutidos nos JSON. O módulo pode gerar a miniatura pelo visor ao publicar; use o WebP correspondente ao código do modelo para aplicar as mesmas miniaturas revisadas pelo endpoint autenticado normal, com CSRF. STL/3MF servem para conferir o modelo padrão em programas externos; não são importadores de receita.

## Reproduzir validações

No worktree com o motor da Mooduo instalado: `python docs/mooduo_3d/catalogo-piloto/gerar.py`; depois `node docs/mooduo_3d/catalogo-piloto/validar.mjs --relatorio`; por último `python docs/mooduo_3d/catalogo-piloto/reabrir.py` (Pillow). A última etapa reabre os arquivos binários e o XML do 3MF, mede volume e apoio, verifica arestas fechadas e renderiza as miniaturas a partir das malhas reais. O teste HTTP `tests/test_mooduo_3d_catalogopiloto.py` precisa de banco descartável e do worktree montado. Não houve teste de impressão física ou fatiamento comercial.
