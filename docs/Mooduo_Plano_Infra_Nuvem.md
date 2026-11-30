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
- Região: **São Paulo**.
- Provedor principal: **Magalu Cloud**. Motivos: PostgreSQL gerenciado em disponibilidade geral, preço em reais, armazenamento compatível com S3.
- Alternativa caso a Magalu não atenda: AWS `sa-east-1` ou Google Cloud `southamerica-east1`.
- Antes de fechar: simulação com o cenário real, SLA escrito, backup com restauração ponto a ponto e lista de datacenters por escrito (as fontes divergem sobre a quantidade).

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
- Certificado A1 guardado **cifrado** (cifra de envelope), com a chave de cifra fora do banco e fora do repositório (cofre de segredos ou variável de ambiente do provedor).
- Acesso ao certificado limitado ao processo de emissão fiscal.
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

Não há cotação. Estimativa de ordem de grandeza, a validar com a simulação da Magalu:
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
- Estoque e caixa podem ficar defasados até a sincronização. Regra de conflito a definir antes de implementar.
- Emissão de NFC-e offline (`tpEmis=9`) exige certificado no terminal, o que conflita com a guarda do A1 só na nuvem (seção 3.8). Fica como pendência fiscal: sem resposta, a emissão só ocorre online.
- O cliente deve ter conexão de backup (4G ou roteador redundante) contratada.

Opções consideradas:

| Opção | O que funciona offline | Limite | Impacto |
|---|---|---|---|
| **A. Navegador (PWA) com buffer local** | Venda e pagamento no terminal, guardados no IndexedDB | Horas, se o terminal não for fechado; sincroniza ao voltar | Estoque e caixa podem divergir até sincronizar; NFC-e offline exige certificado no terminal |
| **B. Nó local na loja** (mini-PC com Docker e cópia do banco da loja) | PDV, caixa, estoque e emissão NFC-e em contingência | Enquanto o nó estiver ligado | Mais hardware e suporte por loja; reabre o relay de sincronização |
| **C. Conexão redundante do cliente** (4G/roteador de backup) | Tudo, enquanto houver conexão de backup | Depende do chip e da cobertura | Não é offline de verdade; cobre queda curta |

## 7. Próximos passos e confirmação

1. Simular o custo na Magalu com o cenário escolhido (seção 4).
2. Estudar o ORM e o roteamento atual antes de mudar a seleção de banco (regra da skill: estudar antes de implementar).
3. Desenhar a sincronização offline do PDV (IndexedDB, UUID da venda, idempotência, regra de conflito de estoque e caixa).
4. Definir a pendência fiscal da NFC-e offline.
5. Revisar [Mooduo_Arquitetura_Hibrida.md](Mooduo_Arquitetura_Hibrida.md) para refletir a decisão de nuvem e o PDV A + C.

**Confirmação:** o plano está aprovado na parte de nuvem. Os passos 2 a 5 dependem de estudo de código antes de qualquer implementação.
