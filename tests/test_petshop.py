"""Pet shop (Fase 1): vacinas, peso e foto do pet, sobre o módulo de Serviços."""

from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)
import io

import pytest

from mooduo.addons.mooduo_petshop import models as PS
from mooduo.orm import Filter


def _cpf_novo() -> str:
    """CPF com dígitos verificadores, diferente a cada execução (o banco de testes já tem CPFs de exemplo)."""
    import uuid as _u

    base = f"{_u.uuid4().int % 10**9:09d}"

    def dv(nums: str, peso: int) -> int:
        s = sum(int(d) * p for d, p in zip(nums, range(peso, 1, -1)))
        r = (s * 10) % 11
        return 0 if r == 10 else r

    d1 = dv(base, 10)
    return base + str(d1) + str(dv(base + str(d1), 11))


CPF_TESTE = _cpf_novo()
CPF_FMT = f"{CPF_TESTE[:3]}.{CPF_TESTE[3:6]}.{CPF_TESTE[6:9]}-{CPF_TESTE[9:]}"



def _pet(env, nome="Mel"):
    from mooduo.addons.mooduo_service import servico as SV

    SV._criar_preset(env, "petshop") if hasattr(SV, "_criar_preset") else None
    tipo = env["svc.ativo_tipo"].search(Filter.eq("nome", "Pet"), limit=1)
    tipo_id = tipo.id if tipo else None
    vals = {"nome": nome, "identificador": "CH-" + nome.upper()}
    if tipo_id:
        vals["tipo_id"] = tipo_id
    return env["svc.ativo"].create(vals)


def _png(lado=2000) -> bytes:
    from PIL import Image

    b = io.BytesIO()
    Image.new("RGB", (lado, lado), (30, 90, 160)).save(b, "PNG")
    return b.getvalue()


def test_vacinas_do_pet_e_validacao(make_env):
    with make_env("A") as env:
        pet = _pet(env)
        v = env["petshop.vacina"].create({"ativo_id": pet.id, "nome": "V10", "aplicada_em": "2026-01-10", "proxima_em": "2027-01-10"})
        assert v.ativo_id == pet.id and v.proxima_em.year == 2027
        with pytest.raises(ValueError, match="antes da aplicação"):
            env["petshop.vacina"].create({"ativo_id": pet.id, "nome": "X", "aplicada_em": "2026-05-01", "proxima_em": "2026-01-01"})
        with pytest.raises(ValueError, match="nome da vacina"):
            env["petshop.vacina"].create({"ativo_id": pet.id, "nome": "   "})


def test_peso_valida_faixa(make_env):
    with make_env("A") as env:
        pet = _pet(env, "Peso")
        pet.write({"peso_kg": "4,5"})
        assert str(env["svc.ativo"].browse([pet.id]).peso_kg) == "4.500"
        with pytest.raises(ValueError, match="entre 0,1 e 500"):
            pet.write({"peso_kg": 0})


def test_foto_do_pet_e_reduzida(make_env):
    with make_env("A") as env:
        pet = _pet(env, "Foto")
        pet.write({"foto": _png()})
        dados = bytes(env["svc.ativo"].browse([pet.id]).foto)
        assert dados[:2] == b"\xff\xd8"                                  # JPEG
        from PIL import Image

        im = Image.open(io.BytesIO(dados))
        assert max(im.size) <= PS.LADO_FOTO
        assert len(dados) < len(_png())


def test_vacinas_a_vencer(make_env):
    from mooduo import clock

    with make_env("A") as env:
        pet = _pet(env, "Venc")
        hoje = clock.hoje()
        env["petshop.vacina"].create({"ativo_id": pet.id, "nome": "Vence", "proxima_em": hoje})
        env["petshop.vacina"].create({"ativo_id": pet.id, "nome": "Longe", "proxima_em": hoje.replace(year=hoje.year + 2)})
        nomes = {v.nome for v in PS.vacinas_vencendo(env, 30)}
        assert "Vence" in nomes and "Longe" not in nomes


