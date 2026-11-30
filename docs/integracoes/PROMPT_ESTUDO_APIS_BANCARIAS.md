# Prompt para o ChatGPT: estudar as APIs bancárias (Sicoob e principais bancos) para o Mooduo

Copie tudo o que está abaixo da linha e cole no ChatGPT (de preferência com pesquisa na web ligada / modo de pesquisa aprofundada).
Depois traga a resposta para o Claude Code implementar. Quanto mais a resposta citar a documentação oficial, melhor.

---

## PAPEL
Você é um engenheiro de integrações bancárias brasileiro, sênior, com experiência em PIX (API Pix do Banco Central), cobrança/boleto registrado,
extrato e conciliação bancária. Vai estudar as APIs oficiais de bancos e produzir um estudo técnico que um desenvolvedor use para implementar,
sem precisar abrir a documentação de novo. **Responda em português do Brasil.**

## REGRAS DE OURO (muito importante)
1. **Use só fontes oficiais** (portais de desenvolvedores dos bancos, documentação do Banco Central, manuais da FEBRABAN/CNAB). Cite o **link** de cada afirmação relevante e a
   **data/versão** da documentação consultada. Blog, vídeo e fórum só como pista, nunca como prova.
2. **Não invente.** Caminho de endpoint, nome de campo, escopo OAuth, URL de sandbox, limite de taxa, tarifa: se você não conseguiu **confirmar na documentação oficial**, escreva
   `NÃO VERIFICADO` e diga onde o desenvolvedor deve conferir. Prefira lacuna declarada a detalhe plausível.
3. Distinga sempre: **(a)** o que é padrão nacional (API Pix do BCB, CNAB, OFX) de **(b)** o que é específico de cada banco.
4. Informe o que **exige contrato, aprovação ou credenciamento** do cliente do banco (e quanto tempo/burocracia isso costuma levar), pois isso decide se dá para o Mooduo atender um cliente.
5. Nada de código de produção com segredos. Exemplos de requisição com valores fictícios.

## CONTEXTO DO PRODUTO (Mooduo)
O Mooduo é um ERP brasileiro (varejo, PDV, serviços, restaurante, fiscal) feito em **Python (FastAPI + Jinja), PostgreSQL com RLS por empresa e ORM próprio**, organizado em **módulos**.
- É **multiempresa** (matriz e filiais, cada uma com CNPJ, certificado e configurações próprias). Credenciais bancárias precisam ser **por empresa** (às vezes por conta bancária).
- Roda **local primeiro** (o balcão funciona sem internet e sincroniza depois com a nuvem). Chamadas a banco só acontecem com internet; precisam tolerar falha, repetir sem duplicar (idempotência) e deixar rastro.
- Já existe: cadastro de **bancos e contas bancárias** da empresa; **fatura/parcela** com forma de pagamento (PIX, boleto, cartão...); campos para guardar código de barras e PDF de boleto (manual);
  e, só no módulo de restaurante, uma abstração `GatewayPix` (`criar(valor, descricao, referencia) -> {id, copia_cola}` e `pago(id) -> bool`) com um adaptador de Mercado Pago, testado só com respostas simuladas.
- **Não existe** hoje: receber PIX na tela de fechamento da venda com baixa automática, boleto registrado via API, importação/conciliação de extrato, nem integração direta com nenhum banco.
- Segredos (tokens, certificados) ficam por empresa; certificados A1 (.pfx) já são tratados pelo módulo fiscal. Testes usam respostas simuladas (mock) e nunca chamam produção.

## OBJETIVO
Entregar um **estudo para implementar no Mooduo**, começando pelo **Sicoob**, depois os demais bancos principais que tenham API pública para clientes empresariais. O Mooduo quer, nesta ordem de prioridade:
1. **PIX cobrança imediata ao fechar a venda**: gerar QR Code dinâmico e "copia e cola", mostrar na tela, e **confirmar o pagamento automaticamente** (webhook e/ou consulta), dando baixa na parcela/conta bancária da empresa.
2. **Conciliação bancária**: puxar extrato/lançamentos (API ou arquivo) e casar com recebimentos e pagamentos do Mooduo.
3. **Boleto registrado** (cobrança): emitir, consultar situação, baixar, receber liquidação por webhook/retorno.
4. Em seguida, se houver API: **pagamentos** (PIX/TED/boleto a fornecedores) e DDA.

## O QUE ESTUDAR

### A. Sicoob (prioridade 1)
Portal de desenvolvedores do Sicoob e documentação das APIs de: **PIX (cobrança, recebimentos, webhook, devolução)**, **Cobrança Bancária (boleto)**, **Conta Corrente (saldo e extrato)** e **Pagamentos**, o que houver.
Para cada API:
- finalidade, versão atual e o que mudou recentemente (descontinuações);
- **ambientes** (sandbox/homologação e produção) e as URLs-base **exatamente como estão na doc**;
- **autenticação**: fluxo OAuth 2.0 usado (client credentials?), **mTLS/certificado** (tipo, quem emite, como cadastrar), escopos por API, validade e renovação do token;
- **endpoints** que importam (método, caminho, parâmetros, corpo, resposta de sucesso e erros) para: criar cobrança PIX imediata, consultar cobrança, listar PIX recebidos, configurar/consultar webhook, devolver PIX, emitir/consultar/baixar boleto, consultar extrato e saldo;
- **webhook**: como registrar a URL, formato do evento, **como autenticar que o aviso veio do banco** (certificado/assinatura/IP), política de reenvio, e como confirmar por consulta (nunca confiar só no aviso);
- **limites**: taxa de requisições, paginação, janela máxima de extrato;
- **onboarding do cliente**: o que a empresa precisa fazer no Sicoob (cooperativa, contrato, habilitar API, gerar credenciais, cadastrar certificado), quem aprova, prazo típico, e se o integrador (software house) precisa de credenciamento próprio ou se cada cliente usa as suas credenciais;
- **tarifas** conhecidas (ou "NÃO VERIFICADO");
- como funciona a **homologação/testes** e o que o banco exige antes de liberar produção.

