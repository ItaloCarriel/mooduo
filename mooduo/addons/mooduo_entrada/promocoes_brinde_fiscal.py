"""Contrato interno de parametrização fiscal de brindes, ainda sem emissão.

A configuração é explícita, por cenário, com versões imutáveis. NUNCA copia
tributação de venda, define isenção, ou promete validade tributária. Nesta
etapa apenas valida o formato de grupos suportados pelo emissor; a homologação
fiscal do cenário, montagem XML e conciliação precisam acontecer antes de
habilitar qualquer canal.
"""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation
from uuid import UUID

from psycopg.pq import TransactionStatus
from psycopg.types.json import Jsonb

from mooduo import clock
from mooduo.addons.mooduo_catalogo import promocoes_uso as U
from mooduo.addons.mooduo_core.models import is_admin
from mooduo.addons.mooduo_financeiro.regras_contabeis import tipo_sem_estoque
from mooduo.orm import AccessError

UFS = frozenset("AC AL AP AM BA CE DF ES GO MA MT MS MG PA PB PR PE PI RJ RN RS RO RR SC SP SE TO".split())


def _chaves(obj, campos):
    if not isinstance(obj, dict) or set(obj) != set(campos.split()):
        raise ValueError("Informe todos e somente os campos fiscais previstos.")


def _texto(v, tamanho):
    if not isinstance(v, str) or not 1 <= len(v.strip()) <= tamanho:
        raise ValueError("Texto fiscal obrigatório ou fora do limite.")
    return v.strip()


def _codigo(v, formato):
    if not isinstance(v, str) or not re.fullmatch(formato, v, flags=re.ASCII):
        raise ValueError("Código fiscal inválido.")
    return v


def _numero(v, casas, maximo, *, positivo=False):
    if isinstance(v, (bool, float)):
        raise ValueError("Informe valor decimal exato.")
    try:
        d = Decimal(str(v))
        if not d.is_finite() or d < 0 or d > maximo or (positivo and not d):
            raise ValueError("Valor fiscal inválido.")
        if d != d.quantize(Decimal(1).scaleb(-casas)):
            raise ValueError("Precisão fiscal inválida.")
    except InvalidOperation as exc:
        raise ValueError("Valor fiscal inválido.") from exc
    return format(d.normalize(), "f")


def _percentual(v):
    return _numero(v, 4, 100)


def _base(v):
    # Base unitária determinada pelo responsável, não deduzida do preço de venda.
    return _numero(v, 6, Decimal("9999999999.999999"))


def _aliquota(grupo, campos, cst):
    _chaves(grupo, campos + " base_unitaria aliquota")
    return {"cst": cst, "base_unitaria": _base(grupo["base_unitaria"]),
            "aliquota": _percentual(grupo["aliquota"])}


def _icms(g, crt):
    if not isinstance(g, dict):
        raise ValueError("ICMS obrigatório.")
    cst = g.get("cst")
    if crt == 3 and cst in ("00", "20"):
        campos = "cst orig mod_bc" + (" reducao_base" if cst == "20" else "")
        saida = _aliquota(g, campos, cst)
        if cst == "20":
            saida["reducao_base"] = _percentual(g["reducao_base"])
            if not 0 < Decimal(saida["reducao_base"]) < 100:
                raise ValueError("Redução da base inválida.")
        saida["mod_bc"] = _codigo(g["mod_bc"], "[0-3]")
    elif ((crt == 3 and cst in ("40", "41", "50")) or
          (crt == 1 and cst in ("102", "103", "300", "400"))):
        _chaves(g, "cst orig")
        saida = {"cst": cst}
    else:
        raise ValueError("Grupo de ICMS/CRT não coberto para remessa de brinde.")
    saida["orig"] = _codigo(g["orig"], "[0-8]")
    return saida


