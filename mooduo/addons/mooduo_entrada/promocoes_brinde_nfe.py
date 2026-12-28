"""Montagem privada de prévia NF-e de brinde, SEM transmissão ou numeração real.

Somente homologação (XML sem assinatura). Nenhuma rota, integração com SEFAZ,
estoque, faturamento ou cobrança chama este módulo. Não reutiliza a NF-e da
venda; depende de uma reserva física/fiscal íntegra. A cópia assinada em teste
usa certificado efêmero e valida o XSD oficial, sem valor fiscal.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP

from psycopg.errors import LockNotAvailable

from mooduo import clock
from mooduo.addons.mooduo_catalogo import promocoes_uso as U
from mooduo.addons.mooduo_core.documentos import cnpj_valido, so_digitos
from mooduo.addons.mooduo_entrada import promocoes_brinde_fiscal as F
from mooduo.addons.mooduo_entrada import promocoes_brindes as P
from mooduo.orm import AccessError

_CENT = Decimal(".01")
_MAX = Decimal("99999999999.99")


def _centavos(v):
    valor = v.quantize(_CENT, ROUND_HALF_UP)
    if not 0 <= valor <= _MAX:
        raise ValueError("Valor fiscal fora do limite do leiaute NF-e.")
    return valor


def _grupo(dados, quantidade):
    if dados is None:
        return None
    g = dict(dados)
    if "base_unitaria" in g:
        base = _centavos(Decimal(g.pop("base_unitaria")) * quantidade)
        aliquota = Decimal(g["aliquota"])
        g.update(base=base, aliquota=aliquota, valor=_centavos(base * aliquota / 100))
    return g


def _item(linha, *, empresa, emitente, destino, dia):
    from mooduo.addons.mooduo_fiscal_br.emissor.nfe import builder as B

    prova = linha["fiscal"]
    aprovacao = prova["aprovacao"]
    m = aprovacao["minuta"]
    p = aprovacao["produto_fiscal"]
    dados = m["dados"]
    if (prova.get("versao") != 1 or not aprovacao.get("aprovacao") or
            m["empresa"] != empresa or m["produto"] != linha["produto"] or p["id"] != linha["produto"] or
            m["ponto"] != linha["ponto"] or prova["destino"] != destino or
            m["crt"] != emitente.crt or m["uf_origem"] != emitente.endereco.uf or
            m["municipio_origem"] != emitente.endereco.cod_municipio or
            (m["uf_destino"], m["municipio_destino"], m["ind_ie"], m["ind_final"]) !=
            (destino["uf"], destino["municipio"], destino["ind_ie"], destino["ind_final"]) or
            not date.fromisoformat(m["inicio"]) <= dia < date.fromisoformat(m["fim"])):
        raise ValueError("Cenário fiscal do brinde divergente ou fora da vigência.")
    normal = F.normalizar({k: v for k, v in dados.items() if k != "versao"},
                          crt=m["crt"], uf_origem=m["uf_origem"], uf_destino=m["uf_destino"],
                          ind_ie=m["ind_ie"], ind_final=m["ind_final"])
    if normal != dados or aprovacao["referencia_rtc"] != F._referencia_rtc(dados, dia):
        raise ValueError("Aprovação fiscal do brinde inválida ou desatualizada.")
    if p["origem"] != dados["icms"]["orig"]:
        raise ValueError("Origem do produto diverge da aprovação fiscal.")
    # O emissor comum atualmente omite IPI sem valor e não soma IPI ao vNF.
    # Não mascarar esse limite nem descartar um IPI explicitamente aprovado.
    if dados["ipi"] is not None:
        raise ValueError("Prévia de brinde com IPI ainda não coberta pelo emissor.")
    qtd = Decimal(P._qtd(linha["quantidade"]))
    if qtd >= Decimal("100000000000"):
        raise ValueError("Quantidade de brinde fora do limite do leiaute NF-e.")
    unit = Decimal(dados["valor_unitario"])
    if _centavos(qtd * unit) <= 0:
        raise ValueError("Valor fiscal total do brinde deve ser positivo em centavos.")
    ibs = None
    if g := dados["ibscbs"]:
        ibs = B.calcular_ibscbs(_centavos(Decimal(g["base_unitaria"]) * qtd),
                                 Decimal(g["ibs_uf"]), Decimal(g["ibs_mun"]), Decimal(g["cbs"]),
                                 cst=g["cst"], c_class_trib=g["c_class_trib"])
    item = B.Item(codigo=p["sku"], descricao=p["nome"], ncm=p["ncm"], cfop=dados["cfop"],
                  unidade=p["unidade"], quantidade=qtd, valor_unitario=unit, cest=p["cest"],
                  ean=p["gtin"] or "SEM GTIN", icms=_grupo(dados["icms"], qtd),
                  pis=_grupo(dados["pis"], qtd), cofins=_grupo(dados["cofins"], qtd), ibscbs=ibs)
    return item, dados["natureza"], dados["fundamento"]


def _montar(linhas, *, empresa, emitente, destinatario, destino, emissao, identidade_reservada=None):
    from mooduo.addons.mooduo_fiscal_br.emissor.nfe import builder as B

    if (not isinstance(emissao, datetime) or emissao.utcoffset() is None or
            not linhas or len(linhas) > 990 or not destinatario.endereco or
            (destinatario.endereco.uf, destinatario.endereco.cod_municipio, destinatario.ind_ie) !=
            (destino["uf"], destino["municipio"], destino["ind_ie"])):
        raise ValueError("Cabeçalho ou quantidade de itens da prévia de brinde inválidos.")
    itens, naturezas, fundamentos = [], set(), []
    for linha in linhas:
        item, natureza, fundamento = _item(linha, empresa=empresa, emitente=emitente,
                                          destino=destino, dia=emissao.date())
        itens.append(item)
        naturezas.add(natureza)
        if fundamento not in fundamentos:
            fundamentos.append(fundamento)
    if len(naturezas) != 1:
        raise ValueError("Naturezas fiscais distintas exigem remessas separadas.")
    _centavos(sum(i.valor_produto for i in itens))
    for grupo in ("icms", "pis", "cofins"):
        for campo in ("base", "valor"):
            _centavos(sum((getattr(i, grupo).get(campo, Decimal(0)) for i in itens), Decimal(0)))
    gs = [i.ibscbs for i in itens if i.ibscbs]
    if gs:
        _centavos(sum(g["base"] for g in gs))
        _centavos(sum(g["v_ibs"] for g in gs))
        for ente in ("ibs_uf", "ibs_mun", "cbs"):
            _centavos(sum(g[ente]["v"] for g in gs))
    info = "PREVIA SEM VALOR FISCAL. " + " | ".join(fundamentos)
    serie, numero, cnf = 999, 1, 12345678
    if identidade_reservada is not None:
        serie, numero, cnf, info = identidade_reservada
        if (not 1 <= serie <= 999 or not 1 <= numero <= 999999999 or
                not 1 <= cnf <= 99999999 or cnf == 12345678 or
                not info.startswith("MOODUO-BRINDE-V1 ")):
            raise ValueError("Identidade reservada inválida para a remessa.")
    if len(info) > 5000:
        raise ValueError("Fundamentos da remessa excedem o leiaute da NF-e.")
    # A prévia mantém identidade fictícia; a montagem interna recebe somente
    # a identidade congelada pelo serviço privado. Nunca assina ou transmite.
    nf = B.NotaFiscal(emitente=emitente, destinatario=destinatario, itens=itens,
                      pagamentos=[B.Pagamento("90", Decimal(0))], numero=numero, serie=serie,
                      codigo_numerico=cnf, modelo=55, ambiente=2, emissao=emissao,
                      natureza=naturezas.pop(), tp_nf=1, fin_nfe=1,
                      id_dest=1 if emitente.endereco.uf == destino["uf"] else 2,
                      ind_final=int(destino["ind_final"]), ind_pres=0, modalidade_frete=9,
                      informacao_complementar=info, fuso=emissao.tzinfo)
    return B.montar(nf)


def _emitente(env):
    from mooduo.addons.mooduo_fiscal_br.emissor.nfe import builder as B

    rows = U._rows(env, "SELECT cnpj,razao_social,inscricao_estadual,crt,logradouro,numero,bairro,"
                       "municipio_ibge,municipio,uf,cep FROM core_company "
                       "WHERE id=%s AND ativo FOR SHARE NOWAIT", (env.company_id,))
    if not rows:
        raise AccessError("Empresa emitente indisponível.")
    r = rows[0]
    cnpj, ie, cep = (so_digitos(r[k]) for k in ("cnpj", "inscricao_estadual", "cep"))
    if (not cnpj_valido(cnpj) or not ie or len(cep) != 8 or
            any(not str(r[k] or "").strip() for k in ("razao_social", "logradouro", "numero", "bairro", "municipio"))):
        raise ValueError("Cadastro fiscal completo do emitente obrigatório para a prévia.")
    endereco = B.Endereco(r["logradouro"], r["numero"], r["bairro"], r["municipio_ibge"],
                          r["municipio"], r["uf"], cep)
    return B.Emitente(cnpj, r["razao_social"], endereco, ie=ie, crt=r["crt"])


def previa_homologacao(env, canal, referencia, *, documento):
    """Retorna XML NÃO assinado e chave fictícia, sem qualquer efeito comercial.

    A transação relê a reserva e seus cadastros. Não aceita emitente,
    destinatário, data de emissão ou dados tributários fornecidos pelo cliente.
    """
    from mooduo.addons.mooduo_fiscal_br.emissor.nfe import builder as B

    try:
        with env.conn.transaction():
            uso = P.revalidar_reserva_fiscal(env, canal, referencia, documento=documento)
            prova, r = P._dados_destino_fiscal(env, documento)
            endereco = B.Endereco(r["logradouro"], r["numero"], r["bairro"], r["municipio_ibge"],
                                  r["cidade"], r["estado"], so_digitos(r["cep"]))
            dest = B.Destinatario(r["cpf_cnpj"], r["nome"], endereco, ind_ie=prova["ind_ie"],
                                  ie=so_digitos(r["inscricao_estadual"]) if prova["ind_ie"] == 1 else "")
            return _montar(uso["snapshot"]["brindes"], empresa=str(env.company_id),
                           emitente=_emitente(env), destinatario=dest, destino=prova,
                           emissao=clock.now().astimezone(clock.fuso(env)))
    except LockNotAvailable as exc:
        raise ValueError("Cadastro fiscal em atualização. Faça uma nova prévia.") from exc
