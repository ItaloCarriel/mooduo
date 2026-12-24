"""Materialização privada de candidato a nfeProc de brinde (homologação).

Ainda não ocupa fiscal_emitido. O registro imutável é um candidato, jamais
uma autorização fiscal por si só: a adoção precisa revalidar os atestados
e o proc, sob identidade de implantação independente. Nada é expedido.
"""
from __future__ import annotations

import hashlib
from datetime import datetime

from lxml import etree

from mooduo.addons.mooduo_catalogo import promocoes_uso as U
from mooduo.addons.mooduo_entrada import promocoes_brinde_conciliar_atestado as V
from mooduo.addons.mooduo_entrada import promocoes_brinde_conciliacao as C
from mooduo.addons.mooduo_entrada import promocoes_brinde_retorno as R
from mooduo.addons.mooduo_entrada import promocoes_brinde_tentativa as T


def _montar_candidato(uso, xml, intencao, registros, contexto):
    # Revalidar a prova integral ANTES de aceitar protocolo/bytes. Não
    # aceitar estado booleano, XML/protocolo livre ou campo de formulário.
    par = V._conferir_par(uso, xml, intencao, registros, contexto)
    if par["estado"] != "par_coerente_pendente_adocao":
        raise ValueError("Par fiscal ainda inconclusivo; não preparar adoção.")
    a = registros["autorizacao"][2]
    c = registros["consulta"][2]
    if a["chave_atestado_sha256"] != c["chave_atestado_sha256"]:
        raise ValueError("Chave atestadora divergente.")
    ret, _ = R._raiz_resposta(a["resposta"], "autorizacao")
    prot = C._um(ret, "protNFe")
    psha = hashlib.sha256(etree.tostring(prot, method="c14n", exclusive=True)).hexdigest()
    if psha != par["protocolo_sha256"]:
        raise ValueError("Protocolo original não corresponde ao par conciliado.")
    inf = C._um(prot, "infProt")
    protocolo = C._texto(inf, "nProt")
    autorizado_em = datetime.fromisoformat(C._texto(inf, "dhRecbto"))
    cstat = int(C._texto(inf, "cStat"))
    proc = etree.Element(C.NFE+"nfeProc", nsmap={None: C._NS}, versao="4.00")
    proc.append(C._xml(xml, "NFe"))
    proc.append(prot)
    bruto = etree.tostring(proc, encoding="utf-8", xml_declaration=True)
    # O protocolo pode carregar namespace/signature; não aceitar que o
    # reencapsulamento mude o conteúdo canonicalizado.
    lido = C._um(C._xml(bruto, "nfeProc"), "protNFe")
    if hashlib.sha256(etree.tostring(lido, method="c14n", exclusive=True)).hexdigest() != psha:
        raise ValueError("Protocolo mudou durante a montagem do nfeProc.")
    registro = {"id": uso["id"], "company_id": uso["company_id"], "origem_id": uso["id"],
                "origem_modelo": C._ORIGEM, "documento": "nfe", "modelo": 55,
                "ambiente": 2, "tp_emis": 1, "situacao": "autorizada", "cstat": cstat,
                "chave": intencao["chave"], "protocolo": protocolo, "pacote_xsd": intencao["pacote_xsd"],
                "serie": intencao["serie"], "numero": intencao["numero"],
                "xml_assinado": xml.decode("utf-8"), "xml_autorizado": bruto.decode("utf-8")}
    # Confere nfeProc no XSD do pacote congelado, conteúdo integral da
    # reserva, assinatura, digest, número e protocolo pela rotina existente.
    local = C._conferir(uso, registro, **{k: v for k, v in contexto.items() if k != "certificado_der"})
    if local["sha256_xml"] != hashlib.sha256(bruto).hexdigest():
        raise ValueError("Hash do XML processado divergente.")
    return {"company_id": uso["company_id"], "uso_id": uso["id"],
            "execucao_autorizacao_id": a["execucao_id"], "execucao_consulta_id": c["execucao_id"],
            "xml_sha256": intencao["xml_sha256"], "certificado_sha256": intencao["certificado_sha256"],
            "chave_atestado_sha256": a["chave_atestado_sha256"],
            "resposta_autorizacao_sha256": a["resposta_sha256"], "resposta_consulta_sha256": c["resposta_sha256"],
            "protocolo_sha256": psha, "proc_sha256": local["sha256_xml"], "xml_proc": bruto,
            "protocolo": protocolo, "cstat": cstat, "autorizado_em": autorizado_em, "versao": 1}


def _preparar(env, canal, referencia):
    dados = _montar_candidato(*V._ler_contexto(env, canal, referencia))
    args = (env.company_id, dados["uso_id"])
    anterior = U._rows(env, "SELECT * FROM estoque_brinde_adocao_preparada WHERE company_id=%s AND uso_id=%s", args)
    if anterior:
        # Retry revalida as fontes, jamais substitui bytes ou compromisso.
        if len(anterior)!=1 or any(anterior[0][k]!=v for k,v in dados.items()):
            raise ValueError("Candidato a adoção já existe com compromisso divergente.")
    else:
        cols = tuple(dados)
        env.conn.execute("INSERT INTO estoque_brinde_adocao_preparada(" + ",".join(cols) + ",autor_id) VALUES(" +
                         ",".join(["%s"]*(len(cols)+1)) + ")", (*dados.values(), env.user_id))
    return {"estado": "adocao_preparada_nao_aplicada", "uso_id": str(dados["uso_id"]),
            "proc_sha256": dados["proc_sha256"], "ambiente": 2, "permite_consumir": False,
            "evidencia_autorizacao": False}


def preparar(conn, *, empresa, autor, canal, referencia):
    """Somente após COMMIT durável; nunca retorna XML ou protocolo literal."""
    with T._transacao_duravel(conn, empresa=empresa, autor=autor) as env:
        resultado = _preparar(env, canal, referencia)
    return resultado
