"""Listas de códigos fiscais usadas no Cadastro de Produto (rótulos em português simples)."""

UFS = [(u, u) for u in ("AC", "AL", "AM", "AP", "BA", "CE", "DF", "ES", "GO", "MA", "MG", "MS", "MT", "PA", "PB",
                       "PE", "PI", "PR", "RJ", "RN", "RO", "RR", "RS", "SC", "SE", "SP", "TO")]

TIPO_PRODUTO = [  # SPED, registro 0200, campo TIPO_ITEM
    ("00", "00 – Mercadoria para revenda"), ("01", "01 – Matéria-prima"), ("02", "02 – Embalagem"),
    ("03", "03 – Produto em processo"), ("04", "04 – Produto acabado"), ("05", "05 – Subproduto"),
    ("06", "06 – Produto intermediário"), ("07", "07 – Material de uso e consumo"), ("08", "08 – Ativo imobilizado"),
    ("09", "09 – Serviço"), ("10", "10 – Outros insumos"), ("99", "99 – Outras"),
]

ORIGEM = [
    ("0", "0 – Nacional"), ("1", "1 – Estrangeira, importação direta"),
    ("2", "2 – Estrangeira, comprada no mercado interno"),
    ("3", "3 – Nacional, conteúdo importado acima de 40% e até 70%"),
    ("4", "4 – Nacional, processo produtivo básico"), ("5", "5 – Nacional, conteúdo importado até 40%"),
    ("6", "6 – Estrangeira, importação direta, sem similar nacional"),
    ("7", "7 – Estrangeira, mercado interno, sem similar nacional"),
    ("8", "8 – Nacional, conteúdo importado acima de 70%"),
]

CST_CSOSN = [
    ("00", "00 – Tributada integralmente"), ("02", "02 – Monofásico próprio (combustível)"),
    ("10", "10 – Tributada, com ICMS por substituição tributária"), ("15", "15 – Monofásico próprio e com retenção"),
    ("20", "20 – Com redução da base de cálculo"),
    ("30", "30 – Isenta ou não tributada, com ICMS por substituição tributária"), ("40", "40 – Isenta"),
    ("41", "41 – Não tributada"), ("50", "50 – Suspensão"), ("51", "51 – Diferimento"),
    ("53", "53 – Monofásico com recolhimento diferido"),
    ("60", "60 – ICMS cobrado antes por substituição tributária"),
    ("61", "61 – Monofásico cobrado anteriormente (combustível)"),
    ("70", "70 – Redução da base e ICMS por substituição tributária"), ("90", "90 – Outras"),
    ("101", "101 – Simples Nacional, com permissão de crédito"),
    ("102", "102 – Simples Nacional, sem permissão de crédito"),
    ("103", "103 – Simples Nacional, isenção por faixa de receita"),
    ("201", "201 – Simples Nacional, com crédito e com substituição tributária"),
    ("202", "202 – Simples Nacional, sem crédito e com substituição tributária"),
    ("203", "203 – Simples Nacional, isenção e com substituição tributária"), ("300", "300 – Imune"),
    ("400", "400 – Não tributada pelo Simples Nacional"),
    ("500", "500 – ICMS cobrado antes por substituição tributária ou antecipação"), ("900", "900 – Outros"),
]

MODALIDADE_BC = [("0", "0 – Margem de valor agregado (%)"), ("1", "1 – Pauta (valor)"),
                 ("2", "2 – Preço tabelado máximo"), ("3", "3 – Valor da operação")]

MODALIDADE_BC_ST = [("0", "0 – Preço tabelado ou máximo sugerido"), ("1", "1 – Lista negativa (valor)"),
                    ("2", "2 – Lista positiva (valor)"), ("3", "3 – Lista neutra (valor)"),
                    ("4", "4 – Margem de valor agregado (%)"), ("5", "5 – Pauta (valor)"),
                    ("6", "6 – Valor da operação")]

MOTIVO_DESONERACAO = [
    ("3", "3 – Uso na agropecuária"), ("6", "6 – Utilitários e motocicletas da Amazônia Ocidental e ALC"),
    ("7", "7 – SUFRAMA"), ("8", "8 – Venda a órgão público"), ("9", "9 – Outros"),
    ("10", "10 – Deficiente condutor"), ("11", "11 – Deficiente não condutor"),
    ("12", "12 – Órgão de fomento e desenvolvimento agropecuário"), ("16", "16 – Olimpíadas Rio 2016"),
    ("90", "90 – Solicitado pelo Fisco"),
]

