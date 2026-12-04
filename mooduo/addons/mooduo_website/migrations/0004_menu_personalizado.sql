-- Editor de menu: item de página com rótulo, ordem ou item pai escolhidos no editor não é sobrescrito
-- quando a página muda (o endereço e o "Está no menu" continuam seguindo a página).
ALTER TABLE site_menu ADD COLUMN IF NOT EXISTS personalizado boolean NOT NULL DEFAULT false;