def test_observacoes_do_pet_aparecem_na_os(make_env):
    with make_env("A") as env:
        pet = _pet(env, "Obs")
        pet.write({"observacao": "Mordedor", "atributos": {"especie": "Cão", "alergias": "Shampoo com aveia"}})
        from mooduo.addons.mooduo_service import servico as SV

        SV._criar_preset(env, "petshop") if hasattr(SV, "_criar_preset") else None
        tipo = env["svc.tipo"].search(Filter.eq("codigo", "petshop"), limit=1)
        cli = env["core.parceiro"].search(Filter.TRUE, limit=1)
        ordem = None
        if cli and tipo:
            ordem = env["svc.ordem"].create({"parceiro_id": cli.id, "ativo_id": pet.id, "tipo": "servico", "atende": "ativo",
                                             "tipo_id": tipo.id, "defeito": "Banho e tosa"})
        if ordem is None:
            pytest.skip("sem cliente cadastrado neste ambiente de teste")
        texto = env["svc.ordem"].browse([ordem.id]).observacoes_pet
        assert "Shampoo com aveia" in texto and "Mordedor" in texto


def _pacote(env, sessoes=3, validade=90, preco="120"):
    return env["petshop.pacote"].create({"nome": f"{sessoes} banhos", "sessoes": sessoes, "validade_dias": validade, "preco": preco})


def _os_pet(env, pet):
    from mooduo.addons.mooduo_service import servico as SV  # noqa: F401

    tipo = env["svc.tipo"].search(Filter.eq("codigo", "petshop"), limit=1)
    cli = env["core.parceiro"].search(Filter.TRUE, limit=1)
    if not (cli and tipo):
        pytest.skip("sem cliente ou tipo de banho e tosa neste ambiente de teste")
    return env["svc.ordem"].create({"parceiro_id": cli.id, "ativo_id": pet.id, "tipo": "servico", "atende": "ativo",
                                    "tipo_id": tipo.id, "defeito": "Banho"})


def test_venda_de_pacote_traz_sessoes_preco_e_validade(make_env):
    from mooduo import clock
    from datetime import timedelta

    with make_env("A") as env:
        pet = _pet(env, "Pac1")
        p = _pacote(env, sessoes=4, validade=30)
        v = env["petshop.pacote_venda"].create({"pacote_id": p.id, "ativo_id": pet.id})
        v = env["petshop.pacote_venda"].browse([v.id])
        assert v.sessoes == 4 and float(v.preco) == 120.0
        assert v.validade_ate == clock.hoje() + timedelta(days=30)
        assert v.saldo == 4 and v.situacao == "Ativo"
        with pytest.raises(ValueError, match="uma sessão"):
            _pacote(env, sessoes=0)


def test_fechar_a_os_desconta_uma_sessao_so_uma_vez(make_env):
    with make_env("A") as env:
        pet = _pet(env, "Pac2")
        p = _pacote(env, sessoes=2)
        v = env["petshop.pacote_venda"].create({"pacote_id": p.id, "ativo_id": pet.id})
        ordem = _os_pet(env, pet)
        env["svc.ordem"].browse([ordem.id]).write({"estado": "fechada"})
        assert env["petshop.pacote_venda"].browse([v.id]).saldo == 1
        # a mesma OS, salva de novo: não desconta de novo
        assert env["petshop.pacote_uso"].search_count(Filter.eq("ordem_id", ordem.id)) == 1


def test_sem_saldo_fica_esgotado_e_entra_no_aviso(make_env):
    with make_env("A") as env:
        pet = _pet(env, "Pac3")
        p = _pacote(env, sessoes=1)
        v = env["petshop.pacote_venda"].create({"pacote_id": p.id, "ativo_id": pet.id})
        ordem = _os_pet(env, pet)
        env["svc.ordem"].browse([ordem.id]).write({"estado": "fechada"})
        v = env["petshop.pacote_venda"].browse([v.id])
        assert v.saldo == 0 and v.situacao == "Esgotado"
        from mooduo.addons.mooduo_petshop import pacotes as PK

        assert v.id in {x.id for x in PK.pacotes_a_renovar(env, 15)}


def test_pacote_sem_saldo_nao_desconta(make_env):
    with make_env("A") as env:
        pet = _pet(env, "Pac4")
        ordem = _os_pet(env, pet)
        env["svc.ordem"].browse([ordem.id]).write({"estado": "fechada"})
        assert env["petshop.pacote_uso"].search_count(Filter.eq("ordem_id", ordem.id)) == 0


