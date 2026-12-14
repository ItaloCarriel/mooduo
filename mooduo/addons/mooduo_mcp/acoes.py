"""Ações de negócio do MCP: allowlist fixa em código, sempre pelos serviços (nunca ``estado`` direto).

Nível A: a IA faz sozinha. Nível B: vira proposta que um humano aprova na tela. Nível C: proibido no MCP.
Toda ação roda com a guarda fiscal ligada (``SEM_EFEITO_FISCAL``): nenhum caminho cancela ou emite nota.

Pendências (parecer do Contador e do Fiscal, rev 1.1 do plano): lançar fatura, baixar parcela, estornar, confirmar
entrada, devolver e estoque.lancar ficam DESLIGADOS no P0 até as etapas P0.14 a P0.17 (data do fato com fonte e
trava contábil, segregação com permissão mcp.aprovar.<acao>, trilha com hash e classificação A/B do Contador).
"""
from __future__ import annotations

import uuid

from . import generico as G

MODULO = "mooduo_fatura"
JUSTIFICATIVA = (15, 255)

# nome: (modelo, nível, descrição). O nível do cancelamento depende da situação do pedido (Seção A).
ACOES = {
    "venda_pedido_confirmar": ("venda.pedido", "A",
        "Confirma o pedido de venda em rascunho: numera, abre o carrinho de entrega e cria a fatura em RASCUNHO. "
        "Não lança contabilidade, não baixa estoque e não emite nota."),
    "compra_pedido_confirmar": ("compra.pedido", "A",
        "Confirma o pedido de compra em rascunho: numera, abre o carrinho de recebimento e cria a fatura de "
        "fornecedor em RASCUNHO. Não lança contabilidade nem estoque."),
    "venda_pedido_cancelar": ("venda.pedido", "A/B",
        "Cancela pedido de venda. Rascunho: cancela na hora. Confirmado sem nota, sem pagamento e sem entrega: "
        "vira proposta para aprovação humana. Faturado, do PDV ou com nota: recusa e explica o caminho."),
    "compra_pedido_cancelar": ("compra.pedido", "A/B",
        "Cancela pedido de compra. Rascunho: na hora. Confirmado sem nada recebido, sem pagamento e sem NF-e de "
        "entrada: proposta. Faturado ou da NF-e de entrada: recusa."),
    "fin_movimento_cancelar": ("fin.movimento", "A",
        "Cancela uma fatura ou lançamento em RASCUNHO sem documento fiscal ligado. Lançado não se cancela."),
}
# Desligadas no P0 (TODO Contador C1/C2 e etapas P0.14 a P0.17): ficam documentadas para a ajuda.
DESLIGADAS = {
    "fin_movimento_lancar": "lança contabilidade e baixa estoque: nível B, espera P0.14 a P0.16 (Contador)",
    "fin_movimento_estornar": "estorno contábil: nível B sem nota (C com nota), espera data do fato (P0.14)",
    "fin_parcela_baixar": "mexe em caixa/banco: nível B, espera P0.14 a P0.16 (Contador)",
    "entrada_confirmar": "estoque e fatura da NF-e de entrada: P1, B",
    "devolucao_preparar": "NF-e de devolução nunca é transmitida pelo MCP: P1, B",
    "estoque_lancar": "estoque.servico.lancar: B (Contador), espera P0.16",
}
# Nível C (nunca no MCP): emitir/cancelar/inutilizar nota, PDV finalizar/cancelar, fechar comanda, receber OS,
# ciclo DF-e, manifestação. Ver denylist.FUNCOES_FISCAIS_PROIBIDAS.


def disponiveis(env, info) -> list[str]:
    if not info or info["perfil"] not in ("operacional", "amplo") or MODULO not in info["escrita"]:
        return []
    if MODULO not in G.modulos_ativos(env):
        return []
    out = []
    for nome, (modelo, _nivel, _d) in ACOES.items():
        if modelo in env and env.acesso.pode(modelo, "write"):
            out.append(nome)
    return out


