# Pacotes XSD oficiais

Esta pasta recebe os pacotes **oficiais** (Portal Nacional da NF-e/CT-e/MDF-e, SVRS, Portal da NFS-e Nacional),
exatamente como são distribuídos. O Mooduo **não** reescreve schema nenhum.

```
xsd/
  nfe/PL_009_V4/…   nfe/PL_010/…        (nfce usa o mesmo pacote da NF-e: aponte o mesmo conteúdo ou copie)
  cte/PL_CTe_400/…
  mdfe/PL_MDFe_300b/…
  nfse_nacional/DPS_NACIONAL_V1/…   nfse_nacional/openapi/swagger.json
  artefatos.lock.json                    origem, data e SHA-256 de cada instalação
```

* Os nomes de pasta e os arquivos de entrada esperados estão em `../config/matriz_versoes.yaml`.
* Instalar: `python scripts/fiscal_baixar_artefatos.py --doc nfe --pacote PL_010 --zip <arquivo.zip>`.
* Ver o que falta: `python scripts/fiscal_baixar_artefatos.py --conferir`.
* Outra pasta: variável `MOODUO_FISCAL_XSD`.
* NFC-e: a matriz espera `xsd/nfce/<pacote>/`; como o leiaute é o da NF-e, instale o mesmo .zip nos dois.
