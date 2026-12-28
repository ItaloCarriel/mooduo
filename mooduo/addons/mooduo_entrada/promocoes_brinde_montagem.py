"""Montagem interna de XML de brinde, anterior à assinatura e sem rede.

O serviço congela a identidade e conteúdo antes de devolver uma árvore sem
assinatura. Não há rota, worker, assinatura ou emissão neste recorte.
"""
from __future__ import annotations

import hashlib
import json
import secrets
from datetime import timedelta, timezone

from psycopg.errors import CheckViolation, LockNotAvailable, UniqueViolation

from mooduo import clock
from mooduo.addons.mooduo_catalogo import promocoes_uso as U
from mooduo.addons.mooduo_core.documentos import so_digitos
from mooduo.addons.mooduo_entrada import promocoes_brinde_conciliacao as C
from mooduo.addons.mooduo_entrada import promocoes_brinde_intencao as I
from mooduo.addons.mooduo_entrada import promocoes_brinde_nfe as N
from mooduo.addons.mooduo_entrada import promocoes_brinde_numero as Q
from mooduo.addons.mooduo_entrada import promocoes_brindes as P


def hash_conteudo(raiz):
    """Identidade de infNFe independente da assinatura e dos prefixos XML."""
    arvore = C._arvore(C._um(raiz, "infNFe"))
    return hashlib.sha256(json.dumps(arvore, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def preparar_xml(env, canal, referencia, *, documento):
    """Congela uma única montagem; o chamador ainda deve confirmar a transação.

    Nenhum parâmetro de data, número, cNF, emitente ou certificado vem do
    cliente. Repetição monta a mesma árvore ou bloqueia por divergência.
    """
    from mooduo.addons.mooduo_fiscal_br.emissor.nfe import builder as B

    U._empresa(env, canal)  # exige transação prévia, sem COMMIT implícito
    try:
        with env.conn.transaction():
            reserva = Q.reservar_numero(env, canal, referencia, documento=documento)
            uso = P.revalidar_reserva_fiscal(env, canal, referencia, documento=documento)
            emit = N._emitente(env)
            agora = clock.now()
            cert_hash = hashlib.sha256(I._certificado_configurado(env, emit.cnpj, agora)).hexdigest()
            destino, r = P._dados_destino_fiscal(env, documento)
            end = B.Endereco(r["logradouro"], r["numero"], r["bairro"], r["municipio_ibge"],
                             r["cidade"], r["estado"], so_digitos(r["cep"]))
            dest = B.Destinatario(r["cpf_cnpj"], r["nome"], end, ind_ie=destino["ind_ie"],
                                  ie=so_digitos(r["inscricao_estadual"]) if destino["ind_ie"] == 1 else "")
            sementes = U._rows(env, "SELECT emissao,fuso_minutos,cnf,chave,conteudo_sha256,certificado_sha256 "
                                "FROM fiscal_brinde_semente WHERE company_id=%s AND uso_id=%s",
                                (env.company_id, uso["id"]))
            anterior = sementes[0] if sementes else None
            if anterior:
                emissao = anterior["emissao"].astimezone(timezone(timedelta(minutes=anterior["fuso_minutos"])))
                cnf = anterior["cnf"]
            else:
                emissao = agora.astimezone(clock.fuso(env)).replace(microsecond=0)
                cnf = secrets.randbelow(99999999) + 1
                while cnf == 12345678:
                    cnf = secrets.randbelow(99999999) + 1
            if emissao > agora or emissao < uso["reservado_em"].replace(microsecond=0):
                raise ValueError("Data de montagem incompatível com a reserva.")
            xml, chave = N._montar(uso["snapshot"]["brindes"], empresa=str(env.company_id),
                                    emitente=emit, destinatario=dest, destino=destino, emissao=emissao,
                                    identidade_reservada=(reserva["serie"], reserva["numero"], cnf,
                                                          C._informacao(uso)))
            conteudo = hash_conteudo(xml)
            if anterior:
                if (chave, conteudo, cert_hash) != (anterior["chave"], anterior["conteudo_sha256"],
                                                    anterior["certificado_sha256"]):
                    raise ValueError("Montagem fiscal congelada diverge; concilie antes de continuar.")
            else:
                env.conn.execute("INSERT INTO fiscal_brinde_semente(company_id,uso_id,emissao,fuso_minutos,cnf,"
                                 "chave,conteudo_sha256,certificado_sha256,autor_id) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                                 (env.company_id, uso["id"], emissao, int(emissao.utcoffset().total_seconds() // 60),
                                  cnf, chave, conteudo, cert_hash, env.user_id))
            return xml, chave
    except (LockNotAvailable, UniqueViolation, CheckViolation) as exc:
        raise ValueError("Montagem fiscal concorrente ou inválida; concilie antes de continuar.") from exc
