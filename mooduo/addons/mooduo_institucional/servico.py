"""Publicar e reverter o site, e gravar o contato que o site público recebe.

A publicação só grava quando a lista de pendências está vazia. O preço na vitrine é o marcador
"[preço a definir]": não há número decidido (seção 6.1). O site público não envia e-mail.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from pathlib import Path

from mooduo import clock
from mooduo.addons.mooduo_core.documentos import cnpj_valido
from mooduo.addons.mooduo_core.models import format_cnpj
from mooduo.addons.mooduo_crm.servico import registrar_lead
from mooduo.orm import Filter
from mooduo.site_publico.paginas import renderizar

from .models import SiteErro, tem_marcador

_DIG = re.compile(r"\D+")


def pasta_do_site() -> Path:
    return Path(os.environ.get("MOODUO_SITE_DIR") or "var/site-mooduo")


def _empresa(env) -> dict:
    row = env.conn.execute(
        """SELECT razao_social, nome_fantasia, cnpj, regime_tributario, uf, municipio,
                  logradouro, numero, bairro, cep, report_slogan
             FROM core_company WHERE id = %s""", (env.company_id,)).fetchone()
    if not row:
        return {}
    chaves = ("razao_social", "nome_fantasia", "cnpj", "regime", "uf", "municipio",
              "logradouro", "numero", "bairro", "cep", "slogan")
    return dict(zip(chaves, row))


def _pendencias(env, emp, dados, ramos, docs) -> list[str]:
    faltas = []
    if not emp.get("razao_social"):
        faltas.append("razão social")
    if not cnpj_valido(emp.get("cnpj")):
        faltas.append("CNPJ válido")
    if not emp.get("regime") or not emp.get("uf") or not emp.get("municipio"):
        faltas.append("regime, UF e município")
    if not dados or not (dados.encarregado_nome and dados.encarregado_email):
        faltas.append("encarregado de dados")
    if not dados or not (dados.whatsapp or dados.email_publico):
        faltas.append("WhatsApp ou e-mail público")
    priv = [d for d in docs if d.tipo == "privacidade" and d.publicado_em]
    if not priv:
        faltas.append("política de privacidade vigente")
    textos = []
    if dados:
        textos += [dados.whatsapp, dados.email_publico, dados.encarregado_nome, dados.encarregado_canal, dados.demo_url]
    for r in ramos:
        textos += [r.rotulo, r.linha_1, r.linha_2, r.linha_3]
    for d in docs:
        textos.append(d.texto)
    rodape = env["inst.rodape"].search(Filter.TRUE, limit=1)
    if rodape:
        textos.append(next(iter(rodape)).texto_legal)
    for texto in textos:
        if tem_marcador(texto):
            faltas.append(f'texto com marcador "{_trecho(texto)}"')
            break
    for r in ramos:
        if r.atividade and r.visivel:
            from mooduo.addons.mooduo_core import segmentos
            if r.atividade not in segmentos.ATIVIDADE:
                faltas.append(f"ramo {r.rotulo} não existe")
    hoje = clock.hoje(env)
    visiveis = env.conn.execute(
        """SELECT p.nome, v.id FROM pln_plano p
             JOIN pln_versao v ON v.id = p.versao_vigente_id
            WHERE p.company_id = %s AND v.estado = 'publicada' AND v.visivel_site
              AND v.valido_de <= %s AND (v.valido_ate IS NULL OR v.valido_ate >= %s)""",
        (env.company_id, hoje, hoje)).fetchall()
    from mooduo.addons.mooduo_planos.models import modulos_conhecidos
    conhecidos = modulos_conhecidos()
    for nome, vid in visiveis:
        if tem_marcador(nome):
            faltas.append(f"plano {nome} com marcador")
        n = env.conn.execute(
            "SELECT count(*) FROM pln_item WHERE versao_id = %s AND tipo = 'modulo'", (vid,)).fetchone()[0]
        if not n:
            faltas.append(f"{nome} sem módulo")
        ruins = env.conn.execute(
            "SELECT modulo FROM pln_item WHERE versao_id = %s AND tipo = 'modulo'", (vid,)).fetchall()
        for (mod,) in ruins:
            if mod not in conhecidos:
                faltas.append(f"módulo {mod} não existe")
    return faltas


def _trecho(texto) -> str:
    achou = re.search(r"\[[^\]\n]{1,40}\]", str(texto or ""))
    return achou.group(0) if achou else "[...]"


def _snapshot(env, emp, dados, ramos) -> dict:
    hoje = clock.hoje(env)
    planos = []
    linhas = env.conn.execute(
        """SELECT p.codigo, p.nome, p.resumo, v.destaque, v.selo, v.botao_rotulo, v.ordem, v.id
             FROM pln_plano p JOIN pln_versao v ON v.id = p.versao_vigente_id
            WHERE p.company_id = %s AND p.ativo AND v.estado = 'publicada' AND v.visivel_site
              AND v.valido_de <= %s AND (v.valido_ate IS NULL OR v.valido_ate >= %s)
            ORDER BY v.ordem, p.nome""", (env.company_id, hoje, hoje)).fetchall()
    for codigo, nome, resumo, destaque, selo, botao, ordem, vid in linhas:
        itens = [r[0] for r in env.conn.execute(
            """SELECT coalesce(rotulo, modulo) FROM pln_item
                WHERE versao_id = %s AND incluido ORDER BY ordem, modulo""", (vid,)).fetchall()]
        planos.append({"codigo": codigo, "nome": nome, "resumo": resumo or "", "destaque": bool(destaque),
                       "selo": selo or "", "botao": botao or "Falar sobre este plano", "ordem": ordem,
                       "itens": itens, "preco": "[preço a definir]"})
    docs = {}
    for tipo in ("privacidade", "termos"):
        row = env.conn.execute(
            """SELECT numero, texto, vigente_de FROM inst_documento
                WHERE company_id = %s AND tipo = %s AND publicado_em IS NOT NULL AND vigente_de <= %s
                ORDER BY numero DESC LIMIT 1""", (env.company_id, tipo, hoje)).fetchone()
        if row:
            docs[tipo] = {"numero": row[0], "texto": row[1], "vigente_de": row[2].strftime("%d/%m/%Y")}
    links = []
    for link in env["inst.rodape_link"].search(Filter.TRUE, limit=20, order="ordem"):
        links.append({"rotulo": link.rotulo, "url": link.url})
    cards = []
    tambem = []
    for r in ramos:
        if not r.visivel:
            continue
        if r.card and len(cards) < 3:
            cards.append({"titulo": r.rotulo, "texto": " ".join(x for x in (r.linha_1, r.linha_2, r.linha_3) if x)})
        else:
            tambem.append(r.rotulo)
    digitos = _DIG.sub("", dados.whatsapp or "")
    if digitos and not digitos.startswith("55"):
        digitos = "55" + digitos
    return {
        "sem_dados": False,
        "ano": clock.hoje(env).year,
        "teste_ativo": bool(dados.teste_ativo),
        "teste_dias": int(dados.teste_dias or 3),
        "empresa": {"razao_social": emp["razao_social"], "nome_fantasia": emp.get("nome_fantasia") or "",
                    "cnpj": emp["cnpj"], "cnpj_fmt": format_cnpj(emp["cnpj"]),
                    "municipio": emp.get("municipio") or "", "uf": emp.get("uf") or "",
                    "logradouro": emp.get("logradouro") or "", "numero": emp.get("numero") or "",
                    "slogan": emp.get("slogan") or "",
                    "nota_teste": "Telas com a empresa de demonstração TESTE."},
        "dados": {"whatsapp": dados.whatsapp or "", "whatsapp_digitos": digitos,
                  "email": dados.email_publico or "", "encarregado_nome": dados.encarregado_nome or "",
                  "encarregado_email": dados.encarregado_email or "", "encarregado_canal": dados.encarregado_canal or "",
                  "demo_url": dados.demo_url or "", "mostrar_entrar": bool(dados.mostrar_entrar),
                  "teste_ativo": bool(dados.teste_ativo), "teste_dias": int(dados.teste_dias or 3),
                  "mostrar_endereco": bool(dados.mostrar_endereco),
                  "instagram": dados.rede_instagram or "", "linkedin": dados.rede_linkedin or "",
                  "youtube": dados.rede_youtube or ""},
        "planos": planos,
        "documentos": docs,
        "links": links,
        "cards": cards,
        "tambem": ("Também para " + ", ".join(tambem) + ".") if tambem else "",
        "ramos": [{"codigo": r.atividade, "rotulo": r.rotulo} for r in ramos if r.visivel],
        "empresa_hash": hashlib.sha256(json.dumps(emp, sort_keys=True, default=str).encode()).hexdigest(),
    }


def publicar(env, *, pasta: Path | None = None) -> object:
    emp = _empresa(env)
    dados_rs = env["inst.dados"].search(Filter.TRUE, limit=1)
    dados = next(iter(dados_rs)) if dados_rs else None
    ramos = list(env["inst.ramo"].search(Filter.TRUE, limit=50, order="ordem"))
    docs = list(env["inst.documento"].search(Filter.TRUE, limit=50))
    faltas = _pendencias(env, emp, dados, ramos, docs)
    if faltas:
        raise SiteErro("Não publicado. Falta: " + " · ".join(faltas) + ".")
    snap = _snapshot(env, emp, dados, ramos)
    arquivos = renderizar(snap)
    bruto = json.dumps({"snap": snap, "arquivos": arquivos}, ensure_ascii=False, sort_keys=True).encode()
    sha = hashlib.sha256(bruto).hexdigest()
    numero = (env.conn.execute(
        "SELECT coalesce(max(numero), 0) + 1 FROM inst_publicacao WHERE company_id = %s",
        (env.company_id,)).fetchone()[0])
    from psycopg.types.json import Jsonb

    from mooduo.uuid7 import uuid7

    rid = uuid7()
    env.conn.execute("UPDATE inst_publicacao SET vigente = false WHERE company_id = %s AND vigente", (env.company_id,))
    env.conn.execute(
        """INSERT INTO inst_publicacao (id, company_id, numero, criado_em, criado_por, vigente, purge, sha256, conteudo)
           VALUES (%s,%s,%s,%s,%s,true,'ok',%s,%s)""",
        (rid, env.company_id, numero, clock.now(), env.user_id, sha, Jsonb({"snap": snap})))
    _gravar(pasta or pasta_do_site(), numero, arquivos)
    return env["inst.publicacao"].browse([rid])


def reverter(env, publicacao, *, pasta: Path | None = None):
    if not publicacao or not publicacao.id:
        raise SiteErro("Escolha uma publicação para reverter.")
    env.conn.execute("UPDATE inst_publicacao SET vigente = false WHERE company_id = %s", (env.company_id,))
    env.conn.execute("UPDATE inst_publicacao SET vigente = true WHERE id = %s", (publicacao.id,))
    caixa = publicacao.conteudo or {}
    if isinstance(caixa, str):
        caixa = json.loads(caixa)
    snap = caixa.get("snap") or {}
    arquivos = renderizar(snap)
    _gravar(pasta or pasta_do_site(), int(publicacao.numero), arquivos)
    return publicacao


def aviso_republicar(env) -> str:
    vig = env.conn.execute(
        """SELECT conteudo FROM inst_publicacao
            WHERE company_id = %s AND vigente ORDER BY numero DESC LIMIT 1""", (env.company_id,)).fetchone()
    if not vig:
        return ""
    guardado = ((vig[0] or {}).get("snap") or {}).get("empresa_hash")
    atual = hashlib.sha256(json.dumps(_empresa(env), sort_keys=True, default=str).encode()).hexdigest()
    if guardado and guardado != atual:
        return "Os dados da empresa mudaram desde a última publicação."
    return ""


def _gravar(raiz: Path, numero: int, arquivos: dict[str, str]) -> None:
    raiz.mkdir(parents=True, exist_ok=True)
    destino = raiz / str(numero)
    tmp = raiz / f".tmp-{numero}"
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir()
    for nome, texto in arquivos.items():
        (tmp / nome).write_text(texto, encoding="utf-8")
    if destino.exists():
        shutil.rmtree(destino)
    tmp.rename(destino)
    atual_tmp = raiz / ".atual-tmp"
    if atual_tmp.exists():
        shutil.rmtree(atual_tmp)
    shutil.copytree(destino, atual_tmp)
    atual = raiz / "atual"
    antigo = raiz / ".atual-antigo"
    if antigo.exists():
        shutil.rmtree(antigo)
    if atual.exists():
        atual.rename(antigo)
    atual_tmp.rename(atual)
    if antigo.exists():
        shutil.rmtree(antigo)


def publicar_documento(env, doc) -> None:
    if not doc or not doc.id:
        raise SiteErro("Abra o documento para publicar.")
    if doc.publicado_em:
        raise SiteErro("Este documento já está publicado. Para mudar o texto, crie uma versão nova.")
    if tem_marcador(doc.texto):
        raise SiteErro("O texto ainda tem um marcador entre colchetes. Tire antes de publicar.")
    sha = hashlib.sha256((doc.texto or "").encode()).hexdigest()
    cur = env.conn.execute(
        """UPDATE inst_documento SET publicado_em = %s, sha256 = %s
            WHERE id = %s AND publicado_em IS NULL""", (clock.now(), sha, doc.id))
    if cur.rowcount != 1:
        raise SiteErro("Este documento já foi publicado por outra pessoa. Recarregue a tela.")


def contato_do_site(env, dados: dict, *, ip: str, navegador: str, origem: str = "site"):
    """Grava o lead e o consentimento. Sem e-mail."""
    docs = env.conn.execute(
        """SELECT numero FROM inst_documento
            WHERE company_id = %s AND tipo = 'privacidade' AND publicado_em IS NOT NULL
            ORDER BY numero DESC LIMIT 1""", (env.company_id,)).fetchone()
    versao = f"privacidade-{docs[0]}" if docs else ""
    if not versao:
        raise SiteErro("A política de privacidade ainda não está publicada.")
    return registrar_lead(env, dados, versao_texto=versao, ip=ip, navegador=navegador, origem=origem)
