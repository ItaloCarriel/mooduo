# Caixas do PDV: computador, série da NFC-e e impressoras

Tudo fica em **PDV › Cadastros** (só administradores): **Caixas** e **Computadores**.

## Caixa
Cada caixa (`fin.caixa`) tem:

| Campo | Para quê |
|---|---|
| Número | Caixa 1, 2, 3… Único na empresa (filial). Vazio, o sistema usa o próximo livre. |
| Série da NFC-e | Série própria do caixa. Única na empresa. Vazio, usa o número do caixa (ou a próxima série livre). Vai de 1 a 889; 890 a 999 a SEFAZ reserva. |
| Primeiro número da NFC-e | Só vale se a série ainda não tem nota. Serve para continuar a numeração de outro sistema. |
| Computador | O PDV desse computador abre só este caixa. |
| Impressoras | Uma linha por tipo de impressão (abaixo). |

**Numeração da NFC-e.** O número de cada série é o maior já emitido nela + 1. Séries diferentes não se misturam: caixa 1 (série 1) e caixa 2 (série 2) numeram cada um por si. A nota da venda sai na série do caixa onde a venda foi feita. Uma nota rejeitada reaproveita o número e a série que já tinha.

**Caixas que já existiam.** A migração 0004 deu número a cada um. O primeiro de cada empresa ficou com a série que a empresa já usava na NFC-e (a configuração ou a última nota emitida), para a numeração fiscal não voltar ao início.

## Computador (terminal)
- Na primeira vez que o PDV abre num navegador, o servidor cria um token, grava o **hash** dele em `pos.terminal` e entrega o token num cookie (`mooduo_terminal`, HttpOnly, 10 anos). O computador aparece em **PDV › Computadores** como *Aguardando vínculo*.
- O administrador **vincula** o computador a um caixa (nessa tela, ou direto na tela do PDV, botão *Vincular este computador*). Um computador opera um caixa só, e um caixa tem um computador só.
- Com o controle ligado, o PDV de cada computador mostra e abre só o caixa dele. Tela, venda, sangria, suprimento, fechamento e a sincronização de vendas offline passam pela mesma checagem. O computador sem vínculo, bloqueado ou sem cookie não opera nenhum caixa.
- **Caixa aberto não troca de computador.** Para trocar, desvincular ou bloquear, feche o caixa antes.
- **Quando o controle vale.** Configuração *Cada computador abre só o caixa dele* (PDV › Caixa, ligada por padrão) e ao menos um caixa ativo com computador vinculado. Antes do primeiro vínculo o PDV funciona como antes. Desligando a configuração, volta a ser livre.
- Quem cria um caixa a partir de um computador registrado e livre (administrador) já passa a operar esse caixa.
- Limpou os cookies do navegador? O computador volta como novo. Vincule de novo ao mesmo caixa (o caixa fechado troca de computador sem problema).

## Impressoras por tipo de impressão
Por caixa, uma linha para cada tipo: cupom NFC-e (DANFE), comprovante não fiscal, abertura de caixa, sangria, suprimento, relatório de fechamento, comprovante de cancelamento e relatório gerencial do turno. Cada linha guarda o **nome da impressora no Windows**, o **papel** (80 mm, 58 mm, A4), as **cópias** (1 a 5) e se **imprime sozinho**. Nome vazio = impressora padrão do computador.

O PDV lê a configuração em `GET /pdv/terminal/impressoras` (JSON, do caixa do computador que pede) e na função `terminal.impressora_para(env, caixa_id, tipo)`. O programa local de impressão (`agente_impressao/mooduo_impressora.py`) recebe `impressora` + `texto` em `POST /imprimir`.
