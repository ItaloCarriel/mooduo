"""Quem administra o Personalizador 3D (decisão D22 do Italo, 14/12/2026).

* O par de grupos Usuário/Administrador do app (chave ``personalizador_3d``) nasce sozinho (``acesso_padrao.garantir``);
  o grupo Curador Mooduo vem da migração 0001 (catálogo global, etapa E5).
* Ajustes salvos (``m3d.preset``): só o Administrador salva e altera o "Padrão da empresa" (``usuario_id`` vazio) e
  põe o cadeado (``bloqueado``). O Usuário salva, altera e exclui (arquiva) só os próprios ajustes sem cadeado.
* Administrador do sistema e o próprio sistema (sem usuário) passam por tudo.
"""

from __future__ import annotations

APP = "personalizador_3d"
GRUPO_ADMIN = "Administrador"
GRUPO_CURADOR = "Curador Mooduo"


def e_administrador(acesso) -> bool:
    """``acesso``: o ``mooduo.orm.acesso.Acesso`` da pessoa (``env.acesso``)."""
    if acesso.e_super():
        return True
    return acesso.tem_grupo(APP, GRUPO_ADMIN) or acesso.tem_grupo(APP, GRUPO_CURADOR)


def e_admin_empresa(acesso) -> bool:
    """Q2: quem cria e publica modelo da empresa é o grupo Administrador do 3D (e o superusuário, para quem
    ``tem_grupo`` devolve verdadeiro). O Curador Mooduo não entra: modelo global só na central, e gravar global
    pede o RLS do núcleo."""
    return acesso.tem_grupo(APP, GRUPO_ADMIN)


def e_curador(acesso) -> bool:
    return acesso.e_super() or acesso.tem_grupo(APP, GRUPO_CURADOR)


def conferir_preset(env, novo: dict, antigo=None) -> None:
    """Recusa (AccessError) o que o Usuário não pode fazer num ajuste salvo. ``novo``: como o registro fica depois;
    ``antigo``: o registro de antes (na alteração e no arquivar)."""
    from mooduo.orm import AccessError

    if env.user_id is None or e_administrador(env.acesso):
        return
    eu = str(env.user_id)
    if antigo is not None:
        if str(antigo.usuario_id or "") != eu:
            raise AccessError("Você só altera e exclui os seus próprios ajustes salvos.")
        if antigo.bloqueado:
            raise AccessError("Este ajuste está com cadeado: só o Administrador do Personalizador 3D altera.")
    if not novo.get("usuario_id") or novo.get("padrao_da_casa"):
        raise AccessError("Só o Administrador do Personalizador 3D salva o Padrão da empresa.")
    if str(novo["usuario_id"]) != eu:
        raise AccessError("Você só salva ajustes para você mesmo.")
    if novo.get("bloqueado"):
        raise AccessError("Só o Administrador do Personalizador 3D põe o cadeado num ajuste.")
