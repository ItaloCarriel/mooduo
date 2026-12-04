"""NFS-e municipal (fora do Emissor Nacional) para os municípios atendidos.

* Vilhena/RO (IBGE 1100304): WebISS, padrão ABRASF 2.02 (``abrasf`` + ``webiss``).
* Porto Velho/RO (IBGE 1100205): API municipal (E&L) com a DPS do leiaute nacional 1.01 (``porto_velho``).

A NFS-e Nacional continua sendo o padrão; o canal municipal só vale para esses dois municípios e é escolhido por
empresa em Configurações › Fiscal (``fiscal.nfse_canal``).
"""

VILHENA = "1100304"
PORTO_VELHO = "1100205"
MUNICIPIOS = {VILHENA: "Vilhena/RO (WebISS, ABRASF 2.02)", PORTO_VELHO: "Porto Velho/RO (API municipal, DPS nacional 1.01)"}
