"""Vínculo entre a fatura e o documento fiscal (NF-e de entrada ou NF-e/NFC-e emitida)."""
from __future__ import annotations

from mooduo.orm import Filter

from .servico import FaturaErro


def _docs_entrada(env, fatura) -> list:
    if "entrada.nota" not in env:
        return []
    out = []
    if getattr(fatura, "entrada_nota_id", None):
        n = env["entrada.nota"].browse([fatura.entrada_nota_id])
        if n:
            out.append(n)
    for n in env["entrada.nota"].search(Filter.eq("movimento_id", fatura.id), limit=50):
        if all(x.id != n.id for x in out):
            out.append(n)
    return out


def _docs_emitidos(env, fatura) -> list:
    if "fiscal.emitido" not in env:
        return []
    out = []
    if getattr(fatura, "emitido_id", None):
        e = env["fiscal.emitido"].browse([fatura.emitido_id])
        if e:
            out.append(e)
    for e in env["fiscal.emitido"].search(Filter.and_(
            Filter.eq("origem_modelo", "fin.movimento"), Filter.eq("origem_id", str(fatura.id)),
            Filter.in_("documento", ["nfe", "nfce"])), limit=50):
        if all(x.id != e.id for x in out):
            out.append(e)
    return out


def documentos_da_fatura(env, fatura) -> list[dict]:
    """Notas ligadas à fatura: as de entrada (compra) e as emitidas (venda), com série, número, chave e emissão."""
    docs = []
    for n in _docs_entrada(env, fatura):
        docs.append({
            "tipo": "entrada", "id": n.id, "chave": n.chave, "serie": n.serie, "numero": n.numero,
            "emissao": n.emissao, "modelo": "nfe", "rotulo": "NF-e de entrada",
        })
    for e in _docs_emitidos(env, fatura):
        rotulo = "NFC-e" if e.documento == "nfce" else "NF-e"
        docs.append({
            "tipo": e.documento, "id": e.id, "chave": e.chave, "serie": e.serie, "numero": e.numero,
            "emissao": getattr(e, "criado_em", None), "modelo": e.documento,
            "rotulo": rotulo, "situacao": e.situacao,
        })
    return docs


def chaves_da_fatura(env, fatura) -> list[str]:
    seen, out = set(), []
    for d in documentos_da_fatura(env, fatura):
        ch = (d.get("chave") or "").strip()
        if ch and ch not in seen:
            seen.add(ch)
            out.append(ch)
    return out


def sincronizar(env, fatura) -> None:
    """Preenche entrada_nota_id / emitido_id a partir do vínculo que já existia do outro lado, se a fatura ainda não tem."""
    vals = {}
    if not getattr(fatura, "entrada_nota_id", None):
        ents = _docs_entrada(env, fatura)
        if ents:
            vals["entrada_nota_id"] = ents[0].id
    if not getattr(fatura, "emitido_id", None):
        # prefere autorizada
        ems = _docs_emitidos(env, fatura)
        aut = next((e for e in ems if getattr(e, "situacao", None) == "autorizada"), None)
        if aut or ems:
            vals["emitido_id"] = (aut or ems[0]).id
    if vals:
        fatura.write(vals)


def apos_vincular_entrada(env, nota, mov) -> None:
    """Chamado depois de gerar a fatura da NF-e de entrada: grava o vínculo nos dois lados."""
    if not mov:
        return
    if nota.movimento_id != mov.id:
        nota.write({"movimento_id": mov.id})
    if getattr(mov, "entrada_nota_id", None) != nota.id:
        mov.write({"entrada_nota_id": nota.id})


def apos_emitir(env, movimento_id, emitido_id) -> None:
    """Chamado depois de gravar o documento emitido (rascunho ou autorizado)."""
    mov = env["fin.movimento"].browse([movimento_id])
    if mov and getattr(mov, "emitido_id", None) != emitido_id:
        mov.write({"emitido_id": emitido_id})


def vincular_manual(env, fatura_id, *, entrada_nota_id=None, emitido_id=None):
    """Liga à mão a fatura a uma NF-e de entrada ou a um documento emitido, quando o automático faltou."""
    fatura = env["fin.movimento"].browse([fatura_id])
    if not fatura:
        raise FaturaErro("Fatura não encontrada nesta empresa.")
    vals = {}
    if entrada_nota_id is not None:
        if entrada_nota_id:
            n = env["entrada.nota"].browse([entrada_nota_id]) if "entrada.nota" in env else None
            if not n:
                raise FaturaErro("Nota de entrada não encontrada.")
            vals["entrada_nota_id"] = n.id
            if not n.movimento_id:
                n.write({"movimento_id": fatura.id})
        else:
            vals["entrada_nota_id"] = None
    if emitido_id is not None:
        if emitido_id:
            e = env["fiscal.emitido"].browse([emitido_id]) if "fiscal.emitido" in env else None
            if not e:
                raise FaturaErro("Documento fiscal emitido não encontrado.")
            vals["emitido_id"] = e.id
            if not e.origem_id:
                e.write({"origem_modelo": "fin.movimento", "origem_id": str(fatura.id)})
        else:
            vals["emitido_id"] = None
    if vals:
        fatura.write(vals)
    return env["fin.movimento"].browse([fatura.id])
