-- mooduo_fiscal_br 0009 — backfill da data de cancelamento (etapa 6a; spec do Fiscal §6). Idempotente.
-- CHECK 'cancelada <=> data preenchida' (spec do Fiscal, 0009 da spec): NAO entra aqui. A 0009 virou o backfill; o CHECK
-- vai numa migracao de NUMERO A DEFINIR, depois do backfill com relatorio zerado (parecer do Contador 7.1, ressalva 2).
-- Alvo: SOMENTE fiscal_emitido com situacao = 'cancelada' AND data_cancelamento IS NULL.
-- Nunca apaga nada; documento autorizado, denegado etc. não é tocado; nenhuma outra coluna muda (nem atualizado_em).
-- Antes de gravar, guarda o valor antigo (nulo) em fiscal_mig_0009_bkp, que o reverso usa.
-- Eventos candidatos em fiscal_evento, mesma empresa e mesmo documento, chave em (chave, chave_acesso):
--   nfe 110111 | nfce 110111, 110112 | nfse_nacional 101101, 105102, 105104, CANCELAMENTO
--   nfse_municipal abrasf_cancelamento, 101101 | cte 110111 | mdfe 110111 (NUNCA 110112: no MDF-e é encerramento)
-- origem 'retorno'  = o XML do evento mais antigo (por momento) traz dhRegEvento (retEvento) ou dhProc (infEvento NFS-e)
--                     com fuso (TZD); ABRASF (Confirmacao/DataHora) sem fuso vale America/Porto_Velho.
-- origem 'estimada' = há evento de cancelamento, mas nenhum traz a data legível: usa o momento do mais antigo.
-- Sem evento: fica NULL (entra no relatório). Data anterior à emissão (dhEmi/dhProc do xml_autorizado): não grava.
SELECT set_config('mooduo.allowed_company_ids',
                  coalesce((SELECT '{' || string_agg(id::text, ',') || '}' FROM core_company), '{}'), true);

-- Relatório: python -m mooduo contabil data-cancelamento --empresa <id> (só leitura).
-- Reverso: migrations_reverso/0009_reverso.sql.

CREATE TABLE IF NOT EXISTS fiscal_mig_0009_bkp (
  emitido_id                  uuid PRIMARY KEY,
  data_cancelamento_antigo    timestamptz,
  data_cancelamento_origem_antigo text,
  data_cancelamento_novo      timestamptz,
  data_cancelamento_origem_novo text,
  migrado_em                  timestamptz NOT NULL DEFAULT now()
);

CREATE OR REPLACE FUNCTION pg_temp.mooduo_dcanc_texto(x xml, caminho text) RETURNS text
LANGUAGE sql IMMUTABLE AS $$
  SELECT nullif(trim((xpath(caminho, x))[1]::text), '')
$$;

CREATE OR REPLACE FUNCTION pg_temp.mooduo_dcanc_instante(documento text, bruto text) RETURNS timestamptz
LANGUAGE plpgsql STABLE AS $$
DECLARE
  x xml;
  t text;
  caminhos text[];
  c text;
BEGIN
  IF bruto IS NULL OR trim(bruto) = '' THEN
    RETURN NULL;
  END IF;
  BEGIN
    x := bruto::xml;
  EXCEPTION WHEN others THEN
    RETURN '-infinity'::timestamptz;              -- xml_ilegivel: não vira estimada (spec §6 item 4)
  END;
  IF documento IN ('nfe', 'nfce', 'cte', 'mdfe') THEN
    caminhos := ARRAY['//*[local-name()="retEvento" or local-name()="retEventoCTe" or local-name()="retEventoMDFe"]/*[local-name()="infEvento"]/*[local-name()="dhRegEvento"]/text()'];
  ELSIF documento = 'nfse_nacional' THEN
    caminhos := ARRAY['//*[local-name()="infEvento"]/*[local-name()="dhProc"]/text()'];
  ELSIF documento = 'nfse_municipal' THEN
    caminhos := ARRAY['//*[local-name()="RetCancelamento"]/*[local-name()="NfseCancelamento"]/*[local-name()="Confirmacao"]/*[local-name()="DataHora"]/text()',
                      '//*[local-name()="infEvento"]/*[local-name()="dhProc"]/text()'];
  ELSE
    RETURN NULL;
  END IF;
  FOREACH c IN ARRAY caminhos LOOP
    t := pg_temp.mooduo_dcanc_texto(x, c);
    IF t IS NULL THEN
      CONTINUE;
    END IF;
    IF t ~ '(Z|[+-][0-9]{2}:?[0-9]{2})$' THEN
      BEGIN
        RETURN t::timestamptz;
      EXCEPTION WHEN others THEN
        RETURN NULL;
      END;
    ELSIF c LIKE '%DataHora%' THEN
      BEGIN
        RETURN (t::timestamp) AT TIME ZONE 'America/Porto_Velho';
      EXCEPTION WHEN others THEN
        RETURN NULL;
      END;
    END IF;
    RETURN NULL;                                  -- sem TZD: nunca se supõe UTC
  END LOOP;
  RETURN NULL;
