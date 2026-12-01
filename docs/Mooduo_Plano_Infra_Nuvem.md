# Mooduo — Plano de infraestrutura em nuvem

> **Status:** proposta para aprovação · **Data:** 30/11/2026
> **Escopo:** hospedagem do sistema de cada cliente na nuvem (São Paulo).
> **Substitui:** o modelo híbrido de [Mooduo_Arquitetura_Hibrida.md](Mooduo_Arquitetura_Hibrida.md) na parte de nó local por cliente. Ver a seção 6, PDV offline, que ainda está em aberto.

---

## 1. Estudo (o que foi lido)

- [docker-compose.yml](../docker-compose.yml): um banco por instalação (`MOODUO_DB_NAME`), banco separado para a nuvem simulada (`mooduo_cloud`), volume de dados, logs em JSON-lines, `MOODUO_AMBIENTE` (`desenvolvimento` ou `producao`), `MOODUO_SECRET_KEY`, `MOODUO_CSRF`, `MOODUO_SEED_DEMO` e `MOODUO_INSTALL_DEV`.
- [AGENTS.md](../AGENTS.md): branches por tarefa, `main` só por PR, migrações novas com número conferido em `origin/main` (`scripts/proxima_migracao.py`), testes em banco isolado.
- [Mooduo_Arquitetura_Hibrida.md](Mooduo_Arquitetura_Hibrida.md): outbox na mesma transação, relay, fiscal, certificado A1 e contingência NFC-e, todos pensados para nó local.
- Pesquisa de provedores (30/11/2026): Magalu Cloud (PostgreSQL gerenciado em disponibilidade geral, datacenters na Grande São Paulo, armazenamento compatível com S3) e Locaweb Cloud (IaaS lançada em março de 2026, sem PostgreSQL gerenciado encontrado).

## 2. Mapa (relações)

```
Cliente (subdomínio cliente.mooduo.com.br)
   └── Instância da aplicação (processo Python/FastAPI)
          └── Banco PostgreSQL do cliente (cliente_<slug>)
                 └── Empresas do cliente (multi-company, dentro do banco)

Cluster PostgreSQL gerenciado (São Paulo)
   ├── banco cliente_a, cliente_b, ... (um por cliente)
   └── banco de controle (cadastro de clientes, domínios, versões de migração)

Armazenamento de objetos (S3 compatível)
   ├── backups por banco (dump diário)
   └── XML fiscal e anexos
```

Relações que importam:
- **Isolamento entre clientes = banco.** Multi-company não cruza clientes: a empresa ativa e as permitidas valem só dentro do banco do próprio cliente.
- **Multi-company continua dentro de cada banco**, como já está no ORM. Nada muda no modelo de dados por causa da hospedagem.

## 3. Plano

### 3.1 Provedor e região
- **Decidido em 30/11/2026: Magalu Cloud.**
- Região: **São Paulo** (a Magalu tem também Fortaleza; manter os dados em São Paulo).
- Motivos: PostgreSQL gerenciado em disponibilidade geral, preço em reais, armazenamento compatível com S3, dados no Brasil.
- Ressalva registrada: não há certificação verificada (ISO 27001 com escopo, SOC 2, contrato de tratamento de dados) publicada pela Magalu. Antes de cliente real, pedir por escrito esses documentos.
- Antes de fechar contrato: cotação oficial com o cenário real, SLA escrito, backup com restauração ponto a ponto e lista de datacenters por escrito.
- Alternativa caso a Magalu não atenda nos requisitos acima: AWS `sa-east-1`.
- **Teste de cliente (30/11/2026): AWS `sa-east-1`, acesso pelo IP público, sem domínio.** Serve para validar o desenho (aplicação em produção, PostgreSQL gerenciado, bucket S3, backup e restauração). Não muda a decisão de produção, que continua pendente entre Magalu e AWS.

### 3.2 Topologia inicial (1 a 10 clientes)
- 1 VM Linux para a aplicação (Docker Compose, Caddy para TLS e subdomínios).
- 1 PostgreSQL gerenciado com um banco por cliente.
- 1 armazenamento de objetos para backup e XML.
- 1 ambiente de homologação (`hmg`) com mesma topologia reduzida.

