"""Infraestrutura de intenção durável de comunicação. Nenhum transporte real.

O claim não é autorização para movimentar estoque nem prova de que uma
mensagem chegou à SEFAZ. Em caso de queda, nunca iniciar novo envio
automaticamente: só uma preparação de consulta pela mesma chave.
"""
from __future__ import annotations

import hashlib
from contextlib import contextmanager
from uuid import uuid4

from lxml import etree
from psycopg.errors import LockNotAvailable, UniqueViolation
from psycopg.pq import TransactionStatus

from mooduo import clock
from mooduo.addons.mooduo_catalogo import promocoes_uso as U
from mooduo.addons.mooduo_entrada import promocoes_brinde_intencao as I
from mooduo.addons.mooduo_entrada import promocoes_brinde_conciliacao as C
from mooduo.orm import AccessError, Environment


@contextmanager
def _transacao_duravel(conn, *, empresa, autor):
    if not conn.autocommit or conn.info.transaction_status != TransactionStatus.IDLE:
        raise RuntimeError("A tentativa exige conexão independente e transação externa própria, sem savepoint.")
    with conn.transaction():
        conn.execute("SET LOCAL synchronous_commit=on")
        # Não aceitar empresas permitidas fornecidas pelo navegador/chamador.
        # Confirma vínculo ativo explícito e mantém as linhas estáveis.
        if not autor or not conn.execute(
            "SELECT 1 FROM core_user u JOIN core_user_company uc ON uc.user_id=u.id "
            "JOIN core_company c ON c.id=uc.company_id WHERE u.id=%s AND c.id=%s "
            "AND u.ativo AND u.is_admin AND c.ativo FOR SHARE OF u,uc,c NOWAIT", (autor, empresa)
        ).fetchone():
            raise AccessError("Administrador ativo vinculado à empresa obrigatório.")
        env = Environment(conn, user_id=autor, company_id=empresa, company_ids=[empresa])
        env.apply_db_context()
        yield env
    # Com autocommit e IDLE na entrada, o bloco acima confirmou a
    # transação de topo; falha no COMMIT não devolve um claim ao chamador.


def _requisicao(identidade, xml, *, operacao, lote, agora):
    """Usa os builders e roteamento fiscais existentes, sem instanciar conexão."""
    from mooduo.addons.mooduo_fiscal_br.emissor.nfe import transmitter as T, validator
    from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import roteamento, xsd
    from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.transporte import ClienteSoap

    nfe = C._xml(xml, "NFe")
    if identidade["ambiente"] != 2 or hashlib.sha256(xml).hexdigest() != identidade["xml_sha256"]:
        raise ValueError("XML ou ambiente da tentativa divergente.")
    if operacao == "autorizacao" and lote and len(lote) == 15 and lote.isascii() and lote.isdigit():
        raiz = T.montar_envio(nfe, id_lote=lote)
        pacote = validator.validar_transmissao(raiz, modelo=55, em=agora)
    elif operacao == "consulta" and lote is None:
        raiz = etree.Element(C.NFE + "consSitNFe", nsmap={None: T.NS}, versao="4.00")
        for k, v in (("tpAmb", "2"), ("xServ", "CONSULTAR"), ("chNFe", identidade["chave"])):
            etree.SubElement(raiz, C.NFE + k).text = v
        pacote = xsd.validar(raiz, "nfe", "consulta_situacao", em=agora)
    else:
        raise ValueError("Operação ou lote fiscal inválido.")
    if pacote.id != identidade["pacote_xsd"]:
        raise ValueError("Pacote XSD mudou; concilie a preparação antes de prosseguir.")
    uf = C._texto(C._um(C._um(C._um(nfe, "infNFe"), "emit"), "enderEmit"), "UF")
    dest = roteamento.destino("nfe", uf, operacao, 2)
    if not dest.verificado or not dest.url.startswith("https://"):
        raise ValueError("Roteamento fiscal ainda não conferido.")
    envelope = ClienteSoap.envelope(T.WSDL + T.SERVICOS[operacao], "nfeDadosMsg",
                                    etree.tostring(raiz, encoding="unicode"))
    # O futuro transporte deve revalidar ambos os hashes e usar uma única
    # chamada, sem a política padrão de retentativas do ClienteSoap.
    prova = {"requisicao_sha256": hashlib.sha256(envelope).hexdigest(),
             "destino_sha256": hashlib.sha256(dest.url.encode()).hexdigest(),
             "autorizador": dest.autorizador, "pacote_xsd": pacote.id}
    acao = f"{T.WSDL}{T.SERVICOS[operacao]}/{T.OPERACAO[operacao]}"
    return envelope, dest.url, acao, prova


def _envelope(identidade, xml, *, operacao, lote, agora):
    """Compromisso público apenas de hashes; envelope e destino ficam internos."""
    return _requisicao(identidade, xml, operacao=operacao, lote=lote, agora=agora)[3]