END $$;

CREATE OR REPLACE FUNCTION pg_temp.mooduo_dcanc_emissao(bruto text) RETURNS timestamptz
LANGUAGE plpgsql STABLE AS $$
DECLARE
  t text;
BEGIN
  IF bruto IS NULL OR trim(bruto) = '' THEN
    RETURN NULL;
  END IF;
  BEGIN
    t := coalesce(pg_temp.mooduo_dcanc_texto(bruto::xml, '//*[local-name()="dhEmi"]/text()'),
                  pg_temp.mooduo_dcanc_texto(bruto::xml, '//*[local-name()="dhProc"]/text()'));
  EXCEPTION WHEN others THEN
    RETURN NULL;
  END;
  IF t IS NULL OR t !~ '(Z|[+-][0-9]{2}:?[0-9]{2})$' THEN
    RETURN NULL;
  END IF;
  BEGIN
    RETURN t::timestamptz;
  EXCEPTION WHEN others THEN
    RETURN NULL;
  END;
END $$;

WITH alvo AS (
  SELECT e.id, e.company_id, e.documento, e.chave, e.chave_acesso, e.xml_autorizado
    FROM fiscal_emitido e
   WHERE e.situacao = 'cancelada' AND e.data_cancelamento IS NULL
),
brutos AS (
  SELECT a.id, ev.momento, ev.id AS evento_id,
         pg_temp.mooduo_dcanc_instante(a.documento, ev.xml) AS bruto
    FROM alvo a
    JOIN fiscal_evento ev
      ON ev.company_id = a.company_id AND ev.documento = a.documento
     AND ev.chave IN (a.chave, a.chave_acesso)
     AND ev.tp_evento = ANY (CASE a.documento
           WHEN 'nfe' THEN ARRAY['110111']
           WHEN 'nfce' THEN ARRAY['110111', '110112']
           WHEN 'nfse_nacional' THEN ARRAY['101101', '105102', '105104', 'CANCELAMENTO']
           WHEN 'nfse_municipal' THEN ARRAY['abrasf_cancelamento', '101101']
           WHEN 'cte' THEN ARRAY['110111']
           WHEN 'mdfe' THEN ARRAY['110111']
           ELSE ARRAY[]::text[] END)
),
candidatos AS (
  SELECT b.* FROM brutos b
   WHERE b.bruto IS DISTINCT FROM '-infinity'::timestamptz
),
escolha AS (
  SELECT a.id,
         (SELECT c.bruto FROM candidatos c WHERE c.id = a.id AND c.bruto IS NOT NULL
           ORDER BY c.momento, c.evento_id LIMIT 1) AS retorno,
         (SELECT c.momento FROM candidatos c WHERE c.id = a.id ORDER BY c.momento, c.evento_id LIMIT 1) AS estimada,
         pg_temp.mooduo_dcanc_emissao(a.xml_autorizado) AS emissao
    FROM alvo a
),
decidido AS (
  SELECT id,
         CASE WHEN retorno IS NOT NULL THEN retorno ELSE estimada END AS instante,
         CASE WHEN retorno IS NOT NULL THEN 'retorno' ELSE 'estimada' END AS origem,
         emissao
    FROM escolha
   WHERE retorno IS NOT NULL OR estimada IS NOT NULL
),
valido AS (
  SELECT id, instante, origem FROM decidido
   WHERE emissao IS NULL OR instante >= emissao
),
bkp AS (
  INSERT INTO fiscal_mig_0009_bkp (emitido_id, data_cancelamento_antigo, data_cancelamento_origem_antigo,
                                   data_cancelamento_novo, data_cancelamento_origem_novo)
  SELECT v.id, NULL, NULL, v.instante, v.origem FROM valido v
  ON CONFLICT (emitido_id) DO NOTHING
  RETURNING emitido_id
)
UPDATE fiscal_emitido e
   SET data_cancelamento = v.instante, data_cancelamento_origem = v.origem
  FROM valido v
 WHERE e.id = v.id AND e.situacao = 'cancelada' AND e.data_cancelamento IS NULL;
