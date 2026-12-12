"""Entrega padrão do portal: valor configurado por cidade e bairro.

É o método que o fechamento da compra usa por enquanto. As transportadoras
(Correios/Uber/99) continuam como módulos instaláveis e simulação à parte; aqui
não há chamada externa nem preço vindo da tela: o valor sai sempre da tabela
configurada pelo administrador para a empresa do pedido.
"""

from __future__ import annotations

import re
import uuid
from decimal import Decimal

from ...orm import Filter
from . import cotacao as COT
from .models import UFS, normalizar_localidade

CODIGO_PADRAO = "padrao"
CODIGO_RETIRADA = "retirada"
CAMPOS_ENDERECO = ("cep", "logradouro", "numero", "complemento", "bairro", "cidade", "uf")


def completar_pelo_cep(endereco: dict, consultar=None) -> dict:
    """Preenche logradouro/bairro/cidade/UF a partir do CEP, sem travar nada.

    Usa a consulta que o sistema já tem (ViaCEP com BrasilAPI de reserva).
    Só completa campo vazio — o que a pessoa digitou ganha. Se o serviço não
    responder ou não achar o CEP, devolve o endereço como veio: o fechamento
    segue com o preenchimento manual.
    """
    e = limpar_endereco(endereco)
    if len(e["cep"]) != 8 or all(e[c] for c in ("logradouro", "bairro", "cidade", "uf")):
        return e
    if consultar is None:
        from ...integrations.br_lookup import consultar_cep

        consultar = consultar_cep
    try:
        dados = consultar(e["cep"]) or {}
    except Exception:  # noqa: BLE001 — consulta fora do ar não trava o fechamento
        return e
    for campo, chave in (("logradouro", "logradouro"), ("bairro", "bairro"),
                         ("cidade", "municipio"), ("uf", "uf")):
        if not e[campo] and dados.get(chave):
            e[campo] = str(dados[chave]).strip()
    e["uf"] = e["uf"].upper()
    return e


class EntregaPadraoErro(RuntimeError):
    """Texto pronto para o cliente/operador."""


def limpar_endereco(endereco: dict | None) -> dict:
    endereco = endereco or {}
    out = {campo: str(endereco.get(campo) or "").strip() for campo in CAMPOS_ENDERECO}
    out["cep"] = re.sub(r"\D", "", out["cep"])
    out["uf"] = out["uf"].upper()
    return out


def validar_endereco(endereco: dict, *, exigir_completo: bool = False) -> dict:
    """Valida o endereço informado; sem correspondência de entrega a compra não quebra,
    mas endereço incompleto para entregar é erro claro no fechamento."""
    e = limpar_endereco(endereco)
    if e["cep"] and len(e["cep"]) != 8:
        raise EntregaPadraoErro("Informe o CEP com 8 números.")
    if e["uf"] and e["uf"] not in {uf for uf, _ in UFS}:
        raise EntregaPadraoErro("UF inválida. Use a sigla do estado, como RO.")
    if exigir_completo:
        rotulos = {"cep": "CEP", "logradouro": "endereço", "numero": "número",
                   "bairro": "bairro", "cidade": "cidade", "uf": "UF"}
        faltando = [rotulo for campo, rotulo in rotulos.items() if not e[campo]]
        if faltando:
            raise EntregaPadraoErro("Complete o endereço de entrega: falta " + ", ".join(faltando) + ".")
    elif not e["cidade"]:
        raise EntregaPadraoErro("Informe a cidade para calcular a entrega.")
    return e


def endereco_do_parceiro(parceiro) -> dict:
    if not parceiro:
        return limpar_endereco({})
    return limpar_endereco({
        "cep": getattr(parceiro, "cep", "") or "",
        "logradouro": getattr(parceiro, "logradouro", "") or "",
        "numero": getattr(parceiro, "numero", "") or "",
        "complemento": getattr(parceiro, "complemento", "") or "",
        "bairro": getattr(parceiro, "bairro", "") or "",
        "cidade": getattr(parceiro, "cidade", "") or "",
        "uf": getattr(parceiro, "estado", "") or "",
    })


def endereco_para_dict(rec) -> dict:
    return {
        "id": str(rec.id), "rotulo": rec.rotulo or "Endereço", "padrao": bool(rec.padrao),
        **limpar_endereco({campo: getattr(rec, campo, "") or "" for campo in CAMPOS_ENDERECO}),
    }