def _uso(env, canal, referencia):
    U._identificar(referencia)
    U._empresa(env, canal)
    if not env.conn.execute("SELECT pg_try_advisory_xact_lock(hashtextextended(%s,0))",
                            (f"catalogo.promocao.uso:{env.company_id}",)).fetchone()[0]:
        raise ValueError("Reserva concorrente; revise antes de continuar.")
    uso = U._buscar(env, env.company_id, canal, referencia)
    if not uso or uso["estado"] != "reservado":
        raise ValueError("Reserva fiscal de brinde indisponível.")
    return uso


def _preparar_claim(env, canal, referencia, *, operacao):
    if operacao not in ("autorizacao", "consulta"):
        raise ValueError("Operação fiscal não suportada.")
    uso = _uso(env, canal, referencia)
    cid, uid = env.company_id, uso["id"]
    # Início existente jamais devolve outro claim de envio, nem mesmo após
    # crash do processo que ainda não chamou o autorizador.
    eventos = {r[0] for r in env.conn.execute(
        "SELECT acao FROM estoque_brinde_intencao_evento WHERE company_id=%s AND uso_id=%s", (cid, uid)
    ).fetchall()}
    if operacao == "autorizacao" and eventos:
        raise ValueError("Envio já iniciado ou incerto; concilie a mesma chave.")
    if operacao == "consulta" and "retorno_desconhecido" not in eventos:
        raise ValueError("Consulta exige tentativa anterior de resultado desconhecido.")
    if env.conn.execute("SELECT 1 FROM estoque_brinde_tentativa WHERE company_id=%s AND uso_id=%s AND operacao=%s",
                        (cid, uid, operacao)).fetchone():
        raise ValueError("Operação já preparada; concilie sem repetir automaticamente.")
    row = env.conn.execute("SELECT xml_assinado FROM estoque_brinde_xml_preparado WHERE company_id=%s AND uso_id=%s",
                           (cid, uid)).fetchone()
    if not row:
        raise ValueError("Não há XML assinado preparado para esta reserva.")
    xml = bytes(row[0])
    # Reutiliza a validação e comparação byte a byte. A leitura anterior
    # exige que a intenção já exista, portanto nunca gera nova preparação.
    dados = I.persistir_preparacao(env, canal, referencia, documento=uso["snapshot"]["documento"],
                                  xml_assinado=xml)
    lote = f"{uuid4().int % 10**15:015d}" if operacao == "autorizacao" else None
    prova = _envelope(dados, xml, operacao=operacao, lote=lote, agora=clock.now().astimezone(clock.fuso(env)))
    evento = "envio_iniciado" if operacao == "autorizacao" else "retorno_desconhecido"
    if operacao == "autorizacao":
        env.conn.execute("INSERT INTO estoque_brinde_intencao_evento(company_id,uso_id,acao,autor_id) "
                         "VALUES(%s,%s,%s,%s)", (cid, uid, evento, env.user_id))
    tid = uuid4()
    env.conn.execute("INSERT INTO estoque_brinde_tentativa(id,company_id,uso_id,operacao,evento,xml_sha256,"
                     "requisicao_sha256,destino_sha256,autorizador,pacote_xsd,lote,autor_id) "
                     "VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                     (tid, cid, uid, operacao, evento, dados["xml_sha256"], prova["requisicao_sha256"],
                      prova["destino_sha256"], prova["autorizador"], prova["pacote_xsd"], lote, env.user_id))
    return {"tentativa_id": str(tid), "uso_id": str(uid), "operacao": operacao,
            "estado": "intencao_registrada", "permite_consumir": False, "xml_sha256": dados["xml_sha256"], **prova}


def preparar_claim(conn, *, empresa, autor, canal, referencia, operacao):
    """Registra intenção em transação de topo; retorna só após COMMIT.

    Utilização exclusiva do futuro orquestrador, não de rota pública.
    Não envia, consulta, assina, cobra, cria autorização ou consome reserva.
    """
    try:
        with _transacao_duravel(conn, empresa=empresa, autor=autor) as env:
            dados = _preparar_claim(env, canal, referencia, operacao=operacao)
        return dados
    except (LockNotAvailable, UniqueViolation) as exc:
        raise ValueError("Tentativa concorrente ou já registrada; revise antes de continuar.") from exc


def registrar_desconhecido(conn, *, empresa, autor, canal, referencia, tentativa_id):
    """Marca incerteza somente de claim de autorização já registrado.

    Não aceita retorno, protocolo ou chave; não libera nem remete novamente.
    """
    with _transacao_duravel(conn, empresa=empresa, autor=autor) as env:
        uso = _uso(env, canal, referencia)
        args = (env.company_id, uso["id"])
        if not env.conn.execute("SELECT 1 FROM estoque_brinde_tentativa WHERE company_id=%s AND uso_id=%s "
                                "AND operacao='autorizacao' AND id=%s", (*args, tentativa_id)).fetchone():
            raise ValueError("Tentativa de autorização não localizada.")
        env.conn.execute("INSERT INTO estoque_brinde_intencao_evento(company_id,uso_id,acao,autor_id) "
                         "VALUES(%s,%s,'retorno_desconhecido',%s) ON CONFLICT DO NOTHING", (*args, autor))
        resultado = {"estado": "retorno_desconhecido", "permite_consumir": False}
    return resultado
