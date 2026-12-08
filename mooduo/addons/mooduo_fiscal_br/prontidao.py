"""NFS-e Nacional: "Pronto para emitir?" (etapa 3 do plano da barbearia).

Confere, SEM REDE, o que a emissão vai pedir: habilitação, certificado (abre o arquivo guardado, não conecta em nada),
dados da empresa, regime (e o regime de apuração no excesso de sublimite), alíquota, código de tributação nacional,
série, ambiente, ramo e os serviços. Cada item diz onde se corrige. Nada aqui grava, emite ou imprime segredo.

A emissão automática é OPCIONAL: os serviços da barbearia nascem com ela desligada e só o gerente liga (ou desliga) pela
conferência ou no cadastro do serviço. ``ligar_automatica`` só mexe nos serviços ``barbearia_*`` da empresa ativa.
"""

from __future__ import annotations

from dataclasses import dataclass

from mooduo.orm import Filter

OK, AVISO, FALTA = "ok", "aviso", "falta"
PREFIXO_BARBEARIA = "barbearia_"


@dataclass
class Item:
    chave: str
    titulo: str
    estado: str            # ok | aviso | falta
    detalhe: str
    link: str = ""


def _so_digitos(v) -> str:
    return "".join(x for x in str(v or "") if x.isdigit())


def _cfg(env) -> dict:
    from mooduo.addons.mooduo_settings.models import get_values

    chaves = ["fiscal.ambiente", "fiscal.nfse_serie", "fiscal.nfse_ctribnac", "fiscal.nfse_aliquota_iss",
              "fiscal.nfse_reg_ap_trib_sn"]
    try:
        return dict(get_values(env, chaves))
    except Exception:  # noqa: BLE001 — configuração ainda não carregada
        return {}


def servicos_barbearia(env) -> list:
    """Serviços (svc.tipo) da barbearia da empresa ativa, ativos ou não."""
    try:
        tipos = env["svc.tipo"].search(Filter.ilike("codigo", PREFIXO_BARBEARIA + "%"))
    except Exception:  # noqa: BLE001 — sem o módulo Serviços
        return []
    return [t for t in tipos if (t.codigo or "").startswith(PREFIXO_BARBEARIA)]


def ligar_automatica(env, ligar: bool) -> int:
    """Liga ou desliga "Emitir NFS-e ao receber" só nos serviços ``barbearia_*`` da empresa ativa. Devolve quantos mudaram."""
    n = 0
    for t in servicos_barbearia(env):
        if bool(t.emite_nfse_automatica) != bool(ligar):
            t.write({"emite_nfse_automatica": bool(ligar)})
            n += 1
    return n


def _servicos_sem_tipo_09(env) -> list[str]:
    """Produtos lançados como serviço nas comandas (últimos 500 itens) que não são do tipo 09 (Serviço, SPED):
    sem o tipo 09 a linha vai para a NF-e/NFC-e e não para a NFS-e."""
    from .faturamento import _eh_servico

    try:
        itens = env["svc.item"].search(Filter.eq("tipo", "servico"), order="id desc", limit=500)
    except Exception:  # noqa: BLE001 — sem o módulo Serviços
        return []
    nomes, vistos = [], set()
    for it in itens:
        pid = it.produto_id
        if not pid or pid in vistos:
            continue
        vistos.add(pid)
        if not _eh_servico(env, pid):
            prod = env["core.produto"].browse([pid])
            nomes.append(prod.nome if prod else str(pid))
    return sorted(nomes)[:20]


