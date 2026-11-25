-- Linha, sublinha, marca e fabricante compartilhados chamados Genérico.
-- company_id IS NULL: valem para todas as empresas, inclusive as criadas depois.
-- Idempotente: se o cadastro já existe (ou estava só arquivado), reaproveita; não duplica.
-- Produtos com o campo vazio recebem o Genérico; os que já têm valor não mudam.
SELECT set_config('mooduo.allowed_company_ids',
                  coalesce((SELECT '{' || string_agg(id::text, ',') || '}' FROM core_company), '{}'), true);

-- Fabricante
UPDATE catalogo_fabricante
   SET deleted_at = NULL, local_updated_at = now()
 WHERE id = (
   SELECT id FROM catalogo_fabricante
    WHERE company_id IS NULL
      AND deleted_at IS NOT NULL
      AND lower(btrim(nome)) IN ('genérico', 'generico')
      AND NOT EXISTS (
        SELECT 1 FROM catalogo_fabricante x
         WHERE x.company_id IS NULL AND x.deleted_at IS NULL
           AND lower(btrim(x.nome)) IN ('genérico', 'generico'))
    ORDER BY local_created_at, id
    LIMIT 1
 );
INSERT INTO catalogo_fabricante (id, nome, hlc, sync_status)
SELECT gen_random_uuid(), 'Genérico', 'migracao', 'synced'
 WHERE NOT EXISTS (
   SELECT 1 FROM catalogo_fabricante
    WHERE company_id IS NULL AND deleted_at IS NULL
      AND lower(btrim(nome)) IN ('genérico', 'generico'));

-- Linha
UPDATE catalogo_linha
   SET deleted_at = NULL, local_updated_at = now()
 WHERE id = (
   SELECT id FROM catalogo_linha
    WHERE company_id IS NULL
      AND deleted_at IS NOT NULL
      AND lower(btrim(nome)) IN ('genérico', 'generico')
      AND NOT EXISTS (
        SELECT 1 FROM catalogo_linha x
         WHERE x.company_id IS NULL AND x.deleted_at IS NULL
           AND lower(btrim(x.nome)) IN ('genérico', 'generico'))
    ORDER BY local_created_at, id
    LIMIT 1
 );
INSERT INTO catalogo_linha (id, nome, hlc, sync_status)
SELECT gen_random_uuid(), 'Genérico', 'migracao', 'synced'
 WHERE NOT EXISTS (
   SELECT 1 FROM catalogo_linha
    WHERE company_id IS NULL AND deleted_at IS NULL
      AND lower(btrim(nome)) IN ('genérico', 'generico'));

-- Marca (ligada ao fabricante Genérico)
UPDATE catalogo_marca
   SET deleted_at = NULL, local_updated_at = now()
 WHERE id = (
   SELECT id FROM catalogo_marca
    WHERE company_id IS NULL
      AND deleted_at IS NOT NULL
      AND lower(btrim(nome)) IN ('genérico', 'generico')
      AND NOT EXISTS (
        SELECT 1 FROM catalogo_marca x
         WHERE x.company_id IS NULL AND x.deleted_at IS NULL
           AND lower(btrim(x.nome)) IN ('genérico', 'generico'))
    ORDER BY local_created_at, id
    LIMIT 1
 );
INSERT INTO catalogo_marca (id, nome, fabricante_id, hlc, sync_status)
SELECT gen_random_uuid(), 'Genérico', f.id, 'migracao', 'synced'
  FROM catalogo_fabricante f
 WHERE f.company_id IS NULL AND f.deleted_at IS NULL
   AND lower(btrim(f.nome)) IN ('genérico', 'generico')
   AND NOT EXISTS (
     SELECT 1 FROM catalogo_marca
      WHERE company_id IS NULL AND deleted_at IS NULL
        AND lower(btrim(nome)) IN ('genérico', 'generico'))
 LIMIT 1;
UPDATE catalogo_marca m
   SET fabricante_id = f.id, local_updated_at = now()
  FROM catalogo_fabricante f
 WHERE m.company_id IS NULL AND m.deleted_at IS NULL
   AND lower(btrim(m.nome)) IN ('genérico', 'generico')
   AND m.fabricante_id IS NULL
   AND f.company_id IS NULL AND f.deleted_at IS NULL
   AND lower(btrim(f.nome)) IN ('genérico', 'generico');

-- Sublinha (ligada à linha Genérico)
UPDATE catalogo_sublinha
   SET deleted_at = NULL, local_updated_at = now()
 WHERE id = (
   SELECT id FROM catalogo_sublinha
    WHERE company_id IS NULL
      AND deleted_at IS NOT NULL
      AND lower(btrim(nome)) IN ('genérico', 'generico')
      AND NOT EXISTS (
        SELECT 1 FROM catalogo_sublinha x
         WHERE x.company_id IS NULL AND x.deleted_at IS NULL
           AND lower(btrim(x.nome)) IN ('genérico', 'generico'))
    ORDER BY local_created_at, id
    LIMIT 1
 );
INSERT INTO catalogo_sublinha (id, nome, linha_id, hlc, sync_status)
SELECT gen_random_uuid(), 'Genérico', l.id, 'migracao', 'synced'
  FROM catalogo_linha l
 WHERE l.company_id IS NULL AND l.deleted_at IS NULL
   AND lower(btrim(l.nome)) IN ('genérico', 'generico')
   AND NOT EXISTS (
     SELECT 1 FROM catalogo_sublinha
      WHERE company_id IS NULL AND deleted_at IS NULL
        AND lower(btrim(nome)) IN ('genérico', 'generico'))
 LIMIT 1;

-- Produtos: só preenche o campo que está vazio. A sublinha Genérico só entra
-- quando a linha também está vazia ou já é a linha Genérico.
UPDATE core_produto p
   SET fabricante_id = f.id
  FROM catalogo_fabricante f
 WHERE p.fabricante_id IS NULL
   AND f.company_id IS NULL AND f.deleted_at IS NULL
   AND lower(btrim(f.nome)) IN ('genérico', 'generico');

UPDATE core_produto p
   SET marca_id = m.id
  FROM catalogo_marca m
 WHERE p.marca_id IS NULL
   AND m.company_id IS NULL AND m.deleted_at IS NULL
   AND lower(btrim(m.nome)) IN ('genérico', 'generico');

UPDATE core_produto p
   SET linha_id = l.id
  FROM catalogo_linha l
 WHERE p.linha_id IS NULL
   AND l.company_id IS NULL AND l.deleted_at IS NULL
   AND lower(btrim(l.nome)) IN ('genérico', 'generico');

UPDATE core_produto p
   SET sublinha_id = s.id,
       linha_id = COALESCE(p.linha_id, s.linha_id)
  FROM catalogo_sublinha s
 WHERE p.sublinha_id IS NULL
   AND s.company_id IS NULL AND s.deleted_at IS NULL
   AND lower(btrim(s.nome)) IN ('genérico', 'generico')
   AND (p.linha_id IS NULL OR p.linha_id = s.linha_id);
