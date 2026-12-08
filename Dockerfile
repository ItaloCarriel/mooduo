# Mooduo — imagem do nó local (e do stub de nuvem)
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TZ=America/Manaus \
    PGTZ=UTC

RUN apt-get update && apt-get install -y --no-install-recommends \
        libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz0b libffi8 \
        shared-mime-info fonts-liberation \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt requirements-dev.txt ./
# Produção leva só requirements.txt. O docker-compose local passa MOODUO_INSTALL_DEV=1 para ter o pytest.
ARG MOODUO_INSTALL_DEV=0
RUN if [ "$MOODUO_INSTALL_DEV" = "1" ]; then pip install -r requirements-dev.txt; else pip install -r requirements.txt; fi

# Usuário antes da cópia do código: o --chown do COPY já deixa os arquivos com o dono certo,
# sem um chown -R sobre a pasta inteira (que travava o build no Docker Desktop do Windows).
RUN useradd --create-home --uid 1000 mooduo
COPY --chown=mooduo:mooduo . .
# /app/data: chave gerada e o que mais o nó guardar entre restarts (volume mooduo_data no compose)
RUN mkdir -p /app/data && chown mooduo:mooduo /app/data
USER mooduo
# Fiscal: a matriz de versões e os XSD oficiais precisam carregar. Se não, o BUILD falha e o container antigo segue
# no ar, em vez de o caixa descobrir na hora da nota (emissor/checagem.py; sem banco nem rede).
RUN python -m mooduo.addons.mooduo_fiscal_br.emissor.checagem

EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=3s --start-period=20s --retries=5 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=2).status == 200 else 1)"

CMD ["python", "-m", "mooduo", "serve", "--host", "0.0.0.0", "--port", "8080"]
