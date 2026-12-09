"""A Pagar e A Receber: dois atalhos na tela inicial para as contas em aberto do Financeiro.

Não tem tabelas nem telas próprias. Os tiles levam às listas que o painel do Financeiro já usa (``/financeiro/lancamentos``
com ``f=contas_pagar`` e ``f=contas_receber``), e o critério de "em aberto" é o de ``mooduo_fatura``. Os tiles são
registrados em ``mooduo/web/app.py`` (lista APPS) e só aparecem com este módulo e o Financeiro instalados e ligados
para a empresa (Módulos por empresa).
"""
