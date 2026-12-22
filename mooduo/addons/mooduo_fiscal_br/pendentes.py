"""Notas pendentes de transmissão (NF-e e NFC-e): listar, transmitir e agendar.

Pendentes são os documentos emitidos que ainda não têm autorização:

* ``contingencia`` — NFC-e offline (tpEmis 9) na fila (``fiscal.fila_nfce``), esperando a SEFAZ voltar;
* ``assinada`` / ``retorno_desconhecido`` — o XML foi assinado (e talvez enviado), mas o retorno não chegou;
* ``rejeitada`` — a SEFAZ recusou (erro). O XML rejeitado **não** é reenviado como está: corrigir o cadastro e
  emitir de novo pela origem reutiliza o número; reenviar o XML velho autorizaria o dado errado. Para essas, a
  transmissão só **consulta a chave** (adota o protocolo se a nota tiver sido autorizada por fora).

Transmitir nunca duplica: antes de cada envio a chave é consultada na SEFAZ
(``transmitter.adotar_da_consulta``; a fila da contingência já faz isso em ``fila.processar``), o documento é
único por (empresa, documento, chave) e uma trava consultiva por empresa impede duas passagens ao mesmo tempo
(manual × automática). Falha de rede ou SEFAZ paralisada (108/109) para a passagem; as demais notas ficam
pendentes com o motivo registrado em ``fiscal.tentativa`` e na própria nota.

A transmissão automática usa o modo cron/automações do sistema (Studio): uma ação do servidor do tipo
``fiscal_pendentes`` (semeada por :func:`garantir_automacao`) e uma **ação programada por empresa**
(``studio_cron``), configurável na tela Fiscal › Notas pendentes. O resultado de cada execução fica no
``last_run``/``last_status``/``last_error`` da ação programada, na auditoria do Studio e nas tentativas fiscais.
"""

from __future__ import annotations

import datetime as dt
import logging
import uuid

from mooduo import clock
from mooduo.orm import Filter

from .emissor.nfe import transmitter as nfe_transmitter
from .emissor.nucleo.erros import ErroFiscal, ErroRejeicao, ErroSchema, ErroTransporte
from .emissor.nucleo.matriz import momento_transmissao

log = logging.getLogger("mooduo.fiscal.pendentes")

SITUACOES_PENDENTES = ("contingencia", "assinada", "retorno_desconhecido", "rejeitada")
DOCUMENTOS = ("nfe", "nfce")
LIMITE_POR_PASSAGEM = 30

# Automação (Studio): módulo, ação e nome da ação programada semeados/configurados por aqui.
MODULO_AUTOMACAO = "mooduo_x_fiscal_pendentes"
ACAO_AUTOMACAO = "Transmitir notas fiscais pendentes"
TIPO_ACAO = "fiscal_pendentes"

_CLASSIFICACAO = {
    "contingencia": ("contingencia", "Contingência (fila)"),
    "assinada": ("fila", "Assinada, aguardando transmissão"),
    "retorno_desconhecido": ("erro", "Retorno desconhecido"),
    "rejeitada": ("erro", "Rejeitada (erro)"),
}


def _dominio(ids=None):
    nos = [Filter.in_("documento", list(DOCUMENTOS)), Filter.in_("situacao", list(SITUACOES_PENDENTES))]
    if ids:
        nos.append(Filter.in_("id", [uuid.UUID(str(i)) for i in ids]))
    return Filter.and_(*nos)


def _fila_por_chave(env) -> dict:
    if "fiscal.fila_nfce" not in env:
        return {}
    itens = env["fiscal.fila_nfce"].search(
        Filter.in_("estado", ["contingencia", "transmitindo", "rejeitada", "ocorrencia"]), limit=1000)
    return {i.chave: dict(i._records[0]) for i in itens}