def _contribuicao(g):
    if not isinstance(g, dict):
        raise ValueError("PIS e COFINS obrigatórios.")
    cst = _codigo(g.get("cst"), "[0-9]{2}")
    if cst in ("04", "05", "06", "07", "08", "09"):
        _chaves(g, "cst")
        return {"cst": cst}
    if cst in ("01", "02", "49", "99"):
        return _aliquota(g, "cst", cst)
    raise ValueError("CST de PIS/COFINS não coberto para remessa.")


def _ipi(g):
    if g is None:  # opção explícita de não informar, não isenção presumida
        return None
    if not isinstance(g, dict):
        raise ValueError("IPI inválido.")
    cst = _codigo(g.get("cst"), "[0-9]{2}")
    if cst in ("50", "99"):
        saida = _aliquota(g, "cst enq", cst)
    elif cst in ("51", "52", "53", "54", "55"):
        _chaves(g, "cst enq")
        saida = {"cst": cst}
    else:
        raise ValueError("CST de IPI não coberto para remessa.")
    saida["enq"] = _codigo(g["enq"], "[0-9]{3}")
    return saida


def _ibs(g, crt):
    # Contrato inicial limitado ao grupo integral do builder; não inventar
    # cClassTrib, benefícios, regras de redução, diferimento ou monofasia.
    if crt == 1:
        if g is not None:
            raise ValueError("Grupo IBS/CBS do Simples ainda não coberto nesta etapa.")
        return None
    _chaves(g, "cst c_class_trib base_unitaria ibs_uf ibs_mun cbs")
    cst = _codigo(g["cst"], "000")
    classe = _codigo(g["c_class_trib"], "000[0-9]{3}")
    return {"cst": cst, "c_class_trib": classe, "base_unitaria": _base(g["base_unitaria"]),
            **{k: _percentual(g[k]) for k in ("ibs_uf", "ibs_mun", "cbs")}}


def normalizar(dados, *, crt, uf_origem, uf_destino, ind_ie, ind_final):
    """Validação estrutural conservadora; não é autorização de emissão."""
    if (crt not in (1, 3) or uf_origem not in UFS or uf_destino not in UFS
            or ind_ie not in (1, 2, 9) or not isinstance(ind_final, bool)):
        raise ValueError("Cenário fiscal de brinde não coberto.")
    if uf_origem != uf_destino and (ind_ie != 1 or ind_final):
        raise ValueError("Cenário interestadual de brinde requer análise fiscal adicional.")
    _chaves(dados, "natureza cfop valor_unitario fundamento icms pis cofins ipi ibscbs")
    cfop = _codigo(dados["cfop"], "[56][0-9]{3}")
    if cfop[0] != ("5" if uf_origem == uf_destino else "6"):
        raise ValueError("CFOP não corresponde à UF de destino.")
    # Única modalidade candidata desta etapa: remessa própria, não venda,
    # e CFOP informado expressamente. Não oferece um CFOP padrão na tela.
    if cfop not in ("5910", "6910"):
        raise ValueError("CFOP de remessa não coberto nesta etapa.")
    return {"versao": 1, "natureza": _texto(dados["natureza"], 60), "cfop": cfop,
            "valor_unitario": _numero(dados["valor_unitario"], 6, Decimal("9999999999.999999"), positivo=True),
            "fundamento": _texto(dados["fundamento"], 2000),
            "icms": _icms(dados["icms"], crt), "pis": _contribuicao(dados["pis"]),
            "cofins": _contribuicao(dados["cofins"]), "ipi": _ipi(dados["ipi"]),
            "ibscbs": _ibs(dados["ibscbs"], crt)}


