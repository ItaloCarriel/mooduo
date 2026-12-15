"""Importar e exportar planilha em qualquer lista de cadastro."""

from __future__ import annotations

import csv
import io
import re
import zipfile
from datetime import date, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient


def test_planilha_csv_e_xlsx_idem_e_xlsx_com_texto_compartilhado():
    from mooduo.web.planilha import escrever_csv, escrever_xlsx, ler_planilha

    cab = ["Nome", "Nota"]
    linhas = [["Café & <p>", "1;2"], ["  espaço  ", "ok"]]
    lido_csv = ler_planilha("a.csv", escrever_csv(cab, linhas))
    lido_xlsx = ler_planilha("a.xlsx", escrever_xlsx(cab, linhas))
    assert lido_csv == (cab, linhas)
    assert lido_xlsx == (cab, linhas)
    # vírgula como separador também entra
    assert ler_planilha("b.csv", b"Nome,Nota\nA,B\n") == (["Nome", "Nota"], [["A", "B"]])
    with pytest.raises(ValueError, match="XLS antigo"):
        ler_planilha("velho.xls", b"nao")

    # planilha feita à mão, com texto compartilhado e uma célula pulada (A e C)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", "<Types></Types>")
        z.writestr("xl/sharedStrings.xml", (
            '<?xml version="1.0"?><sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            "<si><t>Nome</t></si><si><t>Cidade</t></si><si><t>Ana</t></si></sst>"
        ))
        z.writestr("xl/worksheets/sheet1.xml", (
            '<?xml version="1.0"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
            '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="inlineStr"><is><t>Idade</t></is></c>'
            '<c r="C1" t="s"><v>1</v></c></row>'
            '<row r="2"><c r="A2" t="s"><v>2</v></c><c r="C2"><v>3</v></c></row>'
            "</sheetData></worksheet>"
        ))
    cab2, linhas2 = ler_planilha("feito.xlsx", buf.getvalue())
    assert cab2 == ["Nome", "Idade", "Cidade"]
    assert linhas2 == [["Ana", "", "3"]]


def test_datas_numeros_e_campos_sensiveis_fora_da_arvore(database):
    del database
    from mooduo.orm import registry
    from mooduo.orm.fields import Date, Monetary
    from mooduo.web.io_dados import _parsear, _parsear_data, arvore

    assert _parsear_data(Date("Dia"), "31/12/2024") == date(2024, 12, 31)
    assert _parsear_data(Date("Dia"), "2024-12-31") == date(2024, 12, 31)
    assert _parsear_data(Date("Dia"), "45000") == date(1899, 12, 30) + timedelta(days=45000)
    assert _parsear(None, Monetary("Preço"), "1.234,56", {}) == Decimal("1234.56")

    def caminhos(modelo):
        out = []

        def walk(nos):
            for n in nos:
                out.append(n["path"])
                walk(n["children"])
        walk(arvore(registry.get(modelo)))
        return out

    usuario = caminhos("core.user")
    assert "login" in usuario and "password_hash" not in usuario and "nova_senha" not in usuario
    marca = caminhos("catalogo.marca")
    assert "nome" in marca and "fabricante_id" in marca and "fabricante_id/nome" in marca
    assert "origin_node_id" not in marca and "deleted_at" not in marca


@pytest.fixture()
def web():
    from mooduo.web.app import app

    with TestClient(app) as c:
        c.post("/login", data={"login": "ana", "senha": "mooduo"})
        yield c


def _csv(resposta) -> list[list[str]]:
    return list(csv.reader(io.StringIO(resposta.content.decode("utf-8-sig")), delimiter=";"))


def _token(html: str) -> str:
    return re.search(r'name="token" value="([^"]+)"', html).group(1)


def _escolhidos(html: str) -> list[str]:
    blocos = re.findall(r'<select name="campo"[^>]*>(.*?)</select>', html, re.S)
    out = []
    for bloco in blocos:
        m = re.search(r'<option value="([^"]*)"[^>]*selected', bloco)
        out.append(m.group(1) if m else "")
    return out


