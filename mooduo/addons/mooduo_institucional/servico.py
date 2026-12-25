"""Site da Mooduo: publicar o documento legal e publicar o snapshot que o site serve.

Publicar confere o que a especificação exige (dados da empresa, encarregado, documentos vigentes, planos com preço e
versão publicada, sem marcador ``[...]`` no que aparece). Se algo falta, nada é gravado e a mensagem diz o que falta.
O snapshot vai para uma pasta nova (``<pasta>/<número>/``); só depois do commit o ponteiro ``atual`` muda, então o
site nunca serve uma publicação que não ficou registrada.
"""

from __future__ import annotations

import hashlib
import json
import os
import pathlib
import re
import uuid

from mooduo import clock
from mooduo.addons.mooduo_core import documentos as DOC
from mooduo.addons.mooduo_core import segmentos
from mooduo.orm import Filter
from mooduo.site_publico import paginas
from mooduo.uuid7 import uuid7

from . import blocos_site as BS
from . import modelos_site as MS
from .models import InstErro

MARCADOR_RE = re.compile(r"\[[^\]\n]{1,40}\]")
ESTATICOS_DIR = pathlib.Path(__file__).resolve().parents[2] / "site_publico" / "estatico"


def _hoje():
    return clock.now().date()


def _linha(env, sql: str, args=()):
    return env.conn.execute(sql, args).fetchone()


def _linhas(env, sql: str, args=()):
    return env.conn.execute(sql, args).fetchall()


def pendencias_para_publicar(env) -> list[str]:
    """O que impede a publicação, em frases curtas (lista vazia: pode publicar)."""
    erros: list[str] = []
    emp = _linha(env, "SELECT razao_social, cnpj, municipio, uf, regime_tributario FROM core_company WHERE id = %s",
                 (env.company_id,))
    if emp is None or not (emp[0] or "").strip():
        erros.append("Razão social da empresa.")
    elif not DOC.cnpj_valido(emp[1]):
        erros.append("CNPJ válido da empresa.")
    if emp is not None and not (emp[2] and emp[3] and emp[4]):
        erros.append("Cidade, UF e regime tributário da empresa.")

    dados = _linha(env, """SELECT whatsapp, email_publico, encarregado_nome, encarregado_email
                             FROM inst_dados WHERE company_id = %s""", (env.company_id,))
    if dados is None:
        erros.append("Dados públicos do site (WhatsApp ou e-mail, encarregado de dados).")
    else:
        if not (dados[0] or dados[1]):
            erros.append("WhatsApp ou e-mail público.")
        if not (dados[2] and dados[3]):
            erros.append("Encarregado de dados (nome e e-mail).")

    hoje = _hoje()
    for tipo, rotulo in (("privacidade", "Política de privacidade"), ("termos", "Termos de uso")):
        vigente = _linha(env, """SELECT 1 FROM inst_documento WHERE company_id = %s AND tipo = %s
                                  AND publicado_em IS NOT NULL AND vigente_de <= %s""",
                         (env.company_id, tipo, hoje))
        if vigente is None:
            erros.append(f"{rotulo} publicada e vigente.")

    paginas_ativas = _linhas(env, """SELECT nome, caminho, inicial, blocos FROM inst_pagina
                                      WHERE company_id = %s AND ativo ORDER BY ordem, nome""", (env.company_id,))
    inicial = [p for p in paginas_ativas if p[2]]
    if len(inicial) != 1 or inicial[0][1] != "/":
        erros.append("Uma página inicial ativa, com o endereço /.")
    documentos_vigentes = {r[0] for r in _linhas(env, """SELECT tipo FROM inst_documento WHERE company_id = %s
                           AND publicado_em IS NOT NULL AND vigente_de <= %s""", (env.company_id, hoje))}
    for nome, _caminho, _inicial, blocos in paginas_ativas:
        for bloco in blocos or []:
            if bloco.get("tipo") == "documento" and (bloco.get("props") or {}).get("tipo") not in documentos_vigentes:
                erros.append(f"Página {nome} mostra um documento sem versão publicada vigente.")
                break

    # Marcadores: nada com "[...]" no que o site mostra (páginas, documentos publicados, ramos, planos, dados).
    textos = []
    for nome, _caminho, _inicial, blocos in paginas_ativas:
        if any(MARCADOR_RE.search(t) for t in _textos_do_bloco(blocos)):
            erros.append(f'Página {nome} com texto "[...]" (ex.: "[A DEFINIR]"). Corrija o bloco.')
    if dados is not None:
        textos.extend(str(v) for v in _linha(env, """SELECT COALESCE(whatsapp,''), COALESCE(email_publico,''),
                       COALESCE(telefone_publico,''), COALESCE(encarregado_nome,''), COALESCE(encarregado_canal,''),
                       COALESCE(redes,'') FROM inst_dados WHERE company_id = %s""", (env.company_id,)))
    textos.extend(str(r[0] or "") + " " + str(r[1] or "") for r in _linhas(env, """SELECT rotulo, ja_vem
                   FROM inst_ramo WHERE company_id = %s AND visivel""", (env.company_id,)))
    textos.extend(str(r[0] or "") for r in _linhas(env, """SELECT texto FROM inst_documento
                   WHERE company_id = %s AND publicado_em IS NOT NULL""", (env.company_id,)))
    if any(MARCADOR_RE.search(t) for t in textos):
        erros.append('Texto com marcador "[...]" (ex.: "[A DEFINIR]") no que aparece no site.')

    for nome, situacao, preco in _linhas(env, """SELECT nome, situacao, preco_mensal_txt FROM pln_plano
                                                  WHERE company_id = %s AND visivel_site AND ativo""",
                                         (env.company_id,)):
        if situacao != "publicada":
            erros.append(f"Plano {nome} sem versão publicada vigente.")
        elif not preco:
            erros.append(f"Plano {nome} sem preço.")
        if MARCADOR_RE.search(nome or ""):
            erros.append(f'Plano {nome} com marcador "[...]" no nome.')

    for (ramo,) in _linhas(env, "SELECT ramo FROM inst_ramo WHERE company_id = %s AND visivel", (env.company_id,)):
        if ramo not in segmentos.ATIVIDADE:
            erros.append(f"Ramo {ramo} não existe no sistema.")
    return erros