def listar(env, *, limite: int = 200) -> list[dict]:
    """As pendentes da empresa ativa, da mais antiga para a mais nova, com o estado da fila quando houver."""
    if "fiscal.emitido" not in env:
        return []
    fila = _fila_por_chave(env)
    out = []
    for rec in env["fiscal.emitido"].search(_dominio(), order="criado_em, serie, numero", limit=limite):
        d = dict(rec._records[0])
        item = fila.get(d["chave"]) if d["documento"] == "nfce" else None
        classe, rotulo = _CLASSIFICACAO[d["situacao"]]
        if item and item["estado"] == "ocorrencia":
            classe, rotulo = "erro", "Parada na fila (ocorrência)"
        transmissivel = bool(d.get("xml_assinado")) and d["situacao"] != "rejeitada" and not (
            item and item["estado"] == "ocorrencia")
        if d["situacao"] == "rejeitada":
            acao = "Consultar na SEFAZ"
            porque = ("Rejeitada: corrija o cadastro apontado e emita de novo pela origem (o número é o mesmo). "
                      "Aqui só consultamos a chave, sem reenviar o XML rejeitado.")
        elif item and item["estado"] == "ocorrencia":
            acao, porque = "Consultar na SEFAZ", (item.get("ultimo_erro") or "Parada na fila: confira com o Fiscal.")
        elif not d.get("xml_assinado"):
            acao, porque = "—", "Sem XML assinado: emita de novo pela origem."
        else:
            acao, porque = "Transmitir agora", ""
        out.append({
            "id": d["id"], "documento": d["documento"], "serie": d.get("serie"), "numero": d.get("numero"),
            "chave": d["chave"], "situacao": d["situacao"], "classe": classe, "rotulo": rotulo,
            "ambiente": d.get("ambiente"), "tp_emis": d.get("tp_emis"), "cstat": d.get("cstat"),
            "motivo": (item or {}).get("ultimo_erro") or d.get("motivo") or "",
            "desde": (item or {}).get("dh_emi") or d.get("criado_em"),
            "tentativas": (item or {}).get("tentativas") or 0,
            "proxima_tentativa_em": (item or {}).get("proxima_tentativa_em"),
            "fila_estado": (item or {}).get("estado"),
            "origem_modelo": d.get("origem_modelo"), "origem_id": d.get("origem_id"),
            "transmissivel": transmissivel, "acao": acao, "porque": porque,
        })
    return out


def resumo(env) -> dict:
    """Contadores para a tela e para o resultado da automação."""
    linhas = listar(env, limite=1000)
    return {"total": len(linhas),
            "contingencia": sum(1 for x in linhas if x["classe"] == "contingencia"),
            "fila": sum(1 for x in linhas if x["classe"] == "fila"),
            "erro": sum(1 for x in linhas if x["classe"] == "erro"),
            "transmissiveis": sum(1 for x in linhas if x["transmissivel"])}


def _rotulo_doc(d: dict) -> str:
    nome = "NFC-e" if d["documento"] == "nfce" else "NF-e"
    return f"{nome} {d.get('serie') or '—'}/{d.get('numero') or '—'}"


