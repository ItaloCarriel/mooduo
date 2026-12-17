import json, re, unicodedata, pathlib, itertools
D=pathlib.Path(__file__).parent
def box(w,d,h): return dict(tipo="caixa",largura=w,profundidade=d,altura=h)
def rnd(w,d,h,r): return dict(tipo="placa_arredondada",largura=w,altura=d,espessura=h,raio=r)
def cyl(d,h): return dict(tipo="cilindro",diametro=d,altura=h)
def poly(n,d,h): return dict(tipo="poligono_regular",lados=n,diametro=d,espessura=h)
def op(k,form,**kw): return dict(op=k,forma=form,**kw)
def hole(d,**kw): return dict(op="furo",diametro=d,**kw)
def slug(s): return re.sub(r"[^a-z0-9]+","-",unicodedata.normalize("NFKD",s).encode("ascii","ignore").decode().lower()).strip("-")
def param(k,label,v,delta): return dict(chave=k,rotulo=label,tipo="numero",padrao=v,min=v-delta,max=v+delta,unidade="mm",ajuda="Medida da peça em milímetros.")
def mk(n,d,f,params,forma,ops):
 return dict(codigo="studio-"+slug(n),nome=n,descricao=d,licenca="empresa",autor="Mooduo",tags=[f],receita=dict(schema=1,unidade="mm",parametros=params,partes=[dict(id="corpo",cor="#517C68",forma=forma,operacoes=ops)],limites=dict(triangulos_max=200000,caixa_max_mm=[180,180,160]),geracao="botao",saidas=["stl","3mf"]))
def pocket(n,d,w,l,h,holes=0,div=0,kind="round"):
 W,L="$largura","$profundidade"
 core=rnd(W,L,h,5) if kind=="round" else box(W,L,h)
 ops=[op("subtrair",box(W+" - 6",L+" - 6",h),z=3)]
 for i in range(div):
  x=0 if div==1 else (-1 if i==0 else 1)*w/6
  ops.append(op("unir",box(4,L+" - 4",h-2),x=x,z=1))
 for i in range(holes):
  x=(i-(holes-1)/2)*10
  ops.append(hole(3,x=x,y=L+" / 2 - 1.5"))
 return core,ops,[param("largura","Largura",w,8),param("profundidade","Profundidade",l,5)]
def socket(n,d,w,l,h,points,r=4,kind="round"):
 W,L="$largura","$profundidade"
 core=rnd(W,L,h,r) if kind=="round" else box(W,L,h)
 ops=[op("subtrair",cyl(dia,h),x=x,y=y,z=3) for x,y,dia in points]
 return core,ops,[param("largura","Largura",w,6),param("profundidade","Profundidade",l,5)]
def plate(n,d,w,l,h,ops,kind=0):
 W,L="$largura","$profundidade"
 core=[rnd(W,L,h,4),box(W,L,h),poly(6,W,h),poly(8,W,h),cyl(W,h)][kind]
 ps=[param("largura","Largura",w,6)]
 if kind in (0,1): ps.append(param("profundidade","Profundidade",l,5))
 return core,ops,ps
groups={}
def add(f,n,d,spec):
 form,ops,ps=spec; groups.setdefault(f,[]).append(mk(n,d,f,ps,form,ops))
