# Pet shop no Mooduo: guia rápido

Este guia mostra como usar o módulo **Pet shop e banho e tosa**: cadastrar pets, controlar vacinas, vender pacotes,
avisar os tutores e colher a assinatura de termos. Leva uns 15 minutos para ler.

---

## 1. Instalar o módulo

1. Clique em **Apps** (na grade inicial ou no menu).
2. Pesquise **banho e tosa** ou **pet shop**.
3. Clique em **Instalar**. O sistema instala o módulo e o que ele precisa. Ao terminar, abre o aplicativo **Pet shop**.

Só o administrador instala módulos. Se precisar remover o módulo depois, use **Desinstalar** na mesma tela: os dados ficam guardados.

**Ramo da empresa.** Em **Configurações › Serviços › Tipo de atendimento**, escolha **Pet shop**. Isso faz a grade mostrar só o que é do pet shop
(sem menus de oficina). Ao instalar, o sistema já faz isso sozinho se o campo estiver vazio.

---

## 2. Cadastrar um pet

1. No aplicativo **Pet shop**, clique em **Pets**.
2. Clique em **Novo pet**.
3. Preencha:
   - **Nome** do pet e o **tutor** (o cliente, já cadastrado em Clientes);
   - **Espécie** (Cão, Gato ou Outro), **raça**, **porte** e **nascimento** (o sistema usa a data para lembrar o aniversário);
   - **Alergias ou cuidados** e **observação**: aparecem na ordem de serviço para toda a equipe.
4. Na seção **Pet**, preencha o **peso** e envie a **foto** do animal.
5. Clique em **Salvar**.

---

## 3. Vacinas

Na ficha do pet, na seção **Vacinas**, clique em **Adicionar linha** e preencha:
- o nome da vacina (ex.: V10, antirrábica);
- a data de aplicação e a **próxima dose**;
- o lote e uma observação, se quiser.

A próxima dose vence em uma data. Quando faltar pouco, a vacina aparece em **Avisos do dia** (ver item 6).

---

## 4. Banho e tosa (atendimentos)

1. Clique em **Banho e tosa** no menu do Pet shop. Você vê os atendimentos em colunas, por situação: aberta, em atendimento, pronta, fechada.
2. Clique em **Novo atendimento** para abrir uma ordem de serviço para o pet.
3. Na ordem, aparecem o **cliente** e as **observações do pet** (alergias e cuidados), para a equipe não depender da memória de ninguém.
4. Ao **fechar** (receber) a ordem, o sistema desconta **uma sessão** do pacote do pet, se ele tiver um com saldo.

---

## 5. Pacotes (ex.: 10 banhos)

**Cadastrar o pacote** (uma vez só):
1. Clique em **Pacotes**, depois em **Novo pacote**.
2. Informe o nome (ex.: 10 banhos), o **número de sessões**, a **validade em dias** (ex.: 90) e o **preço**.

**Vender para um pet:**
1. Clique em **Pacotes vendidos**, depois em **Vender pacote**.
2. Escolha o pacote e o pet. Sessões, preço e validade vêm do pacote e podem ser ajustados.

Na ficha do pet, a seção **Pacotes** mostra as sessões **usadas**, o **saldo** e a **situação**:
- **Ativo**: ainda tem sessões e não venceu;
- **Esgotado**: acabaram as sessões;
- **Vencido**: passou a validade.

> A venda do pacote ainda não gera a fatura automaticamente. Lance o recebimento pelo caminho de sempre do sistema.

---

## 6. Avisos do dia

Clique em **Avisos do dia**. A tela lista, nos próximos 30 dias:
- **vacinas** que vencem (ou já venceram, marcadas como atrasadas);
- **pacotes** acabando (sem saldo, com 1 sessão ou vencendo);
- **aniversários** dos pets.

Em cada aviso há um botão **Abrir no WhatsApp**: abre a conversa com o tutor e o texto já escrito. Você confere e envia.

> Os avisos não são enviados sozinhos: quem envia é a equipe, pelo próprio WhatsApp. Sem telefone cadastrado no tutor, o aviso aparece sem o botão.

---

## 7. Termos e documentos para assinatura

Use para termo de responsabilidade do banho, autorização de vacina, autorização de procedimento e outros.

**Criar o modelo do termo (uma vez):**
1. Clique em **Termos e documentos**, depois em **Termos**.
2. Dê um nome, escolha o tipo (Termo, Consentimento ou Documento) e escreva o texto.
3. Use estes campos, que o sistema preenche sozinho na emissão:
   - `{cliente}` nome do tutor
   - `{cpf}` CPF do tutor
   - `{pet}` nome do pet
   - `{empresa}` nome da empresa
   - `{data}` data de emissão

   Exemplo: *"Eu, {cliente}, CPF {cpf}, autorizo o banho do(a) {pet} na {empresa}, em {data}."*

**Enviar para o tutor assinar:**
1. Em **Termos e documentos**, escolha o termo, o **tutor** e, se quiser, o **pet**. Clique em **Emitir documento**.
2. Na lista, copie o **link para o tutor** e envie pelo WhatsApp.

**O que o tutor faz:**
1. Abre o link no celular ou no computador (não precisa de login).
2. Lê o documento.
3. Digita o **nome completo** e o **CPF**.
4. Marca **"Li o documento e concordo com o texto"** e clica em **Assinar**.

Depois de assinado, a tela mostra a data e hora da assinatura. O sistema guarda, como prova: o nome e o CPF digitados,
data e hora, o endereço de internet e o navegador usados, e uma impressão digital do texto (SHA-256). Se o texto for
alterado depois, a lista de documentos mostra **texto alterado**.

> O link vale 30 dias e só pode ser usado uma vez. Um documento já assinado não pode ser assinado de novo.

**Assinatura pelo gov.br (em breve).** A assinatura com a conta gov.br ainda não está ativa. Quando a empresa tiver as
credenciais, ela será liberada nesta mesma tela, sem mudar o processo do tutor.

---

## 8. Dicas

- **Peso e foto**: atualize o peso a cada atendimento; a foto do pet é reduzida automaticamente, então pode enviar a do celular.
- **Observações do pet**: escreva o que a equipe precisa saber (medo de secador, alergia a shampoo). Aparece em toda ordem.
- **Quem vê o quê**: o acesso é controlado por grupos (Configurações › Usuários e Empresas › Grupos de acesso). Por exemplo, a recepção
  pode cadastrar pets e a banhista pode só concluir os atendimentos.

---

## Precisa de ajuda?

Fale com a equipe de suporte pelo WhatsApp da sua implantação.
