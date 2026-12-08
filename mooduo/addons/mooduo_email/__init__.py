"""E-mail: o serviço único de envio de e-mail do Mooduo (qualquer módulo, qualquer tipo de mensagem).

Uso nos módulos::

    from mooduo.addons.mooduo_email import enviar_email
    enviar_email(env, "cliente@exemplo.com", "agenda_lembrete", {"cliente": "Maria", ...},
                 anexos=[("danfe.pdf", pdf_bytes, "application/pdf")])

A mensagem entra na fila (``email.mensagem``) e o agendador do servidor envia, com novas tentativas.
Veja ``docs/email/GUIA_EMAIL.md``.
"""

from . import models  # noqa: F401


def enviar_email(*args, **kwargs):
    from .servico import enviar_email as _enviar

    return _enviar(*args, **kwargs)
