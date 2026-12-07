-- mooduo_mensagens 0002 (etapa M1, D7 do plano): o histórico da O.S. (svc_evento e svc_anexo) passa para o fio genérico.
-- Migrar e arquivar, nunca apagar: as tabelas antigas ficam como estão (outras telas ainda as leem) e cada linha copiada
-- guarda a origem (origem_modelo/origem_id), o que torna a cópia idempotente. Linhas novas são espelhadas pelo gancho
-- (legado.py) e conferidas de novo ao abrir a conversa da O.S.
-- ---------------------------------------------------------------------------------------------------- histórico da O.S.
-- Migra a linha do tempo (svc_evento) e os anexos (svc_anexo) da O.S. para o fio genérico, sem apagar nada:
-- cada linha antiga vira uma mensagem "sistema" (o anexo vai junto, com o arquivo copiado e conferido pelo sha256)
-- e fica marcada pela origem (origem_modelo + origem_id), então rodar de novo não duplica. As tabelas antigas
-- continuam como estão (o Serviços ainda lê e grava nelas): o fio é a cópia que o chatter mostra.
-- Roda com o RLS de quem chama (SECURITY INVOKER): só migra o que as empresas da transação enxergam.
-- p_ordem nulo: todas as O.S.; senão, só a O.S. pedida (o espelho de linhas novas e a conferência ao abrir a O.S.).
CREATE OR REPLACE FUNCTION msg_migrar_legado_servicos(p_ordem uuid DEFAULT NULL) RETURNS integer
LANGUAGE plpgsql AS $fn$
DECLARE
  n integer := 0;
  k integer;
BEGIN
  IF to_regclass('svc_ordem') IS NULL OR to_regclass('svc_evento') IS NULL OR to_regclass('svc_anexo') IS NULL THEN
    RETURN 0;
  END IF;

  INSERT INTO msg_fio (id, company_id, modelo, registro_id)
  SELECT gen_random_uuid(), o.company_id, 'svc.ordem', o.id
    FROM svc_ordem o
   WHERE (p_ordem IS NULL OR o.id = p_ordem)
     AND (EXISTS (SELECT 1 FROM svc_evento e WHERE e.ordem_id = o.id)
          OR EXISTS (SELECT 1 FROM svc_anexo a WHERE a.ordem_id = o.id))
  ON CONFLICT (company_id, modelo, registro_id) DO NOTHING;

  -- linha do tempo → mensagens do sistema (tipo e autor preservados no corpo e em autor_nome)
  INSERT INTO msg_mensagem (id, company_id, fio_id, tipo, subtipo_id, interno, direcao, autor_nome, corpo,
                            criada_em, origem_modelo, origem_id)
  SELECT gen_random_uuid(), e.company_id, f.id, 'sistema',
         (SELECT s.id FROM msg_subtipo s WHERE s.company_id IS NULL AND s.codigo = 'sistema'),
         true, 'interna', e.usuario, e.descricao, coalesce(e.quando, now()), 'svc.evento', e.id
    FROM svc_evento e
    JOIN msg_fio f ON f.company_id = e.company_id AND f.modelo = 'svc.ordem' AND f.registro_id = e.ordem_id
   WHERE (p_ordem IS NULL OR e.ordem_id = p_ordem)
  ON CONFLICT (origem_modelo, origem_id) WHERE origem_id IS NOT NULL DO NOTHING;
  GET DIAGNOSTICS k = ROW_COUNT; n := n + k;

  -- arquivos (um por conteúdo, por empresa)
  INSERT INTO msg_arquivo (id, company_id, sha256, tamanho, mime, armazenamento, conteudo)
  SELECT DISTINCT ON (a.company_id, encode(sha256(a.arquivo), 'hex'))
         gen_random_uuid(), a.company_id, encode(sha256(a.arquivo), 'hex'), octet_length(a.arquivo), a.mime, 'banco', a.arquivo
    FROM svc_anexo a
   WHERE (p_ordem IS NULL OR a.ordem_id = p_ordem)
     AND NOT EXISTS (SELECT 1 FROM msg_anexo x WHERE x.origem_modelo = 'svc.anexo' AND x.origem_id = a.id)
  ON CONFLICT (company_id, sha256) DO NOTHING;

  -- cada anexo vira uma mensagem do sistema com o anexo ligado
  INSERT INTO msg_mensagem (id, company_id, fio_id, tipo, subtipo_id, interno, direcao, autor_nome, corpo,
                            criada_em, origem_modelo, origem_id)
  SELECT gen_random_uuid(), a.company_id, f.id, 'sistema',
         (SELECT s.id FROM msg_subtipo s WHERE s.company_id IS NULL AND s.codigo = 'sistema'),
         true, 'interna', a.usuario,
         CASE a.tipo WHEN 'foto' THEN 'Foto anexada' WHEN 'assinatura' THEN 'Assinatura do cliente registrada'
                     ELSE 'Documento anexado' END || coalesce(': ' || nullif(a.legenda, ''), ''),
         coalesce(a.criado_em, now()), 'svc.anexo', a.id
    FROM svc_anexo a
    JOIN msg_fio f ON f.company_id = a.company_id AND f.modelo = 'svc.ordem' AND f.registro_id = a.ordem_id
   WHERE (p_ordem IS NULL OR a.ordem_id = p_ordem)
  ON CONFLICT (origem_modelo, origem_id) WHERE origem_id IS NOT NULL DO NOTHING;
  GET DIAGNOSTICS k = ROW_COUNT; n := n + k;

  INSERT INTO msg_anexo (id, company_id, arquivo_id, fio_id, mensagem_id, nome, tipo, legenda, mime, tamanho,
                         autor_nome, criado_em, origem_modelo, origem_id)
  SELECT gen_random_uuid(), a.company_id, q.id, m.fio_id, m.id, a.nome, a.tipo, a.legenda, coalesce(a.mime, q.mime),
         octet_length(a.arquivo), a.usuario, coalesce(a.criado_em, now()), 'svc.anexo', a.id
    FROM svc_anexo a
    JOIN msg_mensagem m ON m.origem_modelo = 'svc.anexo' AND m.origem_id = a.id
    JOIN msg_arquivo q ON q.company_id = a.company_id AND q.sha256 = encode(sha256(a.arquivo), 'hex')
   WHERE (p_ordem IS NULL OR a.ordem_id = p_ordem)
  ON CONFLICT (origem_modelo, origem_id) WHERE origem_id IS NOT NULL DO NOTHING;

  -- anexo apagado na O.S. depois de migrado: a cópia fica guardada e é marcada como removida
  UPDATE msg_anexo x SET removido_em = now()
    FROM msg_fio f
   WHERE x.fio_id = f.id AND f.modelo = 'svc.ordem' AND (p_ordem IS NULL OR f.registro_id = p_ordem)
     AND x.origem_modelo = 'svc.anexo' AND x.removido_em IS NULL
     AND NOT EXISTS (SELECT 1 FROM svc_anexo a WHERE a.id = x.origem_id);

  UPDATE msg_fio f SET qtd = s.qtd, ultima_mensagem_em = s.ultima
    FROM (SELECT m.fio_id, count(*) AS qtd, max(m.criada_em) AS ultima
            FROM msg_mensagem m JOIN msg_fio g ON g.id = m.fio_id
           WHERE m.apagada_em IS NULL AND g.modelo = 'svc.ordem' AND (p_ordem IS NULL OR g.registro_id = p_ordem)
           GROUP BY m.fio_id) s
   WHERE s.fio_id = f.id AND f.modelo = 'svc.ordem' AND (p_ordem IS NULL OR f.registro_id = p_ordem)
     AND (f.qtd IS DISTINCT FROM s.qtd OR f.ultima_mensagem_em IS DISTINCT FROM s.ultima);
  RETURN n;
