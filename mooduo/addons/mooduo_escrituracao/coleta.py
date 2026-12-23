"""Junta o que já está no nó para o mês: emitido, entrada e DF-e. A mesma chave entra uma vez.

A leitura filtra no banco por empresa e pela data do período (índice de competência), em lotes,
sem teto. O que foi lido é conferido com um COUNT/SUM no banco; divergência volta como erro.
"""

from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP

from mooduo import clock
from mooduo.orm import Filter
from mooduo.orm.domain import Raw

from mooduo.addons.mooduo_fiscal_br.repositorio import data_de_xml

from .documento import Documento, ler_cte, ler_nfe, ler_nfse

# Situações lidas para a conciliação. Denegada e inutilizada não vão ao arquivo (códigos 04 e 05
# descontinuados); ficam no COUNT e num aviso. Contingência ainda sem autorização não entra.
SITUACOES = ("autorizada", "cancelada", "denegada", "inutilizada")
_SITUACOES_ARQUIVO = ("autorizada", "cancelada")
_SITUACOES_DATA = SITUACOES + ("contingencia",)
_DOCUMENTOS = ("nfe", "nfce", "cte", "nfse_nacional")
_DIA = timedelta(days=1)
_LOTE = 1000  # tamanho da página, não um teto: o laço segue até a última nota
_CENTAVO = Decimal("0.01")

# NFC-e de contingência cuja nota normal já está autorizada, em qualquer mês.
# A normal é a de tpEmis 1, ou a apontada por fiscal_fila_nfce.normal_emitido_id.
# A data da normal não entra no filtro: contingência em 31/03 e normal em 02/04 são a mesma venda.
_SQL_GEMEA_QUANDO = """
t.documento = 'nfce'
AND t.situacao = 'autorizada'
AND (
  EXISTS (
    SELECT 1 FROM fiscal_fila_nfce f
    JOIN fiscal_emitido n ON n.id = f.normal_emitido_id
    WHERE f.emitido_id = t.id
      AND f.company_id = t.company_id
      AND n.company_id = t.company_id
      AND n.situacao = 'autorizada'
  )
  OR (
    t.tp_emis IS NOT NULL AND t.tp_emis <> 1
    AND t.origem_id IS NOT NULL
    AND EXISTS (
      SELECT 1 FROM fiscal_emitido n
      WHERE n.company_id = t.company_id
        AND n.origem_id = t.origem_id
        AND n.id <> t.id
        AND n.documento = 'nfce'
        AND n.situacao = 'autorizada'
        AND COALESCE(n.tp_emis, 1) = 1
    )
  )
)
"""


class ColetaErro(Exception):
    """A leitura não conseguiu avançar. A coleta para com erro em vez de cortar o mês."""


def _centavos(valor) -> Decimal:
    return Decimal(valor or 0).quantize(_CENTAVO, rounding=ROUND_HALF_UP)


def _moeda(valor) -> str:
    return f"{_centavos(valor):.2f}".replace(".", ",")


def _rot(valor: str) -> str:
    return valor or "—"


def _ch(valor) -> str:
    return "" if valor is None else str(valor)


def _padrao(tag: str) -> str:
    """Primeiro grupo é o valor. O mesmo texto vai para o substring() do PostgreSQL e para o re."""
    return rf"<[A-Za-z0-9]*:?{tag}>([0-9]+([.][0-9]+)?)</"


def _tags(documento: str) -> tuple[str, ...]:
    if documento == "cte":
        return ("vTPrest",)
    if documento == "nfse_nacional":
        return ("vServ", "vLiq")
    return ("vNF",)


def _valor_xml(xml: str, *tags: str) -> Decimal:
    texto = xml or ""
    for tag in tags:
        achado = re.search(_padrao(tag), texto)
        if achado:
            return _centavos(achado.group(1))
    return Decimal("0.00")


def _exigir_empresa(env) -> None:
    if getattr(env, "company_id", None) is None:
        raise ColetaErro(
            "Escolha uma empresa. A coleta e o preenchimento de datas não juntam documentos de empresas diferentes."
        )


def _dominio_empresa(env):
    _exigir_empresa(env)
    return Filter.eq("company_id", env.company_id)


def _com_empresa(env, conds: list[str], params: list) -> tuple[str, list]:
    _exigir_empresa(env)
    return " AND ".join(["t.company_id = %s", *conds]), [env.company_id, *params]


