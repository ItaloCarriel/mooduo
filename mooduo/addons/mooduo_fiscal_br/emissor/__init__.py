"""Emissor fiscal unificado (NF-e, NFC-e, CT-e, MDF-e, NFS-e Nacional).

Estrutura (cada documento ganha o seu pacote com ``builder``, ``validator``, ``transmitter`` e ``events``;
o que é comum fica em ``nucleo`` e não conhece nenhum documento):

    nucleo/      assinatura XMLDSIG, validação XSD, SOAP 1.2 / REST com mTLS, retentativa, roteamento, matriz
    config/      matriz_versoes.yaml (leiaute x pacote XSD x NT x vigência) e autorizadores.yaml (URLs)
    xsd/         pacotes XSD OFICIAIS (não versionados aqui; ver xsd/LEIAME.md e scripts/fiscal_baixar_artefatos.py)

REGRA: nenhum schema ou regra de validação é escrito à mão. Se o artefato oficial não está em ``xsd/``,
o código levanta ``ErroArtefatoAusente`` dizendo exatamente onde colocá-lo.
"""
