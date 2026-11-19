-- Visão de relatório (o equivalente da visão QWeb do ir.actions.report).
ALTER TABLE studio_view DROP CONSTRAINT IF EXISTS studio_view_vtype_check;
ALTER TABLE studio_view ADD CONSTRAINT studio_view_vtype_check
  CHECK (vtype IN ('form', 'list', 'kanban', 'search', 'report'));