def P(f,n,d,w,l,h,holes=0,div=0,kind="round"): add(f,n,d,pocket(n,d,w,l,h,holes,div,kind))
def S(f,n,d,w,l,h,p,kind="round"):add(f,n,d,socket(n,d,w,l,h,p,kind=kind))
def A(f,n,d,w,l,h,o,k=0): add(f,n,d,plate(n,d,w,l,h,o,k))
f="mesa-e-escritorio"
P(f,"Bandeja de mesa com dois nichos","Organiza chaves, moeda e acessórios pequenos em dois compartimentos.",122,75,16,0,1)
P(f,"Porta-clipes três nichos","Separa três tamanhos de clipes em uma peça compacta.",96,50,18,0,2)
S(f,"Berço para quatro marcadores","Reúne quatro marcadores na vertical; confira o diâmetro de 17 mm.",94,46,36,[(-30,0,17),(-10,0,17),(10,0,17),(30,0,17)])
S(f,"Porta-lápis em quincunce","Cinco encaixes de 11 mm mantêm lápis separados.",68,58,31,[(-17,-14,11),(17,-14,11),(0,0,11),(-17,14,11),(17,14,11)])
A(f,"Suporte de cartão inclinado","Encaixe transversal para cartão, sem ferragens.",95,48,18,[op("subtrair",box("$largura - 12",3,14),rx=12,z=10)])
A(f,"Guia de cabos quatro ranhuras","Assenta cabos soltos na mesa; não atua como isolante.",80,35,10,[op("subtrair",box(4,40,8),x=x,z=5) for x in [-24,-8,8,24]])
A(f,"Berço de celular com passagem central","Apoia celular sem capa grossa, com abertura para o cabo.",86,72,13,[op("subtrair",box(62,13,13),y=10,rx=15,z=6),op("subtrair",box(18,35,15),y=19,z=4)])
P(f,"Porta-carimbos de bancada","Cavidade alta para guardar carimbos pequenos.",66,69,35)
A(f,"Guia de anotações com dois rasgos","Mantém dois cartões de anotação separados.",106,60,19,[op("subtrair",box(83,4,15),y=y,rx=8,z=8) for y in [-13,13]])
A(f,"Passa-cabo de bancada com três furos","Placa de arrumação para cabos com pontas pequenas.",78,39,5,[hole(10,x=-20),hole(12),hole(8,x=21)])
f="oficina-leve"
S(f,"Porta-bits em fila","Recebe seis bits pequenos em cavidades de 7 mm.",91,35,18,[(i,0,7) for i in [-30,-18,-6,6,18,30]])
S(f,"Porta-brocas em escada","Cinco cavidades graduadas de 3 a 10 mm.",81,38,25,[(-26,-3,3),(-14,4,4),(-2,-3,6),(10,4,8),(25,-3,10)])
P(f,"Bandeja comprida de parafusos","Deixa fixadores de comprimentos diferentes separados.",128,46,20,0,1,"box")
P(f,"Bandeja de triagem de arruelas","Três compartimentos para separar diâmetros.",112,66,22,0,2,"box")
S(f,"Berço de três soquetes","Encaixes de 18, 21 e 24 mm para guardar soquetes fora do uso.",112,59,27,[(-33,-5,18),(0,4,21),(34,-5,24)])
A(f,"Placa gabarito de círculos","Aberturas de referência; conferir dimensões após impressão.",118,43,5,[hole(a,x=x) for a,x in [(5,-44),(8,-27),(12,-8),(16,15),(20,41)]],1)
A(f,"Calço chanfrado para alinhamento leve","Referência de posicionamento, não indicado para sustentar cargas.",64,43,13,[op("subtrair",box(90,65,20),rx=10,z=19)],1)
S(f,"Porta-pontas de pincel em duas fileiras","Mantém seis cabos separados para secagem.",78,62,24,[(x,y,10) for x in [-22,0,22] for y in [-12,12]])
A(f,"Testador de folgas para encaixes","Varia quatro fendas para ensaio de tolerância da impressora.",78,40,6,[op("subtrair",box(a,30,10),x=x,y=10) for a,x in [(2,-24),(3,-8),(4,8),(5,24)]],1)
A(f,"Suporte para rolo pequeno de fita","Disco de repouso com poste central.",77,40,5,[op("unir",cyl(18,35),z=3)],4)
f="casa-e-organizacao"
P(f,"Descarregador de bolsos","Bandeja rasa com nichos largo e estreito para acessórios.",146,82,15,0,1)
P(f,"Bandeja de bijuterias três nichos","Três espaços rasos para separar peças pequenas.",119,65,13,0,2)
P(f,"Bandeja compacta de gaveta","Contém objetos pequenos e empilhamento não é necessário.",90,68,23)
A(f,"Descanso hexagonal com canaletas","Apoio de mesa para objetos frios.",95,0,6,[op("subtrair",box(58,2.5,3),y=y,z=4) for y in [-16,-8,0,8,16]],2)
A(f,"Descanso octogonal com anel","Apoio de mesa com borda elevada.",98,0,5,[op("unir",poly(8,87,2),z=4),op("subtrair",poly(8,81,4),z=5)],3)
A(f,"Apoio para controle remoto","Base com canal único para controle estreito.",93,66,18,[op("subtrair",box(52,18,17),rx=10,z=7)])
S(f,"Organizador de três frascos pequenos","Acomoda três frascos de até 23 mm de base.",116,52,22,[(-30,0,23),(0,0,23),(30,0,23)])
A(f,"Gancho seco de bancada","Bandeja com poste para elásticos e laços leves.",76,58,5,[op("unir",cyl(12,47),z=3),op("unir",cyl(23,4),z=45)])
A(f,"Berço para esponja com drenagem","Base com furos para facilitar o escoamento.",96,68,5,[hole(6,x=x,y=y) for x in [-26,0,26] for y in [-14,14]])
P(f,"Caixa aberta para pilhas soltas","Separa pilhas por tamanho; não é compartimento elétrico.",102,64,28,0,1,"box")
f="presentes-e-sinalizacao"
def tag(n,d,w,l,k,t,more=[]):
 ps=dict(chave="texto",rotulo="Texto",tipo="texto",padrao=t,max_len=10,ajuda="Até dez caracteres; confira a prévia para textos mais largos.")
 form,ops,p=plate(n,d,w,l,4,more+[dict(op="relevo_texto",texto="$texto",tamanho=6,altura=0.8)],k)
 add(f,n,d,(form,ops,p+[ps]))