def _dia_civil(env, valor) -> date | None:
    """Dia do instante no fuso da empresa. Sem instante, devolve None."""
    if not isinstance(valor, datetime):
        return None
    if valor.tzinfo is None:
        valor = valor.replace(tzinfo=timezone.utc)
    return valor.astimezone(clock.fuso(env)).date()


def _sql_dia_xml(coluna: str = "t.xml") -> str:
    """Dia civil do dhEmi/dEmi, os 10 primeiros caracteres, no offset de quem emitiu."""
    return (
        f"COALESCE("
        f"substring(coalesce({coluna}, '') from '<[A-Za-z0-9]*:?dhEmi>([0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}})'), "
        f"substring(coalesce({coluna}, '') from '<[A-Za-z0-9]*:?dEmi>([0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}})')"
        f")::date"
    )


def _depois(campos: list[str], cursor: tuple):
    """(c1, c2, ...) > (v1, v2, ...) para a página seguinte, sem pular empate."""
    ramos = []
    for i, campo in enumerate(campos):
        iguais = [Filter.eq(campos[j], cursor[j]) for j in range(i)]
        maior = Filter.gt(campo, cursor[i])
        ramos.append(Filter.and_(*iguais, maior) if iguais else maior)
    return Filter.or_(*ramos)


def _paginar(modelo, dominio, ordem: str):
    """Todos os registros do filtro, em páginas de chave estável. Sem teto."""
    campos = [p.strip().split()[0] for p in ordem.split(",") if p.strip()]
    cursor = None
    vistos: set = set()
    while True:
        filtro = dominio if cursor is None else Filter.and_(dominio, _depois(campos, cursor))
        lote = modelo.search(filtro, order=ordem, limit=_LOTE)
        if not lote:
            break
        if lote.ids[0] in vistos:
            raise ColetaErro(
                "A paginação da coleta repetiu um registro. A leitura parou com erro, sem cortar o mês."
            )
        ultimo = None
        for rec in lote:
            vistos.add(rec.id)
            ultimo = rec
            yield rec
        if len(lote) < _LOTE:
            break
        cursor = tuple(getattr(ultimo, nome) for nome in campos)


def _acumular(grupos: dict, modelo, serie, situacao, valor: Decimal) -> None:
    chave = (_ch(modelo), _ch(serie), _ch(situacao))
    n, soma = grupos.get(chave, (0, Decimal("0")))
    grupos[chave] = (n + 1, soma + valor)


def _ler_grupos(rows) -> dict:
    return {
        (_ch(modelo), _ch(serie), _ch(situacao)): (int(n), Decimal(soma))
        for modelo, serie, situacao, n, soma in rows
    }


def _conciliar(origem: str, lidos: dict, banco: dict) -> tuple[list[str], list[str]]:
    """Quantidade e soma lidas contra o COUNT/SUM do banco. Divergência é erro, não aviso."""
    avisos: list[str] = []
    erros: list[str] = []
    chaves = sorted(set(lidos) | set(banco))
    if not chaves:
        avisos.append(f"Conciliação {origem}: nenhum documento no período.")
        return avisos, erros
    for modelo, serie, situacao in chaves:
        nl, sl = lidos.get((modelo, serie, situacao), (0, Decimal("0")))
        nb, sb = banco.get((modelo, serie, situacao), (0, Decimal("0")))
        sl, sb = _centavos(sl), _centavos(sb)
        rot = f"modelo {_rot(modelo)}, série {_rot(serie)}, situação {_rot(situacao)}"
        if int(nl) != int(nb) or sl != sb:
            erros.append(
                f"Conciliação {origem} divergente: {rot}: "
                f"lidos {int(nl)} soma {_moeda(sl)}; banco {int(nb)} soma {_moeda(sb)}."
            )
        else:
            avisos.append(f"Conciliação {origem}: {rot}: {int(nl)} documentos, soma {_moeda(sl)}.")
    return avisos, erros


def _grupos(env, tabela: str, colunas: str, valor_sql: str, pads: list, where: str, params: list) -> dict:
    # Os %s do valor estão no SELECT, antes dos %s do WHERE.
    q = (
        f"SELECT {colunas}, count(*)::int, COALESCE(SUM({valor_sql}), 0) "
        f"FROM {tabela} t WHERE {where} GROUP BY 1, 2, 3"
    )
    return _ler_grupos(env.conn.execute(q, [*pads, *params]).fetchall())


