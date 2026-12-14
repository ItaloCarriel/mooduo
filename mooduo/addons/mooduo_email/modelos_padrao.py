"""Modelos de e-mail que vêm com o Mooduo. Cada empresa ganha uma cópia editável na primeira vez que abre a lista
(Configurações › Comunicação › Modelos de e-mail). Sem cópia, vale o texto daqui.

Variáveis sempre disponíveis: ``empresa.nome``, ``empresa.email``, ``empresa.telefone``, ``hoje``.
As outras vêm no contexto que o módulo passa a ``enviar_email`` (veja ``variaveis`` de cada modelo).
"""

from __future__ import annotations

MODELOS: dict[str, dict] = {
    "teste": {
        "nome": "E-mail de teste", "categoria": "teste", "variaveis": "usuario",
        "assunto": "Teste de envio de e-mail · {{ empresa.nome }}",
        "html": "<p>Olá!</p><p>Este é um e-mail de teste do Mooduo para <b>{{ empresa.nome }}</b>.</p>"
                "<p>Se você recebeu, o envio de e-mail está funcionando.</p>"
                "{% if usuario %}<p>Enviado por {{ usuario }}.</p>{% endif %}",
    },
    "agenda_confirmacao": {
        "nome": "Agenda: pedir confirmação", "categoria": "agenda",
        "variaveis": "cliente, servico, profissional, dia, hora, link",
        "assunto": "Seu horário em {{ empresa.nome }}",
        "html": "<p>Olá {{ cliente }}!</p><p>Seu horário de <b>{{ servico }}</b> está marcado para "
                "<b>{{ dia }} às {{ hora }}</b>{% if profissional %} com {{ profissional }}{% endif %}.</p>"
                "{% if link %}<p><a href=\"{{ link }}\">Confirmar ou cancelar o horário</a></p>{% endif %}",
    },
    "agenda_lembrete": {
        "nome": "Agenda: lembrete", "categoria": "agenda",
        "variaveis": "cliente, servico, profissional, dia, hora, link",
        "assunto": "Lembrete do seu horário em {{ empresa.nome }}",
        "html": "<p>Olá {{ cliente }}!</p><p>Passando para lembrar do seu horário de <b>{{ servico }}</b>: "
                "<b>{{ dia }} às {{ hora }}</b>{% if profissional %} com {{ profissional }}{% endif %}.</p>"
                "{% if link %}<p><a href=\"{{ link }}\">Confirmar ou cancelar</a></p>{% endif %}",
    },
    "cobranca": {
        "nome": "Cobrança", "categoria": "cobranca", "variaveis": "cliente, documento, valor, vencimento, link, linha_digitavel, pix",
        "assunto": "{{ empresa.nome }}: cobrança {{ documento }} com vencimento em {{ vencimento }}",
        "html": "<p>Olá {{ cliente }},</p><p>Segue a cobrança <b>{{ documento }}</b> no valor de <b>{{ valor }}</b>, "
                "com vencimento em <b>{{ vencimento }}</b>.</p>"
                "{% if linha_digitavel %}<p>Linha digitável do boleto:<br><code>{{ linha_digitavel }}</code></p>{% endif %}"
                "{% if pix %}<p>Pix copia e cola:<br><code>{{ pix }}</code></p>{% endif %}"
                "{% if link %}<p><a href=\"{{ link }}\">Ver a cobrança</a></p>{% endif %}"
                "<p>Se já pagou, desconsidere este aviso.</p>",
    },
    "boleto": {
        "nome": "Boleto em anexo", "categoria": "cobranca", "variaveis": "cliente, documento, valor, vencimento, linha_digitavel",
        "assunto": "{{ empresa.nome }}: boleto {{ documento }} (vence em {{ vencimento }})",
        "html": "<p>Olá {{ cliente }},</p><p>O boleto <b>{{ documento }}</b> de <b>{{ valor }}</b>, com vencimento em "
                "<b>{{ vencimento }}</b>, está em anexo.</p>"
                "{% if linha_digitavel %}<p>Linha digitável:<br><code>{{ linha_digitavel }}</code></p>{% endif %}",
    },
    "nfe": {
        "nome": "Nota fiscal (NF-e/NFS-e) em anexo", "categoria": "fiscal", "variaveis": "cliente, numero, serie, chave, valor",
        "assunto": "{{ empresa.nome }}: nota fiscal {{ numero }}",
        "html": "<p>Olá {{ cliente }},</p><p>Segue em anexo a nota fiscal <b>{{ numero }}</b>"
                "{% if serie %} (série {{ serie }}){% endif %}{% if valor %}, no valor de {{ valor }}{% endif %}.</p>"
                "{% if chave %}<p>Chave de acesso: <code>{{ chave }}</code></p>{% endif %}"
                "<p>Guarde o XML: ele é o documento fiscal válido.</p>",
    },
    "recibo": {
        "nome": "Recibo", "categoria": "recibo", "variaveis": "cliente, documento, valor, forma, data",
        "assunto": "{{ empresa.nome }}: recibo {{ documento }}",
        "html": "<p>Olá {{ cliente }},</p><p>Recebemos <b>{{ valor }}</b>{% if forma %} ({{ forma }}){% endif %}"
                "{% if data %} em {{ data }}{% endif %}, referente a <b>{{ documento }}</b>. Obrigado!</p>",
    },
    "orcamento": {
        "nome": "Orçamento", "categoria": "orcamento", "variaveis": "cliente, documento, valor, validade, link",
        "assunto": "{{ empresa.nome }}: orçamento {{ documento }}",
        "html": "<p>Olá {{ cliente }},</p><p>Segue o orçamento <b>{{ documento }}</b>{% if valor %} no valor de "
                "<b>{{ valor }}</b>{% endif %}{% if validade %}, válido até {{ validade }}{% endif %}.</p>"
                "{% if link %}<p><a href=\"{{ link }}\">Ver e aprovar o orçamento</a></p>{% endif %}",
    },
    "aviso": {
        "nome": "Aviso geral", "categoria": "aviso", "variaveis": "cliente, titulo, mensagem",
        "assunto": "{{ titulo or ('Aviso de ' ~ empresa.nome) }}",
        "html": "<p>Olá {{ cliente or '' }},</p><p>{{ mensagem }}</p>",
    },
    "marketing": {
        "nome": "Marketing (promoção, novidade)", "categoria": "marketing", "marketing": True,
        "variaveis": "cliente, titulo, mensagem", "assunto": "{{ titulo or ('Novidades de ' ~ empresa.nome) }}",
        "html": "<p>Olá {{ cliente or '' }},</p><p>{{ mensagem }}</p>",
    },
}

