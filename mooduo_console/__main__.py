"""``python -m mooduo_console`` sobe o console (porta 8080 interna; nada é publicado fora do Compose/Tunnel da etapa C2)."""

import os

import uvicorn

if __name__ == "__main__":
    uvicorn.run("mooduo_console.app:app", host=os.getenv("MOODUO_CONSOLE_HOST", "0.0.0.0"), port=int(os.getenv("MOODUO_CONSOLE_PORT", "8080")), proxy_headers=False)
