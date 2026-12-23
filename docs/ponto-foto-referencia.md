# Foto de referência do Ponto

O serviço interno administra uma foto de referência por vínculo de trabalho. Não usa
a foto da conta, não registra uma batida, não compara rostos e não habilita biometria.
Não publica nem replica a imagem. A implementação não cria tela ou endpoint web.

- Requer usuário autenticado, ativo, administrador e integrante da empresa ativa.
  A consulta identifica somente o vínculo dessa empresa, mesmo quando várias
  empresas aparecem na visão. O contexto de sistema não pode ler ou gravar a foto.
- Aceita JPEG ou PNG estático de até 4 MiB e 16 megapixels. Decodifica a imagem e
  grava somente JPEG normalizado, com lado máximo de 1.024 px, sem metadados.
- A foto atual fica em tabela separada e cifrada com a chave da instalação e o
  contexto da empresa, vínculo e funcionário. Se a chave for trocada, recadastre
  as fotos; a chave necessária para restauração não deve ficar junto ao backup.
- Somente o vínculo ativo recebe foto. É possível remover uma foto de vínculo
  arquivado. Para trocar o funcionário do vínculo, remova a foto primeiro.
- Substituição e remoção não mantêm versões antigas na aplicação. Backups e
  retenção da infraestrutura são independentes. A auditoria conserva apenas
  vínculo, empresa, identificador do ator, instante e evento, sem foto ou hash.
- Uma futura rota deve exigir sessão e proteção CSRF de escrita, limitar envio
  antes de ler o corpo inteiro, usar `Cache-Control: private, no-store` e nunca
  incluir o corpo de uma requisição ou resposta de foto nos logs.
