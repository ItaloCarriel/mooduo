# Contas e diários: fronteira de autorização (laboratório, 28/12)

Base auditada: e4d77a67df97f430a62f39c546cd761828276eee.
Este recorte amplia testes de ACL nativa, não concede direitos novos.

## Entradas humanas e efeitos derivados

| Entrada | Superfície | Observação |
|---|---|---|
| Cadastro de grupos, plano e diários | `mooduo/web/records.py`, `_routes`, `form_create`, `form_save`, `bulk_archive`; /financeiro/grupos, /financeiro/contas, /financeiro/diarios | CRUD genérico; menu oculto não impõe ACL. |
| Importador genérico | `records.py`, rota importar; ORM create/write | Necessita mesma regra que formulário, não exceção por origem. |
| Alteração programática | `Model.create_batch`, `_write_vals`, `_do_write`, archive, chamadas ORM relacionais | Autoridade de sistema genérica não distingue intenção humana de função interna. |
| CLI contábil | `mooduo_financeiro/comandos.py`, alteração de tipos de contas com backup | Processo técnico separado; não deve ganhar autorização pelo grupo de venda. |
| Catálogo padrão | `mooduo_financeiro/plano_padrao.py` cria grupos e contas em lote; `regras_contabeis.garantir_contas` cria contas compartilhadas | Inicialização idempotente; NULL de empresa é legítimo. |
| Faturamento/recebimentos | `mooduo_fatura/servico.py`: `conta`, `diario`, `diarios_de_pagamento` | Procura configuração e cria fallback; diário Banco exige conta bancária. |
| Serviço | `mooduo_service/servico.py`, resolução e criação de conta por código predefinido | Depende de configuração contábil. |
| PDV/caixa | `mooduo_pos_base/caixa.py`, procura/cria diário caixa e usa conta contábil | Não confundir fechar caixa com administrar o diário. |
| Studio | `mooduo_studio/regras_contas.py`, `regras_conta_bancaria.py`, garantias e sincronização | Gera contas derivadas de clientes/fornecedores/banco e exige revisão do escopo. |
| Hierarquia | `mooduo_financeiro/models.py`, cálculo de grupo e reclassificação via `_do_write` | Escreve campos derivados, inclusive de outros registros; preservar a atomicidade. |
| Sincronização/importação | `mooduo_fatura/sincronizacao.py`, regras e hooks de importação | Auditar reprodução técnica e origem antes de restringir ou permitir. |

## Próxima fronteira, ainda não implementada

Separar manutenção de contas e manutenção de diários em direitos próprios,
não no direito amplo `financeiro.configurar_contas`. Exigir ACL nativa e
empresa ativa; nunca usar o direito humano para alterar catálogo global,
mudar vínculo de empresa, ou contornar RLS. O acesso de leitura necessário a
operações permanece separado. Cada fallback precisa de escopo privado
vinculado ao ambiente, empresa e operação concreta, validando valores
derivados e referências; não autorizar por `acesso.sistema()` isoladamente.
Tratar concorrência por chave de código/empresa em criação e bloqueio de
referências antes de alterar dados; validar por cenário fiscal, fatura,
recebimento, caixa, Studio e inicialização. Não existe ainda prova de
continuidade para todos esses cenários ou de revogação concorrente.

O teste ampliado de ACL nativa exercita ausência explícita de create/write/unlink,
negação antes do hook, leitura e edição após conceder write, em grupo,
conta e diário. Não demonstra que um modelo sem ACL cadastrada esteja
protegido, nem autoriza a criação automática. A cobertura PostgreSQL depende
da execução do CI. Nenhum layout ou dado de produção é alterado.
