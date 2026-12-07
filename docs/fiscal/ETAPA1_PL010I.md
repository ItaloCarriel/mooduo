# Etapa 1 da NT 2026.005 / PL 010i: guarda do IBS/CBS, virada de 14/12/2026 e rollback

Plano: AM-10 (Arquiteto Mooduo), Etapa 1 (E1.1, E1.2, E1.3). Entra em produção em **14/12/2026** (Ato Técnico
Conjunto 13/2026; NT 2025.002 v1.60, etapa 1). A troca é **por data** na matriz de versões: o código novo pode ir ao ar
antes; até 13/12 tudo sai no PL_010h, de 14/12 em diante no PL_010i.

## O que mudou
- `emissor/config/matriz_versoes.yaml`: cada pacote de `nfe`/`nfce` tem `nivel_rtc` (PL_009g=0, PL_010h=1,
  PL_010i=2). PL_010h termina em 2026-12-13; PL_010i começa em 2026-12-14.
- `emissor/nucleo/matriz.py`: a carga da matriz para com `ErroConfiguracao` se o `nivel_rtc` faltar, for inválido,
  diminuir no tempo, ou se houver lacuna ou sobreposição de vigência em `nfe`/`nfce`. `MOODUO_FISCAL_MATRIZ` vazia
  vale como "matriz do repositório".
- `faturamento.py`: o IBS/CBS do CRT 3 liga por `nivel_rtc >= 1` (antes: `id == "PL_010h"`, que desligaria o grupo
  em silêncio em 14/12). CRT 3 depois de 03/08/2026 com pacote de nível 0 = `ErroConfiguracao` (nota não sai).
- `mooduo_fatura/nfe_devolucao.py`: `pacote_xsd` do rascunho de devolução vem da matriz (antes: "PL_010h" fixo).
- `emissor/xsd/nfe/PL_010i/` instalado (73 XSD) a partir dos zips oficiais; `fontes_xsd.yaml` e `artefatos.lock.json`
  registram origem e SHA-256 (PL_010i_v1.02.zip = `47816c41…adaf5f25b`, Portal da NF-e
  `exibirArquivo.aspx?conteudo=DPdtd5rxWgs=`, idêntico ao espelho da SVRS). O PL 010i não republica `e110300` nem
  `e412140`: eles vêm da pasta Evento do PL 010h e compilam com o `tiposBasico_v1.03` do PL 010i.
- `docker-compose.yml`: repassa `MOODUO_FISCAL_MATRIZ` ao app (vazia por padrão).
- Testes: `tests/test_fiscal_pl010i.py` (guarda, invariantes, XSD, rollback); `tests/conftest.py` ganhou
  `MOODUO_TESTE_HOJE` para o ensaio de virada.

## Ensaio de virada (antes de cada deploy que mexa na matriz)
```
docker compose run --rm -T -e MOODUO_TESTE_HOJE=2026-12-13 app python -m pytest -q tests/test_fiscal_*.py tests/test_qa_fiscal_*.py tests/test_nfse_*.py tests/test_pdv_nfce.py tests/test_nfe_devolucao_aviso_ambiente.py
docker compose run --rm -T -e MOODUO_TESTE_HOJE=2026-12-14 app python -m pytest -q (mesma lista)
```
`MOODUO_TESTE_HOJE` fixa só o "hoje" da matriz (`pacote_vigente` sem data); o `datetime` do resto do sistema não muda.

## Rollback (quem decide: Italo, ouvindo a Fiscal)
Gatilhos: ensaio vermelho antes do deploy; NF-e/NFC-e do CRT 3 sem `IBSCBS` depois do deploy; erro de schema com o
PL_010i; aviso oficial de adiamento de 14/12.

1. **Rollback 1, só configuração (preferido, exige rebuild):** em `matriz_versoes.yaml`, remover a entrada `PL_010i`
   de `nfe` **e** de `nfce`, **e** apagar o `vigencia_fim` do PL_010h nas duas. Tirar só o PL_010i e esquecer o fim
   faz a matriz parar na carga (sem pacote em 14/12): proposital. O CRT 3 continua com IBS/CBS (PL_010h = nível 1).
2. **Rollback 2, sem rebuild:** no `.env` de `C:\PROJETOS\mooduo`:
   `MOODUO_FISCAL_MATRIZ=/app/mooduo/addons/mooduo_fiscal_br/emissor/config/matriz_versoes_pl010h.yaml`
   e recriar o app: `docker compose --env-file C:\PROJETOS\mooduo\.env up -d app` (sem `--build`). Para desfazer,
   apagar a linha e recriar de novo. O arquivo fica em `emissor/config/` (e não em `docs/`) porque `docs/` não entra
   na imagem (`.dockerignore`). Ele passa nos mesmos invariantes (teste `test_rollback2_...`).
3. **Rollback 3, código:** reverter o commit do PL_010i (E1.2) **antes** do da guarda (E1.1). Reverter só a guarda
   com o PL_010i na matriz desliga o IBS/CBS do CRT 3 em 14/12 sem erro: é exatamente o defeito que esta etapa corrige.

Não precisa voltar: a pasta `xsd/nfe/PL_010i/` (não interfere) e o `pacote_xsd` das notas já gravadas (só rastreio).

## Homologação na SEFAZ (autorizada pelo Italo em 07/12/2026, 15:39; **ainda não executada**)
Pré-requisitos que faltam: CNPJ da empresa de teste e certificado A1 (o Italo passa). **Produção é proibida.**
1. Empresa de teste com o CNPJ informado; `fiscal.ambiente = homologacao` (Configurações › Fiscal; padrão do
   settings). Conferir na tela que o ambiente é 2 antes de qualquer envio.
2. Se a trava `MOODUO_AMBIENTE_FISCAL=homologacao` (etapa 7d do plano do cloud) já estiver no main, defini-la no `.env`.
   Hoje ela **não existe** no main (16db303 / f1fce8d): a única trava é `fiscal.ambiente`.
3. Certificado A1: o fluxo atual guarda o .pfx cifrado no banco pelo cadastro da empresa (aba Certificado digital).
   A senha do .pfx não vai para o repositório nem para log; se for preciso passá-la por variável, só no `.env`
   (não versionado) e nunca impressa.
4. Casos (um envio por caso, CRT 3, ambiente 2): NF-e com IBS/CBS emitida em data ≥ 14/12 (valida no PL_010i);
   consulta do status do serviço; NFC-e CRT 3. Conferir no retorno: `tpAmb=2`, `cStat` 100 e o grupo `IBSCBS` no XML.
5. Guardar XML enviado e retorno em `C:\PROJETOS\mooduo-backups\homologacao-pl010i\` e relatar à Fiscal.
