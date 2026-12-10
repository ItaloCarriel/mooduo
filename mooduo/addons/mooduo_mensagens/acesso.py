"""Quem pode o quê no chatter: o acesso vem sempre do **registro pai** (como o ``mail.message`` do Odoo).

* Ver o fio, escrever nota e anexar: quem lê o registro (regra de registro + RLS + o verificador do modelo, ex.: o técnico
  só nas O.S. dele). A nota por quem só lê é a decisão D13 (configurável em ``mensagens.nota_por_leitor``).
* Mensagem ao cliente, seguidores de outros, agendar atividade e iniciar plano: quem altera o registro.
* Concluir, adiar ou cancelar atividade: o responsável (lendo o registro) ou quem altera o registro.
* Tipos de atividade e planos: o administrador do sistema ou o Administrador do aplicativo Serviços.

A RLS por empresa é a segunda barreira (não decide o acesso ao registro).
"""

from __future__ import annotations

import uuid
from typing import Callable

from mooduo.orm import AccessError, Filter, registry

MODULO = "mooduo_mensagens"
# Modelos de negócio ligados ao chatter nativo; não expõe tabelas técnicas nem registros de segurança.
FICHAS_NATIVAS = {
    "core.parceiro": "/clientes",
    "core.produto": "/produtos",
    "venda.pedido": "/vendas",
    "compra.pedido": "/compras",
    "fin.movimento": "/financeiro/movimentos",
    "loc.contrato": "/locacao/contratos",
}


class MensagensErro(ValueError):
    """Erro de uso mostrado à pessoa (texto pronto)."""


# modelo → fn(env, registro, perm) -> None | texto do motivo da recusa
VERIFICADORES: dict[str, Callable] = {}


def registrar_verificador(modelo: str, fn: Callable) -> None:
    VERIFICADORES[modelo] = fn


def instalado(env) -> bool:
    """O módulo está instalado neste banco? (O código pode estar carregado sem o módulo instalado.)"""
    cache = env.__dict__.setdefault("_msg_cache", {})
    if "instalado" not in cache:
        try:
            linha = env.conn.execute("SELECT state FROM mooduo_module_state WHERE name = %s", (MODULO,)).fetchone()
            cache["instalado"] = bool(linha and linha[0] == "installed")
        except Exception:  # noqa: BLE001 — banco sem a tabela de módulos
            cache["instalado"] = False
    return cache["instalado"]


def modelo_habilitado(env, modelo: str) -> bool:
    if modelo not in registry:
        return False
    linha = env.conn.execute("SELECT ativo FROM msg_modelo WHERE modelo = %s", (modelo,)).fetchone()
    return bool(linha and linha[0])


def _negar(texto: str = "Registro não encontrado ou sem acesso.") -> None:
    raise AccessError(texto)


def registro(env, modelo: str, registro_id, perm: str = "read"):
    """O registro pai, se a pessoa pode ``perm`` ('read' ou 'write') nele. Senão, ``AccessError``."""
    if not instalado(env):
        _negar("O módulo Mensagens e atividades não está instalado.")
    if not modelo_habilitado(env, modelo):
        _negar("Este cadastro não tem mensagens.")
    try:
        rid = registro_id if isinstance(registro_id, uuid.UUID) else uuid.UUID(str(registro_id))
    except (TypeError, ValueError):
        _negar()
    rec = env[modelo].browse([rid])                       # regra de registro (ORM) + RLS (banco)
    if not rec:
        _negar()
    if modelo in FICHAS_NATIVAS:
        from mooduo.addons.mooduo_core import segmentos

        url = FICHAS_NATIVAS[modelo]
        if any(url == p or url.startswith(p + "/") for p in segmentos.prefixos_ocultos(env.conn)):
            _negar()
        if modelo == "loc.contrato" and "mooduo_locacao" in segmentos.desligados(env.conn, env.company_id):
            _negar()
        cid = rec._records[0].get("company_id")
        if not env.company_id or (cid and cid != env.company_id):
            _negar()
    if perm == "write":
        env.acesso.exigir(modelo, "write")
        cls = registry.get(modelo)
        if not env[modelo].search(Filter.and_(Filter.eq("id", rid), env.acesso.dominio(cls, "write")), limit=1):
            _negar("Você não pode alterar este registro.")
    fn = VERIFICADORES.get(modelo)
    if fn is not None:
        motivo = fn(env, rec, perm)
        if motivo:
            _negar(motivo)
    return rec


def pode(env, modelo: str, registro_id, perm: str = "read") -> bool:
    try:
        registro(env, modelo, registro_id, perm)
        return True
    except AccessError:
        return False


def perm_nota(env) -> str:
    """Escrever nota interna e anexar: 'read' (recomendado, D13) ou 'write', conforme a configuração da empresa."""
    try:
        from mooduo.addons.mooduo_settings.models import get_value

        return "read" if get_value(env, "mensagens.nota_por_leitor") is not False else "write"
    except Exception:  # noqa: BLE001
        return "read"


def pode_configurar(env) -> bool:
    """Tipos de atividade e planos: administrador do sistema ou Administrador do aplicativo Serviços."""
    if env.acesso.e_super():
        return True
    try:
        return env.acesso.tem_grupo("servicos", "Administrador")
    except Exception:  # noqa: BLE001
        return False


def exigir_configurar(env) -> None:
    if not pode_configurar(env):
        raise AccessError("Só o administrador cuida dos tipos de atividade e dos planos.")


# ------------------------------------------------------------------ O.S.: o técnico só nas dele e não altera a ficha
def _verificar_ordem(env, rec, perm: str):
    try:
        from mooduo.addons.mooduo_service.acesso import papel_do_usuario, tecnico_pode
    except ImportError:                                    # pragma: no cover — Serviços sem o código
        return None
    if env.user_id is None:
        return None
    linha = env.conn.execute("SELECT is_admin FROM core_user WHERE id = %s", (env.user_id,)).fetchone()
    papel, tecnico_id = papel_do_usuario(env.conn, env.user_id, env.company_id, bool(linha and linha[0]))
    if papel != "tecnico":
        return None
    if not tecnico_pode(env, tecnico_id, rec.id):
        return "Esta OS não é sua."
    if perm == "write":
        return "O técnico age na OS pelos botões e pelas notas, sem alterar a ficha."
    return None


registrar_verificador("svc.ordem", _verificar_ordem)