def preencher_datas(env) -> int:
    """Grava data_documento nos emitidos da empresa ativa que ainda estão sem ela, lendo o XML.

    O XML não é reescrito. Sem empresa ativa a função recusa: não grava nas outras empresas.
    A leitura é paginada: uma nota além de qualquer lote também é preenchida.
    """
    _exigir_empresa(env)
    n = 0
    dominio = Filter.and_(_dominio_empresa(env), Filter.is_null("data_documento"))
    for rec in _paginar(env["fiscal.emitido"], dominio, "id"):
        data = data_de_xml(rec.xml_autorizado or rec.xml_assinado)
        if data:
            rec.write({"data_documento": data})
            n += 1
    return n


def _datas_nulas(env, ini: date, fim: date) -> list[str]:
    """Nota sem data só trava o mês em que foi gravada (criado_em no fuso da empresa)."""
    dominio = Filter.and_(
        _dominio_empresa(env),
        Filter.is_null("data_documento"),
        Filter.in_("documento", list(_DOCUMENTOS)),
        Filter.in_("situacao", list(_SITUACOES_DATA)),
    )
    erros = []
    for rec in _paginar(env["fiscal.emitido"], dominio, "id"):
        dia = _dia_civil(env, rec.criado_em)
        if dia is None or not (ini <= dia <= fim):
            continue
        erros.append(
            f"Emitido {rec.chave} ({rec.documento}) sem data do documento. "
            f"Corrija em Fiscal, no documento {rec.chave}, antes de gerar este mês."
        )
    return erros


def _cst2(valor) -> str:
    v = str(valor or "").strip()
    return v.zfill(2) if v else ""


def _preencher_saida(env, doc: Documento, cache: dict) -> None:
    """Natureza da receita da saída própria: do cadastro do produto (cProd = SKU). Sem produto, fica vazia e a
    validação bloqueia o CST que exige (nunca chuta pela NCM)."""
    if "core.produto" not in env:
        return
    for it in doc.itens:
        if not it.cod or it.nat_rec:
            continue
        if it.cod not in cache:
            prod = env["core.produto"].search(Filter.eq("sku", it.cod), limit=1)
            cache[it.cod] = (getattr(prod, "natureza_receita", None) or "") if prod else ""
        it.nat_rec = cache[it.cod]


def _preencher_entrada(env, doc: Documento, nota) -> None:
    """CST de entrada e crédito do adquirente, pela linha da Entrada (o mesmo valor que a fatura grava em
    fin.movimento_linha.pis_credito/cofins_credito, com o ICMS fora da base) e pelo cadastro (grupo de tributação
    do item ou produto). O CST e o PIS do XML do fornecedor não entram."""
    if "entrada.item" not in env:
        return
    por_n = {int(i.n or 0): i for i in _paginar(
        env["entrada.item"], Filter.eq("nota_id", nota.id), "id")}
    for it in doc.itens:
        linha = por_n.get(it.num)
        if linha is None:
            continue
        cfop = "".join(ch for ch in str(linha.cfop_entrada or "") if ch.isdigit())
        if len(cfop) == 4:
            it.cfop = cfop                    # CFOP de entrada do adquirente, não o de saída do fornecedor
        it.credito_pis = Decimal(str(linha.pis_credito or 0))
        it.credito_cofins = Decimal(str(linha.cofins_credito or 0))
        fonte = None
        if linha.grupo_tributacao_id and "fiscal.grupo_tributacao" in env:
            fonte = env["fiscal.grupo_tributacao"].browse([linha.grupo_tributacao_id])
        if (not fonte or not getattr(fonte, "pis_cst_entrada", None)) and linha.produto_id and "core.produto" in env:
            fonte = env["core.produto"].browse([linha.produto_id])
        if fonte:
            it.cst_pis_entrada = _cst2(getattr(fonte, "pis_cst_entrada", None))
            it.cst_cofins_entrada = _cst2(getattr(fonte, "cofins_cst_entrada", None)) or it.cst_pis_entrada


def _where_emitido(env, ini: date, fim: date) -> tuple[str, list]:
    # data_documento é a data civil do dhEmi (os 10 primeiros caracteres, já no fuso escrito no XML,
    # o da empresa). O intervalo usa o índice (company_id, data_documento).
    conds = [
        "t.data_documento >= %s",
        "t.data_documento <= %s",
        "t.documento = ANY(%s::text[])",
        "t.situacao = ANY(%s::text[])",
    ]
    params: list = [ini, fim, list(_DOCUMENTOS), list(SITUACOES)]
    return _com_empresa(env, conds, params)


