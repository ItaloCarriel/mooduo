"""Identidade imutável anterior à futura transmissão de brinde.

Função pura, sem chave privada, alocação de número ou acesso ao autorizador.
O certificado esperado deve vir do contexto fiscal protegido da empresa,
nunca do navegador. A correspondência prova identidade dos bytes, não
validade ICP-Brasil ou autorização de emissão.
"""
from __future__ import annotations

import base64
import hashlib
import re
from datetime import datetime

from cryptography import x509

from mooduo.addons.mooduo_entrada import promocoes_brinde_conciliacao as C


def identidade(uso, xml_assinado: bytes, *, certificado_der: bytes, ambiente, emitente,
               destinatario, destino, agora):
    """Produz os metadados de uma intenção, não transmite nem persiste."""
    from mooduo.addons.mooduo_fiscal_br.emissor.nfe import builder, validator
    from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import assinatura
    from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroFiscal

    if uso["estado"] != "reservado" or ambiente not in (1, 2) or not isinstance(xml_assinado, bytes):
        raise ValueError("Intenção exige reserva ativa, ambiente e bytes assinados.")
    pontos = {b.get("ponto") for b in uso["snapshot"]["brindes"]}
    if len(pontos) != 1 or not next(iter(pontos)):
        raise ValueError("Depósito reservado não identificado.")
    raiz = C._xml(xml_assinado, "NFe")
    inf = C._um(raiz, "infNFe")
    ide = C._um(inf, "ide")
    chave = (inf.get("Id") or "")[3:]
    if (inf.get("Id") != "NFe" + chave or not re.fullmatch(r"[0-9]{44}", chave)
            or C._texto(ide, "tpAmb") != str(ambiente) or C._texto(ide, "mod") != "55"
            or C._texto(ide, "tpEmis") != "1"):
        raise ValueError("Identidade, modelo ou ambiente fiscal divergente.")
    emissao = datetime.fromisoformat(C._texto(ide, "dhEmi"))
    serie, numero, cnf = (int(C._texto(ide, k)) for k in ("serie", "nNF", "cNF"))
    if (emissao.utcoffset() is None or agora.utcoffset() is None
            or not uso["reservado_em"].replace(microsecond=0) <= emissao <= agora
            or (serie, numero, cnf) == (999, 1, 12345678)
            or builder.chave_acesso(emitente.endereco.uf, emissao, emitente.cnpj, 55, serie, numero, 1, cnf) != chave):
        raise ValueError("Data, numeração ou chave inválida ou de prévia.")
    sig = raiz.findall(C.DS + "Signature")
    refs = sig[0].findall(f"{C.DS}SignedInfo/{C.DS}Reference") if len(sig) == 1 else []
    certs = sig[0].findall(f"{C.DS}KeyInfo/{C.DS}X509Data/{C.DS}X509Certificate") if len(sig) == 1 else []
    if len(refs) != 1 or refs[0].get("URI") != "#NFe" + chave or len(certs) != 1:
        raise ValueError("Assinatura ou referência fiscal não exclusiva.")
    try:
        cert_embutido = base64.b64decode("".join((certs[0].text or "").split()), validate=True)
        certificado = x509.load_der_x509_certificate(certificado_der)
    except (ValueError, TypeError) as exc:
        raise ValueError("Certificado fiscal ilegível.") from exc
    try:
        pacote = validator.validar_nfe(raiz, em=agora)
    except ErroFiscal as exc:
        raise ValueError("XML assinado não passou na validação fiscal local.") from exc
    _, algoritmo_sig, algoritmo_digest = assinatura.ALGORITMOS[pacote.algoritmo_assinatura]
    if (cert_embutido != certificado_der
            or sig[0].find(f"{C.DS}SignedInfo/{C.DS}SignatureMethod").get("Algorithm") != algoritmo_sig
            or refs[0].find(C.DS + "DigestMethod").get("Algorithm") != algoritmo_digest
            or assinatura.verificar(raiz, certificado=certificado)):
        raise ValueError("Assinatura não corresponde ao certificado esperado ou pacote vigente.")
    C._conferir_conteudo(uso, inf, ide, chave, ambiente=ambiente, emitente=emitente,
                         destinatario=destinatario, destino=destino, emissao=emissao)
    return {
        "company_id": str(uso["company_id"]), "uso_id": str(uso["id"]), "ponto_id": next(iter(pontos)),
        "ambiente": ambiente, "emitente_cnpj": emitente.cnpj, "serie": serie, "numero": numero,
        "chave": chave, "emissao": emissao, "pacote_xsd": pacote.id, "snapshot_sha256": C._vinculo(uso),
        "xml_sha256": hashlib.sha256(xml_assinado).hexdigest(),
        "certificado_sha256": hashlib.sha256(certificado_der).hexdigest(),
    }


