"""Gera o TXT de uma empresa e de um mês. Várias empresas na tela recusam; o PVA é que assina."""

from __future__ import annotations

import hashlib
from datetime import date

from mooduo.orm import Filter

from .coleta import ColetaErro, coletar
from .leiautes.efd_contribuicoes import v006
from .leiautes.efd_contribuicoes.apuracao import ApuracaoErro, excecoes_cfop_da_empresa
from .leiautes.efd_icms_ipi import v020
from .leiautes.registro import codificar
from .validacao import conferir


class EscrituracaoErro(Exception):
    """A tela pediu arquivo sem uma empresa só. A validação do leiaute não sobe por aqui: ela fica gravada."""


_PACOTE = {"icms_ipi": v020, "contribuicoes": v006}


def _empresa_unica(env):
    if env.company_id is None or len(env.company_ids) != 1:
        raise EscrituracaoErro("Escolha uma empresa. Com várias empresas na tela o arquivo não é gerado.")
    return env.company


def resumo_do_relatorio(erros: list, avisos: list) -> str:
    """Texto lido na tela da geração: o que impediu o arquivo, a conciliação e o que só merece conferência."""
    conciliacao = [a for a in avisos if a.startswith("Conciliação")]
    outros = [a for a in avisos if not a.startswith("Conciliação")]
    partes = []
    if erros:
        partes.append("Impedem o arquivo:\n" + "\n".join(f"- {e}" for e in erros))
    if conciliacao:
        partes.append("Conciliação:\n" + "\n".join(f"- {a}" for a in conciliacao))
    if outros:
        partes.append("Para conferir:\n" + "\n".join(f"- {a}" for a in outros))
    return "\n\n".join(partes)


def gerar(env, *, tipo: str, ini: date, fim: date, finalidade: str = "original"):
    empresa = _empresa_unica(env)
    if tipo not in _PACOTE:
        raise EscrituracaoErro("O arquivo pedido não é EFD ICMS/IPI nem EFD Contribuições.")
    if finalidade not in ("original", "retificadora"):
        raise EscrituracaoErro("A finalidade é original ou retificadora.")
    pacote = _PACOTE[tipo]
    cont = env["escrituracao.contabilista"].search(Filter.TRUE, limit=1)
    try:
        docs, avisos, erros = coletar(env, ini, fim)
    except ColetaErro as exc:
        msg = f"Geração inválida. {exc}"
        return env["escrituracao.geracao"].create({
            "tipo": tipo, "dt_ini": ini, "dt_fin": fim, "cod_ver": pacote.COD_VER, "guia": pacote.GUIA,
            "finalidade": finalidade, "status": "invalido",
            "relatorio": {"erros": [msg], "avisos": []},
            "resumo": resumo_do_relatorio([msg], []),
            "usuario_id": env.user_id,
        })
    excecoes = excecoes_cfop_da_empresa(env, empresa) if tipo == "contribuicoes" else {}
    erros_leiaute, mais = conferir(
        env, tipo=tipo, ini=ini, fim=fim, finalidade=finalidade, docs=docs, empresa=empresa,
        contabilista=cont or None, excecoes_cfop=excecoes)
    erros = erros + erros_leiaute
    avisos = avisos + mais
    anterior = None
    if finalidade == "retificadora":
        anterior = env["escrituracao.geracao"].search(Filter.and_(
            Filter.eq("tipo", tipo), Filter.eq("dt_ini", ini), Filter.eq("dt_fin", fim),
            Filter.eq("status", "gerado")), limit=1)
        if not anterior:
            erros.append("A retificadora precisa da escrituração deste período já gerada. O hash dela fica no cadastro da geração.")
    valores = {
        "tipo": tipo, "dt_ini": ini, "dt_fin": fim, "cod_ver": pacote.COD_VER, "guia": pacote.GUIA,
        "finalidade": finalidade, "hash_anterior": anterior.sha256 if anterior else None,
        "relatorio": {"erros": erros, "avisos": avisos}, "resumo": resumo_do_relatorio(erros, avisos),
        "usuario_id": env.user_id,
    }
    if not erros and tipo == "contribuicoes":
        try:
            ap = v006.apurar([d for d in docs if d.situacao == "autorizada" and not d.so_reforma],
                             empresa.regime_tributario or "", excecoes=excecoes)
            avisos = avisos + ap.avisos
        except ApuracaoErro as exc:
            erros.append(str(exc))
        valores["relatorio"] = {"erros": erros, "avisos": avisos}
        valores["resumo"] = resumo_do_relatorio(erros, avisos)
    if erros:
        return env["escrituracao.geracao"].create({**valores, "status": "invalido"})
    if tipo == "icms_ipi":
        linhas = pacote.montar(empresa, cont, docs, finalidade=finalidade, ini=ini, fim=fim,
                               incluir_ibs=bool(empresa.escrituracao_incluir_ibs))
    else:
        try:
            linhas = pacote.montar(empresa, cont, docs, finalidade=finalidade, ini=ini, fim=fim,
                                   regime=empresa.regime_tributario or "",
                                   incluir_ibs=bool(empresa.escrituracao_incluir_ibs), excecoes_cfop=excecoes)
        except ApuracaoErro as exc:          # invariante do bloco M quebrada: grava como erro, sem TXT
            erros.append(str(exc))
            valores["relatorio"] = {"erros": erros, "avisos": avisos}
            valores["resumo"] = resumo_do_relatorio(erros, avisos)
            return env["escrituracao.geracao"].create({**valores, "status": "invalido"})
    bruto = codificar([ln.texto for ln in linhas])
    geracao = env["escrituracao.geracao"].create({
        **valores, "status": "gerado", "txt": bruto.decode("latin-1"), "sha256": hashlib.sha256(bruto).hexdigest(),
    })
    env["escrituracao.registro"].create_batch([
        {"geracao_id": geracao.id, "bloco": ln.bloco, "codigo": ln.codigo, "ordem": i, "linha": ln.texto, "campos": ln.campos}
        for i, ln in enumerate(linhas, start=1)
    ])
    return geracao
