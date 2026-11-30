"""Site da empresa (mooduo_site): blocos validados, slug único, publicação com versão, público só do publicado,
escape de texto, permissões de publicar e contato que não duplica o cliente. Os modelos prontos são validados aqui também."""

import uuid

import pytest

from mooduo.orm import Filter


def _cpf_novo() -> str:
    base = f"{uuid.uuid4().int % 10**9:09d}"

    def dv(nums: str, peso: int) -> int:
        s = sum(int(d) * p for d, p in zip(nums, range(peso, 1, -1)))
        r = (s * 10) % 11
        return 0 if r == 10 else r

    d1 = dv(base, 10)
    return base + str(d1) + str(dv(base + str(d1), 11))


def _bloco_texto(texto="Texto de teste.", titulo="Sobre"):
    return {"tipo": "texto", "colunas": 1, "conteudo": {"titulo": titulo, "texto": texto}}


def _pagina_com_bloco(env, site, titulo="Sobre", estado="rascunho", texto="Texto de teste."):
    from mooduo.addons.mooduo_site import servico as SV

    pag = SV.nova_pagina(env, site, titulo)
    env["site.bloco"].create({"pagina_id": pag.id, "ordem": 10, **{k: v for k, v in _bloco_texto(texto).items()}})
    if estado != "rascunho":
        pag.write({"estado": estado})
    return pag


# --------------------------------------------------------------- biblioteca de blocos (sem banco)
def test_biblioteca_tem_nove_blocos_e_modelos_validos():
    from mooduo.addons.mooduo_site import blocos as B
    from mooduo.addons.mooduo_site import modelos as MO

    assert len(B.TIPOS) == 9
    for m in MO.MODELOS:
        for p in m["paginas"]:
            for b in p["blocos"]:
                B.validar_bloco(b["tipo"], b.get("colunas", 1), b["conteudo"])     # os 3 modelos passam na validação


def test_bloco_recusa_tipo_coluna_e_campo_fora_do_formato():
    from mooduo.addons.mooduo_site import blocos as B

    with pytest.raises(ValueError, match="Tipo de bloco"):
        B.validar_bloco("html_livre", 1, {})
    with pytest.raises(ValueError, match="Colunas"):
        B.validar_bloco("texto", 9, {"texto": "x"})
    with pytest.raises(ValueError, match="Preencha o campo título"):
        B.validar_conteudo("cabecalho", {"titulo": "   "})
    with pytest.raises(ValueError, match="Escolha|opções"):
        B.validar_conteudo("imagem_texto", {"texto": "x", "posicao": "cima"})
    with pytest.raises(ValueError, match="2 a 4|de 2 a 4"):
        B.validar_conteudo("cards", {"itens": [{"titulo": "Só um"}]})


def test_link_so_aceita_http_ou_pagina_do_proprio_site():
    from mooduo.addons.mooduo_site import blocos as B

    assert B.validar_link("https://exemplo.com.br/x") == "https://exemplo.com.br/x"
    assert B.validar_link("contato") == "contato"
    assert B.validar_link("#precos") == "#precos"
    for ruim in ("javascript:alert(1)", "data:text/html,oi", "//evil.com", "ftp://x"):
        with pytest.raises(ValueError):
            B.validar_link(ruim)


def test_texto_do_cliente_vira_texto_puro():
    from mooduo.addons.mooduo_site import blocos as B

    limpo = B.validar_conteudo("texto", {"titulo": "<script>x()</script>Oi", "texto": "<img src=x onerror=alert(1)>Olá"})
    assert "<" not in limpo["titulo"] and "onerror" not in limpo["texto"] and "Olá" in limpo["texto"]


