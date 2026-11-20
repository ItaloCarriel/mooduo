"""Execução da OS: técnicos, apontamento de horas, fotos e assinatura do cliente.

O tipo de atendimento liga o que vale: vários técnicos, apontamento, assinatura e fotos obrigatórias.
"""

from __future__ import annotations

import datetime as dt

from mooduo import clock
from mooduo.orm import Filter

from .servico import OsErro, _exigir_aberta, _tipo_da_ordem

MAX_ANEXO = 5 * 1024 * 1024
TIPOS_ARQUIVO = ("foto", "documento", "assinatura")


def _nome_usuario(env):
    try:
        if env.user_id:
            linha = env.conn.execute("SELECT nome FROM core_user WHERE id = %s", (env.user_id,)).fetchone()
            return linha[0] if linha else None
    except Exception:  # noqa: BLE001
        return None
    return None


def _tipo(env, ordem_id):
    ordem = env["svc.ordem"].browse([ordem_id]) if ordem_id else None
    return _tipo_da_ordem(env, ordem) if ordem else None


# ------------------------------------------------------------------ técnicos da OS
def preparar_tecnico(model, vals, rec):
    env = model.env
    ordem_id = vals.get("ordem_id", rec.ordem_id if rec else None)
    tecnico_id = vals.get("tecnico_id", rec.tecnico_id if rec else None)
    if tecnico_id:
        pessoa = env["core.parceiro"].browse([tecnico_id])
        if not pessoa or not pessoa.ativo or not pessoa.eh_funcionario:
            raise OsErro("O técnico precisa estar ativo e com a marca de funcionário.")
    tipo = _tipo(env, ordem_id)
    outros = [t for t in env["svc.ordem_tecnico"].search(Filter.eq("ordem_id", ordem_id), limit=50)
              if not rec or t.id != rec.id]
    if any(t.tecnico_id == tecnico_id for t in outros):
        raise OsErro("Este técnico já está na OS.")
    if tipo and not tipo.multi_tecnico and outros:
        raise OsErro("Este tipo de atendimento aceita um técnico só por OS.")
    return vals


# ------------------------------------------------------------------ apontamento
def _fmt_horas(minutos: int) -> str:
    return f"{minutos // 60}h{minutos % 60:02d}"