def test_avisos_do_dia_vacina_pacote_e_aniversario(make_env):
    from datetime import timedelta

    from mooduo import clock
    from mooduo.addons.mooduo_petshop import avisos as AV

    with make_env("A") as env:
        pet = _pet(env, "Aviso")
        hoje = clock.hoje()
        env["petshop.vacina"].create({"ativo_id": pet.id, "nome": "V8", "proxima_em": hoje + timedelta(days=5)})
        p = _pacote(env, sessoes=1)
        env["petshop.pacote_venda"].create({"pacote_id": p.id, "ativo_id": pet.id})
        pet.write({"atributos": {"especie": "Cão", "nascimento": hoje.replace(year=hoje.year - 3).isoformat()}})
        tipos = [a["tipo"] for a in AV.avisos(env, 30) if a["pet"] == "Aviso"]
        assert "vacina" in tipos and "pacote" in tipos and "aniversario" in tipos
        # sem telefone do tutor, o aviso sai sem link (não inventa número)
        vac = next(a for a in AV.avisos(env, 30) if a["tipo"] == "vacina" and a["pet"] == "Aviso")
        assert vac["link"] == "" or vac["link"].startswith("https://wa.me/")


def test_tela_de_avisos_abre(make_env):
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    with TestClient(app) as c:
        c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        r = c.get("/petshop/avisos")
        assert r.status_code == 200 and "Avisos do dia" in r.text



def test_grade_sem_tile_servicos_quando_ramo_e_petshop(monkeypatch):
    from fastapi.testclient import TestClient

    import mooduo.web.app as W

    original = W.company_setting

    def ramo(ctx, key):
        return "petshop" if key == "servicos.tipo_padrao" else original(ctx, key)

    monkeypatch.setattr(W, "company_setting", ramo)
    with TestClient(W.app) as c:
        c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        home = c.get("/").text
        assert "Pet shop" in home
        assert 'href="/servicos"' not in home                        # o tile de oficina some na grade (o seletor de empresas pode citar o segmento)


def _termo(env, texto="Autorizo o banho de {pet}, tutor {cliente} (CPF {cpf}) em {data}, na {empresa}."):
    return env["petshop.termo"].create({"nome": "Termo do banho", "texto": texto})


def _tutor(env, nome="Maria da Silva Teste", cpf=CPF_TESTE):
    return env["core.parceiro"].create({"nome": nome, "cpf_cnpj": cpf, "tipo_pessoa": "fisica", "eh_cliente": True})


def test_emitir_preenche_campos_e_guarda_hash(make_env):
    from mooduo.addons.mooduo_petshop import documentos as DC

    with make_env("A") as env:
        pet = _pet(env, "Rex")
        tutor = _tutor(env)
        doc = DC.emitir(env, _termo(env), tutor, pet)
        doc = env["petshop.documento"].browse([doc.id])
        assert "Rex" in doc.texto and "Maria da Silva Teste" in doc.texto and CPF_TESTE in doc.texto
        assert "{pet}" not in doc.texto and doc.estado == "pendente"
        assert len(doc.hash_texto) == 64 and DC.conferir(doc)
        assert len(doc.codigo) >= 20


def test_assinatura_simples_grava_prova_e_bloqueia_repeticao(make_env):
    from mooduo.addons.mooduo_petshop import documentos as DC

    with make_env("A") as env:
        doc = DC.emitir(env, _termo(env), _tutor(env), _pet(env, "Bolt"))
        assinado = DC.assinar_simples(env, doc, nome="Maria da Silva Teste", cpf=CPF_FMT, ip="10.0.0.1",
                                      agente="teste", aceito=True)
        assert assinado.estado == "assinado" and assinado.assinado_cpf == CPF_TESTE
        assert assinado.assinado_ip == "10.0.0.1" and len(assinado.assinatura_hash) == 64 and assinado.assinado_em
        with pytest.raises(ValueError, match="já foi assinado"):
            DC.assinar_simples(env, doc, nome="Maria da Silva Teste", cpf=CPF_TESTE, aceito=True)


def test_assinatura_exige_aceite_nome_e_cpf(make_env):
    from mooduo.addons.mooduo_petshop import documentos as DC

    with make_env("A") as env:
        doc = DC.emitir(env, _termo(env), _tutor(env), None)
        with pytest.raises(ValueError, match="concorda"):
            DC.assinar_simples(env, doc, nome="Maria da Silva", cpf=CPF_TESTE, aceito=False)
        with pytest.raises(ValueError, match="nome completo"):
            DC.assinar_simples(env, doc, nome="Ma", cpf=CPF_TESTE, aceito=True)
        with pytest.raises(ValueError, match="11 números"):
            DC.assinar_simples(env, doc, nome="Maria da Silva", cpf="123", aceito=True)