def transmitir(env, ids=None, *, permitir_producao: bool | None = None, origem: str = "manual",
               agora: dt.datetime | None = None) -> dict:
    """Uma passagem de transmissão das pendentes da empresa ativa.

    ``ids`` limita às notas escolhidas (tela); sem ``ids``, todas as transmissíveis (até
    :data:`LIMITE_POR_PASSAGEM` por documento, além da fila de contingência). Manual força a fila da
    contingência (ignora a espera crescente); a automática respeita a espera. Devolve o resultado completo
    (contadores + detalhe por nota) para a tela, o toast e o registro da ação programada. Não levanta por
    erro de uma nota: cada desfecho vira um detalhe."""
    from . import fila, servico

    agora = agora or clock.now()
    resultado = {"origem": origem, "tentadas": 0, "autorizadas": 0, "denegadas": 0, "rejeitadas": 0,
                 "consultadas": 0, "paradas": 0, "sem_conexao": False, "ocupada": False, "detalhes": []}
    if "fiscal.emitido" not in env:
        resultado["detalhes"].append("Módulo fiscal não instalado nesta empresa.")
        return resultado
    got = env.conn.execute("SELECT pg_try_advisory_xact_lock(hashtext(%s))",
                           ("fiscal.pendentes:" + str(env.company_id),)).fetchone()[0]
    if not got:
        resultado["ocupada"] = True
        resultado["detalhes"].append("Outra transmissão já está rodando nesta empresa; nada foi enviado de novo.")
        return resultado
    if permitir_producao is None:
        permitir_producao = servico.ambiente_configurado(env) == 1
    em = momento_transmissao(env)
    escolhidas = {str(i) for i in ids} if ids else None

    # 1) NFC-e em contingência: a fila existente (consulta a chave antes de enviar, adota protocolo, para na
    #    falha de rede). Só entra quando nenhuma nota específica foi escolhida ou alguma escolhida está na fila.
    pendentes = listar(env, limite=1000)
    na_fila = [p for p in pendentes if p["documento"] == "nfce" and p["situacao"] == "contingencia"
               and (escolhidas is None or str(p["id"]) in escolhidas)]
    if na_fila:
        if not servico.habilitado(env, "nfce"):
            resultado["paradas"] += len(na_fila)
            resultado["detalhes"].append(
                f"{len(na_fila)} NFC-e em contingência não transmitidas: a empresa não está habilitada para "
                "emitir NFC-e (Configurações › Empresas › aba Fiscal).")
        else:
            antes = {p["chave"]: p for p in na_fila}
            try:
                feitos = fila.processar(env, permitir_producao=permitir_producao, em=em, agora=agora,
                                        forcar=origem == "manual")
            except Exception as exc:  # noqa: BLE001 — certificado/configuração: registra e segue para as demais
                feitos = []
                resultado["paradas"] += len(na_fila)
                resultado["detalhes"].append(f"Fila de contingência não transmitida: {exc}")
            for r in feitos:
                resultado["tentadas"] += 1
                chave = "autorizadas" if r.situacao == "autorizada" else "denegadas"
                resultado[chave] += 1
                p = antes.get(r.chave) or {"documento": "nfce", "serie": None, "numero": None}
                resultado["detalhes"].append(f"{_rotulo_doc(p)} {r.situacao} (protocolo {r.protocolo or '—'}).")
            depois = {p["chave"]: p for p in listar(env, limite=1000)}
            for chave_nota, p in antes.items():
                atual = depois.get(chave_nota)
                if atual and atual["situacao"] == "contingencia":
                    if atual.get("motivo") and "Sem conexão" in atual["motivo"]:
                        resultado["sem_conexao"] = True
                    resultado["detalhes"].append(
                        f"{_rotulo_doc(p)} continua em contingência"
                        + (f": {atual['motivo']}" if atual.get("motivo") else "."))
                elif atual and atual["situacao"] == "rejeitada":
                    resultado["tentadas"] += 1
                    resultado["rejeitadas"] += 1
                    resultado["detalhes"].append(
                        f"{_rotulo_doc(p)} rejeitada na transmissão da contingência: {atual.get('motivo') or ''}")

    # 2) NF-e e NFC-e assinadas/sem retorno (e a consulta das rejeitadas/paradas): consulta a chave e, se a
    #    SEFAZ não tiver a nota, envia o mesmo XML assinado. Mesmo número, mesma chave: sem duplicar.
    alvos = [p for p in pendentes if not (p["documento"] == "nfce" and p["situacao"] == "contingencia")
             and (escolhidas is None or str(p["id"]) in escolhidas)][:LIMITE_POR_PASSAGEM]
    contextos: dict[str, object] = {}
    for p in alvos:
        if resultado["sem_conexao"]:
            resultado["detalhes"].append(f"{_rotulo_doc(p)} não tentada: sem conexão com a SEFAZ nesta passagem.")
            continue
        doc = env["fiscal.emitido"].browse([p["id"]])
        if not doc or doc.situacao not in SITUACOES_PENDENTES:
            continue
        if not doc.xml_assinado:
            resultado["paradas"] += 1
            resultado["detalhes"].append(f"{_rotulo_doc(p)} sem XML assinado: emita de novo pela origem.")
            continue
        documento = p["documento"]
        if documento not in contextos:
            try:
                contextos[documento] = servico.contexto_emissao(env, documento)
            except Exception as exc:  # noqa: BLE001 — não habilitada/sem certificado: uma vez por documento
                contextos[documento] = exc
        ctx = contextos[documento]
        if isinstance(ctx, Exception):
            resultado["paradas"] += 1
            resultado["detalhes"].append(f"{_rotulo_doc(p)} não transmitida: {ctx}")
            continue
        from .repositorio import RepositorioBanco

        repo = RepositorioBanco(env, documento)
        soap = servico.ClienteSoap(ctx.sessao)
        modelo = 65 if documento == "nfce" else 55
        ambiente = int(doc.ambiente or 2)
        so_consulta = not p["transmissivel"]
        resultado["tentadas"] += 1
        try:
            r = nfe_transmitter.adotar_da_consulta(doc.xml_assinado, soap, repo, uf=env.company.uf,
                                                   ambiente=ambiente, modelo=modelo, em=em)
            if r is None and so_consulta:
                resultado["consultadas"] += 1
                repo.registrar_tentativa(doc.chave, "pendentes", cstat=doc.cstat,
                                         motivo=(f"Consulta ({origem}): a SEFAZ não tem a nota; "
                                                 + (p["porque"] or "não reenviada."))[:255], http=0)
                resultado["detalhes"].append(
                    f"{_rotulo_doc(p)} consultada: a SEFAZ não tem a nota. {p['porque']}")
                continue
            if r is None:
                r = nfe_transmitter.autorizar_xml(
                    doc.xml_assinado, soap, repo, uf=env.company.uf, ambiente=ambiente, modelo=modelo,
                    permitir_producao=permitir_producao or ambiente != 1, em=em)
        except ErroTransporte as exc:
            resultado["sem_conexao"] = True
            servico._abrir_janela(env.company_id)
            if doc.situacao == "assinada":
                doc.write({"situacao": "retorno_desconhecido",
                           "motivo": f"Transmissão interrompida ({origem}): sem conexão com a SEFAZ ({exc}). "
                                     "Será consultada antes de qualquer reenvio."[:255]})
            repo.registrar_tentativa(doc.chave, "pendentes",
                                     motivo=f"Sem conexão com a SEFAZ ({origem}): {exc}"[:255], http=0)
            resultado["detalhes"].append(f"{_rotulo_doc(p)} não transmitida: sem conexão com a SEFAZ ({exc}).")
            continue
        except ErroRejeicao as exc:
            cstat = int(getattr(exc, "cstat", 0) or 0)
            if cstat in fila.SERVICO_PARALISADO:
                resultado["sem_conexao"] = True
                servico._abrir_janela(env.company_id)
                resultado["detalhes"].append(
                    f"{_rotulo_doc(p)} não transmitida: SEFAZ paralisada ({cstat}). Fica pendente.")
            elif cstat in nfe_transmitter.CANCELADA_NA_SEFAZ:
                resultado["consultadas"] += 1
                resultado["detalhes"].append(
                    f"{_rotulo_doc(p)} está cancelada na SEFAZ ({cstat}): confira com o Fiscal, nada foi reenviado.")
            else:
                resultado["rejeitadas"] += 1
                resultado["detalhes"].append(
                    f"{_rotulo_doc(p)} rejeitada ({cstat}): {getattr(exc, 'motivo', None) or exc}")
            continue
        except ErroSchema as exc:
            resultado["paradas"] += 1
            resultado["detalhes"].append(f"{_rotulo_doc(p)} continua pendente: {exc}")
            continue
        except ErroFiscal as exc:
            resultado["paradas"] += 1
            resultado["detalhes"].append(f"{_rotulo_doc(p)} não transmitida: {exc}")
            continue
        servico._fechar_janela(env.company_id)
        chave_contador = "autorizadas" if r.situacao == "autorizada" else "denegadas"
        resultado[chave_contador] += 1
        adotada = " (protocolo adotado da consulta, sem reenvio)" if getattr(r, "adotado_da_consulta", False) else ""
        resultado["detalhes"].append(f"{_rotulo_doc(p)} {r.situacao} (protocolo {r.protocolo or '—'}){adotada}.")

    if not resultado["detalhes"]:
        resultado["detalhes"].append("Nenhuma nota pendente para transmitir.")
    resultado["mensagem"] = _mensagem(resultado)
    log.info("pendentes (%s) empresa %s: %s", origem, env.company_id, resultado["mensagem"])
    return resultado


