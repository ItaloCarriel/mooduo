# Catálogo inicial: 60 modelos de empresa

Conteúdo original para o Personalizador 3D da Mooduo, sem migração ou publicação automática. Use somente a empresa pretendida, com conta administradora. Nenhum dos cinco exemplos globais faz parte dos pacotes. Os identificadores estáveis começam com `studio-`.

| Lote | Família | Quantidade |
| ---- | ------- | ---------- |
| 01 | Mesa e escritório | 10 |
| 02 | Oficina leve | 10 |
| 03 | Casa e organização | 10 |
| 04 | Presentes e sinalização | 10 |
| 05 | Exposição e varejo | 10 |
| 06 | Jardinagem e organização | 10 |

## Testar e publicar no catálogo privado

1. No Personalizador 3D, abra **Catálogo de modelos → Administração de modelos**.
2. Importe os seis JSON pela opção **Importar pacote**, um por vez, sem marcar **Como cópia**. O importador cria somente rascunhos da empresa ativa. Para uma nova tentativa, verifique o código de origem e não crie cópias; o importador recusa códigos repetidos.
3. No construtor, abra cada rascunho, valide o padrão e confira sua prévia. Use **Publicar** em homologação para ver o catálogo, e confira as miniaturas com o recurso existente do construtor. O pacote não contém miniaturas nem preenche Categoria/Família: as famílias acima são agrupamentos dos lotes e tags dos modelos.
4. Antes de liberar os modelos reais, aprovar catálogo e parâmetros. Em produção, repita só na empresa autorizada. Caso seja necessário retirar algum modelo, arquive-o pelo construtor sem apagar dados.

## Reproduzir os testes

```powershell
python docs/mooduo_3d/catalogo-60/gerar.py
node docs/mooduo_3d/catalogo-60/validar.mjs --relatorio
python -m pytest -q tests/test_mooduo_3d_catalogo60.py
```

Execute o pytest somente em ambiente de teste com banco descartável e o worktree montado (a imagem padrão exclui `docs`). O manifesto reúne nome, código, descrição e lote. A validação do motor cobre padrões e todas as combinações de extremos numéricos, malha não vazia e exportação binária STL/3MF no padrão. O relatório registra dimensões, contagem de triângulos e tamanho dos arquivos por peça. A impressão física em máquina e material reais não está coberta; confira suportes, folgas e orientação no fatiador antes de imprimir. Não destine estas peças a cargas, segurança elétrica ou contato com alimentos.
