"""Admissão transacional interna de um plano de brindes.

Ainda não é chamada por PDV, vendas ou loja: sem conciliação fiscal e de
estoque, a campanha de brinde permanece indisponível. Não há pagamento,
emissão fiscal ou movimento de saída neste serviço.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from decimal import Decimal
from uuid import UUID

from psycopg.errors import CheckViolation, LockNotAvailable

from mooduo import clock
from mooduo.addons.mooduo_catalogo import promocoes_uso as U
from mooduo.addons.mooduo_catalogo.promocoes import Brinde, Contexto, Item, decimal, dinheiro, simular
from mooduo.addons.mooduo_core.documentos import cnpj_valido, cpf_valido, so_digitos
from mooduo.addons.mooduo_entrada import promocoes_brinde_fiscal as F
from mooduo.addons.mooduo_financeiro.custo import custo_medio
from mooduo.addons.mooduo_financeiro.regras_contabeis import tipo_sem_estoque
from mooduo.orm import AccessError


def _qtd(valor):
    qtd = decimal(valor)
    if qtd <= 0 or qtd >= Decimal("10000000000000") or qtd != qtd.quantize(Decimal(".001")):
        raise ValueError("Quantidade de brinde fora da precisão de estoque.")
    return U._numero(qtd)


def _plano(brindes):
    if not brindes:
        raise ValueError("Informe o plano de brindes aceito.")
    linhas = [{"campanha": str(UUID(str(b.campanha))), "regra": str(UUID(str(b.regra))),
               "item": b.item, "produto": str(UUID(str(b.produto))),
               "quantidade": _qtd(b.quantidade), "quantidade_elegivel": _qtd(b.quantidade_elegivel)}
              for b in brindes]
    chaves = [(b["regra"], b["item"]) for b in linhas]
    if any(not i for _, i in chaves) or len(set(chaves)) != len(chaves):
        raise ValueError("Identidades de brindes duplicadas ou inválidas.")
    return sorted(linhas, key=lambda b: (b["regra"], b["item"]))


def _dados_destino_fiscal(env, documento):
    """Identidade do destinatário autorizada pelo adaptador, não pelo navegador.

    A reserva conserva ID, cenário e hash do cadastro fiscal, sem duplicar
    documento pessoal/endereço na listagem comercial. Alteração exige recotar.
    Não adivinhar cidade, consumidor final ou destinatário anônimo de NFC-e.
    """
    if not isinstance(documento, dict) or type(documento.get("consumidor_final")) is not bool:
        raise ValueError("Informe o destinatário e o perfil fiscal do brinde.")
    try:
        parceiro = UUID(str(documento.get("parceiro")))
    except (ValueError, TypeError) as exc:
        raise ValueError("Destinatário fiscal do brinde obrigatório.") from exc
    rows = U._rows(env, "SELECT id,nome,cpf_cnpj,inscricao_estadual,estado,municipio_ibge,"
                   "logradouro,numero,bairro,cidade,cep FROM core_parceiro "
                   "WHERE id=%s AND (company_id IS NULL OR company_id=%s) AND ativo "
                   "AND eh_cliente AND deleted_at IS NULL FOR SHARE NOWAIT",
                   (parceiro, env.company_id))
    if not rows:
        raise AccessError("Destinatário fiscal indisponível nesta empresa.")
    r = rows[0]
    doc = so_digitos(r["cpf_cnpj"])
    final = documento["consumidor_final"]
    ie = (r["inscricao_estadual"] or "").strip().upper()
    if cpf_valido(doc):
        if not final or ie:
            raise ValueError("Perfil fiscal de pessoa física não coberto para o brinde.")
        ind_ie = 9
    elif cnpj_valido(doc):
        ind_ie = 2 if ie == "ISENTO" else 1 if ie else 9
        if ind_ie == 1 and not so_digitos(ie):
            raise ValueError("Inscrição estadual inválida.")
    else:
        raise ValueError("CPF/CNPJ válido e identificado obrigatório para a NF-e de brinde.")
    uf = (r["estado"] or "").strip().upper()
    municipio = (r["municipio_ibge"] or "").strip()
    if (uf not in F.UFS or len(municipio) != 7 or not municipio.isascii() or not municipio.isdigit()
            or len(so_digitos(r["cep"])) != 8
            or any(not str(r[c] or "").strip() for c in ("nome", "logradouro", "numero", "bairro", "cidade"))):
        raise ValueError("Endereço fiscal completo e município IBGE do destinatário obrigatórios.")
    r["id"] = str(r["id"])
    r["cpf_cnpj"], r["inscricao_estadual"], r["estado"], r["municipio_ibge"] = doc, ie, uf, municipio
    identidade = hashlib.sha256(json.dumps(r, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return {"parceiro": str(parceiro), "uf": uf, "municipio": municipio,
            "ind_ie": ind_ie, "ind_final": final, "identidade": identidade}, r


def _destino_fiscal(env, documento):
    return _dados_destino_fiscal(env, documento)[0]


def _fiscal_do_plano(env, plano, ponto, documento):
    """Prova atual do cenário EXATO, com trava fiscal até o fim da transação."""
    # Empresa/CRT/endereço não podem mudar entre a seleção e a reserva.
    if not env.company_id or env.company_id not in env.company_ids:
        raise AccessError("Empresa ativa obrigatória.")
    F._travar(env)
    if not env.conn.execute("SELECT 1 FROM core_company WHERE id=%s AND ativo FOR SHARE NOWAIT",
                            (env.company_id,)).fetchone():
        raise ValueError("Empresa inativa.")
    destino = _destino_fiscal(env, documento)
    dia = clock.hoje(env)
    aprovados = {produto: F.aprovada_vigente(
        env, produto=produto, ponto=ponto, uf_destino=destino["uf"],
        municipio_destino=destino["municipio"], ind_ie=destino["ind_ie"],
        ind_final=destino["ind_final"], dia=dia
    ) for produto in sorted({b["produto"] for b in plano})}
    return {"versao": 1, "destino": destino, "aprovacoes": aprovados}


def cotar_fiscal(env, brindes, *, ponto_id, documento):
    """Somente infraestrutura interna; não habilita campanhas nem promete estoque."""
    ponto = UUID(str(ponto_id))
    try:
        with env.conn.transaction():
            return _fiscal_do_plano(env, _plano(brindes), ponto, documento)
    except LockNotAvailable as exc:
        raise ValueError("Cadastro fiscal em atualização. Faça nova cotação.") from exc


def _prova_linha(fiscal, produto):
    return {"versao": fiscal["versao"], "destino": fiscal["destino"],
            "aprovacao": fiscal["aprovacoes"][produto]}


def _custos(env, cid, ponto, plano):
    if not env.conn.execute(
        "SELECT 1 FROM estoque_ponto WHERE company_id=%s AND id=%s AND ativo FOR SHARE NOWAIT",
        (cid, ponto),
    ).fetchone():
        raise ValueError("Ponto de estoque de brinde inválido.")
    custos = {}
    for produto in sorted({b["produto"] for b in plano}):
        # Uma ordem de travas previsível; a mesma chave do trigger protege
        # contra movimento ordinário, inclusive transferência/estorno.
        env.conn.execute("SELECT estoque_travar_reserva_brinde(%s,%s,%s)", (cid, ponto, produto))
        row = env.conn.execute(
            "SELECT 1 FROM core_produto WHERE id=%s AND (company_id IS NULL OR company_id=%s) "
            "AND ativo AND deleted_at IS NULL AND NOT controla_lote AND NOT mao_de_obra FOR SHARE NOWAIT",
            (produto, cid),
        ).fetchone()
        if not row or tipo_sem_estoque(env, UUID(produto)):
            raise ValueError("Brinde precisa ser produto físico ativo, sem controle de lote.")
        custo = decimal(custo_medio(env, UUID(produto)))
        if custo <= 0 or custo >= Decimal("10000000000") or custo != custo.quantize(Decimal(".000001")):
            raise ValueError("Brinde sem custo unitário positivo válido.")
        custos[produto] = U._numero(custo)
    return [{**b, "ponto": str(ponto), "custo_unitario": custos[b["produto"]]} for b in plano]


def _conferir_anterior(env, cid, anterior, plano, ponto, fiscal):
    # Retentativa nunca altera preço/custo nem insere outro hold. A prova
    # persistida deve continuar inteira, da mesma empresa e mesmo depósito.
    if anterior["estado"] != "reservado":
        raise ValueError("Reserva de brinde encerrada ou já em conciliação.")
    snapshot = anterior["snapshot"].get("brindes") or []
    if [{k: b.get(k) for k in plano[0]} for b in snapshot] != plano:
        raise ValueError("O plano de brinde reservado não corresponde à operação.")
    if any(b.get("fiscal") != _prova_linha(fiscal, b["produto"]) for b in snapshot):
        raise ValueError("Prova fiscal do brinde reservado ausente ou divergente.")
    rows = U._rows(env, "SELECT b.regra_id,b.item,b.produto_id,b.quantidade_brinde,b.quantidade_elegivel,"
                   "b.custo_unitario,e.ponto_id,e.quantidade FROM catalogo_promocao_brinde b "
                   "LEFT JOIN estoque_promocao_brinde e ON (e.company_id,e.uso_id,e.regra_id,e.item)="
                   "(b.company_id,b.uso_id,b.regra_id,b.item) "
                   "WHERE b.company_id=%s AND b.uso_id=%s ORDER BY b.regra_id,b.item", (cid, anterior["id"]))
    if len(rows) != len(snapshot):
        raise ValueError("Reserva física de brinde incompleta.")
    rows.sort(key=lambda r: (str(r["regra_id"]), r["item"]))
    for b, row in zip(snapshot, rows, strict=True):
        if (str(row["regra_id"]), row["item"], str(row["produto_id"]), U._numero(row["quantidade_brinde"]),
            U._numero(row["quantidade_elegivel"]), U._numero(row["custo_unitario"]),
            str(row["ponto_id"]), U._numero(row["quantidade"])) != (
            b["regra"], b["item"], b["produto"], b["quantidade"], b["quantidade_elegivel"],
            b["custo_unitario"], str(ponto), b["quantidade"]):
            raise ValueError("Reserva física de brinde incompleta ou divergente.")
    return anterior


def _reservar_plano(env, referencia: str, itens: list[Item], ctx: Contexto, *,
                    total_esperado, brindes_esperados: tuple[Brinde, ...], ponto_id, documento, fiscal_esperado):
    """Somente infraestrutura privada, sem fluxo comercial habilitado.

    O adaptador futuro deve fornecer o plano, prova fiscal aceita e documento
    comercial autorizado no servidor. Retorna a intenção e o hold
    num único savepoint; se não houver estoque, nada fica reservado.
    """
    U._identificar(referencia)
    cid = U._empresa(env, ctx.canal)
    if ctx.empresa != str(cid):
        raise AccessError("Contexto de promoção de outra empresa.")
    if not itens or not isinstance(documento, dict) or not documento:
        raise ValueError("Informe o documento comercial e os itens do brinde.")
    ponto = UUID(str(ponto_id))
    plano = _plano(brindes_esperados)
    total = dinheiro(total_esperado)
    fingerprint, doc = U._impressao_documento(itens, ctx, total, documento)
    # Domínio próprio: nem uma chamada normal a reservar() pode reutilizar
    # uma utilização de brinde como se fosse somente desconto monetário.
    if not isinstance(fiscal_esperado, dict) or fiscal_esperado.get("versao") != 1:
        raise ValueError("Prova fiscal aprovada e aceita obrigatória para o brinde.")
    fingerprint = hashlib.sha256(json.dumps(
        ["brinde-fisico-fiscal-v2", fingerprint, str(ponto), plano, fiscal_esperado],
        sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    try:
        with env.conn.transaction():
            U._lock(env, ctx.canal)
            anterior = U._buscar(env, cid, ctx.canal, referencia)
            if anterior and anterior["impressao"] != fingerprint:
                raise ValueError("A operação já foi reservada com outros dados.")
            fiscal = _fiscal_do_plano(env, plano, ponto, doc)
            if fiscal != fiscal_esperado:
                raise ValueError("Prova fiscal aprovada mudou; faça nova cotação do brinde.")
            if anterior:
                return _conferir_anterior(env, cid, anterior, plano, ponto, fiscal)
            ctx = replace(ctx, agora=clock.now())
            regras, saldos, nomes = U._regras_e_saldos(env, ctx, cid, planejar_brindes=True)
            resultado = simular(itens, regras, ctx, saldo_limites=saldos)
            if not resultado.brindes or _plano(resultado.brindes) != plano or resultado.liquido != total:
                raise ValueError("O preço ou o plano de brindes mudou. Faça uma nova cotação.")
            congelados = [{**b, "fiscal": _prova_linha(fiscal, b["produto"])}
                          for b in _custos(env, cid, ponto, plano)]
            uid = U._gravar(env, cid, referencia, itens, ctx, resultado, nomes, fingerprint, doc,
                            brindes=congelados)
            for b in congelados:
                env.conn.execute(
                    "INSERT INTO catalogo_promocao_brinde "
                    "(company_id,uso_id,regra_id,item,produto_id,quantidade_elegivel,quantidade_brinde,custo_unitario) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                    (cid, uid, b["regra"], b["item"], b["produto"], b["quantidade_elegivel"],
                     b["quantidade"], b["custo_unitario"]))
                env.conn.execute(
                    "INSERT INTO estoque_promocao_brinde(company_id,uso_id,regra_id,item,ponto_id,produto_id,quantidade) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s)",
                    (cid, uid, b["regra"], b["item"], ponto, b["produto"], b["quantidade"]))
            return U._buscar(env, cid, ctx.canal, referencia)
    except LockNotAvailable as exc:
        raise ValueError("Estoque ou cadastro fiscal em atualização. Faça uma nova cotação.") from exc
    except CheckViolation as exc:
        if "Estoque disponível insuficiente" not in str(exc):
            raise
        raise ValueError("Estoque insuficiente para o brinde. Faça uma nova cotação.") from exc


def revalidar_reserva_fiscal(env, canal, referencia, *, documento):
    """Gate interno antes de futura cobrança; não confirma, paga ou emite.

    Se a aprovação mudou/expirou, o documento divergiu ou o hold se perdeu,
    bloquear sem liberar a cota. Nenhum canal está ligado nesta etapa.
    """
    U._identificar(referencia)
    cid = U._empresa(env, canal)
    try:
        with env.conn.transaction():
            U._lock(env, canal)
            uso = U._buscar(env, cid, canal, referencia)
            if not uso or uso["estado"] != "reservado":
                raise ValueError("Reserva fiscal de brinde indisponível.")
            snap = uso["snapshot"]
            linhas = snap.get("brindes")
            if not linhas or snap.get("documento") != json.loads(json.dumps(documento, sort_keys=True)):
                raise ValueError("Documento comercial ou brinde reservado divergente.")
            plano = [{k: b[k] for k in ("campanha", "regra", "item", "produto", "quantidade",
                                       "quantidade_elegivel")} for b in linhas]
            pontos = {b.get("ponto") for b in linhas}
            if len(pontos) != 1 or not next(iter(pontos)):
                raise ValueError("Depósito reservado divergente.")
            ponto = UUID(next(iter(pontos)))
            fiscal = _fiscal_do_plano(env, plano, ponto, documento)
            return _conferir_anterior(env, cid, uso, plano, ponto, fiscal)
    except LockNotAvailable as exc:
        raise ValueError("Cadastro fiscal em atualização. Faça uma nova cotação.") from exc