def _certificado_objeto(env, cnpj, agora):
    """Certificado A1 interno do cofre DFe, sob travas, sem cliente HTTP."""

    from mooduo.addons.mooduo_dfe import servico as DFE
    from mooduo.addons.mooduo_core.documentos import cnpj_valido

    # Trava cada empresa da cadeia antes da leitura do .pfx. A configuração
    # herdada não pode ser trocada enquanto a identidade é registrada.
    cid, vistos = env.company_id, set()
    while cid:
        if cid in vistos:
            raise ValueError("Herança de certificado fiscal inconsistente.")
        vistos.add(cid)
        row = env.conn.execute("SELECT parent_id FROM core_company WHERE id=%s FOR SHARE NOWAIT",
                               (cid,)).fetchone()
        if not row:
            raise ValueError("Empresa do certificado indisponível.")
        cid = row[0]
    cert = DFE.carregar_certificado(env)
    x509_cert = cert.certificado_x509
    if (not cnpj_valido(cert.cnpj) or cert.cnpj[:8] != cnpj[:8]
            or not x509_cert.not_valid_before_utc <= agora < x509_cert.not_valid_after_utc):
        raise ValueError("Certificado sem CNPJ compatível ou fora da validade.")
    return cert


def _certificado_configurado(env, cnpj, agora):
    """Exporta somente o certificado público da configuração protegida."""
    from cryptography.hazmat.primitives import serialization

    return _certificado_objeto(env, cnpj, agora).certificado_x509.public_bytes(serialization.Encoding.DER)


def _contexto_identidade(env, documento):
    """Contexto fiscal protegido da empresa; o chamador mantém as travas."""
    from mooduo import clock
    from mooduo.addons.mooduo_core.documentos import so_digitos
    from mooduo.addons.mooduo_entrada import promocoes_brinde_nfe as N
    from mooduo.addons.mooduo_entrada import promocoes_brindes as P
    from mooduo.addons.mooduo_fiscal_br import servico as S
    from mooduo.addons.mooduo_fiscal_br.emissor.nfe import builder as B

    emitente = N._emitente(env)
    S.exigir_habilitado(env, "nfe")
    ambiente = S.ambiente_configurado(env)
    if ambiente != 2:
        raise ValueError("Preparação de brinde disponível somente em homologação.")
    agora = clock.now()
    cert_der = _certificado_configurado(env, emitente.cnpj, agora)
    destino, r = P._dados_destino_fiscal(env, documento)
    end = B.Endereco(r["logradouro"], r["numero"], r["bairro"], r["municipio_ibge"],
                     r["cidade"], r["estado"], so_digitos(r["cep"]))
    dest = B.Destinatario(r["cpf_cnpj"], r["nome"], end, ind_ie=destino["ind_ie"],
                         ie=so_digitos(r["inscricao_estadual"]) if destino["ind_ie"] == 1 else "")
    return dict(certificado_der=cert_der, ambiente=ambiente, emitente=emitente,
                destinatario=dest, destino=destino, agora=agora.astimezone(clock.fuso(env)))


