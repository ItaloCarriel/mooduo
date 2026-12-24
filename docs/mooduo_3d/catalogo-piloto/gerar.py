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
 return dict(codigo="studio-piloto-"+slug(n),nome=n,descricao=d,licenca="empresa",autor="Mooduo",tags=[f],receita=dict(schema=1,unidade="mm",parametros=params,partes=[dict(id="corpo",cor="#517C68",forma=forma,operacoes=ops)],limites=dict(triangulos_max=200000,caixa_max_mm=[180,180,160]),geracao="botao",saidas=["stl","3mf"]))
def sph(d):return dict(tipo="esfera",diametro=d)
def star(d):return dict(tipo="estrela",pontas=5,diametro_externo=d,diametro_interno=d*.48,espessura=1.8)
def heart(d,h):return dict(tipo="coracao",largura=d,espessura=h)
def u(f,x=0,y=0,z=0,**kw):return op("unir",f,x=x,y=y,z=z,**kw)
def cut(f,x=0,y=0,z=0,**kw):return op("subtrair",f,x=x,y=y,z=z,**kw)
def scale():
 return dict(chave="escala",rotulo="Escala",tipo="numero",padrao=100,min=85,max=125,unidade="%",ajuda="Escala proporcional do modelo sólido.")
groups={}
def model(f,n,d,sh,ops,c,params=None):
 if params is None: params=[scale()];ops=ops+[{"op":"escalar","fator":"$escala / 100"}]
 m=mk(n,d,f,params,sh,ops)
 m["receita"]["partes"][0]["cor"]=c
 groups.setdefault(f,[]).append(m)

f="personagens"
model(f,"Robô jardineiro chibi","Personagem original em peça única, com pedestal, viseira escavada e vasinho estilizado.",
  rnd(56,41,4,7),[
    u(rnd(13,16,6,3),-10,0,3),u(rnd(13,16,6,3),10,0,3),
    u(rnd(32,20,23,4),0,0,8),u(rnd(40,26,21,5),0,0,29),
    cut(rnd(28,6,10,3),0,-13,35),u(cyl(3.3,9),0,0,48),u(sph(8),0,0,55),
    u(sph(13),-18,0,17),u(sph(13),18,0,15),
    u(cyl(13,8),23,-3,6),u(sph(10),23,-3,12),u(heart(9,3),23,-4,19,rx=25)
  ],"#377963")
model(f,"Alquimista da lua","Busto original com chapéu estrelado e base oval; silhueta simples para impressão decorativa.",
  rnd(61,52,4,12),[
    u(rnd(31,24,20,6),0,0,3),u(sph(25),0,-1,18),u(sph(7),0,-11,26),
    u(cyl(48,4),0,0,37),u(cyl(32,7),0,0,40),u(cyl(24,8),1,0,46),u(cyl(15,7),3,1,53),
    u(sph(13),4,2,58),cut(star(10),0,-15,44,rx=90)
  ],"#715C93")
model(f,"Piloto de nuvens","Busto original de capacete arredondado com visor gravado, ombreiras e pedestal.",
  rnd(59,47,4,8),[
    u(rnd(36,24,20,7),0,0,3),u(sph(17),-14,0,10),u(sph(17),14,0,10),
    u(cyl(19,8),0,0,19),u(sph(34),0,0,24),
    cut(rnd(26,8,13,4),0,-14,35),u(sph(13),-16,0,33),u(sph(13),16,0,33),
    cut(rnd(16,6,4,2),0,-11,22)
  ],"#426C9D")

f="veiculos"
def rodas(L,W,Z,d=18,t=8):
 return [u(cyl(d,t),sx*L,y,Z,rx=90) for sx in (-1,1) for y in (-W+t*.38,W+t*.62)]
def antes(chassi,X,Y,D):
 # rodas decorativas sobre a base plana presente no chassi; os tambores ficam a 0,15 mm do plano de impressão
 return [u(rnd(*chassi),0,0,3)] + rodas(X,Y,D/2+.15,d=D)
model(f,"Cupê retrô de mesa","Miniatura automotiva original e sem logotipo. Rodas fundidas, sem eixos móveis.",rnd(91,44,4,9),
 antes((88,37,14,8),29,17,18)+[
    u(rnd(40,30,13,8),-5,0,15),u(rnd(32,25,5,7),-5,0,26),
    cut(rnd(25,6,6,2),-7,-14,22),cut(rnd(25,6,6,2),-7,14,22),
    cut(rnd(6,22,5,2),13,0,22),u(rnd(9,33,4,3),41,0,6),u(rnd(8,33,4,3),-42,0,6),
    u(sph(6),39,-10,13),u(sph(6),39,10,13)
 ],"#995843")