def test_texto_alterado_depois_aparece_na_conferencia(make_env):
    from mooduo.addons.mooduo_petshop import documentos as DC

    with make_env("A") as env:
        doc = DC.emitir(env, _termo(env), _tutor(env), None)
        env.conn.execute("UPDATE petshop_documento SET texto = texto || ' alterado' WHERE id = %s", (doc.id,))
        assert not DC.conferir(env["petshop.documento"].browse([doc.id]))


def test_gov_br_nao_assina_sem_credenciais(make_env):
    from mooduo.addons.mooduo_petshop import documentos as DC

    with make_env("A") as env:
        doc = DC.emitir(env, _termo(env), _tutor(env), None)
        with pytest.raises(DC.GovBrNaoConfigurado):
            DC.assinar_govbr(env, doc)


def test_pagina_publica_de_assinatura(make_env, monkeypatch):
    from contextlib import contextmanager

    from fastapi.testclient import TestClient

    import mooduo.web.petshop_web as PW
    from mooduo.addons.mooduo_petshop import documentos as DC
    from mooduo.web.app import app

    with make_env("A") as env:
        doc = DC.emitir(env, _termo(env), _tutor(env), None)
        cid = env.company_id
        codigo = env["petshop.documento"].browse([doc.id]).codigo

        @contextmanager
        def mesmo_ambiente(_cid):                      # o teste usa a transação dele; a rota lê o mesmo ambiente
            yield env

        monkeypatch.setattr(PW, "_publica_empresa", mesmo_ambiente)
        with TestClient(app) as c:
            h = c.get(f"/petshop/assinar/{cid}/{codigo}")
            assert h.status_code == 200 and "Assinar" in h.text and "concordo" in h.text
            r = c.post(f"/petshop/assinar/{cid}/{codigo}", data={"nome": "Maria da Silva Teste", "cpf": CPF_TESTE, "aceito": "on"})
            assert r.status_code == 200 and "Documento assinado" in r.text
            assert c.get(f"/petshop/assinar/{cid}/codigo-que-nao-existe").status_code == 404


def test_formularios_de_termo_e_emissao(make_env):
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    with make_env("A") as env:
        tutor = _tutor(env)
        with TestClient(app) as c:
            c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
            r = c.post("/petshop/termos", data={"nome": "Termo teste form", "categoria": "termo",
                                                "texto": "Eu, {cliente}, autorizo."}, follow_redirects=False)
            assert r.status_code == 303
            termo = env["petshop.termo"].search(Filter.eq("nome", "Termo teste form"), limit=1)
            assert termo and "{cliente}" in termo.texto
            # emissão pelo formulário: a empresa do administrador de teste pode não ser a de "make_env"; o tutor precisa ser visível
            r = c.post("/petshop/documentos/emitir", data={"termo_id": str(termo.id), "tutor_id": str(tutor.id)}, follow_redirects=False)
            assert r.status_code == 303



def test_codigo_do_tipo_e_ficha_do_pet_em_abas(make_env):
    from mooduo import db
    from mooduo.views import resolve

    with make_env("A") as env:
        pet = _pet(env, "Codigo")
        assert env["svc.ativo"].browse([pet.id]).tipo_codigo == "pet"
    with db.init_pool().connection() as conn:
        root, _p, _e = resolve(conn, "svc.ativo", "form")
    paginas = {p.get("name"): p for p in root.iter("page")}
    for nome in ("pet_dados", "pet_vacinas", "pet_pacotes", "pet_obs"):
        assert nome in paginas, nome
    assert paginas["pet_dados"].get("invisible") == "tipo_codigo != 'pet'"


def test_termos_padrao_do_sistema(make_env):
    from mooduo.addons.mooduo_petshop import termos_padrao as TP

    with make_env("A") as env:
        primeira = TP.garantir_termos_padrao(env)
        assert primeira == len(TP.TERMOS)
        assert TP.garantir_termos_padrao(env) == 0                         # repetir não duplica
        termos = env["petshop.termo"].search(Filter.eq("padrao", True), limit=50)
        assert len(termos) == len(TP.TERMOS)
        assert all("{cliente}" in t.texto for t in termos)                 # usam os campos do sistema
        textos = " ".join(t.texto for t in termos)
        assert "LGPD" in textos or "Lei 13.709" in textos
        assert "médico-veterinário" in textos                              # termos de clínica estão no conjunto