# --------------------------------------------------------------- banco: validação na gravação e slug
def test_gravacao_do_bloco_passa_pela_validacao(make_env):
    from mooduo.addons.mooduo_site import servico as SV

    with make_env("A") as env:
        site = SV.site_da_empresa(env)
        pag = SV.nova_pagina(env, site, "Validação")
        with pytest.raises(ValueError, match="Colunas"):
            env["site.bloco"].create({"pagina_id": pag.id, "tipo": "texto", "colunas": 9, "conteudo": {"texto": "x"}})
        with pytest.raises(ValueError, match="Preencha o campo texto"):
            env["site.bloco"].create({"pagina_id": pag.id, "tipo": "texto", "conteudo": {"texto": "  "}})
        bloco = env["site.bloco"].create({"pagina_id": pag.id, "tipo": "texto", "conteudo": {"texto": "ok"}})
        with pytest.raises(ValueError, match="Preencha"):
            bloco.write({"conteudo": {"texto": ""}})


def test_slug_da_pagina_unico_por_site(make_env):
    from mooduo.addons.mooduo_site import servico as SV

    with make_env("A") as env:
        site = SV.site_da_empresa(env)
        a = SV.nova_pagina(env, site, "Contato")
        b = SV.nova_pagina(env, site, "Contato")          # mesmo título: o sistema escolhe outro endereço
        assert a.slug == "contato" and b.slug == "contato-2"
        with pytest.raises(ValueError, match="Já existe uma página"):
            env["site.pagina"].create({"site_id": site.id, "titulo": "Outra", "slug": "contato"})
        with pytest.raises(ValueError, match="reservado"):
            SV.nova_pagina(env, site, "Imagem")            # endereço usado pelo próprio sistema em /s/…


# --------------------------------------------------------------- publicação e público (sem HTTP)
def test_publicar_exige_pagina_completa_e_gera_versao(make_env):
    from mooduo.addons.mooduo_site import publico as PB
    from mooduo.addons.mooduo_site import servico as SV

    with make_env("A") as env:
        site = SV.site_da_empresa(env)
        pag = SV.nova_pagina(env, site, "Sobre")
        with pytest.raises(ValueError, match="Marque pelo menos uma página"):
            SV.publicar(env, site)
        pag.write({"estado": "publicada"})
        with pytest.raises(ValueError, match="pelo menos um bloco"):
            SV.publicar(env, site)
        env["site.bloco"].create({"pagina_id": pag.id, "ordem": 10, "tipo": "texto", "conteudo": {"texto": "v1"}})
        res = SV.publicar(env, site)
        assert res["versoes_novas"] == 1 and site.estado == "publicado"
        assert SV.publicar(env, site)["versoes_novas"] == 0        # nada mudou: não cria versão à toa
        bloco = SV.blocos_da_pagina(env, pag)[0]
        bloco.write({"conteudo": {"texto": "v2"}})
        assert SV.publicar(env, site)["versoes_novas"] == 1
        ultima = env["site.pagina_versao"].search(Filter.eq("pagina_id", pag.id), order="numero desc", limit=1)
        assert ultima.numero == 2
        assert PB.pagina_publica(env, site, "sobre")[1].dados["blocos"][0]["conteudo"]["texto"] == "v2"


def test_pagina_nao_publicada_fica_fora_do_publico(make_env):
    from mooduo.addons.mooduo_site import publico as PB
    from mooduo.addons.mooduo_site import servico as SV

    with make_env("A") as env:
        site = SV.site_da_empresa(env)
        publicada = _pagina_com_bloco(env, site, "Vitrine", estado="publicada", texto="aparece")
        rascunho = _pagina_com_bloco(env, site, "Rascunho secreto", texto="NAO PODE APARECER")
        SV.publicar(env, site)
        slugs = [p.slug for p, _v in PB.paginas_publicadas(env, site)]
        assert publicada.slug in slugs and rascunho.slug not in slugs
        assert PB.pagina_publica(env, site, rascunho.slug) is None
        assert PB.sitemap_entradas(env, site) and rascunho.slug not in [e["slug"] for e in PB.sitemap_entradas(env, site)]


