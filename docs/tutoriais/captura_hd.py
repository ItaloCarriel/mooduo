"""Captura em alta qualidade: quadros PNG da página (CDP) + codificação H.264 com o ffmpeg do Playwright.

Substitui o vídeo WebM do Playwright, que sai com taxa de bits baixa e imagem borrada.
"""

from __future__ import annotations

import base64
import io
import os
import glob
import pathlib
import shutil
import subprocess
import tempfile

from playwright.sync_api import Page


def _ffmpeg() -> str:
    achados = glob.glob(str(pathlib.Path.home() / "AppData/Local/ms-playwright/ffmpeg-*/ffmpeg-win64.exe"))
    if not achados:
        raise RuntimeError("ffmpeg do Playwright não encontrado; rode 'python -m playwright install chromium'.")
    return sorted(achados)[-1]


class Captura:
    def __init__(self, page: Page):
        self.page = page
        self.pasta = pathlib.Path(tempfile.mkdtemp(prefix="quadros_"))
        self.ts: list[float] = []
        self.cdp = page.context.new_cdp_session(page)

    def _quadro(self, ev) -> None:
        n = len(self.ts)
        (self.pasta / f"{n:06d}.png").write_bytes(base64.b64decode(ev["data"]))
        self.ts.append(ev["metadata"]["timestamp"])
        self.cdp.send("Page.screencastFrameAck", {"sessionId": ev["sessionId"]})

    def iniciar(self) -> None:
        self.cdp.on("Page.screencastFrame", self._quadro)
        self.cdp.send("Page.startScreencast", {"format": "png", "quality": 100,
                                               "maxWidth": 1920, "maxHeight": 1080, "everyNthFrame": 1})

    def parar_e_salvar(self, destino: pathlib.Path, fps: int = 15) -> pathlib.Path:
        from PIL import Image

        self.page.wait_for_timeout(800)            # deixa os últimos quadros chegarem
        self.cdp.send("Page.stopScreencast")
        if not self.ts:
            raise RuntimeError("Nenhum quadro capturado.")
        t0, t1 = self.ts[0], self.ts[-1] + 1.0
        n = int((t1 - t0) * fps) + 1
        cache: dict[int, bytes] = {}
        ffmpeg = subprocess.Popen(
            [_ffmpeg(), "-y", "-f", "image2pipe", "-c:v", "mjpeg", "-r", str(fps), "-i", "pipe:0",
             "-vf", "format=yuv420p", "-c:v", "libvpx-vp9", "-crf", "18", "-b:v", "12M", "-deadline", "good",
             "-cpu-used", "2", str(destino)], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        j = 0
        for k in range(n):
            instante = t0 + k / fps
            while j + 1 < len(self.ts) and self.ts[j + 1] <= instante:
                j += 1
            if j not in cache:
                img = Image.open(self.pasta / f"{j:06d}.png").convert("RGB")
                if img.size != (1920, 1080):
                    img = img.resize((1920, 1080), Image.LANCZOS)
                cache.clear()                      # só o quadro atual fica na memória
                buf = io.BytesIO()
                img.save(buf, format="JPEG", quality=100, subsampling=0)
                cache[j] = buf.getvalue()
            try:
                ffmpeg.stdin.write(cache[j])
            except OSError:                    # ffmpeg encerrou: o motivo fica no stderr
                break
        ffmpeg.stdin.close()
        erro = ffmpeg.stderr.read().decode("utf-8", "replace")
        if ffmpeg.wait() != 0:
            raise RuntimeError("ffmpeg falhou: " + erro[-800:])
        shutil.rmtree(self.pasta, ignore_errors=True)
        return destino
