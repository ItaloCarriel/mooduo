ALTER TABLE ecommerce_publicacao
  ADD COLUMN capa_video_id uuid,
  ADD FOREIGN KEY (company_id,site_id,capa_video_id)
    REFERENCES site_midia(company_id,site_id,id);