def test_modelos_prontos_copiam_paginas_para_o_site(make_env):
    from mooduo.addons.mooduo_site import modelos as MO
    from mooduo.addons.mooduo_site import servico as SV

    with make_env("A") as env:
        MO.garantir(env)
        codigos = {m.codigo for m in env["site.modelo"].search(Filter.TRUE, limit=50)}
        assert {"mercado", "servicos", "varejo"} <= codigos
        site = SV.site_da_empresa(env)
        for codigo, definicao in ((m["codigo"], m) for m in MO.MODELOS):
            antes = len(SV.paginas_do_site(env, site))
            n = SV.aplicar_modelo(env, site, codigo)
            assert n == len(definicao["paginas"])
            assert len(SV.paginas_do_site(env, site)) == antes + n
        assert all(p.estado == "rascunho" for p in SV.paginas_do_site(env, site))


# --------------------------------------------------------------- contato: cliente sem duplicar
def test_contato_nao_duplica_cliente(make_env):
    from mooduo.addons.mooduo_site import contato as CT
    from mooduo.addons.mooduo_site import servico as SV

    cpf = _cpf_novo()
    with make_env("A") as env:
        site = SV.site_da_empresa(env)
        fone = "(92) 97777-1234"              # telefone que não existe no cadastro de demonstração
        c1, p1 = CT.registrar_contato(env, site, nome="Maria Souza", contato=fone, mensagem="Oi", documento=cpf, aceite=True)
        # mesmo CPF com outro telefone e outro nome: é a mesma pessoa, nada é trocado
        c2, p2 = CT.registrar_contato(env, site, nome="Maria S.", contato="92 98888-7766", mensagem="De novo", documento=cpf, aceite=True)
        assert p1.id == p2.id and p2.nome == "Maria Souza"
        # só telefone (sem documento), no formato com DDI: continua sendo o mesmo cliente
        c3, p3 = CT.registrar_contato(env, site, nome="Maria", contato="5592977771234", mensagem="x", aceite=True)
        assert p3.id == p1.id
        # mesmo telefone, mas CPF de outra pessoa (família, por exemplo): cliente separado, nada é fundido
        outro = _cpf_novo()
        c6, p6 = CT.registrar_contato(env, site, nome="Pedro", contato=fone, mensagem="x", documento=outro, aceite=True)
        assert p6.id != p1.id
        # cliente novo: e-mail diferente, sem documento nem telefone conhecidos
        c4, p4 = CT.registrar_contato(env, site, nome="João", contato="joao@exemplo.com.br", mensagem="x", aceite=True)
        assert p4.id != p1.id
        # o que estava vazio no cadastro é completado, sem trocar o que já existe
        c5, p5 = CT.registrar_contato(env, site, nome="João", contato="JOAO@exemplo.com.br", mensagem="x", documento="", aceite=True)
        assert p5.id == p4.id
        n = env.conn.execute("SELECT count(*) FROM core_parceiro WHERE cpf_cnpj = %s", (cpf,)).fetchone()[0]
        assert n == 1


def test_contato_exige_aceite_e_contato_valido(make_env):
    from mooduo.addons.mooduo_site import contato as CT
    from mooduo.addons.mooduo_site import servico as SV

    with make_env("A") as env:
        site = SV.site_da_empresa(env)
        with pytest.raises(ValueError, match="confirme que concorda"):
            CT.registrar_contato(env, site, nome="Ana", contato="92999990000", mensagem="x", aceite=False)
        with pytest.raises(ValueError, match="telefone com DDD"):
            CT.registrar_contato(env, site, nome="Ana", contato="123", mensagem="x", aceite=True)
        with pytest.raises(ValueError, match="CPF ou CNPJ inválido"):
            CT.registrar_contato(env, site, nome="Ana", contato="92999990000", mensagem="x", documento="111", aceite=True)


