# Etapa 1 da NT 2026.005 / PL 010i: guarda do IBS/CBS, virada de 14/12/2026 e rollback

Plano: AM-10 (Arquiteto Mooduo), Etapa 1 (E1.1, E1.2, E1.3). Entra em produção em **14/12/2026** (Ato Técnico
Conjunto 13/2026; NT 2025.002 v1.60 + v1.61, etapa 1). A troca é **por data** na matriz de versões: o código novo pode ir ao ar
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

## Data que escolhe o pacote: o momento da transmissão (ressalvas da Fiscal, revisão do PR #186)
Nenhuma fonte oficial diz se o schema vale pelo dhEmi ou pelo recebimento. A regra segura adotada:

- **O pacote XSD é o vigente no momento da transmissão/validação, no fuso da empresa** (`clock.fuso(env)`, via
  `matriz.momento_transmissao(env)`), e não o dhEmi nem o `date.today()` do processo. O dhEmi continua sendo a hora
  real da venda/emissão. `pacote_vigente` aceita `date` ou `datetime` com fuso; sem data usa `matriz.agora()` (fuso
  padrão de `mooduo.clock`). Pontos: `emissor/nucleo/matriz.py` (`dia_de`, `agora`, `momento_transmissao`),
  `emissor/nfe/transmitter.py` (`emitir`, `autorizar_xml`), `servico.py` (`emitir_nfe`, `autorizar_contingencias`),
  `mooduo_fatura/nfe_devolucao.py` (rascunho: pacote de agora no fuso da empresa; a emissão regrava o da transmissão).
- **Contingência transmitida depois** (NFC-e tpEmis 9 de 13/12 enviada em 14/12 ou depois): valida no pacote vigente
  na transmissão. Se o pacote recusar, nada vai à rede e a nota **fica pendente** (situação `contingencia` mantida,
  `motivo` explícito com o pacote e a hora da tentativa, tentativa `validacao` registrada), **sem alterar o dhEmi nem
  remontar o XML**. O `pacote_xsd` só é regravado quando a validação da transmissão passa.
- **Janela de virada**: das 22h da véspera às 2h do dia em que um pacote começa (para o PL_010i: 13/12 22:00 a 14/12
  02:00, no fuso da empresa), `validator.validar_transmissao` valida o XML **nos dois pacotes** (o vigente e o outro,
  `matriz.pacote_da_janela`). Recusa em qualquer um = `ErroSchema` e não transmite. Fora da janela, um pacote só.
  Vale para as viradas seguintes (etapas de 2027) sem mudar código.
- **nfe e nfce viram juntas**: a carga da matriz para com `ErroConfiguracao` se `nfe` e `nfce` tiverem vigências ou
  `nivel_rtc` diferentes. A guarda do IBS/CBS (`faturamento._ibscbs_ligado`) pergunta o pacote do próprio documento
  (`nfce` para o modelo 65).
- `matriz_versoes.yaml`: `vigencia_inicio` é o primeiro dia em que o pacote vale para a transmissão/validação.
- Testes: `tests/test_fiscal_pl010i_ressalvas.py`. `MOODUO_TESTE_HOJE` agora fixa `matriz.agora()` (o dia pedido às
  12h, fora da janela).

### Rodada 2 da revisão (PR #197): ajustes recomendados pela Fiscal
- **Janela estrita por virada** (`janela_estrita` no pacote que começa a virada; padrão `false`). Com `true` (PL_010i,
  em nfe e nfce), recusa no outro pacote dentro da janela = `ErroJanelaVirada`, não transmite. Sem a marca, a recusa
  vira aviso: log + tentativa `aviso_virada` no documento, e a nota segue no pacote vigente. Recusa no pacote
  VIGENTE bloqueia sempre. Para as etapas de 2027: marcar `true` só se o pacote novo for aditivo ao anterior.
- **Janela também no horário de Brasília** (a SEFAZ vira às 00:00 BRT): vale a janela no fuso da empresa OU em
  America/Sao_Paulo. No AC (UTC-5) a janela abre às 20:00 locais de 13/12 (22:00 BRT); em Manaus, às 21:00.
