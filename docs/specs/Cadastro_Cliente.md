# Especificação — Cadastro de Cliente (retaguarda)

Implemente o módulo de clientes da retaguarda. É um cadastro único de pessoas. A mesma ficha pode ser cliente, fornecedor, funcionário, transportador ou representante. Pessoa física e pessoa jurídica têm telas separadas.

Não use os nomes físicos do banco antigo. Nomeie cada campo pelo que ele representa. Vendedor, classe fiscal, classe de cliente e grupo de cliente são buscas de cadastros já existentes.

A tela do app chama-se Clientes (o nome antigo, Contatos, não aparece mais).

## Papéis

Cliente traz limite, crédito autorizado, prazo, classe de cliente, vendedor, documento padrão, referências, cônjuge, avalista e a aba Movimento.

A aba Trabalho, na parte de cima, é análise de crédito: renda, local, cargo, salário e profissão. Não é o cadastro de funcionário da empresa.

Funcionário só existe na pessoa física. Além do texto do tipo, a ficha tem a marca de funcionário. As listas de vendedor e de cobrador usam essa marca junto com a marca de cada um, e só entram ativos. Na aba Trabalho, o bloco Informações do funcionário reúne código, admissão, expediente em dois turnos, classe de pontuação, ANTT, placa e UF, usuário, cota, identificador do posto e meta de comissão. A foto fica no topo da ficha. Em cima do bloco podem ser marcados juntos: Vendedor, Cobrador, Técnico, Comissionado e Trabalha para a empresa. A comissão sai desse bloco.

Fornecedor, transporte e representante não têm bloco exclusivo. Ficam identificados pelo tipo. Transporte entra como transportador na nota. Representante aparece pelo nome na venda e na cotação.

Classe fiscal: contribuinte é quem tem a inscrição estadual conferida, se a validação estiver ligada. Produtor rural só existe na pessoa física e entra na redução de base do grupo de tributação. Isso não acrescenta campo obrigatório no cadastro.

## Pessoa física

Aba Cliente: nome, apelido, CPF, RG, órgão expedidor, UF do documento, data de expedição, inscrição estadual, sexo, estado civil, nascimento, local de nascimento, UF de nascimento, pai, mãe, telefone, segundo telefone, e-mail, CEP, logradouro, número, bairro, cidade, estado, endereço anterior, data de cadastro, se o cadastro vence, data de vencimento, vendedor, classe fiscal, classe de cliente, grupo de cliente, documento padrão e observação.

Aba Tipo: papel da pessoa, podendo acumular cliente, funcionário, fornecedor, transporte e representante. Marcas de cobrador, técnico, comissionado e se trabalha para a empresa. Enquadramento fiscal: consumidor final, contribuinte de ICMS ou produtor rural.

Aba Trabalho: renda extra, local de trabalho, endereço, cargo, salário, profissão, código de funcionário e data de admissão. Comissão extra de venda e comissão extra de serviço. Expediente, entrada, saída, primeiro turno e segundo turno. Quando for funcionário: foto, classe de pontuação, ANTT, placa, usuário, cota, identificador do posto e meta de comissão.

Aba Cônjuge: nome, CPF, RG, salário e quantidade de filhos.

Aba Referências: três referências comerciais, duas pessoas autorizadas com grau de parentesco e três referências pessoais.

Aba Movimento: crédito autorizado, limite de crédito, se usa requisição e o dia de pagamento. Casa própria, tipo da casa e valor do aluguel. Se possui veículo, marca e modelo. Cartão de crédito, bandeira, código de barras, administradora e dia de vencimento. Senha para venda a prazo. Percentual de acréscimo da forma de pagamento e percentual de acréscimo a prazo no PDV. Documento padrão do PDV, tipo de preço (varejo ou atacado), emissor de cheque, carência para bloqueio por conta atrasada e quantidade de dias para atualizar o cadastro. Exigir placa do veículo na venda e solicitar autorização na venda. Conta bancária: banco, agência, conta, dígitos, CPF ou CNPJ do favorecido e se o favorecido é a própria pessoa.

Aba Avalista: nome, pai, mãe, duas referências comerciais e observações.

## Pessoa jurídica

Aba Cadastro: data de cadastro, razão social, nome fantasia, CNPJ, inscrição estadual, inscrição municipal, SUFRAMA, logradouro, número, bairro, cidade, estado, CEP, telefone, segundo telefone, fax, site e e-mail. Dois representantes e o tipo de representação. Ramo de atividade, regime de tributação especial, empresa matriz, classe fiscal, classe de cliente, grupo de clientes, vendedor, limite de crédito, crédito autorizado, se usa requisição e o dia, documento padrão, classe de pontuação, ANTT, placa, UF, senha, código de funcionário, percentual de comissão e dia de vencimento. Enquadramento: consumidor final ou contribuinte de ICMS. Marca de trabalha para a empresa. Observações.

Aba Outros dados: documento padrão do PDV, administradora, percentual de acréscimo da forma de pagamento, percentual de acréscimo a prazo no PDV, carência, dias para atualizar o cadastro, tipo de preço e emissor de cheque. A mesma conta bancária da pessoa física. Exigir placa do veículo na venda e solicitar autorização na venda.

## Classe de cliente

Nome, mensagem mostrada ao operador e tipo. Os itens da classe definem a negociação por produto: prazo médio, espécie de pagamento, acréscimo em percentual, acréscimo em valor, valor máximo, tipo de desconto, valor da classe, valor de varejo e se o preço fica fixo. A classe pode ser inativada e precisa listar os clientes vinculados.

## Grupo de clientes

Descrição do grupo.

## Consulta na venda

Busca por nome ou código. Mostra limite de crédito, duplicata em aberto, duplicata vencida, débito em cheque, débito em cheque e duplicata, cheque sem saldo, crédito restante e saldo do documento de crédito.

Duplicata e cheque ainda não têm módulo próprio: os saldos ficam na ficha, zerados, para o financeiro preencher depois. O crédito restante é o limite menos a duplicata em aberto e o débito em cheque, quando o crédito está autorizado.

## Atalhos

Cadastro rápido de pagamento à vista: nome, RG, órgão expedidor, UF e CPF.

Cliente avulso no cupom: nome, endereço, CPF ou CNPJ e e-mail. No posto, incluir inscrição estadual, placa e quilometragem.

## Ligações

A localização de pessoas serve para cliente e fornecedor. A ficha também abre propriedade rural, prescrição, senha, observação livre, envio de e-mail e referências com colaborador, conta bancária e tanque de leite.

## Uso no PDV

O PDV usa nome, documento, endereço, limite, crédito autorizado, classe, tipo de preço, placa e a senha de venda a prazo. O cadastro completo fica na retaguarda.
