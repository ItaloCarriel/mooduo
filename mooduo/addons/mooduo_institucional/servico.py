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

from mooduo import clock
from mooduo.addons.mooduo_core import documentos as DOC
from mooduo.addons.mooduo_core import segmentos
from mooduo.site_publico import paginas
from mooduo.uuid7 import uuid7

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

    # Marcadores: nada com "[...]" no que o site mostra (documentos publicados, ramos e planos visíveis, dados).
    textos = []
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
    ramos = [{"rotulo": r[0], "ja_vem": r[1]} for r in _linhas(env, """SELECT rotulo, ja_vem FROM inst_ramo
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
    return paginas.DadosSite(empresa=empresa, dados=dados, ramos=ramos, planos=planos, documentos=documentos)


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


def publicar(env, *, diretorio: pathlib.Path, url_base: str, criado_por: str | None = None) -> int:
    """Publica o snapshot da empresa e devolve o número da publicação. Com pendência, não grava nada."""
    arquivos_estaticos = {nome: (ESTATICOS_DIR / nome).read_text(encoding="utf-8") for nome in paginas.ESTATICOS}
    with env.conn.transaction():
        env.conn.execute("SELECT 1 FROM core_company WHERE id = %s FOR UPDATE", (env.company_id,))
        erros = pendencias_para_publicar(env)
        if erros:
            raise InstErro("Não publicado. Falta: " + " ".join(erros))
        conteudo = paginas.renderizar(carregar(env), url_base=url_base)
        conteudo.update(arquivos_estaticos)
        numero = _linha(env, "SELECT COALESCE(MAX(numero), 0) + 1 FROM inst_publicacao WHERE company_id = %s",
                        (env.company_id,))[0]
        pasta = pathlib.Path(diretorio) / str(numero)
        pasta.mkdir(parents=True, exist_ok=True)     # ainda não é a publicação atual: pode ser refeita
        manifesto = {nome: hashlib.sha256(texto.encode("utf-8")).hexdigest() for nome, texto in conteudo.items()}
        for nome, texto in conteudo.items():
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


def _apontar(diretorio: pathlib.Path, numero: int) -> None:
    """O ponteiro ``atual`` muda por substituição atômica, só depois do commit da publicação."""
    tmp = diretorio / "atual.tmp"
    tmp.write_text(str(numero), encoding="utf-8")
    os.replace(tmp, diretorio / "atual")