def _escopo(env, produto, ponto, uf_destino, municipio_destino, ind_ie, ind_final):
    if not env.company_id or env.company_id not in env.company_ids:
        raise AccessError("Empresa ativa obrigatória.")
    if env.conn.info.transaction_status != TransactionStatus.INTRANS:
        raise RuntimeError("Configuração exige transação.")
    cid = env.company_id
    empresa = env.conn.execute("SELECT uf,municipio_ibge,crt FROM core_company WHERE id=%s AND ativo", (cid,)).fetchone()
    if not empresa:
        raise ValueError("Empresa inativa.")
    produto, ponto = UUID(str(produto)), UUID(str(ponto))
    if not env.conn.execute(
        "SELECT 1 FROM estoque_ponto WHERE company_id=%s AND id=%s AND ativo", (cid, ponto)
    ).fetchone():
        raise ValueError("Ponto de estoque inválido.")
    if not env.conn.execute(
        "SELECT 1 FROM core_produto WHERE id=%s AND (company_id IS NULL OR company_id=%s) "
        "AND ativo AND deleted_at IS NULL AND NOT controla_lote AND NOT mao_de_obra", (produto, cid)
    ).fetchone() or tipo_sem_estoque(env, produto):
        raise ValueError("Produto físico de brinde inválido.")
    uf_origem, municipio_origem, crt = empresa
    _codigo(municipio_destino, "[0-9]{7}")
    for uf, municipio in ((uf_origem, municipio_origem), (uf_destino, municipio_destino)):
        if not env.conn.execute(
            "SELECT 1 FROM clientes_cidade c JOIN clientes_estado e ON e.id=c.estado_id "
            "JOIN clientes_pais p ON p.id=c.pais_id AND p.id=e.pais_id "
            "WHERE c.codigo_ibge=%s AND e.codigo=%s AND p.codigo_ibge='1058' "
            "AND c.deleted_at IS NULL AND e.deleted_at IS NULL AND p.deleted_at IS NULL "
            "AND (c.company_id IS NULL OR c.company_id=%s) "
            "AND (e.company_id IS NULL OR e.company_id=%s) "
            "AND (p.company_id IS NULL OR p.company_id=%s)", (municipio, uf, cid, cid, cid)
        ).fetchone():
            raise ValueError("Município fiscal não corresponde à UF no cadastro.")
    return (cid, produto, ponto, uf_origem, uf_destino, municipio_origem, municipio_destino, crt, ind_ie, ind_final)


def _chaves_escopo(escopo):
    _, _, _, origem, destino, _, _, crt, ie, final = escopo
    return dict(crt=crt, uf_origem=origem, uf_destino=destino, ind_ie=ie, ind_final=final)


def cadastrar(env, *, produto, ponto, uf_destino, municipio_destino, ind_ie, ind_final, inicio, fim, dados):
    """Minuta versionada interna, exige operador identificado e administrador."""
    if not env.user_id or not is_admin(env):
        raise AccessError("Administrador identificado obrigatório para configurar o brinde.")
    escopo = _escopo(env, produto, ponto, uf_destino, municipio_destino, ind_ie, ind_final)
    if type(inicio) is not date or type(fim) is not date or inicio < clock.hoje(env) or fim <= inicio:
        raise ValueError("Vigência deve ser futura ou atual, com fim exclusivo posterior ao início.")
    validado = normalizar(dados, **_chaves_escopo(escopo))
    if not env.conn.execute(
        "SELECT 1 FROM entrada_cfop WHERE codigo=%s AND ativo AND (company_id IS NULL OR company_id=%s) FOR SHARE NOWAIT",
        (validado["cfop"], env.company_id),
    ).fetchone():
        raise ValueError("CFOP não consta no cadastro ativo.")
    return env.conn.execute(
        "INSERT INTO estoque_brinde_config_fiscal(company_id,produto_id,ponto_id,uf_origem,uf_destino,"
        "municipio_origem,municipio_destino,crt,ind_ie,ind_final,inicio,fim,dados,responsavel_id) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
        (*escopo, inicio, fim, Jsonb(validado), env.user_id),
    ).fetchone()[0]