CST_PIS_COFINS_SAIDA = [
    ("01", "01 – Tributável, alíquota básica"), ("02", "02 – Tributável, alíquota diferenciada"),
    ("03", "03 – Tributável, alíquota por unidade"), ("04", "04 – Monofásico, revenda a alíquota zero"),
    ("05", "05 – Substituição tributária"), ("06", "06 – Alíquota zero"), ("07", "07 – Isenta"),
    ("08", "08 – Sem incidência"), ("09", "09 – Suspensão"), ("49", "49 – Outras operações de saída"),
    ("99", "99 – Outras operações"),
]

CST_PIS_COFINS_ENTRADA = [
    ("50", "50 – Crédito: receita tributada no mercado interno"),
    ("51", "51 – Crédito: receita não tributada no mercado interno"), ("52", "52 – Crédito: receita de exportação"),
    ("53", "53 – Crédito: receitas tributadas e não tributadas"), ("56", "56 – Crédito: receitas mistas e exportação"),
    ("60", "60 – Crédito presumido: receita tributada"), ("70", "70 – Aquisição sem direito a crédito"),
    ("71", "71 – Aquisição com isenção"), ("72", "72 – Aquisição com suspensão"),
    ("73", "73 – Aquisição a alíquota zero"), ("74", "74 – Aquisição sem incidência"),
    ("75", "75 – Aquisição por substituição tributária"), ("98", "98 – Outras operações de entrada"),
    ("99", "99 – Outras operações"),
]

CST_IPI_SAIDA = [("50", "50 – Saída tributada"), ("51", "51 – Saída tributada com alíquota zero"),
                 ("52", "52 – Saída isenta"), ("53", "53 – Saída não tributada"), ("54", "54 – Saída imune"),
                 ("55", "55 – Saída com suspensão"), ("99", "99 – Outras saídas")]

CST_IPI_ENTRADA = [("00", "00 – Entrada com crédito"), ("01", "01 – Entrada tributada com alíquota zero"),
                   ("02", "02 – Entrada isenta"), ("03", "03 – Entrada não tributada"), ("04", "04 – Entrada imune"),
                   ("05", "05 – Entrada com suspensão"), ("49", "49 – Outras entradas")]

TIPO_ALIQUOTA_IPI = [("percentual", "Percentual (%)"), ("valor", "Valor por unidade")]

CST_IBS_CBS = [  # LC 214/2025 — tabela de CST do IBS/CBS
    ("000", "000 – Tributação integral"), ("010", "010 – Alíquotas uniformes"),
    ("011", "011 – Alíquotas uniformes reduzidas"), ("200", "200 – Alíquota reduzida"),
    ("220", "220 – Alíquota fixa"), ("221", "221 – Alíquota fixa proporcional"),
    ("222", "222 – Redução de base de cálculo"), ("400", "400 – Isenção"),
    ("410", "410 – Imunidade e não incidência"), ("510", "510 – Diferimento"), ("550", "550 – Suspensão"),
    ("620", "620 – Tributação monofásica"), ("800", "800 – Transferência de crédito"), ("810", "810 – Ajustes"),
    ("820", "820 – Regime específico"),
]

INDICADOR_IMPORTACAO = [("0", "0 – Nacional"), ("1", "1 – Importado")]

ESPECIES_PAGAMENTO = [  # meios de pagamento da NFC-e (tPag)
    ("01", "Dinheiro"), ("02", "Cheque"), ("03", "Cartão de crédito"), ("04", "Cartão de débito"),
    ("05", "Crediário da loja"), ("10", "Vale-alimentação"), ("11", "Vale-refeição"), ("12", "Vale-presente"),
    ("13", "Vale-combustível"), ("15", "Boleto"), ("16", "Depósito bancário"), ("17", "PIX"),
    ("18", "Transferência ou carteira digital"), ("19", "Programa de fidelidade"), ("90", "Sem pagamento"),
    ("99", "Outros"),
]

IPPT = [("P", "Própria"), ("T", "Terceiros")]
IAT = [("A", "Arredondamento"), ("T", "Truncamento")]
ABC = [("A", "A – mais vendido"), ("B", "B – intermediário"), ("C", "C – menos vendido")]
