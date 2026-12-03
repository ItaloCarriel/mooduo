# Caixas do PDV: computador, série da NFC-e e impressoras

O caixa é criado e vinculado ao computador em **PDV › Cadastros › Caixas** (só administradores). A tela **Computadores** deixou de ser o caminho do vínculo: fica só para bloquear, renomear, arquivar e passar um caixa aberto para outro computador.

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

## Computador do caixa (vínculo pelo cadastro do caixa)
**Como vincular.** No computador que vai ser o caixa, entre como administrador, abra **PDV › Caixas › Novo** (ou um caixa já salvo) e clique em **Vincular este computador**. O botão:
1. cadastra este computador (só agora, por escolha do administrador) e liga ao caixa;
2. guarda no próprio caixa os dados dele, na seção **Computador do caixa**: *Nome do computador*, *IP* e *Identificador do dispositivo*;
3. grava um cookie (`mooduo_terminal`, HttpOnly, 10 anos) com o token do navegador. O banco guarda só o **hash** do token.

Com o caixa vinculado, o botão vira **Buscar dados deste computador** (atualiza nome e IP; se for outro computador, o caixa passa para ele, desde que esteja fechado) e **Desvincular computador**.

**Como o computador é reconhecido.** Ao abrir o PDV, o servidor lê o cookie, acha o computador pelo hash e abre o caixa dele. O IP **não** identifica: o servidor só vê o endereço de onde o pedido veio (num servidor em Docker ou atrás de proxy, vários computadores aparecem com o mesmo IP, e o próprio servidor aparece como 127.0.0.1). Por isso o IP é guardado como dado do caixa e vira só **aviso**: se o IP de hoje é outro, a tela do PDV avisa "o caixa foi vinculado com o IP X", sem bloquear a venda. Deixe o IP fixo no roteador (reserva por MAC) ou no Windows, para o aviso não aparecer à toa.

**O que cada dado é.**
| Dado | De onde vem |
|---|---|
| Identificador do dispositivo | Início do hash do token do navegador. Único por computador (e perfil do navegador). |
| IP | Endereço de onde veio o clique. Se o navegador está no próprio servidor, o IP da placa de rede dele. Editável. |
| Nome do computador | O nome da máquina quando o navegador roda no servidor; senão "Chrome em Windows" etc. Editável. |
| MAC | O navegador não entrega o MAC. Fica em *Outras informações*, para preencher à mão. |

**Visitar o PDV não cadastra computador.** Antes, todo navegador sem cookie que abria `/pdv` (outra aba anônima, script de teste, uma empresa nova no seletor do topo) criava um "Computador N" aguardando vínculo, e a lista inchava. Agora o PDV só reconhece o que já foi vinculado.

**Regras que continuam.**
- Um computador opera um caixa só, e um caixa tem um computador só.
- Com o controle ligado, o PDV de cada computador mostra e abre só o caixa dele. Tela, venda, sangria, suprimento, fechamento e a sincronização de vendas offline passam pela mesma checagem. O computador sem vínculo, bloqueado ou sem cookie não opera nenhum caixa.
- **Caixa aberto não troca de computador** pelo botão. Para trocar, feche o caixa, ou o gerente passa o caixa aberto em **PDV › Computadores** (com motivo e histórico).
- **Quando o controle vale.** Configuração *Cada computador abre só o caixa dele* (PDV › Caixa, ligada por padrão) e ao menos um caixa ativo com computador vinculado. Antes do primeiro vínculo o PDV funciona como antes.
- Limpou os cookies do navegador? O computador deixa de ser reconhecido. Abra o caixa nele e clique em **Buscar dados deste computador** (o caixa fechado volta para ele sem problema).

**Computadores antigos.** Os "Computador N" que já estavam na lista continuam salvos. Em PDV › Computadores, **Arquivar os que não têm caixa** tira da lista os que só visitaram o PDV, sem apagar (`pos_terminal.ativo = false`); se um deles for vinculado de novo, volta sozinho.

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
