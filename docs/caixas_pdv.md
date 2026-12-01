# Caixas do PDV: computador, série da NFC-e e impressoras

Tudo fica em **PDV › Cadastros** (só administradores): **Caixas** e **Computadores**.

## Caixa
Cada caixa (`fin.caixa`) tem:

| Campo | Para quê |
|---|---|
| Número | Caixa 1, 2, 3… Único na empresa (filial). Vazio, o sistema usa o próximo livre. |
| Série da NFC-e | Série própria do caixa. Única na empresa. Vazio, usa o número do caixa (ou a próxima série livre). Vai de 1 a 889; 890 a 999 a SEFAZ reserva. |
| Emitir NFC-e ao finalizar a venda | *Como na empresa* (padrão), *Sim, emite sozinha* ou *Não, emitir pelo cupom*. Detalhes abaixo. |
| Primeiro número da NFC-e | Só vale se a série ainda não tem nota. Serve para continuar a numeração de outro sistema. |
| Computador | O PDV desse computador abre só este caixa. |
| Impressoras | Uma linha por tipo de impressão (abaixo). |

**Numeração da NFC-e.** O número de cada série é o maior já emitido nela + 1. Séries diferentes não se misturam: caixa 1 (série 1) e caixa 2 (série 2) numeram cada um por si. A nota da venda sai na série do caixa onde a venda foi feita. Uma nota rejeitada reaproveita o número e a série que já tinha.

**Emitir NFC-e ao finalizar a venda (aba NFC-e do caixa).**
- *Sim*: ao finalizar, a NFC-e é pedida à SEFAZ na hora. A tela mostra "Autorizando a NFC-e…" até o cupom abrir com o resultado.
- *Não*: a venda fecha sem nota ("Abrindo o cupom…"). O cupom mostra o aviso "Venda finalizada sem NFC-e" e o botão **Emitir NFC-e** em destaque, para o operador emitir quando quiser.
- *Como na empresa* (padrão; os caixas que já existiam ficaram assim na migração 0008): segue **Configurações › PDV › Emitir NFC-e ao finalizar a venda** (`pdv.emitir_nfce`, ligada por padrão).
- **Ordem:** o caixa com *Sim* ou *Não* vence a configuração da empresa. Em qualquer caso a empresa precisa estar **habilitada para NFC-e** (Fiscal). Sem a habilitação nada sai sozinho, e o botão do cupom explica o motivo.
- **Venda offline:** quando a venda sem internet sincroniza, a nota em contingência segue a mesma regra. Com *Não*, a venda sincroniza sem nota e a emissão fica para o botão do cupom.
- O restaurante (fechar comanda) tem o fluxo próprio e não usa esta opção.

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

## Como cada impressão sai (SM-16)
O PDV imprime cada tipo na impressora configurada no caixa, pelo **programa local de impressão** (`agente_impressao/mooduo_impressora.py`, escutando em `http://127.0.0.1:9911` no PC do caixa).

1. A tela pede ao servidor `GET /pdv/impressao/<tipo>/<id>`: volta o **texto pronto** na largura do papel (48 colunas em 80 mm, 32 em 58 mm, 80 em A4) e a impressora, cópias e *imprime sozinho* do tipo (`mooduo_pos_base/impressao.py`, função `montar`).
2. `static/pdv_impressao.js` manda o texto ao programa (`POST /imprimir`), uma vez por cópia. O programa converte para CP850 e envia RAW ao spooler do Windows, com corte no fim.
3. **Sem impressora com nome para o tipo, ou com o programa fechado ou com erro**, sai pelo navegador: a própria tela do cupom (`window.print()`) ou a página `GET /pdv/impressao/<tipo>/<id>/pagina`, na impressora padrão do Windows. Para não abrir o diálogo, abra o Chrome com `--kiosk-printing`. Quando o programa falha, a tela mostra o motivo.
4. *Imprime sozinho* desligado: nada sai automaticamente; o botão **Imprimir** continua imprimindo.

| Tipo | Quando sai | Registro |
|---|---|---|
| `nfce` | Ao finalizar a venda com NFC-e autorizada (ou em contingência) e no botão Imprimir do cupom. DANFE NFC-e resumido com chave, protocolo e **QR Code ESC/POS** (`GS ( k`) no próprio texto. | venda |
| `comprovante` | Mesmo momento, quando a venda não tem NFC-e autorizada. Sem linha própria, NFC-e e comprovante usam a configuração um do outro. | venda |
| `abertura` | Ao abrir o caixa (`/pdv?imprimir=abertura:<sessão>`). | sessão |
| `sangria` / `suprimento` | Ao registrar (`/pdv/caixa/<id>?imprimir=sangria:<movimento>`). | movimento do caixa |
| `cancelamento` | Ao cancelar a venda. | venda |
| `fechamento` | Ao fechar o caixa: resumo do turno e conferência por forma (sistema, contado, diferença). | sessão |
| `relatorio` | Botão **Imprimir relatório do turno** na tela de fechamento (leitura X: não fecha nada). | sessão |

O pedido de impressão automática vai na URL (`?imprimir=<tipo>:<id>`); o script tira o pedido do histórico para recarregar a página não reimprimir. O QR Code só sai em impressora com comando ESC/POS de QR (Epson, Elgin, Bematech e Daruma atuais); na impressão pelo navegador ele vira imagem.