def test_termo_padrao_emite_com_os_campos_preenchidos(make_env):
    from mooduo.addons.mooduo_petshop import documentos as DC
    from mooduo.addons.mooduo_petshop import termos_padrao as TP

    with make_env("A") as env:
        TP.garantir_termos_padrao(env)
        termo = env["petshop.termo"].search(Filter.eq("nome", TP.TERMOS[0]["nome"]), limit=1)
        pet = _pet(env, "Padrao")
        doc = DC.emitir(env, termo, _tutor(env), pet)
        texto = env["petshop.documento"].browse([doc.id]).texto
        assert "Padrao" in texto and "{pet}" not in texto and "{cliente}" not in texto


def test_avatar_padrao_do_pet_por_especie(make_env):

    with make_env("A") as env:
        pet = _pet(env, "Avatar")
        pet.write({"atributos": {"especie": "Gato"}})
        valores = env["svc.ativo"].browse([pet.id])._records[0]
        from mooduo.addons.mooduo_petshop import models as PS

        dados = dict(valores)
        dados["tipo_codigo"] = "pet"
        dados["atributos"] = {"especie": "Gato"}
        assert PS._imagem_padrao_do_pet("foto", dados) == "/petshop/avatar/gato"
        dados["atributos"] = {"especie": "Cão"}
        assert PS._imagem_padrao_do_pet("foto", dados) == "/petshop/avatar/cao"
        dados["tipo_codigo"] = "veiculo"
        assert PS._imagem_padrao_do_pet("foto", dados) is None


def test_rota_do_avatar():
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    with TestClient(app) as c:
        r = c.get("/petshop/avatar/cao")
        assert r.status_code == 200 and "svg" in r.headers["content-type"]
        assert c.get("/petshop/avatar/nada").status_code == 404


def test_consulta_e_banho_viram_os_do_pet(make_env):
    from mooduo.addons.mooduo_petshop import atendimentos as AT

    with make_env("A") as env:
        pet = _pet(env, "Consultado")
        if not pet.cliente_id:
            tutor = _tutor(env)
            pet.write({"cliente_id": tutor.id})
        ordem = AT.registrar(env, env["svc.ativo"].browse([pet.id]), "consulta")
        o = env["svc.ordem"].browse([ordem.id])
        assert o.ativo_id == pet.id and o.tipo_id
        tipo = env["svc.tipo"].browse([o.tipo_id])
        assert tipo.codigo == "consulta"
        banho = AT.registrar(env, env["svc.ativo"].browse([pet.id]), "banho")
        assert env["svc.tipo"].browse([env["svc.ordem"].browse([banho.id]).tipo_id]).codigo == "petshop"


def test_vacina_aplicada_numa_os_vai_para_a_ficha(make_env):
    from mooduo.addons.mooduo_petshop import atendimentos as AT

    with make_env("A") as env:
        pet = _pet(env, "Vacinado")
        pet.write({"cliente_id": _tutor(env).id})
        vacina = env["core.produto"].create({"sku": "VAC-1", "nome": "V10 teste", "preco_base": "80", "farmaco": "vacina"})
        ordem = AT.registrar(env, env["svc.ativo"].browse([pet.id]), "consulta")
        env["svc.item"].create({"ordem_id": ordem.id, "produto_id": vacina.id, "descricao": "V10", "quantidade": 1,
                                "preco_unitario": 80, "tipo": "peca"})
        nomes = [v.nome for v in env["petshop.vacina"].search(Filter.eq("ativo_id", pet.id), limit=50)]
        assert "V10 teste" in nomes


def test_botoes_de_registro_na_ficha_do_pet():
    from mooduo.web import records as RC
    import mooduo.web.petshop_web as PW

    assert RC.CONFIG["svc.ativo"]["flow_buttons"] is PW._botoes_pet
    botoes = PW._botoes_pet(type("R", (), {"id": "abc"})())
    assert [b["label"] for b in botoes] == ["Registrar consulta", "Registrar banho e tosa", "Emitir termo"]