### 3.3 Escala (50 a 500 clientes)
- 2 a 3 nós de aplicação atrás de load balancer.
- PostgreSQL com réplica de leitura, se a carga pedir.
- Fila para tarefas assíncronas (emissão fiscal, envio de e-mail, relatórios pesados).
- Monitoramento e logs centralizados.

### 3.4 Isolamento e roteamento
- Um banco por cliente, nome `cliente_<slug>`.
- A aplicação escolhe o banco pelo host da requisição (`<slug>.mooduo.com.br`).
- **A implementar:** hoje a instalação aponta para um banco fixo por `MOODUO_DB_NAME`. O roteamento por host é uma mudança de código e precisa de estudo do ORM antes de codar (ver seção 7).

### 3.5 Provisionamento de cliente
Um comando (script) faz, na ordem:
1. Cria o papel e o banco do cliente com permissões mínimas.
2. Aplica todas as migrações, registrando a versão aplicada no banco de controle.
3. Cria a primeira empresa e o usuário administrador com senha gerada e entregue por canal seguro (nunca por e-mail em texto puro).
4. Registra o subdomínio e o certificado TLS.
5. Roda o `/health` do cliente antes de liberar o acesso.

Remover ou desativar cliente: exige confirmação explícita, backup final e período de retenção antes da exclusão definitiva.

### 3.6 Migrações
- Cada release tem migrações novas (regra do AGENTS.md). Nunca alterar migração já aplicada.
- Pipeline aplica a migração em todos os bancos em lotes, com backup antes de cada banco e `/health` depois.
- Falha em um banco para o lote, não o resto. Banco com falha fica marcado e o lote é retomado depois.
- Rollback: restauração do backup do banco afetado.

### 3.7 Backup e restauração
- Backup contínuo do cluster (WAL, ponto a ponto) gerenciado pelo provedor.
- Dump diário por banco para armazenamento de objetos, retenção de 30 dias.
- Cópia semanal fora do provedor principal (outro bucket ou outro provedor), para o caso de falha regional.
- **Teste de restauração mensal** em ambiente separado. Backup não testado não conta.
- XML fiscal: retenção mínima de 5 anos, em armazenamento de objetos com versionamento.

### 3.8 Certificado A1 e segredos
- **Decisão de 30/11/2026:** o certificado A1 fica **instalado localmente** no terminal do PDV, e o agente local faz a assinatura da NFC-e, inclusive offline. A nuvem não é a guarda principal do certificado.
- O certificado no terminal fica cifrado no disco, com senha fora do código e sem log.
- Cópia em nuvem, se houver, também cifrada, com a chave fora do banco e do repositório (cofre de segredos ou variável do provedor). Decidir se é necessária para recuperar o certificado quando o terminal quebrar.
- Acesso ao certificado limitado ao agente de emissão fiscal.
- Segredos de cliente nunca em log, commit ou chat (regra 9 do AGENTS.md).

### 3.9 Segurança mínima antes de cliente real
- Banco sem acesso público. Porta aberta só para a aplicação.
- `MOODUO_AMBIENTE=producao` e `MOODUO_SECRET_KEY` própria.
- `MOODUO_SEED_DEMO=0` e `MOODUO_INSTALL_DEV=0` em produção.
- `MOODUO_CSRF=bloquear`.
- Senha inicial de administrador gerada por cliente, com troca obrigatória no primeiro acesso.
- TLS em todos os subdomínios.
- Logs sem dados sensíveis (CPF/CNPJ mascarados, sem senha, sem certificado).

### 3.10 Ambientes e fluxo de release
- `main` = produção, `hmg` = homologação, `agente/<nome>/<tema>` = desenvolvimento (AGENTS.md).
- Deploy de produção só a partir de `main`, após testes em banco isolado e backup prévio.
- Rollback de aplicação: imagem anterior do Docker.

### 3.11 Monitoramento
- `/health` da aplicação e de cada cliente.
- Alertas de disponibilidade, uso de disco do banco, falha de backup e fila fiscal atrasada.
- Logs JSON-lines já existentes, enviados para armazenamento centralizado.