def prontidao_nfse(env) -> list[Item]:
    from . import servico as fiscal

    c = env.company
    empresa = f"/configuracoes/empresas/{env.company_id}"
    cfg = _cfg(env)
    itens: list[Item] = []

    hab = fiscal.habilitado(env, "nfse_nacional")
    itens.append(Item("habilitacao", "Empresa habilitada para NFS-e Nacional", OK if hab else FALTA,
                      "Marcada no cadastro da empresa." if hab else
                      "Marque «Emite NFS-e Nacional» na aba Fiscal do cadastro da empresa.", empresa))

    try:
        from mooduo.addons.mooduo_dfe import servico as dfe

        if not dfe.tem_certificado(env):
            itens.append(Item("certificado", "Certificado digital A1", FALTA,
                              "Sem certificado. Envie o arquivo .pfx na aba Certificado digital da empresa.", empresa))
        else:
            cert = dfe.carregar_certificado(env)                     # abre o arquivo guardado; não conecta em nada
            dias = cert.dias_para_expirar
            itens.append(Item("certificado", "Certificado digital A1", AVISO if dias <= 30 else OK,
                              f"Válido até {cert.validade:%d/%m/%Y} ({dias} dias).", empresa))
    except Exception as exc:  # noqa: BLE001 — ErroCertificado: vencido, senha, raiz do CNPJ (mensagem sem segredo)
        itens.append(Item("certificado", "Certificado digital A1", FALTA, str(getattr(exc, "motivo", None) or exc)[:300],
                          empresa))

    faltam = [rot for rot, v in (("CNPJ", len(_so_digitos(c.cnpj)) == 14), ("razão social", (c.razao_social or "").strip()),
                                 ("CEP", len(_so_digitos(c.cep)) == 8), ("logradouro", (c.logradouro or "").strip()),
                                 ("município (IBGE)", len(_so_digitos(c.municipio_ibge)) == 7)) if not v]
    itens.append(Item("empresa", "Dados da empresa (prestador)", FALTA if faltam else OK,
                      ("Falta: " + ", ".join(faltam) + ".") if faltam else "CNPJ, razão social, CEP, logradouro e IBGE.",
                      empresa))
    im = (getattr(c, "inscricao_municipal", "") or "").strip()
    itens.append(Item("inscricao_municipal", "Inscrição Municipal", OK if im else AVISO,
                      "Informada." if im else "Sem Inscrição Municipal: confira se o município exige.", empresa))

    regime = c.regime_tributario or ""
    rotulo = {"mei": "MEI", "simples": "Simples Nacional", "simples_excesso": "Simples – excesso de sublimite"}.get(
        regime, regime or "não informado")
    if regime == "simples_excesso":
        ap = str(cfg.get("fiscal.nfse_reg_ap_trib_sn") or "")
        itens.append(Item("regime", "Regime tributário", OK if ap in ("2", "3") else FALTA,
                          f"{rotulo}; regime de apuração {ap}." if ap in ("2", "3") else
                          f"{rotulo}: informe o regime de apuração da NFS-e (2 ou 3) em Configurações › Fiscal.",
                          "/configuracoes"))
    else:
        itens.append(Item("regime", "Regime tributário", OK if regime else FALTA, rotulo, empresa))

    aliq = str(cfg.get("fiscal.nfse_aliquota_iss") or "").strip()
    if regime == "mei":
        itens.append(Item("aliquota", "Alíquota do ISS", OK, "MEI: a DPS sai sem alíquota.", "/configuracoes"))
    elif aliq:
        itens.append(Item("aliquota", "Alíquota do ISS", AVISO,
                          f"Preenchida ({aliq}%): vai na DPS. Confira se o município pede; em dúvida, deixe vazia.",
                          "/configuracoes"))
    else:
        itens.append(Item("aliquota", "Alíquota do ISS", OK, "Vazia: a DPS sai sem alíquota (o município aplica a dele).",
                          "/configuracoes"))

    ctrib = _so_digitos(cfg.get("fiscal.nfse_ctribnac"))
    itens.append(Item("ctribnac", "Código de tributação nacional", OK if len(ctrib) == 6 else FALTA,
                      ctrib if len(ctrib) == 6 else "Informe os 6 dígitos (ex.: 060101) em Configurações › Fiscal.",
                      "/configuracoes"))
    serie = str(cfg.get("fiscal.nfse_serie") or "").strip()
    itens.append(Item("serie", "Série da DPS", OK if serie else FALTA, serie or "Informe a série em Configurações › Fiscal.",
                      "/configuracoes"))
    producao = fiscal.ambiente_configurado(env) == 1
    itens.append(Item("ambiente", "Ambiente", AVISO if producao else OK,
                      "PRODUÇÃO: a nota vale de verdade." if producao else "Homologação (teste, sem valor fiscal).",
                      "/configuracoes"))

    try:
        from mooduo.addons.mooduo_service.servico import ramo

        r = ramo(env)
    except Exception:  # noqa: BLE001
        r = ""
    itens.append(Item("ramo", "Tipo de atendimento padrão", OK if r == "barbearia" else AVISO,
                      "Barbearia." if r == "barbearia" else
                      f"Está «{r or 'não definido'}». As telas da barbearia valem só com Barbearia.", "/configuracoes"))

    sem09 = _servicos_sem_tipo_09(env)
    itens.append(Item("tipo09", "Serviços com produto do tipo 09", AVISO if sem09 else OK,
                      ("Lançados como serviço sem o tipo 09 (vão para a NF-e, não para a NFS-e): " + ", ".join(sem09) + ".")
                      if sem09 else "Nenhum serviço lançado sem o tipo 09.", "/catalogo/produtos"))

    tipos = servicos_barbearia(env)
    ligados = [t.nome for t in tipos if t.emite_nfse_automatica]
    itens.append(Item("automatica", "Emissão automática (opcional)", OK,
                      (f"Ligada em {len(ligados)} de {len(tipos)} serviço(s): " + ", ".join(ligados) + ".") if ligados else
                      f"Desligada nos {len(tipos)} serviço(s) da barbearia. A emissão manual pela comanda e pela fatura "
                      "continua.", "/servicos/tipos"))
    return itens


def pronto(itens: list[Item]) -> bool:
    return not any(i.estado == FALTA for i in itens)
