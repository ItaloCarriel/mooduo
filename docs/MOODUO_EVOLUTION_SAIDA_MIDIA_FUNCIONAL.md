# Envio de anexos Evolution — candidato funcional desligado

Nenhum envio real, alteração de HML, produção ou configuração do provider.
Migração 0020 (0019 reservado à recuperação histórica). Preserva 0016/0017/0018,
inclusive o veto de binário antigo e a separação imutável de evidência laboratório/provider.

## Contrato da interface
* ficha.anexos_habilitados indica opt-in efetivo; respeitar ficha.bloqueado.
* POST multipart /chat/evolution/{cid}/anexos com X-CSRF-Token de sessão,
  arquivo (um único selecionado), chave (UUID por ação explícita),
  origem=arquivo|camera|microfone, confirmar=1; consentimento=1 somente após
  confirmação contextual do primeiro contato. Mesmo nonce nunca reenvia.
* PNG/JPEG estáticos, reencodificados em JPEG sem metadados; Ogg/Opus (4 MiB,
  5 minutos), arquivo TXT UTF-8 literal (sem markup). Câmera e microfone por
  ação explícita; gravação apenas se MediaRecorder suporta Ogg/Opus. Sem URL,
  caminhos no servidor, WebM, MP4, PDF, Office ou conversor remoto.
* Aceito = ACK explícito do provider; entregue/lida = webhook autenticado.
  Falha ambígua bloqueia a conversa. Cancelamento pré-claim ou abandono
  pós-terminal explícito com auditoria; nunca reenviar ou fingir não entrega.
* GET/HEAD mídia exige ACL/RLS conta e conversa; range e nosniff, no-store,
  CSP sandbox; TXT baixado como attachment.

## Ativação requer aprovação e revisão isolada
Nenhuma autorização DB é criada. Manter MOODUO_WA_EVOLUTION_CHAT_OUTBOUND_MEDIA
ausente/0 até testes CI, integração visual e autorização. O envio real geral
e a pinagem empresa/instância/origem também são obrigatórios. Revisar Evolution
2.3.8 e isolamento da conta, S3/MinIO, Chatwoot, brokers, eventos/webhooks, logs
e qualquer replicação auxiliar; não habilitar se destinos não autorizados.
encoding=false impede o conversor externo de áudio.
Somente operador autorizado de deploy pode cadastrar a autorização DB exata
(empresa, conta, conta_ref, data de revisão), sem endpoint de ativação.
Re-pareamento ou conta desativada invalida a autorização.
Validar em banco e transportes sintéticos, posteriormente número de teste
autorizado. Não utilizar mensagens/clientes reais nessa etapa.