# moldura comum (cabeçalho com o nome da empresa e rodapé). ``conteudo`` já vem renderizado.
LAYOUT = """<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>{{ assunto }}</title></head>
<body style="margin:0;padding:0;background:#f4f4f5;font-family:Arial,Helvetica,sans-serif;color:#18181b">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#f4f4f5;padding:24px 0"><tr><td align="center">
<table role="presentation" width="600" cellpadding="0" cellspacing="0" style="max-width:600px;width:100%;background:#ffffff;border-radius:8px">
<tr><td style="padding:20px 28px;border-bottom:1px solid #e4e4e7;font-size:18px;font-weight:bold">{{ empresa.nome }}</td></tr>
<tr><td style="padding:24px 28px;font-size:15px;line-height:1.55">{{ conteudo }}</td></tr>
<tr><td style="padding:16px 28px;border-top:1px solid #e4e4e7;font-size:12px;color:#71717a">
{{ empresa.nome }}{% if empresa.telefone %} · {{ empresa.telefone }}{% endif %}{% if empresa.email %} · {{ empresa.email }}{% endif %}
{% if link_descadastro %}<br>Não quer mais receber estas mensagens? <a href="{{ link_descadastro }}" style="color:#71717a">Descadastre-se</a>.{% endif %}
</td></tr></table></td></tr></table></body></html>"""
