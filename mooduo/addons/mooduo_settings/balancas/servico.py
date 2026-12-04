"""Testar a conexão, enviar PLU e agendar envio pelo adaptador da balança, gravando cada operação no log."""

from __future__ import annotations

from collections.abc import Sequence

from mooduo import clock

from ..balanca_models import AVISO_PROTOCOLO, CONTEUDOS_ENVIO, RECORRENCIAS, registrar
from .adaptadores import Conector, Resultado, adaptador_para


def _adaptador(balanca, conectar: Conector | None = None):
    return adaptador_para(balanca.adaptador, balanca.ip, balanca.porta, balanca.tempo_limite, conectar=conectar)


def testar_conexao(env, balanca, conectar: Conector | None = None) -> Resultado:
    """Abre a conexão na porta configurada, guarda o resultado na balança e grava o log."""
    r = _adaptador(balanca, conectar).testar_conexao()
    balanca.write({"ultimo_teste_em": clock.now(), "ultimo_resultado": "ok" if r.ok else "erro",
                   "ultima_mensagem": r.mensagem})
    registrar(env, balanca, "teste_conexao", r.ok, r.mensagem)
    return r


def enviar_plu(env, balanca, itens: Sequence[dict], conectar: Conector | None = None) -> Resultado:
    """Envia o cadastro de produtos à balança. Sem protocolo confirmado, o adaptador recusa e o log registra."""
    r = _adaptador(balanca, conectar).enviar_plu(list(itens))
    registrar(env, balanca, "envio_plu", r.ok, r.mensagem)
    return r


def _rotulo(opcoes, chave: str) -> str:
    for k, lbl in opcoes:
        if k == chave:
            return lbl
    return chave


def agendar_envio(env, balanca, enviar_em, recorrencia: str = "unica", conteudo: str = "carga_produtos",
                  observacao: str = ""):
    """Grava um envio programado. Não abre conexão com a balança."""
    if not enviar_em:
        raise ValueError("Enviar em: informe a data e a hora do envio.")
    recorrencia = recorrencia or "unica"
    conteudo = conteudo or "carga_produtos"
    if recorrencia not in {k for k, _ in RECORRENCIAS}:
        raise ValueError("Repetição: escolha uma vez, todo dia ou toda semana.")
    if conteudo not in {k for k, _ in CONTEUDOS_ENVIO}:
        raise ValueError("O que enviar: escolha a carga de produtos.")
    ag = env["settings.balanca_agendamento"].create({
        "balanca_id": balanca.id,
        "enviar_em": enviar_em,
        "recorrencia": recorrencia,
        "conteudo": conteudo,
        "situacao": "agendado",
        "observacao": (observacao or "").strip(),
        "criado_em": clock.now(),
    })
    quando = ag.enviar_em
    texto_quando = quando.strftime("%d/%m/%Y %H:%M") if hasattr(quando, "strftime") else str(quando)
    mensagem = (
        f"Envio agendado para {texto_quando} ({_rotulo(RECORRENCIAS, recorrencia)}, "
        f"{_rotulo(CONTEUDOS_ENVIO, conteudo)}). {AVISO_PROTOCOLO}"
    )
    registrar(env, balanca, "agendamento_envio", True, mensagem)
    return ag


def cancelar_agendamento(env, agendamento) -> None:
    """Cancela um envio agendado. O registro continua guardado."""
    if agendamento.situacao == "cancelado":
        return
    agendamento.write({"situacao": "cancelado"})
    balanca = env["settings.balanca"].browse([agendamento.balanca_id])
    registrar(env, balanca, "agendamento_envio", True,
              "Agendamento de envio cancelado. Nada foi transmitido à balança.")
