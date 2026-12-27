"""Calendário da transição de 2027, sem calcular alíquotas nem definir obrigações.

Fonte: comunicado conjunto RFB/CGIBS de 24/12/2026, em cumprimento ao acordo judicial
homologado com eficácia imediata, sujeito a referendo do Plenário.
Os novos tributos têm destaque em teste em janeiro e fevereiro; a incidência/cobrança
efetiva é adiada para março. Os prazos documentais não são deslocados por este calendário.
"""

from datetime import date

INICIO_DESTAQUE_2027 = date(2027, 1, 1)
INICIO_COBRANCA_2027 = date(2027, 3, 1)


def destaque_teste_transicao_2027(dia: date) -> bool:
    """Destaque não constitui tributo exigível nos dois meses da prorrogação."""
    return INICIO_DESTAQUE_2027 <= dia < INICIO_COBRANCA_2027