def _mensagem(r: dict) -> str:
    partes = []
    if r["autorizadas"]:
        partes.append(f"{r['autorizadas']} autorizada(s)")
    if r["denegadas"]:
        partes.append(f"{r['denegadas']} denegada(s)")
    if r["rejeitadas"]:
        partes.append(f"{r['rejeitadas']} rejeitada(s)")
    if r["consultadas"]:
        partes.append(f"{r['consultadas']} consultada(s)")
    if r["paradas"]:
        partes.append(f"{r['paradas']} parada(s)")
    if r["sem_conexao"]:
        partes.append("sem conexão com a SEFAZ")
    if r["ocupada"]:
        return "Outra transmissão já está rodando nesta empresa."
    return "Transmissão das pendentes: " + (", ".join(partes) if partes else "nada a transmitir") + "."


# --------------------------------------------------------------------------- automação (cron do Studio)
def garantir_automacao(conn) -> None:
    """Semeia o módulo e a ação do servidor da transmissão automática (sem ligar nenhuma empresa).

    Chamado na subida do servidor, como as outras regras semeadas. A ação programada por empresa é criada
    quando a empresa liga a transmissão automática na tela Fiscal › Notas pendentes."""
    from mooduo.orm.registry import registry

    if "fiscal.emitido" not in registry:
        return
    from mooduo.addons.mooduo_studio.models import installed_set

    if "mooduo_studio" not in installed_set(conn) or "mooduo_fiscal_br" not in installed_set(conn):
        return
    from mooduo.db import env_transaction

    ids = [r[0] for r in conn.execute("SELECT id FROM core_company").fetchall()]
    with env_transaction(conn, user_id=None, company_id=ids[0] if ids else None, company_ids=ids) as env:
        _sincronizar_acao(env)
    log.info("ação de transmissão das pendentes conferida")


