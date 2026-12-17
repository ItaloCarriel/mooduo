from collections import Counter
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile
import json, math, re, struct
import xml.etree.ElementTree as ET
from PIL import Image, ImageDraw

ROOT=Path(__file__).resolve().parent
A=ROOT/"amostras"
N={"m":"http://schemas.microsoft.com/3dmanufacturing/core/2015/02"}
def stl(p):
    b=p.read_bytes()
    n=struct.unpack_from("<I",b,80)[0]
    assert n>0 and len(b)==84+50*n, p
    return [tuple(tuple(v[i:i+3]) for i in (3,6,9)) for v in struct.iter_unpack("<12fH",b[84:])]
def threemf(p):
    with ZipFile(p) as z:
        assert z.testzip() is None and len(z.namelist())==3, p
        root=ET.fromstring(z.read("3D/3dmodel.model"))
    assert root.attrib["unit"]=="millimeter", p
    assert len(root.findall(".//m:build/m:item",N))==1, p
    v=[tuple(float(t.attrib[d]) for d in "xyz") for t in root.findall(".//m:vertex",N)]
    return [tuple(v[int(t.attrib[d])] for d in ("v1","v2","v3")) for t in root.findall(".//m:triangle",N)]
def support_and_volume(ts):
    edges=Counter()
    signed_edges=Counter()
    volume=0
    contact=0
    for a,b,c in ts:
        assert all(math.isfinite(x) for v in (a,b,c) for x in v)
        ab=[b[i]-a[i] for i in range(3)]
        ac=[c[i]-a[i] for i in range(3)]
        if max(abs(v[2]) for v in (a,b,c))<1e-5:
            contact+=abs(ab[0]*ac[1]-ab[1]*ac[0])/2
        v=a[0]*(b[1]*c[2]-b[2]*c[1])+a[1]*(b[2]*c[0]-b[0]*c[2])+a[2]*(b[0]*c[1]-b[1]*c[0])
        volume+=v/6
        for k,l in ((a,b),(b,c),(c,a)):
            if k==l: continue
            edge=tuple(sorted((k,l)))
            edges[edge]+=1
            signed_edges[edge]+=1 if k<l else -1
    box=[round(max(v[i] for t in ts for v in t)-min(v[i] for t in ts for v in t),4) for i in range(3)]
    assert abs(min(v[2] for t in ts for v in t))<1e-5 and all(0<v<=a for v,a in zip(box,(180,180,160))),box
    assert math.isfinite(volume) and volume>0 and contact>=60,(volume,contact)
    # The output is quantized; coincident faces with multiplicity > 2 are not accepted.
    assert all(n==2 for n in edges.values()) and not any(signed_edges.values()),"Aresta aberta ou inconsistente no arquivo exportado."
    return {"dimensoes_mm":box,"volume_mm3":round(volume,2),"apoio_mm2":round(contact,2),"triangulos":len(ts)}
def render(ps, rgb):
    tris=[]; alluv=[]
    for p in ps:
        v=[tuple(p["v"][i:i+3]) for i in range(0,len(p["v"]),p["s"])]
        uv=[((x+y)*0.707,(x-y)*0.355-z*0.866,(x-y)*0.612+z*0.5) for x,y,z in v]
        alluv+=uv
        for a,b,c in zip(*[iter(p["t"])]*3):
            q=[uv[i] for i in (a,b,c)]
            ab=[v[b][i]-v[a][i] for i in range(3)]
            ac=[v[c][i]-v[a][i] for i in range(3)]
            n=(ab[1]*ac[2]-ab[2]*ac[1],ab[2]*ac[0]-ab[0]*ac[2],ab[0]*ac[1]-ab[1]*ac[0])
            size=math.hypot(*n)
            if size<=0: continue
            luz=0.58+0.42*max(0,sum(x*y for x,y in zip(n,(.35,-.45,.82)))/size)
            tris.append((sum(u[2] for u in q),q,tuple(round(c*luz) for c in rgb)))
    x0,x1=min(p[0] for p in alluv),max(p[0] for p in alluv)
    y0,y1=min(p[1] for p in alluv),max(p[1] for p in alluv)
    s=min(470/max(1,x1-x0),330/max(1,y1-y0))
    i=Image.new("RGB",(640,480),(246,248,247))
    g=ImageDraw.Draw(i)
    for _,q,col in sorted(tris,key=lambda p:p[0]):
        g.polygon([(320+(x-(x0+x1)/2)*s,240+(y-(y0+y1)/2)*s) for x,y,_ in q],fill=col)
    b=BytesIO(); i.resize((320,240),Image.Resampling.LANCZOS).save(b,"WEBP",quality=83)
    return b.getvalue()

meta=json.loads((ROOT/"manifesto.json").read_text(encoding="utf8"))
malhas=json.loads((A/"malhas.json").read_text(encoding="utf8"))
assert len(meta)==len(malhas)==12
colors={}
for f in ROOT.glob("0[1-4]-*.json"):
    for m in json.loads(f.read_text(encoding="utf8"))["modelos"]:
        colors[m["codigo"]]=m["receita"]["partes"][0]["cor"].lstrip("#")
reopen={}; checks={}
for item in meta:
    code=item["codigo"]
    one=stl(A/(code+".stl"));two=threemf(A/(code+".3mf"))
    try:
        x=support_and_volume(one);y=support_and_volume(two)
        assert x["triangulos"]==y["triangulos"] and abs(x["volume_mm3"]-y["volume_mm3"])<.1
    except AssertionError as e:raise AssertionError(f"{code}: {e}") from e
    reopen[code]=x
    rgb=tuple(int(colors[code][i:i+2],16) for i in (0,2,4))
    bb=render(malhas[code],rgb)
    assert len(bb)<50*1024 and Image.open(BytesIO(bb)).size==(320,240)
    m=code+".webp";(A/m).write_bytes(bb)
    checks[m]=sha256(bb).hexdigest()
(A/"miniaturas-sha256.json").write_text(json.dumps(checks,indent=2)+"\n",encoding="utf8")
(ROOT/"reabertura.json").write_text(json.dumps(reopen,indent=2)+"\n",encoding="utf8")
print("12 pares STL/3MF reabertos e 12 miniaturas verificadas.")
