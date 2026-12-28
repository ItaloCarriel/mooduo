"""Compromisso único antes da futura chamada mTLS, sem transporte real.

Não retorna endereço, envelope, certificado, permissão de envio ou prova
fiscal. Um compromisso sem resposta é irreversivelmente incerto: jamais
reivindicar a mesma operação após falha/queda. O futuro worker precisa de
um canal independente para provar a origem do retorno.
"""
from __future__ import annotations

from uuid import UUID, uuid4

from psycopg.errors import CheckViolation, LockNotAvailable, UniqueViolation

from mooduo import clock
from mooduo.addons.mooduo_catalogo import promocoes_uso as U
from mooduo.addons.mooduo_entrada import promocoes_brinde_intencao as I
from mooduo.addons.mooduo_entrada import promocoes_brinde_tentativa as T


def _reservar_execucao(env, canal, referencia, *, tentativa_id):
    tid = UUID(str(tentativa_id))
    uso = T._uso(env, canal, referencia)
    cid, uid = env.company_id, uso["id"]
    args = (cid, uid)
    tentativas = U._rows(env, "SELECT * FROM estoque_brinde_tentativa WHERE company_id=%s AND uso_id=%s "
                           "AND id=%s", (*args, tid))
    if len(tentativas) != 1:
        raise ValueError("Tentativa não pertence à reserva fiscal ativa.")
    tentativa = tentativas[0]
    if env.conn.execute("SELECT 1 FROM estoque_brinde_execucao WHERE tentativa_id=%s", (tid,)).fetchone():
        raise ValueError("Execução já comprometida; concilie, não repita.")
    if env.conn.execute("SELECT 1 FROM estoque_brinde_captura_sintetica WHERE company_id=%s AND uso_id=%s",
                        args).fetchone():
        raise ValueError("Uso de laboratório não pode comprometer execução.")
    row = env.conn.execute("SELECT xml_assinado FROM estoque_brinde_xml_preparado WHERE company_id=%s AND uso_id=%s",
                           args).fetchone()
    if not row:
        raise ValueError("XML preparado indisponível.")
    xml = bytes(row[0])
    # Relê o XML, a aprovação, hold, destinatário, série, pacote e certificado
    # configurado; não aceita dados do cliente, bytes ou hashes fornecidos.
    dados = I.persistir_preparacao(env, canal, referencia, documento=uso["snapshot"]["documento"],
                                  xml_assinado=xml)
    prova = T._envelope(dados, xml, operacao=tentativa["operacao"], lote=tentativa["lote"],
                        agora=clock.now().astimezone(clock.fuso(env)))
    if tentativa["xml_sha256"] != dados["xml_sha256"] or any(tentativa[k] != v for k, v in prova.items()):
        raise ValueError("Compromisso fiscal mudou; concilie antes de continuar.")
    eid = uuid4()
    env.conn.execute(
        "INSERT INTO estoque_brinde_execucao(tentativa_id,id,company_id,uso_id,operacao,xml_sha256,"
        "requisicao_sha256,destino_sha256,certificado_sha256,autor_id) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        (tid, eid, cid, uid, tentativa["operacao"], dados["xml_sha256"], prova["requisicao_sha256"],
         prova["destino_sha256"], dados["certificado_sha256"], env.user_id))
    return {"execucao_id": str(eid), "tentativa_id": str(tid), "uso_id": str(uid),
            "estado": "execucao_comprometida", "operacao": tentativa["operacao"],
            "evidencia_autenticada": False, "permite_consumir": False}


def reservar_execucao(conn, *, empresa, autor, canal, referencia, tentativa_id):
    """Exige conexão própria; apenas retorna metadados depois do COMMIT."""
    try:
        with T._transacao_duravel(conn, empresa=empresa, autor=autor) as env:
            resultado = _reservar_execucao(env, canal, referencia, tentativa_id=tentativa_id)
        return resultado
    except (CheckViolation, LockNotAvailable, UniqueViolation) as exc:
        raise ValueError("Execução incompatível, concorrente ou já comprometida; concilie sem repetir.") from exc