def preparar_apontamento(model, vals, rec):
    env = model.env
    ordem_id = vals.get("ordem_id", rec.ordem_id if rec else None)
    inicio = vals.get("inicio", rec.inicio if rec else None)
    fim = vals.get("fim", rec.fim if rec else None)
    ordem = env["svc.ordem"].browse([ordem_id]) if ordem_id else None
    if not ordem:
        raise OsErro("OS não encontrada nesta empresa.")
    if ordem.estado != "aberta":
        raise OsErro("Esta OS já está fechada ou cancelada.")
    tipo = _tipo_da_ordem(env, ordem)
    if tipo and not tipo.usa_apontamento:
        raise OsErro("Este tipo de atendimento não usa apontamento de horas.")
    if not inicio:
        raise OsErro("Informe o início do apontamento.")
    if fim is not None and fim <= inicio:
        raise OsErro("O fim precisa ser depois do início.")
    vals["minutos"] = int((fim - inicio).total_seconds() // 60) if fim is not None else None
    return vals


def atualizar_horas(env, ordem_id) -> None:
    """Soma o que foi apontado na OS (só o que já fechou) e guarda em Horas e Tempo gasto."""
    total = sum(a.minutos or 0 for a in env["svc.apontamento"].search(Filter.eq("ordem_id", ordem_id), limit=1000))
    ordem = env["svc.ordem"].browse([ordem_id])
    if ordem and ordem.estado == "aberta":
        ordem.write({"horas": round(total / 60, 4), "tempo_gasto": _fmt_horas(total) if total else None})


def em_andamento(env, ordem_id) -> list:
    return [a for a in env["svc.apontamento"].search(Filter.eq("ordem_id", ordem_id), limit=100) if a.fim is None]


def iniciar_apontamento(env, ordem, tecnico_id=None):
    ordem = env["svc.ordem"].browse([ordem.id])
    _exigir_aberta(ordem)
    tecnicos = [t.tecnico_id for t in env["svc.ordem_tecnico"].search(Filter.eq("ordem_id", ordem.id), limit=50)]
    alvo = tecnico_id or ordem.funcionario_id or (tecnicos[0] if tecnicos else None)
    if not alvo:
        raise OsErro("Informe o funcionário ou um técnico na OS para apontar o tempo.")
    if any(a.tecnico_id == alvo for a in em_andamento(env, ordem.id)):
        raise OsErro("Já há um apontamento em andamento para este técnico nesta OS.")
    aberto = env["svc.apontamento"].search(Filter.and_(Filter.eq("tecnico_id", alvo), Filter.is_null("fim")), limit=1)
    if aberto:
        raise OsErro("Este técnico já tem um apontamento em andamento em outra OS. Pare esse antes.")
    return env["svc.apontamento"].create({"ordem_id": ordem.id, "tecnico_id": alvo, "inicio": clock.now()})


def parar_apontamento(env, ordem):
    ordem = env["svc.ordem"].browse([ordem.id])
    _exigir_aberta(ordem)
    abertos = em_andamento(env, ordem.id)
    if not abertos:
        raise OsErro("Não há apontamento em andamento nesta OS.")
    agora = clock.now()
    for a in abertos:
        a.write({"fim": max(agora, a.inicio + dt.timedelta(minutes=1))})
    return env["svc.ordem"].browse([ordem.id])


# ------------------------------------------------------------------ anexos e assinatura
def adicionar_anexo(env, ordem, dados: bytes, *, nome: str = "", tipo: str = "foto", legenda: str = ""):
    ordem = env["svc.ordem"].browse([ordem.id])
    if not ordem:
        raise OsErro("OS não encontrada nesta empresa.")
    if ordem.estado == "cancelada":
        raise OsErro("Esta OS está cancelada.")
    if tipo not in TIPOS_ARQUIVO:
        raise OsErro("Tipo de anexo inválido.")
    if not dados:
        raise OsErro("Escolha um arquivo.")
    if len(dados) > MAX_ANEXO:
        raise OsErro("Arquivo grande demais (máximo 5 MB).")
    mime = _detectar(dados)
    if tipo in ("foto", "assinatura") and not (mime or "").startswith("image/"):
        raise OsErro("Envie uma imagem PNG, JPG, WEBP ou GIF.")
    if tipo == "documento" and mime not in ("application/pdf",) and not (mime or "").startswith("image/"):
        raise OsErro("Documento: envie um PDF ou uma imagem.")
    return env["svc.anexo"].create({
        "ordem_id": ordem.id, "tipo": tipo, "nome": (nome or "")[:120] or None, "legenda": (legenda or "").strip()[:200] or None,
        "mime": mime, "arquivo": dados, "criado_em": clock.now(), "usuario": _nome_usuario(env)})


def _detectar(dados: bytes) -> str | None:
    if dados[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if dados[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if dados[:4] == b"RIFF" and dados[8:12] == b"WEBP":
        return "image/webp"
    if dados[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if dados[:5] == b"%PDF-":
        return "application/pdf"
    return None


def registrar_assinatura(env, ordem, png: bytes, nome: str):
    nome = (nome or "").strip()
    if not nome:
        raise OsErro("Informe o nome de quem assina.")
    if _detectar(png) != "image/png":
        raise OsErro("A assinatura não chegou como imagem. Desenhe de novo.")
    return adicionar_anexo(env, ordem, png, nome="assinatura.png", tipo="assinatura", legenda=f"Assinatura de {nome}")


def remover_anexo(env, anexo):
    ordem = env["svc.ordem"].browse([anexo.ordem_id])
    if ordem and ordem.estado == "fechada":
        raise OsErro("A OS já foi recebida: os anexos ficam guardados.")
    anexo.unlink()


def conferir_para_receber(env, ordem) -> None:
    """Assinatura e fotos que o tipo de atendimento exige antes do recebimento."""
    tipo = _tipo_da_ordem(env, ordem)
    if not tipo:
        return
    tipos = {a.tipo for a in env["svc.anexo"].search(Filter.eq("ordem_id", ordem.id), limit=500)}
    if tipo.exige_assinatura and "assinatura" not in tipos:
        raise OsErro("Este tipo de atendimento exige a assinatura do cliente antes de receber.")
    if tipo.exige_anexo and "foto" not in tipos:
        raise OsErro("Este tipo de atendimento exige ao menos uma foto antes de receber.")