def _saidas(env, ini: date, fim: date, por_chave: dict, produtos: dict) -> tuple[list[str], list[str]]:
    dominio = Filter.and_(
        _dominio_empresa(env),
        Filter.ge("data_documento", ini),
        Filter.le("data_documento", fim),
        Filter.in_("documento", list(_DOCUMENTOS)),
        Filter.in_("situacao", list(SITUACOES)),
    )
    grupos: dict = {}
    erros: list[str] = []
    avisos_nota: list[str] = []
    for rec in _paginar(env["fiscal.emitido"], dominio, "data_documento, id"):
        xml = rec.xml_autorizado or rec.xml_assinado or ""
        mov = rec.origem_id if rec.origem_modelo == "fin.movimento" else None
        if rec.documento in ("nfe", "nfce"):
            doc = ler_nfe(xml, situacao=rec.situacao, ind_emit="0", movimento_id=mov)
        elif rec.documento == "cte":
            doc = ler_cte(xml, situacao=rec.situacao, ind_emit="0", movimento_id=mov)
        else:
            doc = ler_nfse(xml, situacao=rec.situacao, movimento_id=mov)
        if doc is None:
            # Não acumula: o COUNT do banco fica maior e a conciliação acusa a nota que faltou.
            erros.append(f"Emitido {rec.chave}: XML não pôde ser lido e a nota não entra na escrituração.")
            continue
        _acumular(grupos, rec.modelo, rec.serie, rec.situacao, _valor_xml(xml, *_tags(rec.documento)))
        if not doc.chave:
            doc.chave = rec.chave
        if doc.chave in por_chave:
            continue
        if rec.situacao in ("denegada", "inutilizada"):
            avisos_nota.append(
                f"Emitido {rec.chave} ({rec.situacao}) fica na conciliação e não é escriturado."
            )
            continue
        if _e_gemea(env, rec):
            avisos_nota.append(
                f"Pendência fiscal: NFC-e {rec.chave} de {rec.data_documento} no valor "
                f"{_moeda(_valor_xml(xml, 'vNF'))} é a contingência de uma venda que já tem nota normal "
                "autorizada. As duas existem para o Fisco; qual cancelar não é decidido aqui."
            )
            continue
        if rec.situacao == "cancelada" and rec.documento == "nfce":
            avisos_nota.append(f"NFC-e cancelada {doc.chave}.")
        if doc.ind_oper == "1" and doc.situacao == "autorizada":
            _preencher_saida(env, doc, produtos)
        por_chave[doc.chave] = doc
    where, params = _where_emitido(env, ini, fim)
    valor = (
        "CASE t.documento "
        "WHEN 'cte' THEN substring(coalesce(nullif(t.xml_autorizado, ''), t.xml_assinado, '') from %s)::numeric "
        "WHEN 'nfse_nacional' THEN COALESCE("
        "substring(coalesce(nullif(t.xml_autorizado, ''), t.xml_assinado, '') from %s)::numeric, "
        "substring(coalesce(nullif(t.xml_autorizado, ''), t.xml_assinado, '') from %s)::numeric) "
        "ELSE substring(coalesce(nullif(t.xml_autorizado, ''), t.xml_assinado, '') from %s)::numeric END"
    )
    pads = [_padrao("vTPrest"), _padrao("vServ"), _padrao("vLiq"), _padrao("vNF")]
    banco = _grupos(
        env, "fiscal_emitido",
        "COALESCE(t.modelo::text, ''), COALESCE(t.serie::text, ''), COALESCE(t.situacao, '')",
        valor, pads, where, params,
    )
    avisos, div = _conciliar("saídas", grupos, banco)
    erros.extend(div)
    avisos.append(
        "Conciliação: a soma de vNF inclui IPI, ST e frete; confere a leitura, não a receita bruta."
    )
    return avisos_nota + avisos, erros


def _e_gemea(env, rec) -> bool:
    """A nota normal autorizada pode estar em outro mês. A consulta é a de _SQL_GEMEA_QUANDO."""
    if rec.documento != "nfce" or rec.situacao != "autorizada":
        return False
    row = env.conn.execute(
        "SELECT 1 FROM fiscal_emitido t WHERE t.id = %s AND (" + _SQL_GEMEA_QUANDO + ")",
        (rec.id,),
    ).fetchone()
    return bool(row)


