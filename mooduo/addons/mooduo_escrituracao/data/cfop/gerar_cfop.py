"""Gera cfop_receita.csv e duvidosos.md a partir de fonte/saidas2.json (Anexo II do Convênio s/nº/1970, redação do
Ajuste SINIEF 03/24, com o 7.667 pelo Ajuste SINIEF 39/25). Tabela do Fiscal Mooduo. Rode nesta pasta:
    python gerar_cfop.py
Exceção de uma empresa para um CFOP duvidoso não muda esta tabela: ela entra pela regra da empresa (apuracao.py)."""
import json
import csv
import re
r = json.load(open('fonte/saidas2.json'))
# AJ SINIEF 39/25 (efeitos 01/02/2026): nova redação do 7.667
r = [(c, "Saída de combustíveis ou lubrificantes a consumidor ou usuário final." if c == "7667" else d) for c, d in r]
VIG = "2024-06-01"
TRUE_SUF = set("101 102 103 104 105 106 107 108 109 110 111 112 113 114 115 116 117 118 119 120 122 123 124 125 127 129 "
               "251 252 253 254 255 256 257 258 301 302 303 304 305 306 307 351 352 353 354 355 356 357 358 359 360 "
               "401 402 403 404 405 651 652 653 654 655 656 667 932 933".split())
TRUE_EXTRA = {"7501", "7504"}          # exportação direta pela trading / do lote formado
DUVIDA = {   # ficam false
 "131": "Remessa com previsão de posterior ajuste ou fixação de preço em ato cooperativo: a receita surge na fixação de preço (x.132), não na remessa.",
 "132": "Fixação de preço em ato cooperativo: é venda do cooperado, mas a receita da cooperativa em ato cooperativo tem exclusões próprias (Lei 5.764/71, MP 2.158-35/2001 art. 15, Lei 10.676/2003). Decidir por empresa (cooperado: true).",
 "159": "Fornecimento de produção em ato cooperativo (cooperativa ao cooperado): receita com exclusão/isenção específica de ato cooperativo; decidir por empresa.",
 "160": "Fornecimento de mercadoria de terceiros em ato cooperativo: idem x.159.",
 "456": "Saída referente à remuneração do produtor na integração/parceria rural: pode representar receita do integrado; depende do contrato.",
 "501": "Remessa com fim específico de exportação: é venda (receita de exportação indireta, sem contribuição, vai a M410) quando o destino é trading ou comercial exportadora; é transferência quando vai a outro estabelecimento do remetente. O CFOP sozinho não distingue.",
 "502": "Idem x.501, para mercadoria de terceiros.",
 "7552": "Saída para uso ou consumo de bordo em tráfego internacional: em geral é fornecimento vendido, equiparado a exportação, mas o título diz 'saída', não 'venda'.",
 "7667": "Nova redação (Ajuste SINIEF 39/25, efeitos 01/02/2026) troca 'Venda' por 'Saída' a consumidor em tráfego internacional, equiparada a exportação. Na prática é receita isenta (M410), mas o título não garante que haja venda.",
 "922": "Simples faturamento de venda para entrega futura: a receita é reconhecida na entrega (x.116/x.117), não no faturamento antecipado. Se a empresa reconhecer receita no faturamento, inverter, sem contar duas vezes.",
 "929": "Documento fiscal emitido para operação já acobertada por cupom ou NFC-e do varejo: a receita já está no documento do varejo; false evita duplicar.",
}
NOTA = {
 "551": "Venda de ativo imobilizado: receita não operacional excluída da base (Lei 9.718/98 art. 3º §2º IV no cumulativo; Lei 10.637/02 art. 1º §3º VI e Lei 10.833/03 art. 1º §3º II no não cumulativo). Fica fora de M210/M410.",
}
rows, duv = [], []
for c, d in r:
    suf = c[1:]
    t = (suf in TRUE_SUF) or (c in TRUE_EXTRA)
    if c in DUVIDA or (c[0] in "56" and suf in DUVIDA):
        t = False
        duv.append((c, d, DUVIDA.get(c) or DUVIDA[suf]))
    d = re.sub(r"\s+", " ", d).strip().rstrip(".")
    rows.append([c, d, "true" if t else "false", VIG, ""])
assert len({x[0] for x in rows}) == len(rows), "duplicado"
assert all(re.fullmatch(r"[567]\d{3}", x[0]) and not x[0].endswith("00") for x in rows)
assert not any(x[0][1:] in ("000","100","150","200","250","300","350","400","450","500","550","600","650","900") for x in rows)
with open("cfop_receita.csv", "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f, lineterminator="\n"); w.writerow(["cfop","descricao","gera_receita","vigencia_inicio","vigencia_fim"]); w.writerows(rows)
with open("duvidosos.md", "w", encoding="utf-8") as f:
    f.write("# CFOP de saída duvidosos (todos marcados false)\n\nFonte: Anexo II do Convênio s/nº/1970, redação do Ajuste SINIEF 03/24 (efeitos 01/06/2024), com o 7.667 pelo Ajuste SINIEF 39/25.\n\n")
    for c, d, m in duv: f.write(f"- **{c}** ({d.rstrip('.')}): {m}\n")
    f.write("\n## Notas (não são dúvida)\n")
    for c, _ , _ , _, _ in rows:
        if c[1:] in NOTA: f.write(f"- **{c}**: {NOTA[c[1:]]}\n")
print(len(rows), sum(x[2]=="true" for x in rows), len(duv))
print(" ".join(x[0] for x in rows if x[2]=="true"))
print("duv:", " ".join(c for c,_,_ in duv))
