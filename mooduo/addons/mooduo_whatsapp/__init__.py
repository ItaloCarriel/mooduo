"""mooduo_whatsapp — WhatsApp pela API oficial da Meta (Cloud API), módulo opcional.

A fila continua sendo a ``svc.notificacao`` do módulo de Serviços. O Serviços chama o transporte daqui só quando este
módulo está instalado (``mooduo_service/envio.py``). Sem o módulo, a mensagem de WhatsApp fica pendente para o envio
manual pelo link ``wa.me``.

Travas (variáveis de ambiente, só os nomes):
* ``MOODUO_WA_CENTRAL=1``: esta instalação é a central. Sem ela, nada é enviado pela Cloud API e o webhook responde 404.
* ``MOODUO_WHATSAPP_ENVIO_REAL=1``: libera a chamada a ``graph.facebook.com``. Sem ela, o envio é simulado (id ``teste-``).

App Secret e token de verificação do webhook são do app da Mooduo (um só): ``MOODUO_WA_APP_SECRET`` e
``MOODUO_WA_VERIFY_TOKEN``. Por empresa ficam o ID do número, o ID da conta do WhatsApp Business, a versão da Graph API
e o token de acesso (Configurações › WhatsApp).
"""

from . import credenciais, models  # noqa: F401

# Tela de Configurações: token e chave antiga da Evolution vão para as tabelas daqui (ponto de extensão do mooduo_settings).
credenciais.registrar()