def minuta_vigente(env, *, produto, ponto, uf_destino, municipio_destino, ind_ie, ind_final, dia):
    """Retorna somente a última versão do cenário exato, nunca a anterior expirada."""
    if type(dia) is not date:
        raise ValueError("Informe a data fiscal.")
    escopo = _escopo(env, produto, ponto, uf_destino, municipio_destino, ind_ie, ind_final)
    rows = U._rows(env, "SELECT * FROM estoque_brinde_config_fiscal WHERE company_id=%s AND produto_id=%s "
                   "AND ponto_id=%s AND uf_origem=%s AND uf_destino=%s AND municipio_origem=%s AND municipio_destino=%s AND crt=%s AND ind_ie=%s AND ind_final=%s "
                   "AND inicio<=%s ORDER BY inicio DESC,revisao DESC LIMIT 1", (*escopo, dia))
    if not rows or dia >= rows[0]["fim"]:
        raise ValueError("Sem minuta fiscal vigente para o cenário de brinde.")
    row = rows[0]
    dados = row["dados"]
    if dados.get("versao") != 1 or normalizar({k: v for k, v in dados.items() if k != "versao"},
                                             **_chaves_escopo(escopo)) != dados:
        raise ValueError("Minuta fiscal inválida.")
    if not env.conn.execute(
        "SELECT 1 FROM entrada_cfop WHERE codigo=%s AND ativo AND (company_id IS NULL OR company_id=%s) FOR SHARE NOWAIT",
        (dados["cfop"], env.company_id),
    ).fetchone():
        raise ValueError("CFOP da minuta não está ativo.")
    return {"id": str(row["id"]), "empresa": str(escopo[0]), "produto": str(escopo[1]), "ponto": str(escopo[2]),
            "municipio_origem": escopo[5], "municipio_destino": escopo[6],
            **_chaves_escopo(escopo), "inicio": row["inicio"].isoformat(), "fim": row["fim"].isoformat(),
            "responsavel": str(row["responsavel_id"]), "revisao": row["revisao"], "dados": dados}


# Extração da tabela oficial IT 2025.002 v1.71 publicada em 30/10/2026.
# Fonte oficial e referência documental: docs/specs/Promocoes_Catalogo.md.
# Arquivo XLSX sha256 d104ce4df4d2fd8ea6329ce794d8d8ce03855f3adc1692b99f5446d87c4c71f8
# Aba cClass 2026-09-01: CST 000, classe 000001, início 01/01/2026, sem fim,
# indNFe=1, pRedIBS=pRedCBS=0; grupos especiais não exigidos.
# Não é regra automática de tributação: a classe é informada pelo responsável.
# As demais classes 000 são de cenários específicos ou não aceitam NF-e.
def _referencia_rtc(dados, dia):
    g = dados["ibscbs"]
    if g is None:
        return None
    if g["cst"] != "000" or g["c_class_trib"] != "000001" or dia < date(2026, 1, 1):
        raise ValueError("cClassTrib sem suporte comprovado para a NF-e de brinde nesta tabela.")
    # Não aprovar com uma tabela antiga indefinidamente. Nova edição oficial
    # requer atualizar a extração e reaprovar a minuta antes de usar.
    if dia > date(2027, 1, 31):
        raise ValueError("Atualize a referência oficial cClassTrib antes de aprovar para essa data.")
    return {"versao": "IT 2025.002 v1.71", "publicacao": "2026-10-30",
            "sha256": "d104ce4df4d2fd8ea6329ce794d8d8ce03855f3adc1692b99f5446d87c4c71f8",
            "cst": "000", "classe": "000001", "nf_e": True, "inicio": "2026-01-01"}


def _admin(env):
    if not env.user_id or not is_admin(env):
        raise AccessError("Administrador identificado obrigatório para aprovar ou revogar a minuta.")


def _travar(env):
    if not env.company_id or env.company_id not in env.company_ids:
        raise AccessError("Empresa ativa obrigatória.")
    if env.conn.info.transaction_status != TransactionStatus.INTRANS:
        raise RuntimeError("Configuração exige transação.")
    env.conn.execute("SELECT estoque_brinde_fiscal_travar(%s)", (env.company_id,))