def _textos_do_bloco(blocos) -> list[str]:
    """Todos os textos dos blocos (também os de cartões), para conferir marcadores."""
    saida = []

    def andar(valor):
        if isinstance(valor, str):
            saida.append(valor)
        elif isinstance(valor, dict):
            for v in valor.values():
                andar(v)
        elif isinstance(valor, list):
            for v in valor:
                andar(v)

    andar(blocos or [])
    return saida


def _tema_da_empresa(bruto) -> dict:
    """Tema salvo. Se estiver fora do formato (não deveria), cai no padrão em vez de quebrar a publicação."""
    try:
        return BS.validar_tema(bruto or {})
    except InstErro:
        return dict(BS.TEMA_PADRAO)


IMAGEM_NOME_PADRAO = "imagem"


def enviar_imagem(env, nome: str, conteudo: bytes) -> str:
    """Guarda uma imagem da empresa e devolve o identificador. Só PNG, JPEG ou WebP, até 2 MB, até o limite da empresa."""
    tipo = BS.tipo_da_imagem(conteudo or b"")
    if tipo is None:
        raise InstErro("Envie uma imagem PNG, JPEG ou WebP.")
    if not conteudo or len(conteudo) > BS.IMAGEM_MAX_BYTES:
        raise InstErro("A imagem passa de 2 MB ou está vazia.")
    total = _linha(env, "SELECT count(*) FROM inst_imagem WHERE company_id = %s", (env.company_id,))[0]
    if total >= BS.IMAGENS_MAX:
        raise InstErro(f"A empresa já tem {BS.IMAGENS_MAX} imagens. Use as que já estão enviadas.")
    limpo = " ".join(_sem_controle_imagem(nome or IMAGEM_NOME_PADRAO).split())[:120] or IMAGEM_NOME_PADRAO
    iid = uuid7()
    env.conn.execute("""INSERT INTO inst_imagem (id, company_id, nome, tipo, tamanho, conteudo, criado_em)
                        VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                     (iid, env.company_id, limpo, tipo, len(conteudo), conteudo, clock.now()))
    return str(iid)


def _sem_controle_imagem(texto: str) -> str:
    return "".join(ch for ch in texto if ch >= " " and ch != "\x7f")


def listar_imagens(env) -> list[dict]:
    """Imagens da empresa, da mais nova para a mais antiga (para as telas e o editor)."""
    return [{"id": str(r[0]), "nome": r[1], "tipo": r[2], "tamanho": r[3]}
            for r in _linhas(env, """SELECT id, nome, tipo, tamanho FROM inst_imagem WHERE company_id = %s
                                     ORDER BY criado_em DESC""", (env.company_id,))]


def ler_imagem(env, imagem_id: str) -> tuple[str, bytes] | None:
    """Tipo e conteúdo de uma imagem da empresa, ou None se ela não existe para esta empresa."""
    try:
        iid = str(uuid.UUID(str(imagem_id)))
    except ValueError:
        return None
    linha = _linha(env, "SELECT tipo, conteudo FROM inst_imagem WHERE id = %s AND company_id = %s", (iid, env.company_id))
    return (linha[0], bytes(linha[1])) if linha else None


def _imagens_do_site(env, paginas_ativas: list[dict]) -> dict:
    """Só as imagens que as páginas ativas usam: id -> (extensão, conteúdo)."""
    usadas = {iid for p in paginas_ativas for b in p["blocos"] for iid in BS.ids_de_imagens(b.get("tipo"), b.get("props") or {})}
    if not usadas:
        return {}
    saida = {}
    for iid, tipo, conteudo in _linhas(env, """SELECT id, tipo, conteudo FROM inst_imagem
                                             WHERE company_id = %s AND id = ANY(%s::uuid[])""",
                                       (env.company_id, sorted(usadas))):
        saida[str(iid)] = (BS.IMAGENS_TIPOS[tipo], bytes(conteudo))
    return saida


def _conferir_imagens(env, blocos: list[dict]) -> None:
    """Imagem escolhida no bloco precisa existir na empresa. Sem isso, o bloco ficaria sem imagem no site."""
    usadas = {iid for b in blocos for iid in BS.ids_de_imagens(b["tipo"], b["props"])}
    if not usadas:
        return
    achadas = {str(r[0]) for r in _linhas(env, "SELECT id FROM inst_imagem WHERE company_id = %s AND id = ANY(%s::uuid[])",
                                          (env.company_id, sorted(usadas)))}
    if usadas - achadas:
        raise InstErro("Uma imagem escolhida não existe mais nesta empresa. Escolha outra na lista.")


def carregar(env) -> paginas.DadosSite:
    """Lê do banco o que o site mostra. Dado que falta vira vazio: a página some em vez de mostrar "A DEFINIR"."""
    emp = _linha(env, """SELECT razao_social, nome_fantasia, cnpj, municipio, uf, regime_tributario, logradouro,
                                numero, bairro, cep, report_slogan FROM core_company WHERE id = %s""", (env.company_id,))
    chaves_emp = ("razao_social", "nome_fantasia", "cnpj", "municipio", "uf", "regime_tributario", "logradouro",
                  "numero", "bairro", "cep", "report_slogan")
    empresa = dict(zip(chaves_emp, emp or [None] * len(chaves_emp)))
    chaves_dados = ("whatsapp", "email_publico", "telefone_publico", "mostrar_endereco", "encarregado_nome",
                    "encarregado_email", "encarregado_canal", "link_demo", "link_entrar", "redes")
    dados_linha = _linha(env, f"SELECT {', '.join(chaves_dados)} FROM inst_dados WHERE company_id = %s",
                         (env.company_id,))
    dados = dict(zip(chaves_dados, dados_linha or [None] * len(chaves_dados)))
    ramos = [{"rotulo": r[0], "ja_vem": r[1], "ramo": r[2]} for r in _linhas(env, """SELECT rotulo, ja_vem, ramo FROM inst_ramo
              WHERE company_id = %s AND visivel ORDER BY ordem, ramo""", (env.company_id,))]
    planos = [{"nome": r[0], "resumo": r[1], "preco_mensal_txt": r[2], "preco_anual_txt": r[3]}
              for r in _linhas(env, """SELECT nome, resumo, preco_mensal_txt, preco_anual_txt FROM pln_plano
              WHERE company_id = %s AND visivel_site AND ativo AND situacao = 'publicada'
              ORDER BY ordem, nome""", (env.company_id,))]
    documentos: dict = {}
    for tipo, numero, texto, vigente_de in _linhas(env, """SELECT tipo, numero, texto, vigente_de FROM inst_documento
              WHERE company_id = %s AND publicado_em IS NOT NULL AND vigente_de <= %s
              ORDER BY tipo, vigente_de DESC""", (env.company_id, _hoje())):
        documentos.setdefault(tipo, {"numero": numero, "texto": texto, "vigente_de": vigente_de})
    pags = [{"id": str(r[0]), "nome": r[1], "caminho": r[2], "inicial": r[3], "no_menu": r[4], "ordem": r[5],
             "titulo_seo": r[6] or "", "descricao_seo": r[7] or "", "blocos": r[8] or []}
            for r in _linhas(env, """SELECT id, nome, caminho, inicial, no_menu, ordem, titulo_seo, descricao_seo,
                                     blocos FROM inst_pagina WHERE company_id = %s AND ativo
                                     ORDER BY ordem, nome""", (env.company_id,))]
    aceite = ""
    if "privacidade" in documentos:
        doc = documentos["privacidade"]
        vigente = doc["vigente_de"]
        data = vigente.strftime("%d/%m/%Y") if hasattr(vigente, "strftime") else str(vigente)
        aceite = f"Política de privacidade, versão {int(doc['numero'])}, vigente desde {data}"
    tema_linha = _linha(env, "SELECT tema FROM inst_dados WHERE company_id = %s", (env.company_id,))
    tema = _tema_da_empresa(tema_linha[0] if tema_linha else None)
    imagens = _imagens_do_site(env, pags)
    return paginas.DadosSite(empresa=empresa, dados=dados, ramos=ramos, planos=planos, documentos=documentos,
                             paginas=pags, tema=tema, aceite=aceite, imagens=imagens)


def paginas_do_sistema(env) -> list:
    """Páginas ativas, na ordem do menu (para as telas)."""
    return list(env["inst.pagina"].search(Filter.eq("ativo", True), order="ordem, nome"))


def aplicar_modelo(env, codigo: str) -> list[str]:
    """Cria as páginas do modelo que ainda não existem (pelo endereço). As existentes ficam como estão."""
    if codigo not in MS.MODELOS:
        raise InstErro("Modelo desconhecido.")
    criadas = []
    existentes = {p.caminho for p in paginas_do_sistema(env)}
    for modelo in MS.MODELOS[codigo]["paginas"]:
        if modelo["caminho"] in existentes:
            continue
        env["inst.pagina"].create({
            "nome": modelo["nome"], "caminho": modelo["caminho"], "inicial": modelo["inicial"],
            "no_menu": modelo["no_menu"], "ordem": modelo["ordem"], "ativo": True,
            "titulo_seo": modelo["titulo_seo"], "descricao_seo": modelo["descricao_seo"],
            "modelo_codigo": codigo, "blocos": BS.validar_blocos(modelo["blocos"]),
            "atualizado_em": clock.now(),
        })
        criadas.append(modelo["nome"])
    if not criadas:
        raise InstErro("As páginas deste modelo já existem. Para voltar uma página ao modelo, use Restaurar blocos.")
    return criadas


def restaurar_blocos(env, pagina) -> None:
    """Volta os blocos da página ao que o modelo traz. Só vale para página que veio de um modelo."""
    modelo = MS.pagina_do_modelo(pagina.modelo_codigo, pagina.caminho) if pagina.modelo_codigo in MS.MODELOS else None
    if modelo is None:
        raise InstErro("Esta página não veio de um modelo: não há o que restaurar.")
    pagina.write({"blocos": BS.validar_blocos(modelo["blocos"]), "atualizado_em": clock.now()})


def salvar_blocos(env, pagina, blocos) -> None:
    limpos = BS.validar_blocos(blocos)
    _conferir_imagens(env, limpos)
    pagina.write({"blocos": limpos, "atualizado_em": clock.now()})


def tema_atual(env) -> dict:
    dados = env["inst.dados"].search(limit=1)
    return _tema_da_empresa(dados.tema if dados else None)


def salvar_tema(env, tema) -> dict:
    limpo = BS.validar_tema(tema)
    dados = env["inst.dados"].search(limit=1)
    if dados:
        dados.write({"tema": limpo})
    else:
        env["inst.dados"].create({"tema": limpo})
    return limpo


def pagina_para_previa(pagina) -> dict:
    """Página como o renderizador espera, a partir do registro (inclusive o rascunho ainda não publicado)."""
    return {"id": str(pagina.id), "nome": pagina.nome, "caminho": pagina.caminho, "inicial": bool(pagina.inicial),
            "no_menu": bool(pagina.no_menu), "ordem": pagina.ordem or 10, "titulo_seo": pagina.titulo_seo or "",
            "descricao_seo": pagina.descricao_seo or "", "blocos": pagina.blocos or []}


def previa_html(env, pagina, *, css_base: str) -> str:
    dados = carregar(env)
    atual = pagina_para_previa(pagina)
    dados.paginas = [p for p in dados.paginas if p["id"] != atual["id"]] + [atual]
    return paginas.renderizar_pagina(dados, atual, css_base=css_base)


def previa_tema_css(env) -> str:
    return paginas.tema_css(carregar(env).tema)


def previa_site_css() -> str:
    return (ESTATICOS_DIR / "site.css").read_text(encoding="utf-8")


def publicar_documento(env, doc_id) -> None:
    """Publica o rascunho: ele passa a valer a partir de ``vigente_de`` e não muda mais (o banco também garante)."""
    cur = env.conn.execute("""SELECT texto, vigente_de FROM inst_documento
                               WHERE id = %s AND company_id = %s AND publicado_em IS NULL FOR UPDATE""",
                           (doc_id, env.company_id))
    linha = cur.fetchone()
    if linha is None:
        raise InstErro("Documento não encontrado ou já publicado.")
    if linha[1] is None:
        raise InstErro("Informe a data em que o documento passa a valer.")
    if not (linha[0] or "").strip():
        raise InstErro("O documento está vazio.")
    env.conn.execute("""UPDATE inst_documento SET publicado_em = %s,
                               sha256 = encode(sha256(convert_to(texto, 'UTF8')), 'hex')
                         WHERE id = %s""", (clock.now(), doc_id))


def _bytes(conteudo) -> bytes:
    return conteudo if isinstance(conteudo, bytes) else conteudo.encode("utf-8")


def publicar(env, *, diretorio: pathlib.Path, url_base: str, criado_por: str | None = None) -> int:
    """Publica o snapshot da empresa e devolve o número da publicação. Com pendência, não grava nada."""
    arquivos_estaticos = {nome: (ESTATICOS_DIR / nome).read_text(encoding="utf-8") for nome in paginas.ESTATICOS}
    with env.conn.transaction():
        env.conn.execute("SELECT 1 FROM core_company WHERE id = %s FOR UPDATE", (env.company_id,))
        erros = pendencias_para_publicar(env)
        if erros:
            raise InstErro("Não publicado. Falta: " + " ".join(erros))
        dados_site = carregar(env)
        # CTA só em publicação explicitamente habilitada depois da validação da integração.
        dados_site.dados["trial_cta"] = (
            os.environ.get("MOODUO_SITE_TRIAL_PUBLIC_CTA") == "1"
            and {"privacidade", "termos"} <= dados_site.documentos.keys()
        )
        conteudo = paginas.renderizar(dados_site, url_base=url_base)
        conteudo.update(arquivos_estaticos)
        # o servidor do site anota o texto vigente do aceite em cada envio do formulário
        aceite_publicado = {"versao_texto": dados_site.aceite}
        # Revisões imutáveis dos dois documentos, separadas do texto de contato.
        if {"privacidade", "termos"} <= dados_site.documentos.keys():
            aceite_publicado["trial_consent"] = {
                "privacy": hashlib.sha256(dados_site.documentos["privacidade"]["texto"].encode("utf-8")).hexdigest(),
                "terms": hashlib.sha256(dados_site.documentos["termos"]["texto"].encode("utf-8")).hexdigest(),
            }
        conteudo["aceite.json"] = json.dumps(aceite_publicado, ensure_ascii=False)
        numero = _linha(env, "SELECT COALESCE(MAX(numero), 0) + 1 FROM inst_publicacao WHERE company_id = %s",
                        (env.company_id,))[0]
        pasta = pathlib.Path(diretorio) / str(numero)
        pasta.mkdir(parents=True, exist_ok=True)     # ainda não é a publicação atual: pode ser refeita
        manifesto = {nome: hashlib.sha256(_bytes(texto)).hexdigest() for nome, texto in conteudo.items()}
        for nome, texto in conteudo.items():
            (pasta / nome).parent.mkdir(parents=True, exist_ok=True)
            if isinstance(texto, bytes):
                (pasta / nome).write_bytes(texto)
            else:
                (pasta / nome).write_text(texto, encoding="utf-8")
        texto_manifesto = json.dumps(manifesto, sort_keys=True, ensure_ascii=False)
        (pasta / "manifesto.json").write_text(texto_manifesto, encoding="utf-8")
        env.conn.execute("""INSERT INTO inst_publicacao (id, company_id, numero, criado_em, criado_por, situacao,
                                                        manifesto_sha256, diretorio)
                            VALUES (%s, %s, %s, %s, %s, 'publicada', %s, %s)""",
                         (uuid7(), env.company_id, numero, clock.now(), criado_por,
                          hashlib.sha256(texto_manifesto.encode("utf-8")).hexdigest(), str(pasta)))
    _apontar(pathlib.Path(diretorio), numero)
    return numero


CAMPOS_ENTRADA = ("nome", "email", "telefone", "empresa", "mensagem")


def importar_entrada(env, pasta) -> dict:
    """Leva os envios do formulário (um JSON por envio, gravado pelo site) para o CRM, com o aceite registrado.

    Cada arquivo vai para ``processados/`` depois de gravado; o que não passa vai para ``erros/`` e a conta mostra.
    """
    from mooduo.addons.mooduo_crm import servico as CRM

    pasta = pathlib.Path(pasta)
    (pasta / "processados").mkdir(parents=True, exist_ok=True)
    (pasta / "erros").mkdir(parents=True, exist_ok=True)
    importados = falhas = 0
    for arquivo in sorted(pasta.glob("*.json")):
        try:
            envio = json.loads(arquivo.read_text(encoding="utf-8"))
            CRM.registrar_lead(env, {c: envio.get(c) for c in CAMPOS_ENTRADA},
                               versao_texto=envio.get("versao_texto") or "",
                               finalidade=CRM.FINALIDADE_CONTATO, ip=envio.get("ip"),
                               navegador=envio.get("navegador"), origem="site")
        except CRM.CrmErro:                       # envio inválido: vai para erros/ e a conta mostra
            os.replace(arquivo, pasta / "erros" / arquivo.name)
            falhas += 1
            continue
        except (ValueError, OSError):             # arquivo ilegível ou JSON quebrado: também erros/
            os.replace(arquivo, pasta / "erros" / arquivo.name)
            falhas += 1
            continue
        os.replace(arquivo, pasta / "processados" / arquivo.name)
        importados += 1
    return {"importados": importados, "falhas": falhas}


def pendentes_na_entrada(pasta) -> int:
    pasta = pathlib.Path(pasta)
    return len(list(pasta.glob("*.json"))) if pasta.is_dir() else 0


def _apontar(diretorio: pathlib.Path, numero: int) -> None:
    """O ponteiro ``atual`` muda por substituição atômica, só depois do commit da publicação."""
    tmp = diretorio / "atual.tmp"
    tmp.write_text(str(numero), encoding="utf-8")
    os.replace(tmp, diretorio / "atual")