def _sincronizar_acao(env):
    """Cria (ou devolve) a ação do servidor semeada. Devolve o id dela."""
    from mooduo.addons.mooduo_studio import actions as A
    from mooduo.addons.mooduo_studio.models import create_module

    conn = env.conn
    if not conn.execute("SELECT 1 FROM studio_module WHERE name=%s", (MODULO_AUTOMACAO,)).fetchone():
        create_module(
            env, name=MODULO_AUTOMACAO, display_name="Notas fiscais pendentes",
            summary="Transmite sozinho as NF-e/NFC-e pendentes (contingência, fila e retorno desconhecido), "
                    "consultando a chave antes de cada envio para não duplicar.",
            icon="fiscal", depends=["mooduo_fiscal_br"])
        conn.execute("UPDATE studio_module SET application = false WHERE name=%s", (MODULO_AUTOMACAO,))
    dominio = [["documento", "in", list(DOCUMENTOS)], ["situacao", "in", list(SITUACOES_PENDENTES)]]
    linha = conn.execute("SELECT id, kind, model, active FROM studio_action WHERE module=%s AND name=%s",
                         (MODULO_AUTOMACAO, ACAO_AUTOMACAO)).fetchone()
    if linha is None:
        return A.save_action(env, module=MODULO_AUTOMACAO, name=ACAO_AUTOMACAO, model="fiscal.emitido",
                             kind=TIPO_ACAO, binding=False, active=True, domain=dominio)
    if linha[1] != TIPO_ACAO or linha[2] != "fiscal.emitido" or not linha[3]:
        A.save_action(env, module=MODULO_AUTOMACAO, name=ACAO_AUTOMACAO, model="fiscal.emitido",
                      kind=TIPO_ACAO, binding=False, active=True, domain=dominio, action_id=linha[0])
    return linha[0]


