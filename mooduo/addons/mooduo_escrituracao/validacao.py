"""O que impede o TXT. O PVA continua sendo a conferência manual do leiaute."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from mooduo.orm import Filter
from mooduo.rtc_calendario import INICIO_COBRANCA_2027

from .documento import Documento
from .leiautes.efd_contribuicoes import apuracao as AP

MSG_SIMPLES_CONTRIB = ("Simples Nacional não entrega EFD-Contribuições: empresa do Simples ou MEI apura PIS e COFINS "
                       "no DAS. O arquivo não é gerado para este regime.")


def digito_chave(chave: str) -> int | None:
    if len(chave) != 44 or not chave.isdigit():
        return None
    soma, peso = 0, 2
    for ch in reversed(chave[:43]):
        soma += int(ch) * peso
        peso = 2 if peso == 9 else peso + 1
    resto = soma % 11
    return 0 if resto < 2 else 11 - resto


def _regime(empresa, tipo: str = "icms_ipi") -> tuple[list[str], list[str], str]:
    erros, avisos = [], []
    regime = empresa.regime_tributario or ""
    if tipo == "contribuicoes" and regime in ("simples", "simples_excesso", "mei"):
        erros.append(MSG_SIMPLES_CONTRIB)          # bloqueia mesmo com a marca de obrigada
    elif regime == "mei":
        erros.append("MEI não gera EFD.")
    elif regime == "normal":
        erros.append("O regime da empresa ainda é o valor antigo. Escolha Lucro Presumido ou Lucro Real no cadastro.")
    elif regime in ("simples", "simples_excesso"):
        avisos.append("Simples Nacional marcado como obrigado. Confira no PVA se a empresa realmente entrega esta EFD.")
    return erros, avisos, regime


def _pis_cofins_item(doc, it, regime: str, excecoes: dict[str, bool] | None, erros: list[str], avisos: list[str]):
    """CST por direção, CFOP da tabela oficial, monofásico (CST 04) e natureza da receita."""
    ref = f"Documento {doc.numero}, item {it.num}"
    if AP.eh_saida_propria(doc):
        for nome, cst in (("PIS", it.cst_pis), ("COFINS", it.cst_cofins or it.cst_pis)):
            if cst and cst.zfill(2) not in AP.CST_SAIDA:
                erros.append(f"{ref}: CST de {nome} {cst} não é de saída (01 a 09, 49 ou 99).")
        gera = True if doc.modelo == "nfse" else AP.gera_receita(it.cfop, doc.data, excecoes)
        if gera is None:
            erros.append(f"{ref}: CFOP {it.cfop or '(vazio)'} não está na tabela de CFOP que geram receita. "
                         "Revisar com o Fiscal; CFOP desconhecido não entra na apuração.")
            return
        if not gera:
            return
        cst = AP.cst_saida(it)
        if cst in AP.CST_RECUSADO_SAIDA:
            erros.append(f"{ref}: CST {cst} de PIS/COFINS ainda não é apurado no bloco M. Revisar com o Fiscal.")
        if cst == "04" and (it.pis > 0 or it.cofins > 0):
            erros.append(f"{ref}: CST 04 (monofásico na revenda) não pode ter PIS ou COFINS destacado.")
        if cst in AP.CST_DESONERADA and not (it.nat_rec.isdigit() and len(it.nat_rec) == 3):
            erros.append(f"{ref} ({it.cod}, NCM {it.ncm or 'sem NCM'}): CST {cst} sem natureza da receita "
                         "(3 números). Informe no cadastro do produto.")
        if cst in AP.CST_DEBITO and it.bc_pis > 0 and it.pis == 0:
            avisos.append(f"{ref}: CST {cst} com base de PIS e sem valor destacado.")
        return
    if doc.ind_oper == "0":
        cst = AP.cst_entrada(it)
        if cst and cst not in AP.CST_ENTRADA:
            erros.append(f"{ref}: CST de entrada {cst} não é do adquirente (50 a 56, 60 a 66, 70 a 75, 98 ou 99). "
                         "O CST do fornecedor não vale na entrada: lance a nota pela Entrada ou ajuste o cadastro.")
        if regime == "presumido" and cst in AP.CST_CREDITO:
            erros.append(f"{ref}: Lucro Presumido é cumulativo e a entrada está com CST {cst}, que gera crédito.")


def conferir(env, *, tipo: str, ini: date, fim: date, finalidade: str, docs: list[Documento],
             empresa, contabilista, excecoes_cfop: dict[str, bool] | None = None) -> tuple[list[str], list[str]]:
    erros, avisos, regime = _regime(empresa, tipo)
    if tipo == "icms_ipi" and regime in ("simples", "simples_excesso") and not empresa.escrituracao_obrigada_icms:
        erros.append("Simples Nacional só gera a EFD ICMS/IPI se a empresa estiver marcada como obrigada.")
    if tipo == "icms_ipi" and ini.year < 2026:
        erros.append("Competência de 2025 usa o leiaute 019, e esse pacote ainda não está neste Mooduo.")
    if tipo == "icms_ipi" and ini.year > 2026:
        erros.append(f"Não há pacote de leiaute da EFD ICMS/IPI para {ini.year}. O pacote instalado é o 020, de 2026.")
    if tipo == "contribuicoes" and ini.year < 2020:
        erros.append("A EFD Contribuições deste pacote vale para fatos geradores a partir de 01/01/2020.")
    if tipo == "contribuicoes" and ini < INICIO_COBRANCA_2027 <= fim:
        erros.append("Separe as competências da EFD Contribuições antes e depois de 01/03/2027.")
    if tipo == "contribuicoes" and ini >= INICIO_COBRANCA_2027 and finalidade == "original" and docs:
        erros.append("A partir de 01/03/2027 este pacote da EFD Contribuições não apura fato gerador novo. "
                     "Cabe retificadora ou escrituração sem documento novo. "
                     "Regimes específicos de transição ainda precisam de revisão.")
    if not (empresa.inscricao_estadual or "").strip():
        erros.append("A empresa está sem inscrição estadual. Informe o número ou ISENTO.")
    if len("".join(ch for ch in (empresa.municipio_ibge or "") if ch.isdigit())) != 7:
        erros.append("A empresa está sem o código IBGE do município (7 números).")
    if tipo == "icms_ipi" and empresa.escrituracao_perfil not in ("A", "B", "C"):
        erros.append("Informe o perfil do declarante (A, B ou C) na aba Fiscal da empresa.")
    if contabilista is None:
        erros.append("Informe o contabilista: nome, CPF e CRC.")
    else:
        if not (contabilista.nome and contabilista.cpf and contabilista.crc):
            erros.append("O contabilista precisa de nome, CPF e CRC.")
    if empresa.escrituracao_incluir_ibs and any(it.ibs or it.cbs or it.imposto_seletivo for d in docs for it in d.itens):
        avisos.append("A marca de incluir IBS, CBS e IS está ligada. O leiaute deste ano não tem registro para eles; "
                      "os valores não foram escritos.")
    if tipo == "icms_ipi" and (empresa.escrituracao_atividade or "1") != "0" and any(d.vl_ipi for d in docs if not d.so_reforma):
        avisos.append("Há IPI no período e a atividade não é industrial. O bloco E não apura IPI.")

    vistos: dict[str, str] = {}
    for doc in docs:
        if doc.so_reforma and doc.modelo in ("55", "65"):
            avisos.append(f"{doc.chave}: documento só com IBS/CBS/IS, fora do C100.")
            continue
        if doc.modelo in ("55", "65", "57"):
            dv = digito_chave(doc.chave)
            if dv is None or str(dv) != doc.chave[-1]:
                erros.append(f"{doc.chave or doc.numero}: chave com dígito verificador inválido.")
        if doc.situacao != "autorizada":
            continue
        if doc.modelo == "55" and (doc.participante is None or not (doc.participante.cnpj or doc.participante.cpf)):
            erros.append(f"NF-e {doc.numero}: participante sem CNPJ ou CPF.")
        soma = Decimal("0")
        for it in doc.itens:
            if doc.modelo in ("55", "65", "57"):
                if len(it.cfop) != 4:
                    erros.append(f"Documento {doc.numero}, item {it.num}: CFOP ausente.")
                elif doc.ind_oper == "0" and it.cfop[0] not in "123":
                    erros.append(f"Documento {doc.numero}, item {it.num}: CFOP {it.cfop} não é de entrada.")
                elif doc.ind_oper == "1" and it.cfop[0] not in "567":
                    erros.append(f"Documento {doc.numero}, item {it.num}: CFOP {it.cfop} não é de saída.")
                if doc.modelo == "55" and len(it.cst_icms) < 3:
                    erros.append(f"NF-e {doc.numero}, item {it.num}: CST de ICMS vazio.")
            if tipo == "contribuicoes" and doc.modelo in ("55", "65") and not it.cst_pis:
                erros.append(f"Documento {doc.numero}, item {it.num}: CST de PIS/COFINS vazio.")
            if tipo == "contribuicoes" and regime in ("presumido", "real") and doc.modelo in ("55", "65", "57", "nfse"):
                _pis_cofins_item(doc, it, regime, excecoes_cfop, erros, avisos)
            if it.cod:
                ncm = vistos.get(it.cod)
                if ncm is None:
                    vistos[it.cod] = it.ncm
                elif ncm != it.ncm:
                    erros.append(f"O código {it.cod} aparece com NCM diferente no período.")
            soma += it.vl
        if doc.modelo in ("55", "65") and doc.itens and abs(soma - doc.vl_merc) > Decimal("0.05"):
            erros.append(f"Documento {doc.numero}: a soma dos itens ({soma}) difere do total das mercadorias ({doc.vl_merc}).")

    ids = [d.movimento_id for d in docs if d.movimento_id]
    if ids and "fin.movimento_linha" in env:
        linhas = list(env["fin.movimento_linha"].search(Filter.in_("movimento_id", ids), limit=5000))
        produtos = [ln for ln in linhas if (ln.tipo_linha or "") == "produto"]
        if produtos:
            livros = sum((d.vl_icms for d in docs if d.movimento_id and not d.so_reforma), Decimal("0"))
            soma = sum((Decimal(str(ln.icms_valor or 0)) for ln in produtos), Decimal("0"))
            if abs(soma - livros) > Decimal("0.05"):
                erros.append(f"O ICMS das faturas ligadas ({soma}) difere do ICMS dos documentos ({livros}).")
            if regime == "presumido":
                credito = sum((Decimal(str(ln.pis_credito or 0)) + Decimal(str(ln.cofins_credito or 0)) for ln in produtos), Decimal("0"))
                if credito > 0:
                    erros.append("Lucro Presumido é cumulativo e há crédito de PIS ou COFINS lançado na fatura.")
    return erros, avisos