def _competencia_entrada(env, nota, dia_doc: date) -> tuple[date, bool]:
    """Dia que põe a entrada no mês: confirmado_em no fuso da empresa. Sem ele, o dia do XML."""
    dia_entrada = _dia_civil(env, nota.confirmado_em)
    if dia_entrada is None:
        return dia_doc, True
    if dia_entrada < dia_doc:
        # DT_E_S não pode ser anterior ao DT_DOC. O mês passa a ser o da emissão.
        return dia_doc, True
    return dia_entrada, False


def _entradas(env, ini: date, fim: date, por_chave: dict) -> tuple[list[str], list[str]]:
    if "entrada.nota" not in env:
        return [], []
    # Janela larga no instante só para usar o índice; o mês sai da data de entrada ou do dia do XML.
    janela_ini = datetime.combine(ini - timedelta(days=2), time.min, tzinfo=timezone.utc)
    janela_fim = datetime.combine(fim + timedelta(days=3), time.min, tzinfo=timezone.utc)
    dominio = Filter.and_(
        _dominio_empresa(env),
        Filter.eq("estado", "confirmada"),
        Filter.not_null("xml"),
        Filter.ne("xml", ""),
        Filter.or_(
            Filter.and_(Filter.not_null("confirmado_em"), Filter.ge("confirmado_em", janela_ini),
                        Filter.lt("confirmado_em", janela_fim)),
            Filter.and_(Filter.is_null("confirmado_em"), Filter.ge("emissao", janela_ini),
                        Filter.lt("emissao", janela_fim)),
            Filter.and_(Filter.is_null("confirmado_em"), Filter.is_null("emissao")),
        ),
    )
    grupos: dict = {}
    erros: list[str] = []
    avisos_locais: list[str] = []
    sem_entrada = 0
    for nota in _paginar(env["entrada.nota"], dominio, "id"):
        if not (nota.xml or "").strip():
            continue
        doc = ler_nfe(nota.xml, situacao="autorizada", ind_emit="1", movimento_id=nota.movimento_id)
        if doc is None:
            erros.append(f"Entrada {nota.chave}: XML não pôde ser lido e a nota não entra na escrituração.")
            continue
        competencia, faltou = _competencia_entrada(env, nota, doc.data)
        if doc.data > fim or not (ini <= competencia <= fim):
            continue
        if faltou:
            sem_entrada += 1
        doc.entrada = competencia
        _acumular(grupos, "55", nota.serie, nota.estado, _valor_xml(nota.xml, "vNF"))
        if nota.chave in por_chave:
            continue
        doc.chave = doc.chave or nota.chave
        _preencher_entrada(env, doc, nota)
        por_chave[doc.chave] = doc
    if sem_entrada:
        avisos_locais.append(
            f"{sem_entrada} entrada(s) sem data de entrada utilizável: o mês usou a data de emissão do XML."
        )
    tz = str(clock.fuso(env))
    dia_xml = _sql_dia_xml()
    competencia = (
        f"CASE WHEN t.confirmado_em IS NOT NULL "
        f"AND (t.confirmado_em AT TIME ZONE %s)::date >= {dia_xml} "
        f"THEN (t.confirmado_em AT TIME ZONE %s)::date ELSE {dia_xml} END"
    )
    where, params = _com_empresa(env, [
        "t.estado = 'confirmada'",
        "t.xml IS NOT NULL",
        "btrim(t.xml) <> ''",
        f"{dia_xml} <= %s",
        f"({competencia}) >= %s",
        f"({competencia}) <= %s",
    ], [fim, tz, tz, ini, tz, tz, fim])
    # A ordem dos %s segue o texto: os dois do CASE no SELECT não existem; no WHERE,
    # DT_DOC <= fim, depois o CASE (fuso, fuso) >= ini, depois o CASE (fuso, fuso) <= fim.
    # Acima passei fim, tz, tz, ini, tz, tz, fim — confiro na execução do teste.
    banco = _grupos(
        env, "entrada_nota",
        "'55', COALESCE(t.serie, ''), COALESCE(t.estado, '')",
        "substring(coalesce(t.xml, '') from %s)::numeric",
        [_padrao("vNF")], where, params,
    )
    avisos, div = _conciliar("entradas", grupos, banco)
    return avisos_locais + avisos, erros + div