def test_imagem_so_do_proprio_site_e_formato_valido(make_env):
    from mooduo.addons.mooduo_site import servico as SV

    with make_env("A") as env:
        site = SV.site_da_empresa(env)
        with pytest.raises(ValueError, match="Não consegui abrir"):
            SV.guardar_imagem(env, site, "x.jpg", b"isto nao e imagem")
        with pytest.raises(ValueError, match="não existe neste site"):
            SV.checar_imagens(env, site, {"imagem": str(uuid.uuid4())})


# --------------------------------------------------------------- HTTP: editor, público, permissões
def _login(c, user: str) -> None:
    from mooduo.seed import DEMO_PASSWORD

    c.post("/logout")
    senha = DEMO_PASSWORD                                          # o seed dá a mesma senha a todos os usuários de demonstração
    assert c.post("/login", data={"login": user, "senha": senha}).status_code == 200


def _client():
    from mooduo.web.app import app

    return app


def _site_publicado_no_banco(make_env):
    """Deixa um site publicado da empresa A de verdade (commit), para o público ser testado pela rede."""
    from mooduo.addons.mooduo_site import servico as SV

    with make_env("A", rollback=False) as env:
        site = SV.site_da_empresa(env)
        if not env["site.pagina"].search(Filter.and_(Filter.eq("site_id", site.id), Filter.eq("slug", "inicio")), limit=1):
            pag = SV.nova_pagina(env, site, "Início")
            pag.write({"estado": "publicada", "slug": "inicio"})
            env["site.bloco"].create({"pagina_id": pag.id, "ordem": 10, "tipo": "cabecalho",
                                      "conteudo": {"titulo": "Bem-vinda à Empresa A", "subtitulo": "Teste"}})
            env["site.bloco"].create({"pagina_id": pag.id, "ordem": 20, "tipo": "contato",
                                      "conteudo": {"titulo": "Fale conosco", "sucesso": "Mensagem recebida!"}})
        SV.publicar(env, site)
        return site.slug


def test_publico_so_mostra_o_publicado_e_escapa_texto(make_env):
    from fastapi.testclient import TestClient

    from mooduo.addons.mooduo_site import servico as SV

    slug = _site_publicado_no_banco(make_env)
    from mooduo.addons.mooduo_site import servico as SV

    with make_env("A", rollback=False) as env:
        site = SV.site_da_empresa(env)
        _pagina_com_bloco(env, site, "Segredo", texto="SEGREDO-DO-RASCUNHO")          # fica em rascunho
        esc = SV.nova_pagina(env, site, "Escape")
        esc.write({"estado": "publicada"})
        env["site.bloco"].create({"pagina_id": esc.id, "ordem": 10, "tipo": "cabecalho",
                                  "conteudo": {"titulo": "<img src=x onerror=alert(1)>Ana & Co"}})
        SV.publicar(env, site)
    with TestClient(_client()) as c:
        home = c.get(f"/s/{slug}/")
        assert home.status_code == 200
        assert "Bem-vinda à Empresa A" in home.text
        assert "SEGREDO-DO-RASCUNHO" not in c.get(f"/s/{slug}/segredo").text
        assert c.get(f"/s/{slug}/segredo").status_code == 404                  # rascunho não existe para o público
        escape = c.get(f"/s/{slug}/escape")
        assert escape.status_code == 200 and "Ana &amp; Co" in escape.text     # texto escapado, sem tag do cliente
        assert "onerror" not in escape.text and "<img src=x" not in escape.text
        assert "onerror" not in home.text
        sitemap = c.get(f"/s/{slug}/sitemap.xml")
        assert sitemap.status_code == 200 and "<loc>" in sitemap.text and "segredo" not in sitemap.text
        robots = c.get(f"/s/{slug}/robots.txt")
        assert "Sitemap:" in robots.text and f"/s/{slug}/sitemap.xml" in robots.text
        assert c.get("/s/endereco-que-nao-existe/").status_code == 404