tag("Etiqueta retangular para gaveta","Personalize o nome e prenda a placa por dois furos.",74,32,1,"GAVETA",[hole(4,x=-27),hole(4,x=27)])
tag("Identificador circular para caixas","Etiqueta circular com furo superior para cordão.",53,0,4,"CAIXA",[hole(4,y=16)])
tag("Selo hexagonal para presente","Personalize o nome do presente em uma peça hexagonal.",51,0,2,"PARABÉNS",[hole(4,y=14)])
tag("Plaqueta octogonal de bancada","Placa leve para identificar uma bancada.",57,0,3,"OFICINA",[hole(4,x=-18),hole(4,x=18)])
tag("Etiqueta dupla para varal organizador","Dois furos de suspensão na borda superior.",91,48,0,"ORDEM",[hole(5,x=-31,y=12),hole(5,x=31,y=12)])
tag("Placa alongada de nome para porta","Personalizável e preparada para fixação adesiva.",101,41,0,"ENTRADA",[])
A(f,"Medalha de evento com borda","Disco liso com borda elevada e furo para fita fina.",70,0,5,[op("subtrair",cyl("$largura - 9",2),z=4),hole(6,y=25)],4)
A(f,"Pendente coração com ilhó","Ornamento leve sem identificação de marcas.",52,0,4,[op("unir",dict(tipo="coracao",largura=46,espessura=4),y=-12),hole(5,y=16)],4)
A(f,"Estrela de janela","Ornamento regular para pendurar por um fio.",77,0,4,[op("intersectar",dict(tipo="estrela",pontas=5,diametro_externo=70,diametro_interno=36,espessura=4)),hole(4)],4)
A(f,"Placa de identificação de quatro cantos","Placa lisa com quatro pontos de fixação.",100,55,4,[hole(4,x=x,y=y) for x in [-38,38] for y in [-16,16]],1)
f="exposicao-e-varejo"
A(f,"Porta-preço de balcão em canal","Canal transversal para um cartão de preço.",105,43,17,[op("subtrair",box(91,4,16),y=2,rx=13,z=10)])
A(f,"Expositor de dois cartões paralelos","Exibe duas fichas no mesmo apoio.",117,58,20,[op("subtrair",box(94,4,17),y=y,rx=10,z=8) for y in [-11,11]])
A(f,"Expositor escalonado em três alturas","Degraus para itens leves, como caixas de amostra.",116,78,5,[op("unir",box(98,46,9),y=10,z=4),op("unir",box(81,21,17),y=20,z=4)])
S(f,"Tabuleiro com quatro bases de amostras","Quatro rebaixos em quadrado para amostras de embalagem.",97,84,10,[(x,y,23) for x in [-22,22] for y in [-18,18]])
S(f,"Mostruário de cinco miniaturas","Apoios alternados para miniaturas com base circular.",140,70,10,[(x,(i%2)*15-7,17) for i,x in enumerate([-49,-24,0,24,49])])
P(f,"Organizador de cartões de visita","Bandeja aberta para cartões; ajuste a largura pelo editor.",103,72,20,0,0,"box")
A(f,"Descanso de tag inclinado para prateleira","Encaixe central robusto para etiqueta rígida.",70,49,20,[op("subtrair",box(54,7,17),rx=20,z=10)],1)
A(f,"Pedestal octogonal de miniaturas","Base alta para peças leves e pequenas.",88,0,8,[op("unir",poly(8,58,15),z=7)],3)
A(f,"Base dupla para cartões em ângulo","Dois rasgos cruzados permitem posições alternativas.",104,77,20,[op("subtrair",box(66,4,14),rz=z,z=10) for z in [-28,28]])
A(f,"Bandeja perfurada de exposição","Placa com aberturas em disposição alternada.",125,75,7,[hole(8 if i%2 else 12,x=x,y=y) for i,x in enumerate([-38,-12,12,38]) for y in [-20,0,20]])
f="jardinagem-e-organizacao"
A(f,"Marcador de vaso ponta chanfrada","Placa lisa de identificação para inserir em terra macia.",28,134,4,[op("subtrair",box(15,25,6),x=x,y=-66,rz=(28 if x<0 else -28)) for x in [-12,12]],1)
A(f,"Placa de canteiro com dois furos","Etiqueta com ponto para cordão nas duas laterais.",103,51,5,[hole(5,x=-38),hole(5,x=38)])
A(f,"Base de vaso com drenos em cruz","Apoio perfurado para pequenos vasos; sem vedação.",105,0,6,[hole(6,x=x,y=y) for x,y in [(-23,0),(23,0),(0,0),(0,-23),(0,23)]],4)
A(f,"Apoio quadrado para vaso com pés","Quatro pés integrados proporcionam espaço sob o vaso leve.",102,102,7,[op("unir",cyl(15,8),x=x,y=y,z=-6) for x in [-34,34] for y in [-34,34]],1)
P(f,"Porta ferramentas pequenas de jardinagem","Duas cavidades abertas para guardar itens manuais.",134,75,32,0,1,"box")
S(f,"Suporte para três tutores em bancada","Cavidades para organizar tutores pequenos quando guardados.",97,46,30,[(-27,0,9),(0,0,12),(27,0,15)])
A(f,"Anel para separar mudas em bancada","Anel aberto no centro para delimitar grupos de mudas.",84,0,8,[op("subtrair",cyl("$largura - 14",12)),op("subtrair",box(18,40,12),y=34)],4)
A(f,"Grade para escorrer acessórios do jardim","Placa plana com canais transversais de drenagem.",125,86,5,[op("subtrair",box(93,5,7),y=y) for y in [-24,-12,0,12,24]],1)
P(f,"Bandeja de triagem de envelopes de sementes","Três nichos para envelopes secos de tamanhos pequenos.",139,77,26,0,2)
A(f,"Placa circular de vaso com alça","Etiqueta circular com furo largo para amarração.",62,0,4,[op("unir",cyl(22,4),y=32),hole(9,y=33)],4)

def main():
 assert len(groups)==6 and all(len(g)==10 for g in groups.values())
 manifest=[]
 codes=set()
 for i,(family,models) in enumerate(groups.items(),1):
  name=f"{i:02}-{family}.json"
  for m in models:
   assert m["codigo"] not in codes
   codes.add(m["codigo"])
   manifest.append({k:m[k] for k in ("codigo","nome","descricao","tags")} | {"lote":name})
  raw=json.dumps(dict(formato="mooduo-3d-pacote",versao=1,modelos=models),ensure_ascii=False,indent=2)+"\n"
  assert len(raw.encode())<2_000_000
  (D/name).write_text(raw,encoding="utf-8")
 (D/"manifesto.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")

if __name__=="__main__": main()