## 4. Custos

Não há cotação oficial. Os números abaixo vêm de rastreadores de preço de terceiros e precisam ser confirmados.

| Item | Valor encontrado | Observação |
|---|---|---|
| PostgreSQL gerenciado AWS, São Paulo (`db.t4g.medium`, instância única) | ~US$ 100/mês (~US$ 0,137/h) | Multi-AZ ~US$ 0,275/h. Fonte: [Sparecores](https://sparecores.com/database/aws/db.t4g.medium), [Bytebase](https://www.bytebase.com/dbcost/rds/instance/db.t4g.medium/) |
| VM 4 vCPU / 8 GB, Hetzner (fora do Brasil) | ~€ 5,50 a € 14/mês, conforme o plano e a data | Preços divergentes entre fontes; IPv4 cobrado à parte. Fontes: [bitdoze](https://www.bitdoze.com/hetzner-cloud-cost-optimized-plans/), [Hetzner](https://www.hetzner.com/cloud/cost-optimized) |
| Magalu Cloud (VM, PostgreSQL, armazenamento) | **encontrado no preço oficial**, ver abaixo | [Lista de preços Magalu Cloud](https://docs.magalu.cloud/docs/finops/bss/price/price-list/), região Sudeste (SE1), consulta em 30/11/2026 |

Interpretação: o banco gerenciado é o item mais caro. Uma VM barata sai bem abaixo disso. Um banco na AWS fica na casa de US$ 100/mês para a instância menor, sem contar armazenamento, backup e transferência.

### 4.1 Preços oficiais Magalu Cloud, região Sudeste (SE1)

Valores em reais, referência mensal de 730 horas, conforme a [lista oficial](https://docs.magalu.cloud/docs/finops/bss/price/price-list/). A cobrança real é por segundo de uso.

| Item | Configuração | Preço de referência/mês |
|---|---|---|
| VM Balanced Value (BV) | 4 vCPU, 8 GB RAM, 100 GB disco | R$ 219,99 |
| PostgreSQL instância única (BV) | 2 vCPU, 4 GB RAM, 10 GB disco | R$ 100,00 |
| PostgreSQL instância única (BV) | 4 vCPU, 8 GB RAM, 10 GB disco | R$ 188,49 |
| PostgreSQL alta disponibilidade (BV) | 4 vCPU, 16 GB RAM, 10 GB disco | R$ 249,15 |
| PostgreSQL alta disponibilidade (BV) | 8 vCPU, 16 GB RAM, 10 GB disco | R$ 324,97 |
| Object Storage (classe Standard) | por GiB armazenado | R$ 0,10/GiB |
| Tráfego de saída (outbound) | por GiB transferido | R$ 0,10/GiB |
| Load balancer e IP público | não localizados na lista | a confirmar |

Observações:
- O disco do PostgreSQL na lista aparece com 10 GB e 40 GB para as classes DP. Não há preço por GB extra na tabela consultada. **Confirmar** se 50 GB de dados custam mais.
- Os preços já incluem impostos, segundo a própria lista.

**Estimativa para a fase de 1 a 10 clientes** (VM 4/8 + PostgreSQL 2/4 + 500 GiB de armazenamento + 500 GiB de saída):
- VM R$ 219,99 + PostgreSQL R$ 100,00 + armazenamento R$ 50,00 + saída R$ 50,00 = **cerca de R$ 420/mês**, sem IP e balanceador.

**Estimativa para a fase de 50 a 500 clientes:** 2 ou 3 VMs de aplicação (R$ 220 cada), PostgreSQL em alta disponibilidade (R$ 249 a R$ 325) e balanceador a confirmar. Ordem de grandeza: **R$ 1.000 a R$ 1.500/mês** sem o balanceador. Depende do tráfego real e do tamanho dos bancos, então é estimativa.

Estimativa de ordem de grandeza para o dimensionamento, anterior à lista oficial e agora superada pela tabela acima:
- 1 a 10 clientes: VM, banco gerenciado pequeno, armazenamento de objetos e backup.
- 50 a 500 clientes: cluster de banco maior, 2 a 3 nós de aplicação, load balancer e monitoramento.

## 5. Riscos

| Risco | Impacto | Mitigação |
|---|---|---|
| Dependência de um provedor | Migração difícil | Docker, PostgreSQL padrão, API S3 padrão |
| Falha regional em São Paulo | Todos os clientes param | Cópia semanal de backup fora do provedor; plano de restauração testado |
| Migração em 500 bancos | Lote quebra no meio | Lotes, backup antes de cada banco, retomada e marcação de falha |
| Vazamento entre clientes | Grave (LGPD) | Banco por cliente, roteamento testado, teste automatizado de isolamento |
| Certificado A1 exposto | Grave (fiscal) | Cifra de envelope, acesso restrito, log sem segredo |
| Fornecedor com preço/SLA incerto | Custo e disponibilidade | Simulação e contrato antes de fechar |
| Dados de cliente fora do país | LGPD | Região São Paulo, contrato de operador com o provedor |

## 6. PDV offline — decisão: A + C

**Decidido em 30/11/2026: opção A + C.** O PDV continua sem nó local. Quedas curtas são cobertas pelo buffer no navegador e a conexão de backup do cliente cobre o resto. Se o cliente precisar operar por dias sem internet, ou se a NFC-e precisar emitir offline, a opção B volta à discussão.

Consequências da escolha:
- Venda e pagamento são guardados no IndexedDB do terminal e sincronizados quando a conexão volta. Precisa de identificador de venda gerado no terminal (UUID) e de sincronização idempotente no servidor.
- **Estoque:** venda offline nunca é recusada por falta de estoque, porque se o item está sendo vendido ele existe. O saldo pode ficar negativo até sincronizar, e o sistema marca a divergência para conferência. Não há regra de conflito entre terminais para estoque.
- **Caixa:** é por sessão de terminal, então não há disputa entre terminais.
- **NFC-e offline:** emite direto em contingência (`tpEmis=9`), consultando o certificado A1 **instalado localmente** no terminal. Isso muda a seção 3.8: o certificado sai da guarda exclusiva na nuvem. Um navegador não acessa certificado instalado no sistema operacional, então o terminal precisa de um componente local (agente de assinatura) que guarde o certificado e assine a NFC-e. Esse agente é a parte local que sobra no modelo.
- O cliente deve ter conexão de backup (4G ou roteador redundante) contratada.

Opções consideradas:

| Opção | O que funciona offline | Limite | Impacto |
|---|---|---|---|
| **A. Navegador (PWA) com buffer local** | Venda e pagamento no terminal, guardados no IndexedDB | Horas, se o terminal não for fechado; sincroniza ao voltar | Estoque e caixa podem divergir até sincronizar; NFC-e offline exige certificado no terminal |
| **B. Nó local na loja** (mini-PC com Docker e cópia do banco da loja) | PDV, caixa, estoque e emissão NFC-e em contingência | Enquanto o nó estiver ligado | Mais hardware e suporte por loja; reabre o relay de sincronização |
| **C. Conexão redundante do cliente** (4G/roteador de backup) | Tudo, enquanto houver conexão de backup | Depende do chip e da cobertura | Não é offline de verdade; cobre queda curta |

## 7. Próximos passos e confirmação

1. Cotação oficial da Magalu para o cenário real e pedido das certificações (seção 3.1).
2. Estudar o ORM e o roteamento atual antes de mudar a seleção de banco (regra da skill: estudar antes de implementar).
3. Desenhar a sincronização offline do PDV (IndexedDB, UUID da venda, idempotência, saldo de estoque negativo permitido e conferência).
4. Desenhar o agente local de assinatura da NFC-e (certificado A1 no terminal, contingência `tpEmis=9`, fila de transmissão).
5. Revisar [Mooduo_Arquitetura_Hibrida.md](Mooduo_Arquitetura_Hibrida.md) para refletir a decisão de nuvem, o PDV A + C e o agente local.

**Confirmação:** o plano está aprovado na parte de nuvem. Os passos 2 a 5 dependem de estudo de código antes de qualquer implementação.