def test_contato_pelo_site_cria_contato_e_bloqueia_robo(make_env):
    from fastapi.testclient import TestClient

    slug = _site_publicado_no_banco(make_env)
    with make_env("A", rollback=False) as env:
        antes = env.conn.execute("SELECT count(*) FROM site_contato").fetchone()[0]
    with TestClient(_client()) as c:
        r = c.post(f"/s/{slug}/enviar", follow_redirects=False, data={"pagina": "inicio", "nome": "Carlos", "contato": "92 99123-4567",
                                              "mensagem": "Quero orçamento", "aceite": "1", "site_extra": ""})
        assert r.status_code == 303, r.text[:1500]
        r = c.post(f"/s/{slug}/enviar", follow_redirects=False, data={"pagina": "inicio", "nome": "Robô", "contato": "92 99123-0000",
                                              "mensagem": "spam", "aceite": "1", "site_extra": "sou robo"})
        assert r.status_code == 303                                     # finge que deu certo
        sem_aceite = c.post(f"/s/{slug}/enviar", data={"pagina": "inicio", "nome": "Ana", "contato": "92 99123-1111",
                                                       "mensagem": "oi"}, follow_redirects=True)
        assert "confirme que concorda" in sem_aceite.text
    with make_env("A", rollback=False) as env:
        depois = env.conn.execute("SELECT count(*) FROM site_contato").fetchone()[0]
    assert depois == antes + 1


def test_so_administrador_do_site_publica(make_env):
    from fastapi.testclient import TestClient

    _site_publicado_no_banco(make_env)
    with TestClient(_client()) as c:
        _login(c, "ana")
        r = c.post("/site/publicar", follow_redirects=True)
        assert "Só quem é administrador do site pode publicar" in r.text
        assert c.get("/site/editar").status_code == 200           # mas pode editar
        _login(c, "admin")
        r = c.post("/site/publicar", follow_redirects=True)
        assert "Site publicado" in r.text