def automatico(env) -> dict | None:
    """A ação programada desta empresa (configuração + última execução), ou ``None`` se nunca foi ligada."""
    try:
        linhas = env.conn.execute(
            """SELECT c.id, c.name, c.interval_number, c.interval_type, c.next_run, c.last_run, c.last_status,
                      c.last_error, c.active
               FROM studio_cron c JOIN studio_action a ON a.id = c.action_id
               WHERE c.module=%s AND a.kind=%s AND c.company_id=%s ORDER BY c.created_at LIMIT 1""",
            (MODULO_AUTOMACAO, TIPO_ACAO, env.company_id)).fetchall()
    except Exception:  # noqa: BLE001 — Studio não instalado: sem automação para mostrar
        return None
    if not linhas:
        return None
    r = linhas[0]
    return {"id": r[0], "nome": r[1], "intervalo": r[2], "unidade": r[3], "proxima": r[4], "ultima": r[5],
            "ultimo_status": r[6], "ultimo_erro": r[7], "ativo": bool(r[8])}


def configurar_automatico(env, *, ativo: bool, intervalo: int = 1, unidade: str = "horas") -> dict:
    """Liga/desliga e agenda a transmissão automática **desta empresa** (ação programada do Studio).

    Grava direto em ``studio_cron`` (a mesma tabela que o agendador executa e que a tela Técnico › Automação
    mostra), porque configurar o fiscal não exige ser desenvolvedor do Studio; a mudança fica na auditoria."""
    from mooduo.addons.mooduo_studio import automacao as AU
    from mooduo.addons.mooduo_studio.models import audit
    from mooduo.uuid7 import uuid7

    if unidade not in AU.UNITS:
        raise ErroFiscal("Escolha a unidade do intervalo (minutos, horas ou dias).")
    intervalo = int(intervalo or 0)
    if intervalo < 1:
        raise ErroFiscal("Repetir a cada: use um número maior que zero.")
    acao_id = _sincronizar_acao_sistema(env)
    atual = automatico(env)
    nome = f"Transmitir notas pendentes — {env.company.razao_social}"[:120]
    proxima = clock.now() + dt.timedelta(minutes=5) if ativo else (atual or {}).get("proxima") or clock.now()
    if atual:
        env.conn.execute(
            """UPDATE studio_cron SET name=%s, action_id=%s, interval_number=%s, interval_type=%s, next_run=%s,
                      active=%s WHERE id=%s""",
            (nome, acao_id, intervalo, unidade, proxima, bool(ativo), atual["id"]))
        cron_id = atual["id"]
    else:
        cron_id = uuid7()
        env.conn.execute(
            """INSERT INTO studio_cron (id, module, name, action_id, company_id, interval_number, interval_type,
                      next_run, active, priority) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,5)""",
            (cron_id, MODULO_AUTOMACAO, nome, acao_id, env.company_id, intervalo, unidade, proxima, bool(ativo)))
    audit(env, "transmissão automática das pendentes " + ("ligada" if ativo else "desligada"), nome,
          {"intervalo": intervalo, "unidade": unidade, "empresa": str(env.company_id)})
    AU._cache["cron"] = None
    return automatico(env)


def _sincronizar_acao_sistema(env):
    """A ação semeada, criada com o usuário de sistema (semear ação do Studio exige desenvolvedor)."""
    from mooduo.db import env_transaction

    try:
        with env_transaction(env.conn, user_id=None, company_id=env.company_id,
                             company_ids=[env.company_id]) as sistema:
            return _sincronizar_acao(sistema)
    finally:
        env.apply_db_context()       # o SET LOCAL do env de sistema não pode vazar para o env de quem chamou
