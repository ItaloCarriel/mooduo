# Infraestrutura de brindes: ensaio de release separado

O teste de laboratório `test_promocoes_papeis_release_lab.py` usa quatro papéis
independentes em banco PostgreSQL descartável, não altera o bootstrap nem
habilita a adoção de brinde.

- Dono sem login, migrador autenticado e sem herança automática (SET ROLE
  explicitamente durante instalação/migração), runtime sem associação com
  dono, writer fiscal independente com reserva restrita.
- Instalação real de todos os módulos; repetição idempotente, proprietários
  esperados, guardas da migração 0012 preservadas e tentativa de DDL negada.
- DDL nativo do Studio e histórico físico revertidos na mesma transação;
  execução bem-sucedida pelo migrador e leitura limitada pelo runtime.
- Repetir o preflight após migrar; não permitir grants por coluna
  INSERT/UPDATE/REFERENCES da reserva ao runtime.
- Em CI, nomes aleatórios exclusivos e DROP de banco/papéis criados pelo
  ensaio. Não usar banco existente.

## Ordem de uma futura release (não executar hoje)

1. Inventário de donos, ACLs, grants por coluna, funções, sequências, policies,
   objetos de extensões e grants padrão; backup verificado por restauração em
   ambiente descartável. Guardar inventário protegido para comparação.
2. Adaptar CLI e provisionamento para **não** chamar bootstrap legado com
   runtime (hoje repair_ownership devolve a propriedade ao db_user e
   bootstrap faz ALTER ROLE LOGIN). Separar credenciais fora do processo web;
   dono NOLOGIN jamais deve virar login.
3. Migrador mediado recebe exclusivamente operações Studio tipadas e revisadas
   (não SQL arbitrário), verifica ator com fonte independente, release, nonce,
   metadados e vínculo; executar tudo em transação com auditoria e locks.
   Concessões DML de cada modelo novo explicitamente revistas, nunca ALL.
   Instalação nativa pelo mesmo migrador fora da web.
4. Validar com dois tenants e usuários reais fictícios: login, vendas, PDV,
   fiscal sem SEFAZ, menus, instalação/upgrade, Studio CRUD/exporta/importa,
   rollback e ACL. Runtime não altera core_user/is_admin/is_developer, nem
   metadados protegidos; ações de administração e manutenção exigem serviço
   mediado separado. GUC não autentica ator nem prova isolamento de conexão
   comprometida. Writer deve validar identidade/vínculo independentemente.
5. Só após aprovação de infra independentemente, implementar adoção fiscal
   autenticada e provar unicidade/reserva/reconciliação em homologação. Guardar
   a trava da 0012 até prova integral; nenhum preço zero no PDV.
6. Rollback antes da aceitação: parar serviços novos, manter guardas e usar
   restauração validada do backup/snapshot em ambiente isolado. Após operações
   reais, não restaurar snapshot antigo sobre dados novos nem regredir papéis
   automaticamente; preservar documentos e reservas, planejar recuperação
   específica e aprovada. Nunca executar reparo legado como fallback.

O ensaio não comprova que toda a aplicação funcione com grants mínimos;
metadados, autenticação independente, mediador e migração de bancos existentes
continuam bloqueios de publicação. Nenhuma reserva/adopção fiscal real ou DDL
no ambiente de produção é autorizada pelo teste.