def formatar_endereco(endereco: dict | None) -> str:
    e = limpar_endereco(endereco)
    rua = ", ".join(p for p in [e["logradouro"], e["numero"]] if p)
    if e["complemento"]:
        rua = f"{rua} - {e['complemento']}" if rua else e["complemento"]
    cidade_uf = "/".join(p for p in [e["cidade"], e["uf"]] if p)
    cep = f"{e['cep'][:5]}-{e['cep'][5:]}" if len(e["cep"]) == 8 else e["cep"]
    return " · ".join(p for p in [rua, e["bairro"], cidade_uf, cep] if p)


def enderecos_do_cliente(env, parceiro_id, company_id) -> list[dict]:
    if "entrega.endereco_cliente" not in env or not parceiro_id:
        return []
    recs = env["entrega.endereco_cliente"].search(Filter.and_(
        Filter.eq("company_id", company_id), Filter.eq("parceiro_id", parceiro_id),
        Filter.eq("ativo", True)))
    out = [endereco_para_dict(r) for r in recs]
    for e in out:
        e["texto"] = formatar_endereco(e)
    return out


def endereco_salvo(env, parceiro_id, company_id, endereco_id):
    """Endereço salvo só se for do próprio cliente e da empresa do pedido."""
    if not endereco_id or "entrega.endereco_cliente" not in env:
        return None
    try:
        rid = uuid.UUID(str(endereco_id))
    except (ValueError, AttributeError):
        raise EntregaPadraoErro("Endereço salvo inválido. Escolha um dos seus endereços.") from None
    rec = env["entrega.endereco_cliente"].search(Filter.and_(
        Filter.eq("id", rid), Filter.eq("company_id", company_id),
        Filter.eq("parceiro_id", parceiro_id), Filter.eq("ativo", True)), limit=1)
    if not rec:
        raise EntregaPadraoErro("Esse endereço não está entre os seus endereços salvos.")
    return rec


def _mesmo_endereco(a: dict, b: dict) -> bool:
    a, b = limpar_endereco(a), limpar_endereco(b)
    return all(normalizar_localidade(a[c]) == normalizar_localidade(b[c]) for c in CAMPOS_ENDERECO)


def salvar_endereco_do_cliente(env, parceiro_id, company_id, endereco: dict, *,
                               rotulo: str = "Casa", padrao: bool = False, endereco_id=None) -> dict:
    """Salva/atualiza endereço do cliente sem duplicar o mesmo endereço."""
    e = validar_endereco(endereco, exigir_completo=True)
    vals = {"company_id": company_id, "parceiro_id": parceiro_id,
            "rotulo": (rotulo or "Casa").strip()[:80] or "Casa", "padrao": bool(padrao), "ativo": True,
            **{campo: e[campo] or None for campo in CAMPOS_ENDERECO}}
    if endereco_id:
        rec = endereco_salvo(env, parceiro_id, company_id, endereco_id)
        rec.write(vals)
        return endereco_para_dict(env["entrega.endereco_cliente"].browse([rec.id]))
    for existente in env["entrega.endereco_cliente"].search(Filter.and_(
            Filter.eq("company_id", company_id), Filter.eq("parceiro_id", parceiro_id),
            Filter.eq("ativo", True))):
        if _mesmo_endereco(endereco_para_dict(existente), e):
            existente.write({"rotulo": vals["rotulo"], "padrao": bool(padrao) or bool(existente.padrao)})
            return endereco_para_dict(env["entrega.endereco_cliente"].browse([existente.id]))
    if not enderecos_do_cliente(env, parceiro_id, company_id):
        vals["padrao"] = True
    rec = env["entrega.endereco_cliente"].create(vals)
    return endereco_para_dict(rec)


def atualizar_endereco_do_parceiro(parceiro, endereco: dict) -> None:
    """O endereço confirmado no fechamento vira o endereço atual do cadastro."""
    if not parceiro:
        return
    e = limpar_endereco(endereco)
    # core.parceiro não tem complemento: ele fica no endereço salvo da conta.
    vals = {
        "cep": e["cep"] or None, "logradouro": e["logradouro"] or None,
        "numero": e["numero"] or None, "complemento": e["complemento"] or None,
        "bairro": e["bairro"] or None, "cidade": e["cidade"] or None,
        "estado": e["uf"] or None,
    }
    parceiro.write({k: v for k, v in vals.items() if k in parceiro._fields})