def _cadastro_fiscal_produto(env, produto, dados, *, cest_nao_aplicavel):
    # NCM não é inferido pelo nome e CEST, se cadastrado, precisa ter vínculo
    # com aquele NCM. Nunca confiar em gravação de outra empresa compartilhada.
    cid = env.company_id
    rows = U._rows(env, "SELECT p.id,p.sku,p.nome,p.uom,p.gtin,p.origem_mercadoria,p.ncm_id,p.cest_id "
                   "FROM core_produto p WHERE p.id=%s AND (p.company_id IS NULL OR p.company_id=%s) "
                   "AND p.ativo AND p.deleted_at IS NULL AND NOT p.controla_lote AND NOT p.mao_de_obra FOR SHARE NOWAIT",
                   (produto, cid))
    if not rows or not rows[0]["ncm_id"]:
        raise ValueError("Brinde sem NCM cadastrado e ativo.")
    p = rows[0]
    ncm = env.conn.execute("SELECT codigo FROM fiscal_ncm WHERE id=%s AND deleted_at IS NULL "
                           "AND (company_id IS NULL OR company_id=%s) FOR SHARE NOWAIT", (p["ncm_id"], cid)).fetchone()
    if not ncm or not re.fullmatch(r"[0-9]{8}", ncm[0]):
        raise ValueError("NCM do brinde inválido.")
    if type(cest_nao_aplicavel) is not bool or bool(p["cest_id"]) == cest_nao_aplicavel:
        raise ValueError("Confirme explicitamente o CEST ou declare que não se aplica ao brinde.")
    cest = ""
    if p["cest_id"]:
        c = env.conn.execute("SELECT codigo FROM fiscal_cest WHERE id=%s AND deleted_at IS NULL "
                             "AND (company_id IS NULL OR company_id=%s) FOR SHARE NOWAIT", (p["cest_id"], cid)).fetchone()
        if not c or not re.fullmatch(r"[0-9]{7}", c[0]) or not env.conn.execute(
            "SELECT 1 FROM fiscal_cest_ncm WHERE cest_id=%s AND ncm_id=%s FOR SHARE NOWAIT",
            (p["cest_id"], p["ncm_id"]),
        ).fetchone():
            raise ValueError("CEST incompatível com o NCM do brinde.")
        cest = c[0]
    if not p["sku"] or not p["nome"] or not p["uom"] or p["origem_mercadoria"] != dados["icms"]["orig"]:
        raise ValueError("Cadastro fiscal de origem, código ou unidade do brinde diverge da minuta.")
    return {"id": str(p["id"]), "sku": p["sku"], "nome": p["nome"], "unidade": p["uom"],
            "gtin": p["gtin"] or "", "origem": p["origem_mercadoria"], "ncm": ncm[0], "ncm_id": str(p["ncm_id"]),
            "cest": cest, "cest_id": str(p["cest_id"]) if p["cest_id"] else ""}


def _minuta_id(env, config_id):
    rows = U._rows(env, "SELECT * FROM estoque_brinde_config_fiscal WHERE company_id=%s AND id=%s",
                   (env.company_id, UUID(str(config_id))))
    if not rows:
        raise AccessError("Minuta não pertence à empresa ativa.")
    return rows[0]


def _kwargs_da_minuta(row):
    return dict(produto=row["produto_id"], ponto=row["ponto_id"], uf_destino=row["uf_destino"],
                municipio_destino=row["municipio_destino"], ind_ie=row["ind_ie"], ind_final=row["ind_final"])


def _snapshot(env, minuta, dia, *, cest_nao_aplicavel):
    dados = minuta["dados"]
    return {"referencia_rtc": _referencia_rtc(dados, dia),
            "produto_fiscal": _cadastro_fiscal_produto(env, UUID(minuta["produto"]), dados, cest_nao_aplicavel=cest_nao_aplicavel),
            "cest_nao_aplicavel": cest_nao_aplicavel,
            "minuta": minuta}


