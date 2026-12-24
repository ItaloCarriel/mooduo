"""Conferência local de um CANDIDATO à conciliação fiscal de brinde.

Não emite, consulta SEFAZ, grava protocolo, movimenta estoque ou confirma
a utilização. Sem a futura intenção de emissão protegida e a prova do
autorizador, a coerência local não é autorização para consumir o hold.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from uuid import UUID

from lxml import etree
from psycopg.errors import LockNotAvailable

from mooduo import clock
from mooduo.addons.mooduo_catalogo import promocoes_uso as U
from mooduo.addons.mooduo_core.documentos import so_digitos
from mooduo.addons.mooduo_entrada import promocoes_brinde_nfe as N
from mooduo.addons.mooduo_entrada import promocoes_brindes as P

_ORIGEM = "catalogo.promocao.brinde"
_NS = "http://www.portalfiscal.inf.br/nfe"
_DSIG = "http://www.w3.org/2000/09/xmldsig#"
NFE = f"{{{_NS}}}"
DS = f"{{{_DSIG}}}"
_MAX_XML = 16 * 1024 * 1024


def _xml(conteudo, raiz):
    if isinstance(conteudo, str):
        conteudo = conteudo.encode("utf-8")
    if not isinstance(conteudo, bytes) or not 0 < len(conteudo) <= _MAX_XML:
        raise ValueError("XML fiscal ausente ou fora do limite.")
    try:
        xml = etree.fromstring(conteudo, parser=etree.XMLParser(resolve_entities=False, no_network=True,
                                                               load_dtd=False, recover=False))
    except etree.XMLSyntaxError as exc:
        raise ValueError("XML fiscal inválido.") from exc
    if xml.tag != NFE + raiz or xml.getroottree().docinfo.doctype:
        raise ValueError("XML fiscal fora do formato esperado.")
    return xml


def _texto(elem, nome):
    tags = elem.findall(NFE + nome)
    if len(tags) != 1 or not tags[0].text:
        raise ValueError(f"Campo fiscal obrigatório ou duplicado: {nome}.")
    return tags[0].text


def _um(elem, nome):
    nodes = elem.findall(NFE + nome)
    if len(nodes) != 1:
        raise ValueError(f"Grupo fiscal obrigatório ou duplicado: {nome}.")
    return nodes[0]


def _arvore(elem):
    # Compara todo conteúdo/atributos de grupos, sem depender de prefixo de
    # namespace. Exige mesma ordem e valores explícitos do builder.
    return (elem.tag, tuple(sorted(elem.attrib.items())), elem.text or "", tuple(_arvore(x) for x in elem))


def _vinculo(uso):
    conteudo = json.dumps(
        {"id": str(uso["id"]), "empresa": str(uso["company_id"]),
         "impressao": uso["impressao"], "snapshot": uso["snapshot"]},
        ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False,
    )
    return hashlib.sha256(conteudo.encode()).hexdigest()


def _informacao(uso):
    fundamentos = list(dict.fromkeys(
        b["fiscal"]["aprovacao"]["minuta"]["dados"]["fundamento"]
        for b in uso["snapshot"]["brindes"]
    ))
    info = f"MOODUO-BRINDE-V1 {_vinculo(uso)} | " + " | ".join(fundamentos)
    if len(info) > 5000:
        raise ValueError("Fundamento e vínculo da remessa excedem o leiaute NF-e.")
    return info


def _conferir(uso, registro, *, ambiente, emitente, destinatario, destino, agora):
    """Somente coerência estrutural/criptográfica de registros locais.

    O certificado embutido permite verificar integridade, não prova sua
    identidade ICP-Brasil nem que a SEFAZ efetivamente autorizou o XML.
    Este retorno não autoriza alteração comercial ou física.
    """
    from mooduo.addons.mooduo_fiscal_br.emissor.nfe import builder as B
    from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import assinatura, matriz, xsd
    from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroFiscal

    if (uso["estado"] != "reservado" or registro["company_id"] != uso["company_id"] or
            registro["origem_modelo"] != _ORIGEM or str(registro["origem_id"]) != str(uso["id"]) or
            registro["documento"] != "nfe" or registro["modelo"] != 55 or registro["ambiente"] != ambiente or
            ambiente not in (1, 2) or registro["tp_emis"] != 1 or registro["situacao"] != "autorizada" or
            registro["cstat"] not in (100, 150) or registro.get("data_cancelamento") or
            not re.fullmatch(r"[0-9]{44}", registro["chave"] or "") or
            not re.fullmatch(r"[0-9]{15}", registro["protocolo"] or "") or not registro["pacote_xsd"]):
        raise ValueError("Registro fiscal não corresponde à reserva autorizada.")
    chave = registro["chave"]
    proc = _xml(registro["xml_autorizado"], "nfeProc")
    assinada = _xml(registro["xml_assinado"], "NFe")
    nfe = _um(proc, "NFe")
    inf = _um(nfe, "infNFe")
    ide = _um(inf, "ide")
    prot = _um(_um(proc, "protNFe"), "infProt")
    if _arvore(nfe) != _arvore(assinada):
        raise ValueError("XML assinado diverge do XML autorizado local.")
    if (inf.get("Id") != "NFe" + chave or _texto(prot, "chNFe") != chave or
            _texto(prot, "nProt") != registro["protocolo"] or
            _texto(prot, "cStat") != str(registro["cstat"]) or
            _texto(prot, "tpAmb") != str(ambiente) or _texto(ide, "tpAmb") != str(ambiente) or
            _texto(ide, "mod") != "55" or _texto(ide, "tpEmis") != "1"):
        raise ValueError("Protocolo fiscal, chave ou ambiente divergente.")
    sig = nfe.findall(DS + "Signature")
    refs = sig[0].findall(f"{DS}SignedInfo/{DS}Reference") if len(sig) == 1 else []
    if (len(refs) != 1 or refs[0].get("URI") != "#NFe" + chave or
            refs[0].findtext(DS + "DigestValue") != _texto(prot, "digVal")):
        raise ValueError("Digest de autorização não corresponde ao XML assinado.")
    try:
        emissao = datetime.fromisoformat(_texto(ide, "dhEmi"))
        recebimento = datetime.fromisoformat(_texto(prot, "dhRecbto"))
        serie, numero, cnf = (int(_texto(ide, k)) for k in ("serie", "nNF", "cNF"))
        if (emissao.utcoffset() is None or recebimento.utcoffset() is None or
                not uso["reservado_em"].replace(microsecond=0) <= emissao <= recebimento <= agora or
                registro["serie"] != serie or registro["numero"] != numero or
                (serie, numero, cnf) == (999, 1, 12345678) or
                B.chave_acesso(emitente.endereco.uf, emissao, emitente.cnpj, 55, serie, numero, 1, cnf) != chave):
            raise ValueError("Data, numeração ou chave fiscal inválida ou de prévia.")
        if matriz.pacote_vigente("nfe", recebimento).id != registro["pacote_xsd"]:
            raise ValueError("Pacote XSD não corresponde à data da autorização.")
        xsd.validar(proc, "nfe", "proc", pacote=registro["pacote_xsd"])
        if assinatura.verificar(assinada):
            raise ValueError("Assinatura da NF-e não está íntegra.")
    except ErroFiscal as exc:
        raise ValueError("Falha na validação local do XML autorizado.") from exc
    _conferir_conteudo(uso, inf, ide, chave, ambiente=ambiente, emitente=emitente,
                       destinatario=destinatario, destino=destino, emissao=emissao)
    return {
        "estado": "coerente_localmente", "ambiente": ambiente,
        "emitido_id": str(registro["id"]), "uso_id": str(uso["id"]),
        "vinculo": _vinculo(uso),
        "sha256_xml": hashlib.sha256(registro["xml_autorizado"].encode("utf-8")).hexdigest(),
        "permite_consumir": False,
    }


def _conferir_conteudo(uso, inf, ide, chave, *, ambiente, emitente, destinatario, destino, emissao):
    """Compara o conteúdo da remessa antes ou depois da comunicação."""
    # O mesmo recorte aprovado do builder é usado para comparar, nunca
    # para emitir. Nenhum XML de homologação é promovido à produção.
    linhas = uso["snapshot"]["brindes"]
    esperado, _ = N._montar(linhas, empresa=str(uso["company_id"]), emitente=emitente,
                            destinatario=destinatario, destino=destino, emissao=emissao)
    ein = _um(esperado, "infNFe")
    if ambiente == 1:
        _um(_um(ein, "dest"), "xNome").text = destinatario.nome
        _um(_um(ein.findall(NFE + "det")[0], "prod"), "xProd").text = linhas[0]["fiscal"]["aprovacao"]["produto_fiscal"]["nome"]
    _um(_um(ein, "infAdic"), "infCpl").text = _informacao(uso)
    for tag in ("emit", "dest", "total", "transp", "pag", "infAdic"):
        if _arvore(_um(inf, tag)) != _arvore(_um(ein, tag)):
            raise ValueError(f"Grupo {tag} diverge da reserva fiscal de brinde.")
    if [_arvore(e) for e in inf.findall(NFE + "det")] != [_arvore(e) for e in ein.findall(NFE + "det")]:
        raise ValueError("Itens ou tributos divergem da reserva fiscal de brinde.")
    # Não aceitar referências, grupos de cobrança, frete, adicionais ou
    # outras estruturas estranhas ao recorte de remessa que foi aprovado.
    if [e.tag for e in inf] != [e.tag for e in ein]:
        raise ValueError("Grupos adicionais não previstos na remessa de brinde.")
    ei = _um(ein, "ide")
    ignorar = {"cNF", "serie", "nNF", "dhEmi", "cDV", "tpAmb"}
    if ([_arvore(e) for e in ide if etree.QName(e).localname not in ignorar] !=
            [_arvore(e) for e in ei if etree.QName(e).localname not in ignorar]):
        raise ValueError("Cabeçalho da NF-e diverge da operação fiscal aprovada.")
    if _texto(ide, "cDV") != chave[-1]:
        raise ValueError("Dígito verificador da NF-e divergente.")

def conferir_candidato(env, canal, referencia, *, documento):
    """Lê exclusivamente o documento fiscal localizado pela origem da reserva.

    Não aceita XML, chave, protocolo ou ambiente enviados pelo cliente.
    Retorno serve somente à conciliação futura; não prova autorização atual.
    """
    from mooduo.addons.mooduo_fiscal_br.emissor.nfe import builder as B
    from mooduo.addons.mooduo_fiscal_br.servico import ambiente_configurado

    try:
        with env.conn.transaction():
            uso = P.revalidar_reserva_fiscal(env, canal, referencia, documento=documento)
            if not env.conn.execute("SELECT to_regclass('fiscal_emitido')").fetchone()[0]:
                raise ValueError("Emissor fiscal não instalado.")
            rows = U._rows(env, "SELECT * FROM fiscal_emitido WHERE company_id=%s AND origem_modelo=%s "
                                "AND origem_id=%s FOR UPDATE NOWAIT", (env.company_id, _ORIGEM, UUID(str(uso["id"]))))
            if len(rows) != 1:
                raise ValueError("Nenhum documento fiscal exclusivo de brinde ou origem ambígua.")
            reg = rows[0]
            # O emissor guarda 104 para o lote processado e o cStat
            # individual no registro/protocolo. Uma tentativa não é garantia.
            if not env.conn.execute(
                "SELECT 1 FROM fiscal_tentativa WHERE company_id=%s AND documento='nfe' AND chave=%s "
                "AND ((etapa='autorizacao' AND cstat=104) OR (etapa='consulta' AND cstat IN (100,150))) "
                "AND http>0 FOR SHARE NOWAIT", (env.company_id, reg["chave"])
            ).fetchone():
                raise ValueError("Sem histórico de comunicação fiscal do documento.")
            if env.conn.execute(
                "SELECT 1 FROM fiscal_evento WHERE company_id=%s AND documento='nfe' AND chave=%s "
                "AND tp_evento='110111' FOR SHARE NOWAIT", (env.company_id, reg["chave"])
            ).fetchone():
                raise ValueError("Documento com evento de cancelamento requer conciliação.")
            destino, r = P._dados_destino_fiscal(env, documento)
            end = B.Endereco(r["logradouro"], r["numero"], r["bairro"], r["municipio_ibge"],
                             r["cidade"], r["estado"], so_digitos(r["cep"]))
            dest = B.Destinatario(r["cpf_cnpj"], r["nome"], end, ind_ie=destino["ind_ie"],
                                  ie=so_digitos(r["inscricao_estadual"]) if destino["ind_ie"] == 1 else "")
            return _conferir(uso, reg, ambiente=ambiente_configurado(env), emitente=N._emitente(env),
                             destinatario=dest, destino=destino, agora=clock.now())
    except LockNotAvailable as exc:
        raise ValueError("Documento fiscal em atualização. Revise após a conclusão.") from exc