def metodo_padrao(env, company_id):
    if "entrega.metodo" not in env:
        return None
    return env["entrega.metodo"].search(Filter.and_(
        Filter.eq("company_id", company_id), Filter.eq("ativo", True),
        Filter.eq("padrao", True)), limit=1) or None


def janelas_do_metodo(env, company_id) -> list[dict]:
    """Janelas ativas do método padrão, na ordem configurada."""
    metodo = metodo_padrao(env, company_id)
    if not metodo or "entrega.metodo_janela" not in env:
        return []
    return [{"id": str(j.id), "rotulo": j.rotulo or "", "hora_inicio": j.hora_inicio,
             "hora_fim": j.hora_fim, "texto": j.texto}
            for j in env["entrega.metodo_janela"].search(Filter.and_(
                Filter.eq("company_id", company_id), Filter.eq("metodo_id", metodo.id),
                Filter.eq("ativo", True)))]


def validar_janela(env, company_id, janela: str) -> str:
    """A janela escolhida precisa ser uma das configuradas; devolve o texto dela."""
    texto = str(janela or "").strip()
    if not texto:
        return ""
    for j in janelas_do_metodo(env, company_id):
        if texto in (j["id"], j["texto"]):
            return j["texto"]
    raise EntregaPadraoErro("Escolha uma das janelas de entrega disponíveis.")


def _mercadorias_do_pedido(pedido) -> Decimal:
    """Valor das mercadorias já com desconto (itens, pedido e cupom)."""
    subtotal = Decimal(str(getattr(pedido, "subtotal", None) or 0))
    desconto = Decimal(str(getattr(pedido, "desconto_valor", None) or 0))
    return max(subtotal - desconto, Decimal("0"))


def buscar_valor(env, company_id, endereco: dict) -> dict | None:
    """Valor do método padrão para cidade/bairro informados.

    Bairro cadastrado ganha do padrão da cidade; linha com UF só casa quando a
    UF informada é a mesma (sem UF, não arrisca cidade homônima de outro estado).
    """
    e = limpar_endereco(endereco)
    if not e["cidade"]:
        return None
    metodo = metodo_padrao(env, company_id)
    if not metodo:
        return None
    cidade = normalizar_localidade(e["cidade"])
    bairro = normalizar_localidade(e["bairro"])
    candidatos = []
    for linha in env["entrega.metodo_local"].search(Filter.and_(
            Filter.eq("company_id", company_id), Filter.eq("metodo_id", metodo.id),
            Filter.eq("ativo", True))):
        if normalizar_localidade(linha.cidade) != cidade:
            continue
        uf_linha = (linha.uf or "").upper()
        if uf_linha and uf_linha != e["uf"]:
            continue
        bairro_linha = normalizar_localidade(linha.bairro)
        if bairro_linha and bairro_linha != bairro:
            continue
        # bairro exato > padrão da cidade; dentro disso, UF específica > sem UF
        pontos = (2 if bairro_linha else 1, 1 if uf_linha else 0)
        candidatos.append((pontos, linha))
    if not candidatos:
        return None
    _, linha = max(candidatos, key=lambda item: item[0])
    return {
        "metodo_id": str(metodo.id), "metodo_nome": metodo.nome or "Entrega padrão",
        "prazo": metodo.prazo or "", "local_id": str(linha.id),
        "cidade": linha.cidade, "uf": linha.uf or "", "bairro": linha.bairro or "",
        "valor": Decimal(str(linha.valor or 0)).quantize(Decimal("0.01")),
        "bairro_especifico": bool(linha.bairro),
    }