def test_toda_lista_tem_importar_e_exportar(web):
    for path in ("/catalogo/marcas", "/catalogo/linhas", "/clientes", "/financeiro/contas", "/servicos"):
        t = web.get(path).text
        assert "Importar registros" in t and "Planilha" in t, path
        assert f'href="{path}/importar"' in t, path
        assert "Exportar dados" in t and 'id="dlg-exportar"' in t, path
        assert web.get(path + "/importar").status_code == 200
    marcas = web.get("/catalogo/marcas").text
    assert "fabricante_id/nome" in marcas
    assert "Escolha um arquivo" in web.post("/catalogo/linhas/importar", data={}).text
    recusa = web.post("/catalogo/marcas/exportar", data={"formato": "csv", "campos": "password_hash"})
    assert "Escolha ao menos um campo" in recusa.text


def test_exporta_atualiza_e_cria_por_planilha(web):
    token = "ZX" + uuid_curto()
    fab = web.post("/catalogo/fabricantes", data={"nome": f"Fab {token}"})
    fab_id = str(fab.url).split("?")[0].rsplit("/", 1)[-1]
    marca = web.post("/catalogo/marcas", data={"nome": f"Marca {token}", "fabricante_id": fab_id})
    assert "salva." in marca.text  # marca é feminina: "Marca … salva."
    marca_id = str(marca.url).split("?")[0].rsplit("/", 1)[-1]
    assert web.post("/catalogo/marcas", data={"nome": f"Outra {token}"}).status_code == 200

    humano = web.post("/catalogo/marcas/exportar?q=" + token, data={
        "formato": "csv", "campos": ["nome", "fabricante_id"],
    })
    assert "text/csv" in humano.headers["content-type"]
    tabela = _csv(humano)
    assert tabela[0] == ["Nome da marca", "Fabricante"]
    nomes = {linha[0] for linha in tabela[1:]}
    assert f"Marca {token}" in nomes and f"Outra {token}" in nomes
    linha_marca = next(l for l in tabela[1:] if l[0] == f"Marca {token}")
    assert linha_marca[1] == f"Fab {token}"

    comp = web.post("/catalogo/marcas/exportar", data={
        "formato": "csv", "compativel": "1", "campos": ["nome", "fabricante_id"],
        "ids": marca_id,
    })
    so_uma = _csv(comp)
    assert so_uma[0] == ["id", "nome", "fabricante_id"]
    assert len(so_uma) == 2 and so_uma[1][0] == marca_id and so_uma[1][2] == f"Fab {token}"
    assert fab_id not in so_uma[1]

    novo = f"Marca {token} alterada"
    criada = f"Marca {token} nova"
    ruim = f"Marca {token} ruim"
    arquivo = io.StringIO()
    csv.writer(arquivo, delimiter=";").writerows([
        so_uma[0],
        [marca_id, novo, f"Fab {token}"],
        ["", criada, f"Fab {token}"],
        ["", ruim, "Fantasma que nao existe"],
    ])
    passo = web.post("/catalogo/marcas/importar", files={
        "arquivo": ("marcas.csv", arquivo.getvalue().encode("utf-8"), "text/csv"),
    })
    assert _escolhidos(passo.text) == ["id", "nome", "fabricante_id"]
    fim = web.post("/catalogo/marcas/importar", data={
        "token": _token(passo.text), "campo": ["id", "nome", "fabricante_id"],
    })
    assert "1 registro criado" in fim.text
    assert "1 registro atualizado" in fim.text
    assert "Fantasma que nao existe" in fim.text
    lista = web.get("/catalogo/marcas?q=" + token).text
    assert novo in lista and criada in lista and ruim not in lista

    # a outra marca não foi tocada, e o xlsx da linha filtrada só traz ela
    xlsx = web.post(f"/catalogo/marcas/exportar?q=Outra%20{token}", data={"formato": "xlsx", "campos": "nome"})
    assert xlsx.content[:2] == b"PK"
    from mooduo.web.planilha import ler_planilha
    cab, linhas = ler_planilha("m.xlsx", xlsx.content)
    assert cab == ["Nome da marca"] and linhas == [[f"Outra {token}"]]