def persistir_preparacao(env, canal, referencia, *, documento, xml_assinado: bytes):
    """Guarda intenção e bytes numa única transação do chamador.

    Exclusivamente interno: não recebe parâmetros de certificado/ambiente
    do cliente, não gera XML, assina, aloca número, grava fiscal_emitido,
    registra envio ou chama rede. Neste recorte só aceita homologação.
    O chamador futuro terá de COMMITAR antes de qualquer envio e reconciliar
    resultado desconhecido. O retorno contém somente a identidade.
    """
    from psycopg.errors import LockNotAvailable, UniqueViolation

    from mooduo.addons.mooduo_catalogo import promocoes_uso as U
    from mooduo.addons.mooduo_core.models import is_admin
    from mooduo.addons.mooduo_entrada import promocoes_brinde_montagem as M
    from mooduo.addons.mooduo_entrada import promocoes_brindes as P
    from mooduo.orm import AccessError

    U._empresa(env, canal)  # empresa ativa e transação pré-existente
    if not env.user_id or not is_admin(env):
        raise AccessError("Administrador identificado obrigatório para preparar a remessa.")
    try:
        with env.conn.transaction():
            uso = P.revalidar_reserva_fiscal(env, canal, referencia, documento=documento)
            if not env.conn.execute("SELECT to_regclass('fiscal_emitido')").fetchone()[0]:
                raise ValueError("Emissor fiscal não instalado.")
            contexto = _contexto_identidade(env, documento)
            ambiente = contexto["ambiente"]
            dados = identidade(uso, xml_assinado, **contexto)
            # A preparação somente pode assinar a identidade numérica já
            # reservada na sequência comum, nunca um número escolhido pelo cliente.
            if not env.conn.execute(
                "SELECT 1 FROM fiscal_brinde_numero WHERE company_id=%s AND uso_id=%s AND serie=%s "
                "AND numero=%s AND ambiente=%s AND snapshot_sha256=%s AND emitente_cnpj=%s",
                (env.company_id, uso["id"], dados["serie"], dados["numero"], ambiente,
                 dados["snapshot_sha256"], dados["emitente_cnpj"])
            ).fetchone():
                raise ValueError("XML não corresponde à reserva de numeração fiscal.")
            # Assinar somente a montagem congelada, incluindo hora, cNF e
            # conteúdo completo. A assinatura não altera a árvore infNFe.
            raiz = C._xml(xml_assinado, "NFe")
            if not env.conn.execute(
                "SELECT 1 FROM fiscal_brinde_semente WHERE company_id=%s AND uso_id=%s "
                "AND chave=%s AND emissao=%s AND conteudo_sha256=%s AND certificado_sha256=%s",
                (env.company_id, uso["id"], dados["chave"], dados["emissao"],
                 M.hash_conteudo(raiz), dados["certificado_sha256"])
            ).fetchone():
                raise ValueError("XML não corresponde à montagem fiscal congelada.")
            cols = tuple(dados)
            anterior = U._rows(env, "SELECT " + ",".join("i." + k for k in cols) +
                                ",x.xml_assinado FROM estoque_brinde_intencao_emissao i "
                                "LEFT JOIN estoque_brinde_xml_preparado x ON (x.company_id,x.uso_id)=(i.company_id,i.uso_id) "
                                "WHERE i.company_id=%s AND i.uso_id=%s", (env.company_id, uso["id"]))
            if anterior:
                atual = anterior[0]
                if (atual["xml_assinado"] is None or bytes(atual["xml_assinado"]) != xml_assinado
                        or any(str(atual[k]) != str(dados[k]) if k in ("company_id", "uso_id", "ponto_id")
                               else atual[k] != dados[k] for k in cols)):
                    raise ValueError("Já existe outra intenção de emissão; concilie antes de continuar.")
                # Uma repetição exata não representa autorização de reenvio.
                return dados
            if env.conn.execute(
                "SELECT 1 FROM fiscal_emitido WHERE company_id=%s AND documento='nfe' "
                "AND (chave=%s OR (origem_modelo=%s AND origem_id=%s) "
                "OR (ambiente=%s AND serie=%s AND numero=%s)) FOR SHARE NOWAIT",
                (env.company_id, dados["chave"], C._ORIGEM, uso["id"],
                 ambiente, dados["serie"], dados["numero"])
            ).fetchone():
                raise ValueError("Já existe documento fiscal para esta origem ou numeração; concilie primeiro.")
            env.conn.execute("INSERT INTO estoque_brinde_intencao_emissao(" + ",".join(cols) + ",autor_id) VALUES(" +
                             ",".join(["%s"] * (len(cols) + 1)) + ")", (*dados.values(), env.user_id))
            env.conn.execute("INSERT INTO estoque_brinde_xml_preparado(company_id,uso_id,xml_sha256,xml_assinado,autor_id) "
                             "VALUES(%s,%s,%s,%s,%s)",
                             (env.company_id, uso["id"], dados["xml_sha256"], xml_assinado, env.user_id))
            return dados
    except LockNotAvailable as exc:
        raise ValueError("Contexto fiscal em atualização. Revise antes de preparar novamente.") from exc
    except UniqueViolation as exc:
        raise ValueError("Outra intenção usa esta numeração fiscal. Concilie antes de continuar.") from exc