def _situacao_dfe(valor) -> str:
    texto = str(valor or "").strip().lower()
    if texto in ("cancelada", "cancelado"):
        return "cancelada"
    if texto in ("denegada", "denegado"):
        return "denegada"
    if texto in ("inutilizada", "inutilizado"):
        return "inutilizada"
    return "autorizada"


def _dfes(env, ini: date, fim: date, por_chave: dict) -> tuple[list[str], list[str]]:
    if "dfe.documento" not in env:
        return [], []
    dia_xml = _sql_dia_xml()
    dominio = Filter.and_(
        _dominio_empresa(env),
        Filter.in_("tipo", ["nfe", "cte"]),
        Raw(f"{dia_xml} >= %s AND {dia_xml} <= %s", (ini, fim)),
    )
    grupos: dict = {}
    erros: list[str] = []
    avisos_locais: list[str] = []
    for rec in _paginar(env["dfe.documento"], dominio, "data_documento, id"):
        xml = rec.xml or ""
        modelo = "57" if rec.tipo == "cte" else "55"
        tags = _tags("cte" if rec.tipo == "cte" else "nfe")
        situacao = _situacao_dfe(rec.situacao)
        if rec.chave in por_chave and not (rec.tipo.startswith("resumo") or "<resNFe" in xml or "<resCTe" in xml):
            # Chave já escriturada: não repete o aviso de resumo.
            pass
        if rec.tipo.startswith("resumo") or "<resNFe" in xml or "<resCTe" in xml:
            _acumular(grupos, modelo, rec.serie, rec.situacao, _valor_xml(xml, *tags))
            if rec.chave not in por_chave:
                avisos_locais.append(f"{rec.chave}: só há resumo, sem o XML completo.")
            continue
        doc = ler_cte(xml, situacao=situacao, ind_emit="1") if rec.tipo == "cte" else ler_nfe(
            xml, situacao=situacao, ind_emit="1")
        if doc is None:
            erros.append(f"DF-e {rec.chave}: XML não pôde ser lido e o documento não entra na escrituração.")
            continue
        if not (ini <= doc.data <= fim):
            continue
        _acumular(grupos, modelo, rec.serie, rec.situacao, _valor_xml(xml, *tags))
        if situacao in ("denegada", "inutilizada"):
            avisos_locais.append(f"DF-e {rec.chave} ({situacao}) fica na conciliação e não é escriturado.")
            continue
        if rec.chave in por_chave:
            continue
        doc.chave = doc.chave or rec.chave
        por_chave[doc.chave] = doc
    where, params = _com_empresa(env, [
        "t.tipo = ANY(%s::text[])",
        f"{dia_xml} >= %s",
        f"{dia_xml} <= %s",
    ], [["nfe", "cte"], ini, fim])
    valor = (
        "CASE WHEN t.tipo = 'cte' "
        "THEN substring(coalesce(t.xml, '') from %s)::numeric "
        "ELSE substring(coalesce(t.xml, '') from %s)::numeric END"
    )
    banco = _grupos(
        env, "dfe_documento",
        "CASE WHEN t.tipo = 'cte' THEN '57' ELSE '55' END, COALESCE(t.serie, ''), COALESCE(t.situacao, '')",
        valor, [_padrao("vTPrest"), _padrao("vNF")], where, params,
    )
    avisos, div = _conciliar("DF-e", grupos, banco)
    return avisos_locais + avisos, erros + div


def coletar(env, ini: date, fim: date) -> tuple[list[Documento], list[str], list[str]]:
    """Documentos do período, avisos e erros. Erro de conciliação ou data nula impede o arquivo."""
    _exigir_empresa(env)
    preencher_datas(env)
    erros = _datas_nulas(env, ini, fim)
    avisos: list[str] = []
    por_chave: dict[str, Documento] = {}
    produtos: dict[str, str] = {}
    a, e = _saidas(env, ini, fim, por_chave, produtos)
    avisos.extend(a)
    erros.extend(e)
    a, e = _entradas(env, ini, fim, por_chave)
    avisos.extend(a)
    erros.extend(e)
    a, e = _dfes(env, ini, fim, por_chave)
    avisos.extend(a)
    erros.extend(e)
    # NFC-e cancelada: o aviso usa a chave que ficou na lista (pode ter sido a da saída).
    docs = sorted(por_chave.values(), key=lambda d: (d.data, d.modelo, d.numero or "", d.chave))
    return docs, avisos, erros