- **Emissão normal recusada na janela** (virada estrita): a nota fica `rejeitada` com cStat 0, motivo
  "Recusada na validação local, não enviada à SEFAZ (...)" e tentativa `validacao`. Nada vai à rede.
- **Raio do erro de carga**: erro de nível, vigência ou `janela_estrita` em nfe/nfce (ou nfe ≠ nfce) bloqueia só
  NF-e e NFC-e; CT-e, MDF-e e NFS-e continuam emitindo.
- **Checagem no build/deploy, não no caixa**: `emissor/checagem.py` carrega a matriz, confere um pacote vigente em
  nfe/nfce de hoje até hoje+30 dias e roda `xsd.faltando()`.
  - Build: o `Dockerfile` roda a checagem; matriz do repositório ou XSD quebrados param o build e o container antigo
    segue no ar.
  - **Deploy (passo novo, antes do `up -d`)**, que confere o ambiente real, inclusive `MOODUO_FISCAL_MATRIZ`:
    `docker compose --env-file C:\PROJETOS\mooduo\.env run --rm --no-deps -T app python -m mooduo checar-fiscal`
    Saída diferente de 0 = não fazer o deploy. Está no roteiro: `deploy/README.md` e
    `scripts/checar_fiscal_antes_do_deploy.ps1` (rodada 3).
  - Partida (`serve`): o mesmo resultado só vai para o log (`mooduo.fiscal`); o servidor sobe.
  - Em 07/12/2026 o `.env` de produção não define `MOODUO_FISCAL_MATRIZ` e o container no ar a recebe vazia, ou
    seja, usa a matriz do repositório.

### Rodada 3 da revisão (PR #232): observações baixas
- **Erro estrutural na matriz vira ErroConfiguracao.** Os casos cobertos são pacote sem `id`, documento sem
  `versao_leiaute`, data inválida, seção que não é mapa ou lista, arquivo inexistente, ilegível ou sem `documentos`.
  Antes isso subia como KeyError/TypeError/OSError e a tela do PDV devolvia 500 com a venda paga. Agora é ErroFiscal:
  o caixa vê "NFC-e não emitida: matriz de versões ..." e a venda fica paga, sem nota, pendente de documento fiscal
  (rev 2.10: a venda nunca é bloqueada). Erro estrutural em nfe/nfce bloqueia só os dois; em outro documento ou no
  arquivo, bloqueia todos, mas como mensagem. O botão "Emitir NFC-e" do cupom também não devolve mais 500 em erro
  inesperado.
- **`checar-fiscal` no roteiro de deploy**: `deploy/README.md` e `scripts/checar_fiscal_antes_do_deploy.ps1`.

### Evento e211120: não implementar (pendência fechada em 14/12/2026)
- **Evento e211120**: **não implementar**. O evento foi **extinto na NT 2025.002 v1.40**. Por isso não está na pasta
  Evento do PL_010h nem do PL_010i instalados no repositório, embora o `Eventos_RTC.zip` baixado da SVRS em
  07/12/2026 ainda o trouxesse (zip de versão anterior). Nenhum código gera ou espera esse evento.

### Ajuste SINIEF 32/25, cláusula 3ª, §9º (desde 14/12/2026)
- `mooduo_fiscal_br/sinief_32_25.py`: a NF-e (modelo 55) de saída (tpNF=1) que referencia NFC-e (refNFe com chave modelo
  65), exceto a complementar (finNFe=2), e a NF-e com CFOP 5929/6929 são recusadas **antes da transmissão**, com
  mensagem em português. Não dependemos das rejeições 679/375 da SEFAZ (não confirmadas).
- Pontos de checagem: `servico.emitir_nfe` (porta única: fatura, pedido, devolução e contingência),
  `nfe_devolucao.preparar_rascunho` (rascunho da devolução de compra) e a tela de conferência `/fiscal/fatura/<id>`
  (aviso). A devolução de venda (tpNF=0) que referencia a NFC-e do cliente continua permitida. O builder não mudou.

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
