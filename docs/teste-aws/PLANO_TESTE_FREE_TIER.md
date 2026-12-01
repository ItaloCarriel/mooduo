# Teste de cliente na AWS — plano gratuito (free tier)

> **Data:** 30/11/2026 · **Região:** sa-east-1 (São Paulo) · **Acesso:** pelo IP público, sem domínio
> **Objetivo:** validar o desenho do plano de infraestrutura (um banco por cliente, aplicação em modo produção, armazenamento S3, backup e restauração) sem custo.
> **Limite do teste:** a instância gratuita tem 1 GB de RAM. Serve para validar funcionamento, não desempenho.

## 1. O que entra no plano gratuito

Itens a conferir no painel **Billing > Free Tier** antes de criar qualquer coisa. Os limites abaixo são os que a AWS informa para contas no nível gratuito, mas podem mudar; a confirmação vale mais que este texto.

| Recurso | Escolha | Limite gratuito a conferir |
|---|---|---|
| EC2 (aplicação) | `t3.micro` (1 vCPU, 1 GB), Ubuntu LTS x86 | 750 horas por mês de t2.micro/t3.micro |
| RDS PostgreSQL 16 | `db.t3.micro`, Single-AZ, 20 GB gp3 | 750 horas por mês e 20 GB de armazenamento |
| S3 | bucket `mooduo-teste-<sufixo>` | 5 GB de Standard, 20 mil leituras e 2 mil gravações |
| Segredos | **SSM Parameter Store (SecureString)**, não Secrets Manager | Parâmetros padrão sem custo |
| Orçamento | AWS Budgets, US$ 1 com alerta em 80% e 100% | Os dois primeiros orçamentos costumam ser gratuitos |
| Rede | VPC padrão, **sem NAT Gateway e sem balanceador** | Ambos cobram por hora |
| IP público | IP automático da EC2 (sem Elastic IP) | Confirmar se o IPv4 público está coberto pelo free tier; se não estiver, o custo é de cerca de US$ 3,65 por mês |

**Não criar** no teste: NAT Gateway, Load Balancer, Elastic IP (se não estiver coberto), Secrets Manager, Multi-AZ, instância maior que `t3.micro`/`db.t3.micro`.

## 2. Antes de começar (você faz)

1. Abrir **Billing and Cost Management > Free Tier** e anotar o que ainda resta do nível gratuito da conta.
2. Criar um **usuário IAM** chamado `mooduo-teste-cli` (não usar a conta root).
3. Anexar a política de `docs/teste-aws/politica-iam-teste.json` (pode colar no editor JSON do IAM).
4. Criar uma chave de acesso para esse usuário e configurar **no seu computador**, sem colar a chave no chat:

```powershell
aws configure --profile mooduo-teste
```

5. Descobrir seu IP para liberar a porta 22:

```powershell
(Invoke-RestMethod https://checkip.amazonaws.com).Trim()
```

Me informe o IP no formato `x.x.x.x/32`. Essa informação não é secreta.

## 3. Sequência de criação (eu executo, depois da sua aprovação)

Tudo com `--region sa-east-1 --profile mooduo-teste`. Cada etapa só roda após sua confirmação.

1. **Conferir identidade e região:** `aws sts get-caller-identity`.
2. **Orçamento de US$ 1** com alerta por e-mail.
3. **Grupos de segurança:**
   - `mooduo-teste-app`: SSH (22) só do seu IP; HTTP (80) e HTTPS (443) de qualquer lugar, por ser teste.
   - `mooduo-teste-db`: PostgreSQL (5432) somente a partir de `mooduo-teste-app`.
4. **Bucket S3** `mooduo-teste-<sufixo>`: bloqueio total de acesso público, versionamento e criptografia padrão.
5. **Parâmetros no SSM:** senha do banco e `MOODUO_SECRET_KEY`, ambas geradas aleatoriamente, tipo SecureString, em `/mooduo-teste/`.
6. **Perfil da instância** (`mooduo-teste-ec2`): acesso só ao bucket de teste e aos parâmetros de `/mooduo-teste/`.
7. **RDS** `mooduo-teste-db`: PostgreSQL 16, `db.t3.micro`, 20 GB gp3, sem acesso público, backup de 1 dia (mínimo, para reduzir custo).
8. **EC2** `mooduo-teste-app`: `t3.micro`, Ubuntu LTS x86, 20 GB, sem IP elástico.
9. Dentro da EC2: instalar Docker, subir a aplicação em modo produção (`MOODUO_AMBIENTE=producao`, `MOODUO_SEED_DEMO=0`, `MOODUO_INSTALL_DEV=0`), com 2 GB de swap para não estourar a memória.
10. Verificações: `/health` pelo IP; conexão do app ao RDS pela rede interna; upload e download de um arquivo de teste no S3; backup manual e restauração em banco paralelo.

## 4. Custos e encerramento

- Ao final de cada sessão de teste, **parar a EC2 e o RDS**. O RDS para sozinho após 7 dias, então anote a data de parada.
- Quando o teste acabar: apagar EC2, RDS (com snapshot final, se quiser guardar), bucket (esvaziar antes), parâmetros, grupos de segurança, perfil IAM e orçamento. Só com sua confirmação.
- O IP muda se a EC2 for parada. Anote o IP sempre que subir a máquina.

## 5. O que este teste não valida

- Desempenho e concorrência (1 GB de RAM não representa 8 GB).
- Certificado HTTPS (sem domínio, o acesso é HTTP pelo IP).
- Custo real da produção (o teste usa a configuração gratuita, não a de produção).

## 6. Próximo passo depois do teste

Com o resultado em mãos, decidir a configuração de produção e confirmar a escolha entre Magalu e AWS (seção 3.1 do plano de infraestrutura).
