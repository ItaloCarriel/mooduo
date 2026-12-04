-- "Está no menu" da página. Padrão true: toda página ativa continua no menu, como antes.
ALTER TABLE site_pagina ADD COLUMN IF NOT EXISTS no_menu boolean NOT NULL DEFAULT true;
