# Fotos e vídeos da ficha de produto

A aba E-commerce da ficha de produto, visível aos administradores com Site e
E-commerce ativos, oferece sete posições independentes. A primeira é a capa.
As posições antigas 7 e 8, quando já preenchidas antes da mudança, são mantidas
na loja e podem ser removidas no editor avançado. O salvamento da mídia é
separado dos campos gerais e não publica rascunhos. Uma capa em vídeo gera
também uma imagem para o catálogo e a visualização do vídeo.

- Imagens JPEG, PNG e WebP: até 8 MB, até 24 megapixels, normalizadas em JPEG.
- Vídeos MP4 (H.264, áudio AAC opcional): até 30 segundos, 16 MB e
  1920 × 1080 ou 1080 × 1920. A validação usa PyAV 19.0.2 e decodifica os quadros.
- As prévias internas exigem administração e empresa/site ativos; a entrega
  pública verifica a publicação do produto e seu vínculo com o arquivo.
- A migração 0013_capa_video.sql só adiciona a referência de vídeo da capa.
  Arquivos substituídos não são excluídos do disco nesta operação.
- Use o volume de mídia do Site; um proxy deve aceitar requisições multipart
  acima de 16 MB para permitir o tamanho máximo anunciado.