def definicao(nome: str) -> dict:
    modelo, nivel, desc = ACOES[nome]
    props = {"id": {"type": "string", "format": "uuid"}, "versao": {"type": "integer"}, **G._EXTRAS_ESCRITA}
    req = ["id"]
    if nome.endswith("_cancelar"):
        props["justificativa"] = {"type": "string", "minLength": JUSTIFICATIVA[0], "maxLength": JUSTIFICATIVA[1]}
        req.append("justificativa")
    return {"name": nome, "description": f"{desc} Nível {nivel}.",
            "inputSchema": {"type": "object", "properties": props, "required": req, "additionalProperties": False},
            "annotations": {"readOnlyHint": False, "destructiveHint": nome.endswith("_cancelar"),
                            "idempotentHint": True, "openWorldHint": False}}


def _registro(env, modelo, args):
    try:
        rid = uuid.UUID(str(args.get("id")))
    except ValueError:
        raise G.Recusa("argumentos", "id inválido.", "id") from None
    rec = env[modelo].browse([rid])
    if not rec:
        raise G.Recusa("nao_encontrado", "Registro não encontrado ou sem acesso.", "id")
    G._versao(rec, args.get("versao"))
    return rec


def _justificativa(args):
    texto = " ".join(str(args.get("justificativa") or "").split())
    if not JUSTIFICATIVA[0] <= len(texto) <= JUSTIFICATIVA[1]:
        raise G.Recusa("justificativa", "Justificativa de 15 a 255 caracteres é obrigatória pelo MCP.",
                       "justificativa")
    return texto


def nivel_efetivo(env, nome, rec) -> str:
    """A, B ou C para este registro agora."""
    if nome in ("venda_pedido_cancelar", "compra_pedido_cancelar"):
        return "A" if rec.estado in ("rascunho", "cancelado") else "B"
    return ACOES[nome][1]


def executar(env, nome, args) -> tuple[dict, list, str]:
    """Roda a ação A (ou a ação B já aprovada). Devolve (resultado, ids, nível). Erros de serviço viram Recusa."""
    from ..mooduo_fatura import servico as S

    modelo = ACOES[nome][0]
    G._so_chaves(args, ("id", "versao", "simular", "chave_idempotencia", "justificativa", "_aprovada"), ("id",))
    rec = _registro(env, modelo, args)
    aprovada = bool(args.get("_aprovada"))
    try:
        if nome == "venda_pedido_confirmar":
            if S.pedido_do_pdv(env, rec):
                raise G.Recusa("pdv", "Venda do PDV é só leitura no MCP.")
            r = S.confirmar_venda(env, rec)
            return {"pedido": str(r.id), "numero": r.nome, "estado": r.estado}, [r.id], "A"
        if nome == "compra_pedido_confirmar":
            S.confirmar_compra(env, rec)
            r = env[modelo].browse([rec.id])
            return {"pedido": str(r.id), "numero": r.nome, "estado": r.estado}, [r.id], "A"
        if nome in ("venda_pedido_cancelar", "compra_pedido_cancelar"):
            texto = _justificativa(args)
            nivel = nivel_efetivo(env, nome, rec)
            if nivel == "B" and not aprovada:
                raise G.Recusa("exige_proposta", "Pedido confirmado: o cancelamento vira proposta.")
            r = S.cancelar_pedido(env, rec, texto, permitir_confirmado=aprovada)
            return {"pedido": str(r.id), "estado": r.estado}, [r.id], nivel
        if nome == "fin_movimento_cancelar":
            texto = _justificativa(args) if args.get("justificativa") else None
            if rec.estado != "rascunho":
                raise G.Recusa("situacao", "Só rascunho se cancela. Lançado se estorna, pela tela (Contador).")
            S.recusar_se_fiscal(env, movimentos=[rec.id])
            r = S.cancelar(env, rec, texto)
            return {"movimento": str(r.id), "estado": r.estado}, [r.id], "A"
    except S.FaturaErro as exc:
        raise G.Recusa("servico", str(exc)) from None
    raise G.Recusa("ferramenta", "Ação desconhecida.")


def previa(env, nome, args) -> dict:
    """O que a ação faria, sem gravar (para a proposta e para simular)."""
    from ..mooduo_fatura import servico as S

    modelo = ACOES[nome][0]
    rec = _registro(env, modelo, args)
    out = {"acao": nome, "registro": str(rec.id), "numero": getattr(rec, "nome", None), "estado_atual": rec.estado,
           "nivel": nivel_efetivo(env, nome, rec)}
    if modelo in ("venda.pedido", "compra.pedido"):
        out["diagnostico"] = S.situacao_cancelamento(env, rec) if nome.endswith("_cancelar") else None
    return out
