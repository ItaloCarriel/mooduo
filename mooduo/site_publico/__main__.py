"""python -m mooduo.site_publico — sobe o site público na porta 8090."""

import os

import uvicorn

from mooduo.site_publico.app import app

if __name__ == "__main__":
    uvicorn.run(app, host=os.environ.get("MOODUO_SITE_HOST", "127.0.0.1"),
                port=int(os.environ.get("MOODUO_SITE_PORT", "8090")))