def test_importa_xlsx_e_grava_modelo(web):
    from mooduo.web.planilha import escrever_xlsx

    token = "ZY" + uuid_curto()
    nome = f"Linha {token}"
    passo = web.post("/catalogo/linhas/importar", files={
        "arquivo": ("linhas.xlsx", escrever_xlsx(["nome"], [[nome]]),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    })
    assert _escolhidos(passo.text) == ["nome"]
    fim = web.post("/catalogo/linhas/importar", data={"token": _token(passo.text), "campo": "nome"})
    assert "1 registro criado" in fim.text
    assert nome in web.get("/catalogo/linhas?q=" + token).text

    salvo = web.post("/catalogo/linhas/modelo", json={
        "nome": f"Modelo {token}", "campos": ["nome"], "formato": "csv", "compativel": True,
    })
    assert salvo.status_code == 200 and salvo.json()["nome"] == f"Modelo {token}"
    pagina = web.get("/catalogo/linhas").text
    assert f"Modelo {token}" in pagina
    apagado = web.post("/catalogo/linhas/modelo", json={"apagar": salvo.json()["id"]})
    assert apagado.json()["ok"] is True
    assert f"Modelo {token}" not in web.get("/catalogo/linhas").text


def uuid_curto() -> str:
    import uuid
    return uuid.uuid4().hex[:8]



def test_importa_produtos_com_codigos_e_nomes_de_unidades(web):
    tag = uuid_curto()
    url = "/produtos/importar"
    arquivo = ("ID,Código,Descrição,Unidade,Preço\n"
               f"123,{tag}A,Item um,Unidade,\"84,9\"\n"
               f"124,{tag}B,Item dois,Peça,10\n"
               f"125,{tag}C,Item três,UNI,20\n"
               f"126,{tag}D,Item quatro,PC,30\n"
               f"127,{tag}E,Item inválido,Balde,40\n")
    passo = web.post(url, files={"arquivo": ("produtos.csv", arquivo.encode(), "text/csv")})
    mapa = _escolhidos(passo.text)
    assert mapa == ["", "sku", "nome", "uom", "preco_base"]
    fim = web.post(url, data={"token": _token(passo.text), "campo": mapa})
    assert "4 registros criados" in fim.text
    assert "Balde" in fim.text and "Peça (pç)" not in fim.text
    comp = web.post("/produtos/exportar?q=" + tag, data={
        "formato": "csv", "compativel": "1", "campos": ["sku", "uom", "preco_base"],
    })
    cab, *linhas = _csv(comp)
    indices = [cab.index(campo) for campo in ("sku", "uom", "preco_base")]
    registros = {row[indices[0]]: (row[indices[1]], Decimal(row[indices[2]])) for row in linhas}
    assert registros == {f"{tag.upper()}{k}": (un, Decimal(v)) for k, un, v in (
        ("A", "un", "84.9"), ("B", "pc", "10"), ("C", "un", "20"), ("D", "pc", "30"),
    )}



def test_importacao_relacoes_e_opcoes_preservam_identidade(monkeypatch):
    from types import SimpleNamespace

    from mooduo.orm import fields
    from mooduo.web import io_dados

    escolhas = fields.Selection([("a", "São José"), ("b", "Sao  Jose")], "Opção")
    assert io_dados._parsear(None, escolhas, "SÃO JOSÉ", {}) == "a"
    with pytest.raises(ValueError, match="ambíguo"):
        io_dados._parsear(None, escolhas, "sao jose", {})

    ids = {"Fábrica, Norte": 1, "Loja Sul": 2}
    monkeypatch.setattr(io_dados, "_resolver", lambda _env, _model, valor, _cache, _rotulo: ids[valor])
    tags = fields.Many2many("etiqueta.gerencial", "rel", "Etiquetas")
    assert io_dados._parsear(None, tags, "Fábrica, Norte | Loja Sul | Loja Sul", {}) == [1, 2]

    for modelo, valor in (("fiscal.ncm", "3916.90.10 — Descrição"),
                          ("fiscal.cest", "10.005.00")):
        filtros = []
        def buscar(filtro, limit):
            filtros.append(filtro)
            return SimpleNamespace(ids=[77])
        classe = SimpleNamespace(_name=modelo, _rec_name="codigo", _fields={"codigo": SimpleNamespace(column=True)})

        assert io_dados._buscar_relacionado({modelo: SimpleNamespace(search=buscar)}, classe, valor) == [77]
        esperado = "39169010" if modelo == "fiscal.ncm" else "1000500"
        assert filtros == [io_dados.Filter.eq("codigo", esperado)]



def test_produtos_cadastram_marcas_e_linhas_sem_duplicar(web):
    tag = uuid_curto()
    url = "/produtos/importar"
    colunas = ["sku", "nome", "marca_id", "linha_id", "uom"]
    marca, linha = f"Marca {tag}", f"Linha {tag}"
    orfa = f"Sem produto {tag}"
    arquivo = io.StringIO()
    csv.writer(arquivo).writerows([
        colunas,
        [f"{tag}A", "Produto A", marca, linha, "Unidade"],
        [f"{tag}B", "Produto B", marca.upper().replace(" ", "   "), linha.lower(), "Peça"],
        [f"{tag}C", "", orfa, linha, "un"],
    ])
    passo = web.post(url, files={"arquivo": ("produtos.csv", arquivo.getvalue().encode(), "text/csv")})
    assert _escolhidos(passo.text) == colunas
    fim = web.post(url, data={"token": _token(passo.text), "campo": colunas})
    assert "2 registros criados" in fim.text
    assert "Preencha o nome e o código do produto." in fim.text
    for recurso, esperado in (("marcas", marca), ("linhas", linha)):
        exp = web.post(f"/catalogo/{recurso}/exportar?q={tag}", data={"formato": "csv", "campos": "nome"})
        assert _csv(exp)[1:] == [[esperado]]
    comp = web.post(f"/produtos/exportar?q={tag}", data={
        "formato": "csv", "compativel": "1", "campos": ["sku", "marca_id", "linha_id"],
    })
    cab, *linhas = _csv(comp)
    assert len(linhas) == 2
    assert all(row[cab.index("marca_id")] == marca and row[cab.index("linha_id")] == linha for row in linhas)



def test_saldo_inicial_por_deposito_so_com_opcao_e_sem_repetir(web):
    tag = uuid_curto()
    produto = f"Saldo #{tag}"
    ponto = f"Depósito {tag}"
    url = "/produtos/importar"
    cab = ["Código", "Descrição", "Unidade", "Estoque", "Localização", "Preço de custo"]
    mapa = ["sku", "nome", "uom", "_saldo_inicial", "_saldo_deposito", "_saldo_custo"]

    def importar(registros, *, estoque=False, padrao=""):
        arquivo = io.StringIO()
        csv.writer(arquivo).writerows([cab, *registros])
        passo = web.post(url, files={"arquivo": ("saldo.csv", arquivo.getvalue().encode(), "text/csv")})
        assert _escolhidos(passo.text) == mapa
        assert 'name="importar_estoque"' in passo.text
        dados = {"token": _token(passo.text), "campo": mapa, "deposito_padrao": padrao}
        if estoque:
            dados["importar_estoque"] = "1"
        return web.post(url, data=dados).text

    linha = [tag, produto, "UN", "3,125", ponto, "10,25"]
    assert "1 registro criado" in importar([linha])
    assert produto not in web.get("/estoque/movimentos").text
    primeira = importar([linha], estoque=True)
    assert "Depósitos criados: 1" in primeira and "Saldos lançados: 1" in primeira
    assert produto in web.get("/estoque/movimentos").text
    repetida = importar([[*linha[:4], ponto.upper(), linha[5]]], estoque=True)
    assert "Depósitos criados: 0" in repetida and "Saldos já importados: 1" in repetida
    assert "Saldos lançados: 0" in repetida
    assert web.get("/estoque/movimentos").text.count(produto) == 1

    divergente = importar([[tag, "Nome que não deve sobrescrever", "UN", "8", ponto, "10,25"]], estoque=True)
    assert "Já existe saldo inicial diferente" in divergente
    assert produto in web.get(f"/produtos?q={tag}").text
    assert "Nome que não deve sobrescrever" not in web.get(f"/produtos?q={tag}").text

    com_padrao = importar([[tag + "B", f"Outro {tag}", "PC", "5", "", ""]], estoque=True, padrao=ponto)
    assert "Depósitos criados: 0" in com_padrao and "Saldos lançados: 1" in com_padrao
    sem_ponto = importar([[tag + "C", f"Sem depósito {tag}", "PC", "5", "", ""]], estoque=True)
    assert "Informe o depósito da linha" in sem_ponto
    assert f"Sem depósito {tag}" not in web.get(f"/produtos?q={tag}").text
    invalido = importar([[tag + "D", f"Inválido {tag}", "PC", "1.2,5", f"Outro depósito {tag}", ""]], estoque=True)
    assert "Saldo inicial:" in invalido and "Depósitos criados: 0" in invalido