END
$fn$;

-- Conferência da migração: contagem e hash de cada linha antiga contra a cópia (com o RLS de quem chama).
CREATE OR REPLACE FUNCTION msg_conferir_legado_servicos()
RETURNS TABLE (origem text, total_origem bigint, migrados bigint, hash_divergente bigint)
LANGUAGE plpgsql AS $fn$
BEGIN
  IF to_regclass('svc_evento') IS NULL OR to_regclass('svc_anexo') IS NULL THEN
    RETURN;
  END IF;
  RETURN QUERY
  SELECT 'svc.evento'::text, (SELECT count(*) FROM svc_evento),
         (SELECT count(*) FROM svc_evento e JOIN msg_mensagem m ON m.origem_modelo = 'svc.evento' AND m.origem_id = e.id),
         (SELECT count(*) FROM svc_evento e JOIN msg_mensagem m ON m.origem_modelo = 'svc.evento' AND m.origem_id = e.id
           WHERE m.corpo IS DISTINCT FROM e.descricao);
  RETURN QUERY
  SELECT 'svc.anexo'::text, (SELECT count(*) FROM svc_anexo),
         (SELECT count(*) FROM svc_anexo a JOIN msg_anexo x ON x.origem_modelo = 'svc.anexo' AND x.origem_id = a.id),
         (SELECT count(*) FROM svc_anexo a JOIN msg_anexo x ON x.origem_modelo = 'svc.anexo' AND x.origem_id = a.id
            JOIN msg_arquivo q ON q.id = x.arquivo_id
           WHERE q.sha256 <> encode(sha256(a.arquivo), 'hex'));
END
$fn$;

-- Migração do que já existe neste banco, com todas as empresas liberadas só dentro desta transação.
DO $$
BEGIN
  IF to_regclass('svc_evento') IS NOT NULL AND to_regclass('svc_anexo') IS NOT NULL THEN
    PERFORM set_config('mooduo.allowed_company_ids',
                       coalesce((SELECT '{' || string_agg(id::text, ',') || '}' FROM core_company), '{}'), true);
    PERFORM msg_migrar_legado_servicos(NULL);
    PERFORM set_config('mooduo.allowed_company_ids', '', true);
  END IF;
END $$;
