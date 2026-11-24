"""O que impede o TXT. O PVA continua sendo a conferência manual do leiaute."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from mooduo.orm import Filter

from .documento import Documento


def digito_chave(chave: str) -> int | None:
    if len(chave) != 44 or not chave.isdigit():
        return None
    soma, peso = 0, 2
    for ch in reversed(chave[:43]):
        soma += int(ch) * peso
        peso = 2 if peso == 9 else peso + 1
    resto = soma % 11
    return 0 if resto < 2 else 11 - resto


def _regime(empresa) -> tuple[list[str], list[str], str]:
    erros, avisos = [], []
    regime = empresa.regime_tributario or ""
    if regime == "mei":
        erros.append("MEI não gera EFD.")
    elif regime == "normal":
        erros.append("O regime da empresa ainda é o valor antigo. Escolha Lucro Presumido ou Lucro Real no cadastro.")
    elif regime in ("simples", "simples_excesso"):
        avisos.append("Simples Nacional marcado como obrigado. Confira no PVA se a empresa realmente entrega esta EFD.")
    return erros, avisos, regime


def conferir(env, *, tipo: str, ini: date, fim: date, finalidade: str, docs: list[Documento],
             empresa, contabilista) -> tuple[list[str], list[str]]:
    erros, avisos, regime = _regime(empresa)
    if tipo == "icms_ipi" and regime in ("simples", "simples_excesso") and not empresa.escrituracao_obrigada_icms:
        erros.append("Simples Nacional só gera a EFD ICMS/IPI se a empresa estiver marcada como obrigada.")
    if tipo == "contribuicoes" and regime in ("simples", "simples_excesso") and not empresa.escrituracao_obrigada_contrib:
        erros.append("Simples Nacional só gera a EFD Contribuições se a empresa estiver marcada como obrigada.")
    if tipo == "icms_ipi" and ini.year < 2026:
        erros.append("Competência de 2025 usa o leiaute 019, e esse pacote ainda não está neste Mooduo.")
    if tipo == "icms_ipi" and ini.year > 2026:
        erros.append(f"Não há pacote de leiaute da EFD ICMS/IPI para {ini.year}. O pacote instalado é o 020, de 2026.")
    if tipo == "contribuicoes" and ini.year < 2020:
        erros.append("A EFD Contribuições deste pacote vale para fatos geradores a partir de 01/01/2020.")
    if tipo == "contribuicoes" and ini >= date(2027, 1, 1) and finalidade == "original" and docs:
        erros.append("A partir de 2027 a EFD Contribuições não apura fato gerador novo. "
                     "Cabe retificadora ou escrituração sem documento novo.")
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