def aprovar(env, config_id, *, motivo, cest_nao_aplicavel=False):
    """Aprovação explícita da minuta; não é emissão nem validação SEFAZ."""
    _admin(env)
    motivo = _texto(motivo, 2000)
    _travar(env)
    row = _minuta_id(env, config_id)
    dia = max(clock.hoje(env), row["inicio"])
    minuta = minuta_vigente(env, **_kwargs_da_minuta(row), dia=dia)
    if minuta["id"] != str(row["id"]):
        raise ValueError("A minuta não é a revisão vigente deste cenário.")
    if env.conn.execute("SELECT 1 FROM estoque_brinde_fiscal_evento WHERE config_id=%s AND company_id=%s",
                        (row["id"], env.company_id)).fetchone():
        raise ValueError("Minuta já aprovada ou revogada; crie nova revisão.")
    snap = _snapshot(env, minuta, dia, cest_nao_aplicavel=cest_nao_aplicavel)
    # Também validar o último dia da vigência; o início sozinho não basta
    # quando a referência oficial tem prazo interno de revisão.
    from datetime import timedelta
    _referencia_rtc(minuta["dados"], row["fim"] - timedelta(days=1))
    return env.conn.execute(
        "INSERT INTO estoque_brinde_fiscal_evento(company_id,config_id,acao,autor_id,motivo,snapshot) "
        "VALUES (%s,%s,'aprovar',%s,%s,%s) RETURNING id",
        (env.company_id, row["id"], env.user_id, motivo, Jsonb(snap))).fetchone()[0]


def revogar(env, config_id, *, motivo):
    _admin(env)
    motivo = _texto(motivo, 2000)
    _travar(env)
    row = _minuta_id(env, config_id)
    eventos = U._rows(env, "SELECT acao,id FROM estoque_brinde_fiscal_evento WHERE company_id=%s AND config_id=%s",
                      (env.company_id, row["id"]))
    mapa = {e["acao"]: e["id"] for e in eventos}
    if "revogar" in mapa:
        return mapa["revogar"]
    if "aprovar" not in mapa:
        raise ValueError("A minuta ainda não foi aprovada.")
    return env.conn.execute(
        "INSERT INTO estoque_brinde_fiscal_evento(company_id,config_id,acao,autor_id,motivo) "
        "VALUES (%s,%s,'revogar',%s,%s) RETURNING id", (env.company_id, row["id"], env.user_id, motivo)).fetchone()[0]


def aprovada_vigente(env, *, produto, ponto, uf_destino, municipio_destino, ind_ie, ind_final, dia):
    """Retorna prova versionada e revalidada; não habilita a oferta do canal."""
    _travar(env)
    minuta = minuta_vigente(env, produto=produto, ponto=ponto, uf_destino=uf_destino,
                            municipio_destino=municipio_destino, ind_ie=ind_ie, ind_final=ind_final, dia=dia)
    e = U._rows(env, "SELECT * FROM estoque_brinde_fiscal_evento WHERE company_id=%s AND config_id=%s",
                 (env.company_id, UUID(minuta["id"])))
    eventos = {r["acao"]: r for r in e}
    if "aprovar" not in eventos or "revogar" in eventos:
        raise ValueError("Minuta fiscal não aprovada ou revogada.")
    aprovado = eventos["aprovar"]
    atual = _snapshot(env, minuta, dia, cest_nao_aplicavel=aprovado["snapshot"].get("cest_nao_aplicavel"))
    if atual != aprovado["snapshot"]:
        raise ValueError("Cadastro fiscal mudou; nova revisão e aprovação obrigatórias.")
    return {**atual, "aprovacao": str(aprovado["id"]), "aprovador": str(aprovado["autor_id"]),
            "aprovado_em": aprovado["criado_em"].isoformat()}