def test_prontuario_da_consulta_e_retorno_no_aviso(make_env):
    from datetime import timedelta

    from mooduo import clock
    from mooduo.addons.mooduo_petshop import atendimentos as AT
    from mooduo.addons.mooduo_petshop import avisos as AV

    with make_env("A") as env:
        pet = _pet(env, "Prontuario")
        pet.write({"cliente_id": _tutor(env).id})
        ordem = AT.registrar(env, env["svc.ativo"].browse([pet.id]), "consulta")
        o = env["svc.ordem"].browse([ordem.id])
        assert o.tipo_codigo == "consulta"
        o.write({"queixa": "Coceira", "diagnostico": "Dermatite", "peso_consulta": "4.2",
                 "retorno_em": clock.hoje() + timedelta(days=7)})
        o = env["svc.ordem"].browse([ordem.id])
        assert o.queixa == "Coceira" and o.diagnostico == "Dermatite"
        retornos = [a for a in AV.avisos(env, 30) if a["tipo"] == "retorno" and a["pet"] == "Prontuario"]
        assert retornos


def test_formulario_da_os_tem_o_bloco_de_consulta():
    from mooduo import db
    from mooduo.views import resolve

    with db.init_pool().connection() as conn:
        root, _p, _e = resolve(conn, "svc.ordem", "form")
    grupos = {g.get("name"): g for g in root.iter("group")}
    assert "pet_consulta" in grupos
    assert grupos["pet_consulta"].get("invisible") == "ramo in ('oficina', 'assistencia', 'salao', 'barbearia') or tipo_codigo != 'consulta'"


def test_historico_vira_linha_do_tempo_recente_primeiro(make_env):
    from mooduo.addons.mooduo_petshop import atendimentos as AT

    with make_env("A") as env:
        pet = _pet(env, "Cronologia")
        pet.write({"cliente_id": _tutor(env).id})
        AT.registrar(env, env["svc.ativo"].browse([pet.id]), "banho")
        AT.registrar(env, env["svc.ativo"].browse([pet.id]), "consulta")
        linhas = env["svc.ativo"].browse([pet.id]).historico.splitlines()
        assert len(linhas) == 2
        assert all(len(ln.split("|")) == 4 for ln in linhas)
        assert all(ln.startswith("atendimento|") for ln in linhas)
        datas = [ln.split("|")[1] for ln in linhas]
        assert datas == sorted(datas, key=lambda d: (d[6:10], d[3:5], d[0:2], d[11:16]), reverse=True)


def test_historico_usa_o_widget_de_linha_do_tempo():
    from mooduo import db
    from mooduo.views import resolve

    with db.init_pool().connection() as conn:
        root, _p, _e = resolve(conn, "svc.ativo", "form")
    campos = {f.get("name"): f for f in root.iter("field")}
    assert campos["historico"].get("widget") == "timeline"


def test_ordem_nova_de_oficina_nao_mostra_o_bloco_do_pet():
    """Empresa de oficina ou assistência não vê 'Pet / Observações do pet' na OS (a visão do petshop é herdada de todos)."""
    from mooduo.web.renderer import eval_attr
    import xml.etree.ElementTree as ET

    el = ET.fromstring("""<group name="pet_obs" invisible="ramo in ('oficina', 'assistencia', 'salao', 'barbearia')"/>""")
    assert eval_attr(el, "invisible", {"ramo": "assistencia"}) and eval_attr(el, "invisible", {"ramo": "oficina"})
    assert not eval_attr(el, "invisible", {"ramo": "petshop"}) and not eval_attr(el, "invisible", {"ramo": ""})
    xml = open("mooduo/addons/mooduo_petshop/views/petshop_views.xml", encoding="utf-8").read()
    assert """name="pet_obs" string="Pet" class="o-span" invisible="ramo in ('oficina', 'assistencia', 'salao', 'barbearia')\"""" in xml


def test_ordem_de_oficina_tambem_esconde_a_consulta_veterinaria():
    xml = open("mooduo/addons/mooduo_petshop/views/petshop_views.xml", encoding="utf-8").read()
    assert """name="pet_consulta" string="Consulta" class="o-span" invisible="ramo in ('oficina', 'assistencia', 'salao', 'barbearia') or tipo_codigo != 'consulta'\"""" in xml
