"""Referências CST/cClassTrib e CBS DF-e publicadas pela SVRS; somente staging.

As planilhas descrevem classes, vigência, indicadores e alíquota documental.
Não são uma regra automática de tributação de produtos nem ordem de pagamento.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import tempfile
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib import parse, request
from zipfile import BadZipFile, ZipFile

PORTAL = "https://dfe-portal.svrs.rs.gov.br/Nfe/Documentos"
CALCULADORA = "https://piloto-cbs.tributos.gov.br/servico/calculadora-consumo/api/calculadora/dados-abertos"
COMUNICADO_20261224 = (
    "https://www.gov.br/receitafederal/pt-br/assuntos/noticias/2026/dezembro/"
    "comunicado-conjunto-receita-federal-do-brasil-2013-rfb-e-comite-gestor-do-ibs-2013-cgibs/"
)
CLASSES_NOME = "IT 2025.002 v.1.80 - cClassTrib.xlsx"
CBS_NOME = "IT 2026.002 v.2.00 - Aliquotas da CBS.xlsx"
LIMITE_BYTES = 8 * 1024 * 1024
LIMITE_DESCOMPACTADO = 32 * 1024 * 1024

CAB_CLASSES = (
    "CST-IBS/CBS", "Descrição CST-IBS/CBS", "cClassTrib", "Nome cClassTrib", "Descrição cClassTrib",
    "LC Redação", "LC 214/25", "Regulamento CBS", "Regulamento IBS", "Tipo de Alíquota", "pRedIBS", "pRedCBS",
    "ind_gTribRegular", "ind_gCredPresOper", "ind_gMonoPadrao", "ind_gMonoReten", "ind_gMonoRet",
    "ind_gpBioDiferenca", "ind_gEstornoCred", "tpRBSN", "tpDoacao", "dIniVig", "dFimVig", "DataAtualização",
    "indNFeABI", "indNFe", "indNFCe", "indCTe", "indCTeOS", "indBPe", "indBPeTA", "indBPeTM", "indNF3e",
    "indNFSe", "indNFSe Via", "indNFCom", "indNFAg", "indNFGas", "indDERE", "indDIR", "indDUIMP", "ANEXO", "Link",
)
CAB_CST = (
    "CST-IBS/CBS", "Descrição CST-IBS/CBS", "ind_gIBSCBS", "ind_gIBSCBSMono", "ind_gRed", "ind_gDif",
    "ind_gTransfCred", "ind_ gCredPresIBSZFM", "ind_gAjusteCompet", "ind_RedutorBC",
)
CAB_CBS = ("Ano", "Alíquota a ser informada nos Documentos Fiscais", "Base Legal", "Data de atualização")
MODELOS_DFE = {55: "indNFe", 65: "indNFCe", 57: "indCTe", 67: "indCTeOS", 91: "indNFSe"}
UFS = set("AC AL AP AM BA CE DF ES GO MA MT MS MG PA PB PR PE PI RJ RN RS RO RR SC SE SP TO".split())
REGIMES = {"real", "presumido", "simples", "simples_excesso", "mei", "normal"}


def _url(nome: str) -> str:
    return "https://dfe-portal.svrs.rs.gov.br/DFE/DownloadArquivoEstatico/?" + parse.urlencode(
        {"sistema": "DFE", "tipoArquivo": 12, "nomeArquivo": nome}
    )


def _json(dado) -> bytes:
    return json.dumps(dado, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()


def _sha(bruto: bytes) -> str:
    return hashlib.sha256(bruto).hexdigest()


class _SemRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def baixar(url: str, *, json_: bool = False) -> bytes:
    """Somente URLs geradas internamente, sem redirecionamento, sem credenciais."""
    if url not in {_url(CLASSES_NOME), _url(CBS_NOME)} and not (
        json_ and url.startswith(CALCULADORA + "/") and parse.urlsplit(url).netloc == "piloto-cbs.tributos.gov.br"
    ):
        raise ValueError("Fonte RTC não autorizada")
    req = request.Request(url, headers={"Accept": "application/json" if json_ else "application/octet-stream",
                                        "User-Agent": "Mooduo-RTC-Referencia/1"})
    with request.build_opener(_SemRedirect()).open(req, timeout=30) as resp:
        if resp.status != 200:
            raise ValueError("Resposta RTC inesperada")
        if json_ and resp.headers.get_content_type() != "application/json":
            raise ValueError("Resposta do piloto não é JSON")
        bruto = resp.read(LIMITE_BYTES + 1)
    if not 0 < len(bruto) <= LIMITE_BYTES:
        raise ValueError("Arquivo RTC fora do limite")
    return bruto


def abrir_excel(bruto: bytes):
    if not 0 < len(bruto) <= LIMITE_BYTES:
        raise ValueError("Planilha RTC fora do limite")
    try:
        with ZipFile(io.BytesIO(bruto)) as z:
            membros = z.infolist()
            if (len(membros) > 200 or sum(m.file_size for m in membros) > LIMITE_DESCOMPACTADO
                    or any(m.flag_bits & 1 or "vbaproject" in m.filename.lower() for m in membros)):
                raise ValueError("Planilha RTC fora do perfil permitido")
    except BadZipFile as exc:
        raise ValueError("Resposta RTC não é XLSX") from exc
    # Dependência opcional da estação de pesquisa, como fontes_oficiais.py.
    from openpyxl import load_workbook

    return load_workbook(io.BytesIO(bruto), read_only=True, data_only=True, keep_links=False)


def _texto(valor, campo, opcional=False):
    if valor is None and opcional:
        return None
    if not isinstance(valor, str) or not valor.strip() or len(valor) > 50000:
        raise ValueError(f"Campo RTC inválido: {campo}")
    return valor.strip()


def _codigo(valor, n):
    # Excel da SVRS contém CST 400 tanto texto quanto inteiro. Permite
    # inteiro somente se já possui a largura esperada; não completa zeros.
    if type(valor) is int:
        valor = str(valor)
    if not isinstance(valor, str) or not re.fullmatch(f"[0-9]{{{n}}}", valor):
        raise ValueError("Código RTC inválido")
    return valor


def _data(valor, opcional=False):
    if valor is None and opcional:
        return None
    if isinstance(valor, datetime):
        if valor.time() != datetime.min.time():
            raise ValueError("Data RTC com hora inesperada")
        return valor.date().isoformat()
    if type(valor) is date:
        return valor.isoformat()
    raise ValueError("Data RTC ausente ou inválida")


def _inteiro(valor, possibilidades):
    if type(valor) is not int or valor not in possibilidades:
        raise ValueError("Indicador RTC inválido")
    return valor


def _percentual(valor, multiplicador=1):
    if type(valor) not in (int, float, Decimal):
        raise ValueError("Percentual RTC inválido")
    try:
        n = Decimal(str(valor)) * Decimal(multiplicador)
    except InvalidOperation as exc:
        raise ValueError("Percentual RTC inválido") from exc
    if not n.is_finite() or not 0 <= n <= 100:
        raise ValueError("Percentual RTC fora do limite")
    return format(n.normalize(), "f")


def _tabela(linhas, cab):
    it = iter(linhas)
    primeiro = tuple(next(it, ()))
    if primeiro[:len(cab)] != cab or any(v is not None for v in primeiro[len(cab):]):
        raise ValueError("Cabeçalho RTC alterado; conferir nova versão oficial")
    for linha in it:
        if not any(v is not None for v in linha):
            continue
        if len(linha) < len(cab) or any(v is not None for v in linha[len(cab):]):
            raise ValueError("Colunas RTC inesperadas")
        yield dict(zip(cab, linha))


def interpretar_classes(linhas_classes, linhas_cst, *, minimo_classes=150, minimo_cst=15) -> dict:
    csts, classes = {}, {}
    rodape = []
    legenda = ["Legenda:", "0 = Não é permitido", "1 = Exige"]
    for r in _tabela(linhas_cst, CAB_CST):
        if r["CST-IBS/CBS"] is None:
            if (len(rodape) >= len(legenda) or r["Descrição CST-IBS/CBS"] != legenda[len(rodape)]
                    or any(r[k] is not None for k in CAB_CST[2:])):
                raise ValueError("Rodapé CST inesperado")
            rodape.append(r["Descrição CST-IBS/CBS"])
            continue
        if rodape:
            raise ValueError("Registro CST após legenda")
        cst = _codigo(r["CST-IBS/CBS"], 3)
        if cst in csts:
            raise ValueError("CST duplicado")
        csts[cst] = {"descricao": _texto(r["Descrição CST-IBS/CBS"], "Descrição CST"),
                     "indicadores": {k: _inteiro(r[k], {0, 1}) for k in CAB_CST[2:]}}
    if rodape and rodape != legenda:
        raise ValueError("Legenda CST incompleta")
    for r in _tabela(linhas_classes, CAB_CLASSES):
        cst, classe = _codigo(r["CST-IBS/CBS"], 3), _codigo(r["cClassTrib"], 6)
        if classe in classes or classe[:3] != cst or cst not in csts:
            raise ValueError("cClassTrib duplicado ou incompatível com CST")
        inicio, fim, atualizado = _data(r["dIniVig"]), _data(r["dFimVig"], True), _data(r["DataAtualização"])
        if fim and fim < inicio:
            raise ValueError("Intervalo de vigência RTC inválido")
        classes[classe] = {
            "cst": cst, "nome": _texto(r["Nome cClassTrib"], "Nome"),
            "descricao": _texto(r["Descrição cClassTrib"], "Descrição"), "tipo_aliquota": _texto(r["Tipo de Alíquota"], "Tipo"),
            "fundamento": {k: _texto(r[k], k, True) for k in CAB_CLASSES[5:9]},
            "fonte_legal_informada": _texto(r["Link"], "Link"),
            "anexo": None if r["ANEXO"] is None else _inteiro(r["ANEXO"], range(1, 1_000_000)),
            "reducao_ibs_pct": _percentual(r["pRedIBS"]), "reducao_cbs_pct": _percentual(r["pRedCBS"]),
            "vigencia_inicio": inicio, "vigencia_fim": fim, "atualizado_em": atualizado,
            "indicadores": {k: _inteiro(r[k], {0, 1}) for k in CAB_CLASSES[12:19] + CAB_CLASSES[24:41]},
            "receita_simples": _inteiro(r["tpRBSN"], {0, 1, 2, 3, 4, 5, 9}),
            "doacao": _inteiro(r["tpDoacao"], {0, 1, 2}),
        }
    if len(classes) < minimo_classes or len(csts) < minimo_cst:
        raise ValueError("Tabela RTC possivelmente incompleta")
    return {"csts": csts, "classes": classes}


def interpretar_cbs(linhas) -> dict:
    it = iter(linhas)
    titulo = tuple(next(it, ()))
    if not titulo or titulo[0] != "Contribuição Sobre Bens e Serviços - CBS":
        raise ValueError("Título CBS inesperado")
    dados = {}
    for r in _tabela(it, CAB_CBS):
        ano = _inteiro(r["Ano"], range(2026, 2100))
        if str(ano) in dados:
            raise ValueError("Ano CBS repetido")
        dados[str(ano)] = {
            "aliquota_documental_pct": _percentual(r[CAB_CBS[1]], 100),
            "fundamento": _texto(r["Base Legal"], "Base Legal"),
            "atualizado_em": _data(r["Data de atualização"], True),
        }
    if not {"2026", "2027"} <= dados.keys():
        raise ValueError("Referências CBS 2026 e 2027 ausentes")
    # Fontes da versão 2.00 e comunicado oficial conferidos em 27/12.
    # Uma alteração futura exige leitura do ato, não substituição silenciosa.
    if dados["2026"]["aliquota_documental_pct"] != "0.9" or dados["2027"]["aliquota_documental_pct"] != "10.4":
        raise ValueError("Alíquotas divergentes da versão oficial revisada")
    return dados


def _buscar_aba(workbook, prefixo):
    candidatos = [w for w in workbook if w.title.startswith(prefixo)]
    if len(candidatos) != 1:
        raise ValueError(f"Aba RTC ausente/ambígua: {prefixo}")
    return candidatos[0].values


def coletar_tabelas(bruto_classes: bytes, bruto_cbs: bytes, *, origem: str) -> dict:
    w = abrir_excel(bruto_classes)
    try:
        tabelas = interpretar_classes(_buscar_aba(w, "cClass "), _buscar_aba(w, "CST "))
    finally:
        w.close()
    w = abrir_excel(bruto_cbs)
    try:
        if len(w.sheetnames) != 1:
            raise ValueError("Planilha CBS com abas inesperadas")
        tabelas["cbs_documental"] = interpretar_cbs(w.active.values)
    finally:
        w.close()
    return {
        "versao_formato": 1, "origem": origem, "portal": PORTAL, "comunicado_transicao": COMUNICADO_20261224,
        "fontes": {"classes": {"versao": "1.80", "url": _url(CLASSES_NOME), "sha256": _sha(bruto_classes)},
                   "cbs": {"versao": "2.00", "url": _url(CBS_NOME), "sha256": _sha(bruto_cbs)}},
        "sha256_conteudo": _sha(_json(tabelas)), "dados": tabelas, "publicacao_automatica": False,
    }


def consultar_piloto(ncm: str, classe: str, dia: date) -> dict:
    """Um par explicitamente indicado, não busca exaustiva sobre milhares de NCMs."""
    _codigo(ncm, 8)
    _codigo(classe, 6)
    iso = dia.isoformat()
    rotas = {
        "versao": CALCULADORA + "/versao",
        "elegibilidade": CALCULADORA + "/classificacoes-tributarias/ncm-aplicavel?" + parse.urlencode(
            {"cClassTrib": classe, "ncm": ncm, "dataOcorrenciaFatoGerador": iso}),
        "aliquota": CALCULADORA + "/aliquota-uniao?" + parse.urlencode({"data": iso}),
    }
    saida = {}
    for nome, url in rotas.items():
        bruto = baixar(url, json_=True)
        valor = json.loads(bruto)
        if not isinstance(valor, dict):
            raise ValueError("Contrato piloto inesperado")
        saida[nome] = valor
    versao_final = json.loads(baixar(rotas["versao"], json_=True))
    if not isinstance(versao_final, dict) or versao_final != saida["versao"]:
        raise ValueError("Versão do piloto mudou durante a consulta; repetir a coleta.")
    return saida


def _aliquota_piloto(a: dict, db_data: date) -> tuple[str, str]:
    """Comparação documental auxiliar, sem resolver alíquotas legais.

    O contrato publicado em 31/12 distingue referência, própria e forma
    de aplicação. Não combinar percentuais, nem presumir lei específica.
    """
    if not isinstance(a, dict):
        raise ValueError("Contrato de alíquota inválido")
    ref, propria = a.get("aliquotaReferencia"), a.get("aliquotaPropria")
    if a.get("formaAplicacao") is not None:
        raise ValueError("Composição de alíquotas exige revisão específica")
    if ref is None and propria is None:
        raise ValueError("Alíquota ausente")
    if ref is not None and propria is not None:
        ref_pct, propria_pct = _percentual(ref), _percentual(propria)
        if ref_pct != propria_pct:
            raise ValueError("Referência e própria distintas sem regra validada")
        return ref_pct, "referencia_e_propria_coincidentes"
    if ref is not None:
        if db_data < date(2026, 12, 31):
            raise ValueError("Resposta somente referência anterior à revisão do contrato")
        return _percentual(ref), "referencia"
    return _percentual(propria), "propria"


def conferir_candidato(tabelas: dict, *, ncm: str, cst: str, classe: str, dia: date, modelo: int,
                       regime: str, uf_origem: str, uf_destino: str, operacao: str, piloto: dict) -> dict:
    """Somente compatibilidade técnica da referência proposta, nunca classificação definitiva."""
    _codigo(ncm, 8)
    _codigo(cst, 3)
    _codigo(classe, 6)
    if modelo not in MODELOS_DFE or regime not in REGIMES or uf_origem not in UFS or uf_destino not in UFS:
        raise ValueError("Contexto da operação não reconhecido")
    if operacao not in ("venda_interna", "venda_interestadual"):
        raise ValueError("Operação não contemplada")
    motivos = []
    if (operacao == "venda_interna") != (uf_origem == uf_destino):
        motivos.append("operacao_uf_inconsistente")
    if operacao != "venda_interna":
        motivos.append("regra_interna_nao_aplicavel")
    ref = tabelas["classes"].get(classe)
    iso = dia.isoformat()
    if not ref or ref["cst"] != cst:
        motivos.append("cst_cclass_incompativel")
    elif (ref["vigencia_inicio"] > iso or ref["vigencia_fim"] and ref["vigencia_fim"] < iso
          or ref["indicadores"][MODELOS_DFE[modelo]] != 1):
        motivos.append("classe_inativa_ou_dfe_nao_permitido")
    e = piloto.get("elegibilidade", {})
    if (e.get("ncm") != ncm or e.get("cClassTrib") != classe or e.get("dataOcorrenciaFatoGerador") != iso
            or e.get("valido") is not True):
        motivos.append("elegibilidade_nao_confirmada")
    v = piloto.get("versao", {})
    a = piloto.get("aliquota", {})
    ano = tabelas["cbs_documental"].get(str(dia.year), {})
    # Piloto oferece prova auxiliar, não referência de alíquota. Um conflito
    # ou ausência também impede considerar esse par tecnicamente revisado.
    fonte_aliquota = None
    if (not isinstance(v, dict) or not v.get("versaoDb") or not v.get("versaoApp") or not v.get("dataVersaoDb")
            or not ano or not isinstance(a, dict)
            or (a.get("aliquotaPropria") is None and a.get("aliquotaReferencia") is None)):
        motivos.append("fonte_piloto_sem_versao_ou_aliquota")
    else:
        try:
            db_data = date.fromisoformat(v["dataVersaoDb"])
            if dia.year == 2027 and db_data < date(2026, 12, 24):
                motivos.append("piloto_anterior_ao_comunicado_transicao")
            percentual, fonte_aliquota = _aliquota_piloto(a, db_data)
            if percentual != ano["aliquota_documental_pct"]:
                motivos.append("aliquota_piloto_divergente_da_oficial")
        except (ValueError, TypeError):
            motivos.append("fonte_piloto_invalida")
    # Necessidade de avaliar produto, benefícios, papel do contribuinte,
    # regime de IBS/CBS (opção regular do Simples), operação e fundamento.
    # Nem compatibilidade técnica permite escrever uma regra no cadastro.
    return {
        "ncm": ncm, "cst": cst, "classe": classe, "data": iso, "modelo": modelo, "regime": regime,
        "operacao": operacao, "uf_origem": uf_origem, "uf_destino": uf_destino,
        "compatibilidade_tecnica": not motivos, "motivos": motivos, "fonte_aliquota_piloto": fonte_aliquota,
        "exige_validacao_legal": True, "aplicar_automaticamente": False,
    }


def _ler(path: Path) -> bytes:
    with path.open("rb") as f:
        b = f.read(LIMITE_BYTES + 1)
    if len(b) > LIMITE_BYTES:
        raise ValueError("Arquivo RTC fora do limite")
    return b


def estagiar(pacote: dict, diretorio: Path) -> Path:
    bruto = _json(pacote)
    diretorio.mkdir(parents=True, exist_ok=True)
    destino = diretorio / f"rtc-referencia-{_sha(bruto)}.json"
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=diretorio, prefix=".rtc-", delete=False) as f:
            temp = Path(f.name)
            f.write(bruto)
            f.flush()
            os.fsync(f.fileno())
        try:
            os.link(temp, destino)
        except FileExistsError:
            if _ler(destino) != bruto:
                raise ValueError("Manifesto RTC divergente")
        return destino
    finally:
        if temp:
            temp.unlink(missing_ok=True)


def principal(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--saida", required=True, type=Path)
    p.add_argument("--classes", type=Path)
    p.add_argument("--cbs", type=Path)
    args = p.parse_args(argv)
    try:
        if bool(args.classes) != bool(args.cbs):
            raise ValueError("Informe as duas planilhas ou nenhuma")
        raw1 = _ler(args.classes) if args.classes else baixar(_url(CLASSES_NOME))
        raw2 = _ler(args.cbs) if args.cbs else baixar(_url(CBS_NOME))
        pacote = coletar_tabelas(raw1, raw2, origem="arquivo_fornecido" if args.classes else "download_svrs")
        destino = estagiar(pacote, args.saida)
    except (OSError, ValueError, TypeError, KeyError, ImportError) as exc:
        p.exit(2, f"Referência RTC não atualizada: {exc}\n")
    print(json.dumps({"manifesto": str(destino), "classes": len(pacote["dados"]["classes"]),
                      "csts": len(pacote["dados"]["csts"]), "sha256_conteudo": pacote["sha256_conteudo"],
                      "cbs_documental": pacote["dados"]["cbs_documental"],
                      "publicacao_automatica": False}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(principal())
