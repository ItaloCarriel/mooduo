"""Conciliação privada das duas capturas atestadas, sem adoção fiscal.

Não chama rede, não assina, não altera o banco nem a reserva. Somente a
leitura interna de registros vinculados ao uso ativo pode chegar ao
verificador. Mesmo um par coerente requer adoção fiscal separada; não
é autorização de consumo e não aceita documentos/retornos do operador.
"""
from __future__ import annotations

from mooduo.addons.mooduo_catalogo import promocoes_uso as U
from mooduo.addons.mooduo_entrada import promocoes_brinde_atestado as A
from mooduo.addons.mooduo_entrada import promocoes_brinde_intencao as I
from mooduo.addons.mooduo_entrada import promocoes_brinde_retorno as R
from mooduo.addons.mooduo_entrada import promocoes_brinde_tentativa as T


def _conferir_captura(uso, xml, intencao, tentativa, execucao, candidato, contexto):
    dados = R.conferir_claim(uso, xml, intencao, tentativa, **contexto)
    if (str(execucao["tentativa_id"]) != str(tentativa["id"])
            or any(str(execucao[k]) != str(dados[k]) for k in ("company_id", "uso_id"))
            or any(execucao[k] != tentativa[k] for k in ("operacao", "xml_sha256",
                                                         "requisicao_sha256", "destino_sha256"))
            or execucao["certificado_sha256"] != dados["certificado_sha256"]
            or not tentativa["criado_em"] <= execucao["criado_em"] <= contexto["agora"]):
        raise ValueError("Execução não corresponde à tentativa fiscal congelada.")
    A.verificar_atestado(execucao, candidato, agora=contexto["agora"])
    return R._classificar(xml, dados, tentativa, candidato["resposta"],
                         candidato["status_http"], candidato["recebido_em"])


def _conferir_par(uso, xml, intencao, registros, contexto):
    """Núcleo verificável com chaves efêmeras nos testes, sem rede ou escrita."""
    resultado = {"uso_id": str(uso["id"]), "ambiente": 2,
                 "estado": "aguardando_capturas", "atestado_duplo_verificado": False,
                 "evidencia_autorizacao": False, "permite_consumir": False}
    classificados = {}
    for op, tripla in registros.items():
        t, x, a = tripla
        if op not in ("autorizacao", "consulta") or t["operacao"] != op:
            raise ValueError("Operação de conciliação divergente.")
        classificados[op] = _conferir_captura(uso, xml, intencao, t, x, a, contexto)
    resultado["capturas"] = {op: {k: v for k, v in c.items() if k in (
        "estado", "resposta_sha256", "cstat", "cstat_protocolo")} for op, c in classificados.items()}
    if set(classificados) != {"autorizacao", "consulta"}:
        return resultado
    ta, xa, aa = registros["autorizacao"]
    tc, xc, ac = registros["consulta"]
    if (str(xa["id"]) == str(xc["id"]) or str(ta["id"]) == str(tc["id"])
            or not aa["recebido_em"] <= tc["criado_em"] <= xc["criado_em"] <= ac["recebido_em"]
            or xa["certificado_sha256"] != xc["certificado_sha256"]):
        raise ValueError("Consulta não é posterior e independente da captura de autorização.")
    resultado["atestado_duplo_verificado"] = True
    ca, cc = classificados["autorizacao"], classificados["consulta"]
    if ca["estado"] != "protocolo_coerente" or cc["estado"] != "protocolo_coerente":
        resultado["estado"] = "retornos_requerem_revisao"
        return resultado
    # Protocolo integralmente idêntico e emitido dentro da janela da
    # autorização capturada. A SEFAZ informa segundos, não microssegundos.
    if (ca["protocolo_sha256"] != cc["protocolo_sha256"]
            or not xa["criado_em"].replace(microsecond=0) <= ca["protocolo_em"] <= aa["recebido_em"]):
        resultado["estado"] = "protocolos_divergentes"
        return resultado
    return {**resultado, "estado": "par_coerente_pendente_adocao",
            "protocolo_sha256": ca["protocolo_sha256"],
            "execucao_autorizacao_id": str(xa["id"]), "execucao_consulta_id": str(xc["id"])}


def _ler_contexto(env, canal, referencia):
    """Relê tudo do banco sob trava de uso; somente administrador vinculado."""
    uso = T._uso(env, canal, referencia)
    cid, uid = env.company_id, uso["id"]
    args = (cid, uid)
    if env.conn.execute("SELECT 1 FROM estoque_brinde_captura_sintetica WHERE company_id=%s AND uso_id=%s",
                        args).fetchone():
        raise ValueError("Uso de laboratório não pode conciliar atestado.")
    rows = U._rows(env, "SELECT * FROM estoque_brinde_intencao_emissao WHERE company_id=%s AND uso_id=%s", args)
    row = env.conn.execute("SELECT xml_assinado FROM estoque_brinde_xml_preparado WHERE company_id=%s AND uso_id=%s",
                           args).fetchone()
    if len(rows) != 1 or not row:
        raise ValueError("Preparação fiscal indisponível na empresa ativa.")
    intencao, xml = rows[0], bytes(row[0])
    doc = uso["snapshot"]["documento"]
    # Revalida a reserva física, aprovações vigentes, numeração, semente,
    # certificado e identidade exata. A intenção existente não é regravada.
    I.persistir_preparacao(env, canal, referencia, documento=doc, xml_assinado=xml)
    contexto = I._contexto_identidade(env, doc)
    registros = {}
    for candidato in U._rows(env, "SELECT * FROM estoque_brinde_retorno_atestado WHERE company_id=%s AND uso_id=%s", args):
        tentativas = U._rows(env, "SELECT * FROM estoque_brinde_tentativa WHERE company_id=%s AND uso_id=%s AND id=%s",
                            (*args, candidato["tentativa_id"]))
        execucoes = U._rows(env, "SELECT * FROM estoque_brinde_execucao WHERE company_id=%s AND uso_id=%s AND id=%s",
                           (*args, candidato["execucao_id"]))
        op = candidato["operacao"]
        if len(tentativas) != 1 or len(execucoes) != 1 or op in registros:
            raise ValueError("Captura atestada não vinculada exclusivamente à reserva.")
        registros[op] = tentativas[0], execucoes[0], candidato
    return uso, xml, intencao, registros, contexto


def _conciliar(env, canal, referencia):
    return _conferir_par(*_ler_contexto(env, canal, referencia))


def conciliar(conn, *, empresa, autor, canal, referencia):
    """Conferência privada de topo: sem protocolo externo, sem consumo."""
    with T._transacao_duravel(conn, empresa=empresa, autor=autor) as env:
        resultado = _conciliar(env, canal, referencia)
    return resultado