def aplicar_no_pedido(env, pedido, endereco: dict, *, substituir_transportadora: bool = False) -> dict:
    """Puxa o valor da entrega padrão para o pedido, quando houver correspondência.

    Sem correspondência a compra não quebra: entrega fica a combinar. Se já
    havia frete de transportadora escolhido pelo operador e ninguém pediu para
    substituir, ele é mantido; valor padrão antigo sem correspondência é limpo
    para não cobrar entrega de outro endereço.
    """
    e = limpar_endereco(endereco)
    atual = getattr(pedido, "frete_transportadora", None) or ""
    valor_atual = Decimal(str(getattr(pedido, "frete_valor", None) or 0))
    if pedido.estado != "rascunho":
        return {"situacao": "nao_editavel", "valor": valor_atual,
                "mensagem": "O pedido já foi confirmado; a entrega não muda mais no fechamento."}
    if atual == CODIGO_RETIRADA and not substituir_transportadora:
        return {"situacao": "retirada", "valor": Decimal("0"),
                "mensagem": "Retirada na loja: sem valor de entrega."}
    if atual and atual != CODIGO_PADRAO and not substituir_transportadora:
        return {"situacao": "transportadora_mantida", "valor": valor_atual,
                "mensagem": "A entrega já foi definida pela transportadora escolhida no pedido."}
    achado = buscar_valor(env, pedido.company_id, e)
    if achado is None:
        if atual == CODIGO_PADRAO or (atual == CODIGO_RETIRADA and substituir_transportadora):
            COT.limpar_frete_do_pedido(env, pedido.id)
            valor_atual = Decimal("0")
        metodo = metodo_padrao(env, pedido.company_id)
        if metodo is None:
            mensagem = ("A entrega padrão ainda não foi configurada para esta empresa. "
                        "A compra segue com entrega a combinar.")
            situacao = "sem_metodo"
        elif not e["cidade"]:
            mensagem = "Informe a cidade e o bairro para calcular a entrega."
            situacao = "sem_endereco"
        else:
            local = e["cidade"] + (f"/{e['uf']}" if e["uf"] else "")
            if e["bairro"]:
                local += f" — {e['bairro']}"
            mensagem = (f"Não há valor de entrega padrão para {local}. "
                        "A compra segue com entrega a combinar, sem valor de entrega no total.")
            situacao = "sem_correspondencia"
        return {"situacao": situacao, "valor": valor_atual, "mensagem": mensagem}
    metodo = metodo_padrao(env, pedido.company_id)
    faixa = getattr(metodo, "frete_gratis_acima", None) if metodo else None
    faixa = Decimal(str(faixa)) if faixa is not None else None
    gratis = bool(faixa is not None and faixa > 0 and _mercadorias_do_pedido(pedido) >= faixa)
    valor = Decimal("0.00") if gratis else achado["valor"]
    COT.aplicar_frete_no_pedido(env, pedido.id, COT.OpcaoFrete(
        transportadora=CODIGO_PADRAO, servico=achado["metodo_nome"], preco=valor,
        prazo=achado["prazo"], referencia=f"metodo:{achado['metodo_id']};local:{achado['local_id']}"
        + (";frete_gratis" if gratis else "")),
        cep_destino=e["cep"])
    onde = achado["cidade"] + (f"/{achado['uf']}" if achado["uf"] else "")
    onde += f" — {achado['bairro']}" if achado["bairro"] else " (valor padrão da cidade)"
    if gratis:
        return {**achado, "situacao": "frete_gratis", "valor": valor,
                "mensagem": f"Frete grátis para {onde}: a compra atingiu a faixa de "
                            f"R$ {faixa:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") + "."}
    return {**achado, "situacao": "aplicado", "valor": valor,
            "mensagem": f"Entrega calculada para {onde}."}


def aplicar_retirada(env, pedido) -> dict:
    """Retirada na loja: sem valor de entrega, com o aviso de onde retirar."""
    if pedido.estado != "rascunho":
        return {"situacao": "nao_editavel", "valor": Decimal(str(getattr(pedido, "frete_valor", None) or 0)),
                "mensagem": "O pedido já foi confirmado; a entrega não muda mais no fechamento."}
    metodo = metodo_padrao(env, pedido.company_id)
    if not metodo or not getattr(metodo, "permite_retirada", False):
        raise EntregaPadraoErro("A retirada na loja não está disponível nesta loja.")
    onde = (getattr(metodo, "endereco_retirada", None) or "").strip()
    aviso = f"Retire na loja: {onde}" if onde else "Retire na loja no balcão de atendimento."
    COT.aplicar_frete_no_pedido(env, pedido.id, COT.OpcaoFrete(
        transportadora=CODIGO_RETIRADA, servico="Retirada na loja", preco=Decimal("0"),
        prazo=aviso, referencia=f"metodo:{metodo.id};retirada"), cep_destino="")
    return {"situacao": "retirada", "valor": Decimal("0"), "mensagem": aviso + " Sem valor de entrega."}