def test_editor_cria_pagina_bloco_salva_reordena_e_publica(make_env):
    """Fluxo do editor pela tela: página nova, bloco de cards (2 a 4), salvar, subir/descer e publicar."""
    from fastapi.testclient import TestClient

    titulo = f"Serviços {uuid.uuid4().hex[:6]}"
    with TestClient(_client()) as c:
        _login(c, "admin")
        r = c.post("/site/pagina/nova", data={"titulo": titulo}, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"].startswith("/site/editar?pagina=")
        with make_env("A", rollback=False) as env:
            pid = env.conn.execute("SELECT id FROM site_pagina WHERE titulo = %s", (titulo,)).fetchone()[0]
        c.post(f"/site/pagina/{pid}/bloco", data={"tipo": "cards"}, follow_redirects=False)
        c.post(f"/site/pagina/{pid}/bloco", data={"tipo": "texto"}, follow_redirects=False)
        with make_env("A", rollback=False) as env:
            ids = [r_[0] for r_ in env.conn.execute(
                "SELECT id FROM site_bloco WHERE pagina_id = %s ORDER BY ordem", (pid,)).fetchall()]
        assert len(ids) == 2
        salvo = c.post(f"/site/bloco/{ids[0]}/salvar", follow_redirects=True, data={
            "colunas": "3", "cartao_icone_0": "🧽", "cartao_titulo_0": "Limpeza", "cartao_texto_0": "Residencial",
            "cartao_titulo_1": "Pós-obra", "cartao_texto_1": "", "cartao_titulo_2": "", "cartao_texto_2": ""})
        assert "Bloco salvo" in salvo.text
        ruim = c.post(f"/site/bloco/{ids[0]}/salvar", follow_redirects=True, data={"colunas": "3",
                      "cartao_titulo_0": "Só um"})
        assert "de 2 a 4 cards" in ruim.text                                   # menos de dois cards: recusado e avisado
        c.post(f"/site/bloco/{ids[1]}/mover", data={"direcao": "cima"}, follow_redirects=False)
        with make_env("A", rollback=False) as env:
            ordem = [r_[0] for r_ in env.conn.execute(
                "SELECT id FROM site_bloco WHERE pagina_id = %s ORDER BY ordem", (pid,)).fetchall()]
        assert ordem[0] == ids[1]                                              # o texto subiu para o topo
        c.post(f"/site/pagina/{pid}/salvar", follow_redirects=False, data={"titulo": titulo, "slug": "servicos-teste",
                                                                             "estado": "publicada"})
        pub = c.post("/site/publicar", follow_redirects=True)
        assert "Site publicado" in pub.text, "o site só publica páginas completas: ver a mensagem do sistema"
        editor = c.get(f"/site/editar?pagina={pid}")
        assert editor.status_code == 200 and "Limpeza" in editor.text and "Adicionar bloco" in editor.text


def test_lista_e_configurar_site(make_env):
    """Lista do site da empresa e formulário de configuração: nome, endereço (único) e cores validadas."""
    from fastapi.testclient import TestClient

    tag = uuid.uuid4().hex[:6]
    with TestClient(_client()) as c:
        _login(c, "admin")
        lista = c.get("/site")
        assert lista.status_code == 200 and "Editar páginas" in lista.text
        form = c.get("/site/configurar")
        assert form.status_code == 200 and 'name="cor_principal"' in form.text
        ok = c.post("/site/configurar", follow_redirects=False, data={
            "nome": f"Loja {tag}", "endereco": f"loja-{tag}", "cor_principal": "#112233", "cor_apoio": "#EEEEEE",
            "cor_destaque": "#445566", "fonte": "caps", "cantos": "reto", "hero": "gradiente"})
        assert ok.status_code == 303
        with make_env("A", rollback=False) as env:
            slug = env.conn.execute("SELECT slug FROM site_site WHERE company_id = %s", (env.company_id,)).fetchone()
            pub = env.conn.execute("SELECT slug FROM site_publico WHERE slug = %s", (f"loja-{tag}",)).fetchone()
        assert pub is not None and slug[0] == f"loja-{tag}"                       # endereço novo vale no diretório público
        ruim = c.post("/site/configurar", follow_redirects=True, data={
            "nome": f"Loja {tag}", "endereco": f"loja-{tag}", "cor_principal": "vermelho", "cor_apoio": "#EEEEEE",
            "cor_destaque": "#445566", "fonte": "caps", "cantos": "reto", "hero": "gradiente"})
        assert "Cor principal: escolha uma cor." in ruim.text
        outro = c.post("/site/configurar", follow_redirects=True, data={
            "nome": "Outro", "endereco": "fino-faro-racoes-xyz-inexistente", "cor_principal": "#112233", "cor_apoio": "#EEEEEE",
            "cor_destaque": "#445566", "fonte": "caps", "cantos": "reto", "hero": "gradiente"})
        assert outro.status_code == 200


def test_modelo_aplica_o_tema_visual_ao_site(make_env):
    """Cada modelo traz o visual (cores, fonte, cantos, topo) e o site o recebe ao aplicar."""
    from mooduo.addons.mooduo_site import modelos as MO
    from mooduo.addons.mooduo_site import servico as SV

    with make_env("A") as env:
        MO.garantir(env)
        site = SV.site_da_empresa(env)
        SV.aplicar_modelo(env, site, "servicos")
        assert site.tema == "servicos" and site.fonte == "condensada" and site.cantos == "reto"
        assert site.cor_principal == "#F5D90A" and site.hero == "solido"
        SV.aplicar_modelo(env, site, "mercado")
        assert site.fonte == "serifada" and site.hero == "gradiente" and site.cantos == "arredondado"


def test_escolhas_do_assistente_criam_so_o_que_a_empresa_pediu(make_env):
    """Sem vender pelo site não entram a página de produtos nem os blocos de vitrine; o contato segue o agendamento."""
    from mooduo.addons.mooduo_site import modelos as MO
    from mooduo.addons.mooduo_site import servico as SV

    base = {"marca": "nome", "cor_principal": "#123456", "cor_destaque": "#654321", "vende_pelo_site": False,
            "agendamento": True, "orcamento": False, "mostrar_whatsapp": False}
    with make_env("A") as env:
        MO.garantir(env)
        site = SV.site_da_empresa(env)
        SV.aplicar_modelo(env, site, "mercado", base)
        slugs = [p.slug for p in SV.paginas_do_site(env, site)]
        assert not any(s.startswith("produtos") for s in slugs)
        assert all(b.tipo != "produtos" for p in SV.paginas_do_site(env, site) for b in SV.blocos_da_pagina(env, p))
        assert site.marca == "nome" and site.vende_pelo_site is False and site.cor_principal == "#123456"
        SV.aplicar_modelo(env, site, "servicos", dict(base, agendamento=True, orcamento=True))
        titulos = [b.conteudo.get("titulo") for p in SV.paginas_do_site(env, site) for b in SV.blocos_da_pagina(env, p)
                   if b.tipo == "contato"]
        assert "Agende seu horário ou peça um orçamento" in titulos
        SV.aplicar_modelo(env, site, "varejo", dict(base, vende_pelo_site=True))
        assert any(p.slug == "loja" for p in SV.paginas_do_site(env, site))


def test_whatsapp_so_aparece_se_a_empresa_escolheu(make_env):
    from mooduo.addons.mooduo_site import publico as PB
    from mooduo.addons.mooduo_site import servico as SV

    dados = {"blocos": [{"tipo": "mapa_contato", "colunas": 1, "conteudo": {"titulo": "Onde", "horario": "x"}}]}
    with make_env("A") as env:
        site = SV.site_da_empresa(env)
        empresa = env["core.company"].browse([env.company_id])
        empresa.write({"telefone": "(92) 99111-2233"})
        site.write({"mostrar_whatsapp": False})
        assert PB.montar_blocos(env, site, empresa, dados)[0]["whatsapp"] == ""
        site.write({"mostrar_whatsapp": True})
        assert PB.montar_blocos(env, site, empresa, dados)[0]["whatsapp"].startswith("https://wa.me/55")


def test_assistente_abre_antes_de_criar(make_env):
    from fastapi.testclient import TestClient

    with TestClient(_client()) as c:
        _login(c, "admin")
        r = c.get("/site/modelo/servicos")
        assert r.status_code == 200
        assert "Criar site com estas escolhas" in r.text and 'name="orcamento"' in r.text
        assert 'name="agendamento"' in r.text and 'name="cor_principal"' in r.text
        assert c.get("/site/modelo/inexistente").status_code == 404


def test_cores_do_assistente_sao_escolha_visual(make_env):
    """No assistente a cor é escolhida em amostras ou no seletor: nenhum campo de texto pede código hexadecimal."""
    from fastapi.testclient import TestClient

    with make_env("A", rollback=False) as env:
        env["core.company"].browse([env.company_id]).write({"report_cor_primaria": "#7A1F5C"})
    with TestClient(_client()) as c:
        _login(c, "admin")
        r = c.get("/site/modelo/mercado")
        assert r.status_code == 200
        assert 'data-grupo="cor_principal"' in r.text and 'data-grupo="cor_destaque"' in r.text
        assert 'value="#7a1f5c"' in r.text and "Cor da empresa" in r.text         # cor da empresa já marcada
        assert 'type="color"' in r.text
        import re as _re
        campos_cor = [t for t in _re.findall(r"<input[^>]*>", r.text) if 'name="cor_' in t or 'data-escolhe' in t]
        assert campos_cor and all('type="radio"' in t or 'type="color"' in t for t in campos_cor), campos_cor
