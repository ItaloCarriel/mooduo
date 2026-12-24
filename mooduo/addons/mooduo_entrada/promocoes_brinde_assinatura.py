"""Preparação assinada privada de remessa de brinde em homologação.

Nenhum SOAP, sessão mTLS, rota, cron ou fiscal_emitido. Retorna metadados
somente depois do commit de topo; não é autorização nem claim de envio.
"""
from __future__ import annotations

import hashlib
from datetime import datetime

from lxml import etree
from psycopg.errors import LockNotAvailable, UniqueViolation

from mooduo import clock
from mooduo.addons.mooduo_catalogo import promocoes_uso as U
from mooduo.addons.mooduo_entrada import promocoes_brinde_conciliacao as C
from mooduo.addons.mooduo_entrada import promocoes_brinde_intencao as I
from mooduo.addons.mooduo_entrada import promocoes_brinde_montagem as M
from mooduo.addons.mooduo_entrada import promocoes_brinde_nfe as N
from mooduo.addons.mooduo_entrada import promocoes_brinde_tentativa as T


def _assinar_montagem(xml, chave, *, assinador, agora, certificado_sha256):
    """Assina a árvore interna conforme pacote vigente, não cria chave ou número."""
    from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import assinatura, matriz, xsd

    inf = C._um(xml, "infNFe")
    ide = C._um(inf, "ide")
    if (xml.tag != C.NFE + "NFe" or inf.get("Id") != "NFe" + chave
            or xsd.tem_assinatura(xml) or C._texto(ide, "tpAmb") != "2"
            or C._texto(ide, "mod") != "55" or C._texto(ide, "tpEmis") != "1"
            or C._texto(ide, "cNF") == "12345678"
            or not C._texto(C._um(inf, "infAdic"), "infCpl").startswith("MOODUO-BRINDE-V1 ")):
        raise ValueError("Somente montagem congelada de brinde em homologação pode ser assinada.")
    if hashlib.sha256(assinador.certificado_der).hexdigest() != certificado_sha256:
        raise ValueError("Certificado diverge da montagem fiscal congelada.")
    emissao = datetime.fromisoformat(C._texto(ide, "dhEmi"))
    pacote = matriz.pacote_vigente("nfe", agora)
    if emissao.utcoffset() is None or emissao > agora or matriz.pacote_vigente("nfe", emissao).id != pacote.id:
        raise ValueError("Data ou pacote fiscal mudou; concilie a montagem antes de assinar.")
    assinatura.assinar(xml, id_referencia="NFe" + chave, assinador=assinador,
                       algoritmo=pacote.algoritmo_assinatura)
    # Validação XSD, assinatura e conteúdo inteiro serão rechecados pelo
    # writer de intenção. Não se confunde assinatura com autorização fiscal.
    return etree.tostring(xml, encoding="UTF-8", xml_declaration=True)


def _preparar_assinado(env, canal, referencia):
    """Núcleo transacional privado; documento e identidade vêm apenas do ledger."""
    from mooduo.addons.mooduo_fiscal_br import servico as S
    from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import assinatura

    U._empresa(env, canal)
    try:
        with env.conn.transaction():
            uso = T._uso(env, canal, referencia)
            cid, uid = env.company_id, uso["id"]
            documento = uso["snapshot"]["documento"]
            S.exigir_habilitado(env, "nfe")
            if S.ambiente_configurado(env) != 2:
                raise ValueError("Preparação de brinde disponível somente em homologação.")
            # Estados anteriores nunca geram outra assinatura. Caso já exista
            # uma intenção incompleta, bloquear em vez de reconstruir bytes.
            anterior = env.conn.execute(
                "SELECT x.xml_assinado FROM estoque_brinde_intencao_emissao i "
                "LEFT JOIN estoque_brinde_xml_preparado x ON (x.company_id,x.uso_id)=(i.company_id,i.uso_id) "
                "WHERE i.company_id=%s AND i.uso_id=%s", (cid, uid)).fetchone()
            if anterior:
                if not anterior[0]:
                    raise ValueError("Intenção fiscal sem XML; concilie antes de continuar.")
                bruto = bytes(anterior[0])
            else:
                xml, chave = M.preparar_xml(env, canal, referencia, documento=documento)
                semente = env.conn.execute(
                    "SELECT certificado_sha256,conteudo_sha256 FROM fiscal_brinde_semente "
                    "WHERE company_id=%s AND uso_id=%s AND chave=%s", (cid, uid, chave)).fetchone()
                if not semente or semente[1] != M.hash_conteudo(xml):
                    raise ValueError("Montagem fiscal sem identidade congelada.")
                emit = N._emitente(env)
                agora = clock.now().astimezone(clock.fuso(env))
                cert = I._certificado_objeto(env, emit.cnpj, agora)
                bruto = _assinar_montagem(xml, chave, assinador=assinatura.AssinadorA1.de_certificado(cert),
                                           agora=agora, certificado_sha256=semente[0])
            dados = I.persistir_preparacao(env, canal, referencia, documento=documento, xml_assinado=bruto)
            return {"uso_id": str(uid), "ambiente": dados["ambiente"], "xml_sha256": dados["xml_sha256"],
                    "estado": "xml_preparado", "permite_consumir": False}
    except (LockNotAvailable, UniqueViolation) as exc:
        raise ValueError("Preparação fiscal concorrente; concilie antes de continuar.") from exc


def preparar_assinado(conn, *, empresa, autor, canal, referencia):
    """Só retorna após commit durável, em conexão independente e IDLE.

    Não devolve XML, chave, certificado ou claim. A próxima operação
    ainda deverá validar o estado e os bytes da preparação persistida.
    """
    with T._transacao_duravel(conn, empresa=empresa, autor=autor) as env:
        dados = _preparar_assinado(env, canal, referencia)
    return dados