### B. Padrões nacionais (valem para vários bancos)
- **API Pix do Banco Central** (a especificação oficial): recursos `cob`, `cobv`, `loc`, `pix`, `webhook`, devoluções; estrutura do **BR Code/copia e cola**; txid; expiração; regras de conciliação por txid. Diga o que é obrigatório e o que cada banco costuma estender.
- **CNAB 240/400** (remessa e retorno de cobrança) como alternativa para banco sem API de boleto: versões e layouts oficiais relevantes.
- **OFX** e outros formatos de extrato como alternativa a API de extrato.
- **Open Finance (Brasil)**: vale a pena para extrato/iniciação de pagamento a um software como o Mooduo? Prós, contras e regras de participação (resumido).

### C. Demais bancos principais com API (prioridade 2)
Para **cada um** abaixo, faça a mesma ficha resumida (portal oficial, ambientes, autenticação, APIs de PIX/cobrança/extrato/pagamentos disponíveis, webhook, onboarding, tarifas conhecidas, grau de maturidade):
Banco do Brasil, Itaú, Bradesco, Santander, Caixa, Banco Inter, C6 Bank, BTG Pactual (empresas), Sicredi, Banrisul, Cora, e bancos digitais/IPs que ofereçam API aberta a PMEs.
Se algum não tiver API pública utilizável por software de terceiros, diga isso explicitamente.
Inclua também, como **alternativa/complemento**, gateways e instituições de pagamento com API de PIX e boleto (Efí/Gerencianet, Asaas, Mercado Pago, PagBank, Iugu, Pagar.me ou outros que você ache relevantes): quando compensa usar um gateway em vez de falar direto com o banco.

## O QUE ENTREGAR (formato)
1. **Resumo executivo** (1 página): recomendação do que implementar primeiro, em que ordem de bancos e por quê (cobertura de clientes, facilidade de onboarding, maturidade da API).
2. **Matriz comparativa** (tabela): banco × {PIX cobrança, webhook PIX, boleto registrado, extrato por API, pagamentos, mTLS exigido, sandbox, facilidade de onboarding, tarifas conhecidas, nível de confiança da informação}.
3. **Ficha técnica detalhada do Sicoob** (seção A completa) e **fichas resumidas** dos demais (seção C).
4. **Especificação PIX (BCB)** em linguagem de implementação: campos, estados da cobrança, ciclo de vida, devolução, o que checar para confirmar pagamento.
5. **Proposta de arquitetura para o Mooduo**, respondendo:
   - uma **interface única** (por exemplo `ContaBancariaApi` com operações `criar_cobranca_pix`, `consultar_cobranca`, `devolver_pix`, `listar_extrato`, `emitir_boleto`, `consultar_boleto`, `baixar_boleto`) e um **adaptador por banco**; o que fica **de fora** da interface por ser específico;
   - **modelo de dados** mínimo (credenciais por empresa/conta, cobrança PIX, evento recebido, lançamento de extrato, conciliação) e **onde guardar segredos e certificados** com segurança;
   - **fluxo de confirmação** do pagamento: webhook + consulta de confirmação + fallback de polling quando a loja estiver offline; **idempotência** (txid, referência da venda) e proteção contra **baixa duplicada**;
   - **regras de conciliação** (por txid, valor, data, nome/CPF-CNPJ; casos ambíguos; divergência de centavos; pagamento a maior/menor; PIX devolvido);
   - **recebimento do webhook** no sistema que roda local-primeiro: como expor um endpoint público e seguro (ou usar a nuvem do Mooduo como receptor e repassar ao balcão);
   - **tratamento de erros e rastro**: o que registrar por tentativa para suporte e auditoria; o que nunca registrar (segredo, número de cartão);
   - **LGPD e segurança** (dados do pagador, vazamento de credencial, rotação de segredos).
6. **Plano de implementação em incrementos** (cada um entregável e testável): por exemplo (1) PIX cobrança + confirmação no Sicoob em sandbox; (2) baixa automática e conciliação básica; (3) extrato; (4) boleto; (5) segundo banco. Para cada incremento: escopo, pré-requisitos do banco, como testar **sem tocar produção** e critérios de pronto.
7. **Riscos e pontos de atenção** (descontinuação de API, mudança de certificado, limite de taxa, aprovação lenta do banco, diferença sandbox × produção).
8. **Perguntas em aberto** para o dono do produto responder (por exemplo: quais bancos os clientes realmente usam, se o cliente aceita gateway intermediário, se o Mooduo será o titular das credenciais ou cada cliente, volume esperado de transações).
9. **Lista de fontes**: todos os links oficiais consultados, com título e data.

## COMO TRABALHAR
- Comece pelo Sicoob e pelo PIX/BCB; só depois passe para os outros bancos.
- Se a documentação oficial exigir login ou estiver bloqueada para você, diga qual página e **o que o desenvolvedor deve baixar manualmente**; não preencha o buraco com suposição.
- No fim, faça uma **revisão crítica do seu próprio estudo**: liste as 10 afirmações de que você tem **menos certeza** e como conferir cada uma.
- Se a resposta ficar longa demais para uma mensagem só, **entregue por partes numeradas** (1/n, 2/n...) sem cortar nenhuma seção.

Comece agora pelo item 1 (pesquisa) e traga a entrega completa conforme o formato acima.