model(f,"Furgão urbano em miniatura","Van decorativa original de teto alto e janelas rasas. Rodas e carroceria em peça única.",rnd(100,47,4,7),
 antes((94,39,14,7),31,18,19)+[
    u(rnd(62,37,28,6),-13,0,13),u(rnd(27,35,23,6),28,0,13),u(rnd(54,34,4,5),-13,0,40),
    cut(rnd(36,6,8,2),-14,-17,27),cut(rnd(36,6,8,2),-14,17,27),
    cut(rnd(7,29,11,3),39,0,22),cut(rnd(4,30,10,2),-43,0,23),
    u(rnd(9,36,4,3),45,0,7),u(rnd(8,36,4,3),-45,0,7)
 ],"#527D73")
model(f,"Buggy de dunas estilizado","Veículo original compacto com cabine aberta e pneus fundidos. Sem componentes móveis.",rnd(83,47,4,9),
 antes((78,33,12,7),28,18,21)+[
    u(rnd(29,30,10,5),22,0,13),u(rnd(20,32,13,4),-28,0,13),
    u(rnd(20,24,10,3),-7,0,12),cut(rnd(19,20,7,3),0,0,17),
    u(rnd(8,35,7,4),34,0,7),u(rnd(8,35,7,4),-34,0,7),
    u(rnd(7,31,11,3),-16,0,22),u(rnd(22,31,5,3),-8,0,31)
 ],"#B88436")

f="animais"
model(f,"Coruja geométrica de mesa","Coruja decorativa com olhos e penas gravados em um sólido de base plana.",poly(8,56,4),[
 u(sph(41),0,0,3),u(sph(37),0,0,30),
 u(poly(3,15,12),-13,0,54),u(poly(3,15,12),13,0,54),
 u(sph(22),-9,-12,35),u(sph(22),9,-12,35),
 cut(cyl(8,6),-9,-24,45,rx=-90),cut(cyl(8,6),9,-24,45,rx=-90),
 u(poly(3,10,8),0,-19,37),u(sph(15),-17,0,13),u(sph(15),17,0,13),
 cut(poly(3,9,5),0,-23,21,rx=-90)
 ],"#826149")
model(f,"Gato sentado estilizado","Animal decorativo com orelhas triangulares, focinho e cauda apoiada no pedestal.",rnd(60,45,4,9),[
 u(sph(38),0,3,3),u(sph(32),0,0,30),u(sph(24),0,0,21),
 u(poly(3,19,13),-12,0,50,rz=25),u(poly(3,19,13),12,0,50,rz=-25),
 u(sph(14),-8,-11,3),u(sph(14),8,-11,3),u(sph(12),-5,-13,38),u(sph(12),5,-13,38),
 cut(cyl(4,6),-7,-17,47,rx=-90),cut(cyl(4,6),7,-17,47,rx=-90),
 u(sph(15),16,8,3),u(sph(14),23,6,7),u(sph(12),25,1,12),u(sph(10),23,-6,16)
 ],"#986F62")
model(f,"Tartaruga de casco hexagonal","Tartaruga decorativa com casco facetado, pescoço curto e nadadeiras fundidas.",rnd(81,58,4,12),[
 u(rnd(51,37,11,13),-4,0,3),u(sph(41),-7,0,6),
 u(poly(6,29,10),-7,0,36),cut(poly(6,15,6),-7,0,44),
 u(sph(25),26,0,5),u(sph(15),11,0,7),
 u(rnd(20,13,8,4),7,-20,3,rz=-25),u(rnd(20,13,8,4),7,20,3,rz=25),
 u(rnd(20,12,8,4),-24,-20,3,rz=-15),u(rnd(20,12,8,4),-24,20,3,rz=15),
 u(poly(3,14,8),-32,0,3)
 ],"#648148")

f="molduras"
def frame(n,d,out,jan,rebaixo,ps,c):
 model(f,n,d,out,[cut(jan,z=-1),cut(rebaixo,z=-1)],c,ps)
W,H="$janela_largura","$janela_altura"
frame("Moldura retrato retangular","Janela padrão de 66 × 96 mm, rebaixo traseiro de 72 × 102 mm, 3 mm de profundidade; sem vidro ou apoio vertical.",
 rnd(W+" + 24",H+" + 24",7,3),box(W,H,9),box(W+" + 6",H+" + 6",4),
 [param("janela_largura","Largura útil",66,12),param("janela_altura","Altura útil",96,16)],"#548275")
Q="$janela"
frame("Moldura quadrada arredondada","Janela padrão de 77 × 77 mm, rebaixo de 83 × 83 mm, 3 mm de profundidade; sem vidro ou apoio vertical.",
 rnd(Q+" + 26",Q+" + 26",7,11),rnd(Q,Q,9,6),rnd(Q+" + 6",Q+" + 6",4,8),
 [param("janela","Janela útil",77,15)],"#466A84")
Q="$diametro"
frame("Moldura octogonal circular","Janela circular padrão de 78 mm, rebaixo traseiro de 84 mm, 3 mm de profundidade; sem vidro ou apoio vertical.",
 poly(8,Q+" * 1.2 + 24",7),cyl(Q,9),cyl(Q+" + 6",4),
 [param("diametro","Diâmetro útil",78,12)],"#986C5C")
def main():
 assert len(groups)==4 and all(len(g)==3 for g in groups.values())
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
