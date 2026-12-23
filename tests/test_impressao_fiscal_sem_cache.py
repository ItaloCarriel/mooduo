"""Os documentos auxiliares mudam a cada impressão e são privados à empresa."""
import datetime as dt
import uuid
from contextlib import nullcontext
from types import SimpleNamespace as NS

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from mooduo import clock
from tests.test_qa_dfe_impressao import CH, CH_NFCE, _nfe, _nfce, _texto_pdf


@pytest.mark.parametrize("origem", ["emitido", "recebido"])
@pytest.mark.parametrize("tipo,xml,chave", [("nfe", _nfe(tp_amb="2"), CH), ("nfce", _nfce(tp_amb="2"), CH_NFCE)])
def test_pdf_regenerado_e_sem_cache_http(monkeypatch, origem, tipo, xml, chave):
    # Carrega as rotas reais, sem conectar banco nem enviar nada à SEFAZ.
    from mooduo.web import app as _app  # noqa: F401
    from mooduo.web import dfe_web, fiscal_web

    instante = [dt.datetime(2026, 12, 22, 14, 35, tzinfo=dt.timezone.utc)]
    monkeypatch.setenv("TZ", "America/Manaus")
    monkeypatch.setattr(clock, "now", lambda: instante[0])
    rid = uuid.uuid4()
    emitido = NS(_records=[{"documento": tipo, "xml_autorizado": xml,
                             "situacao": "autorizada", "chave": chave}])
    recebido = NS(tipo=tipo, xml=xml, chave=chave, nsu="1", situacao="autorizada",
                  pdf=b"PDF antigo", write=lambda *a: pytest.fail("Leitura não deve gravar"))
    class Env(dict):
        acesso = NS(pode=lambda *a: False)
    env = Env({"fiscal.emitido": NS(browse=lambda ids: emitido if ids == [rid] else None),
               "dfe.documento": NS(browse=lambda ids: recebido if ids == [rid] else None)})
    for mod in (fiscal_web, dfe_web):
        monkeypatch.setattr(mod, "load_context", lambda request: {})
        monkeypatch.setattr(mod, "env_of", lambda ctx: nullcontext(env))
    api = FastAPI()
    api.include_router(fiscal_web.router)
    api.include_router(dfe_web.router)
    rota = f"/fiscal/{rid}/danfe" if origem == "emitido" else f"/dfe/{rid}/pdf"
    with TestClient(api) as client:
        for baixar in (0, 1):
            r = client.get(rota, params={"baixar": baixar})
            assert r.status_code == 200
            assert r.headers["content-type"] == "application/pdf"
            assert r.headers["cache-control"] == "private, no-store"
            assert r.headers["content-disposition"].startswith("attachment" if baixar else "inline")
            texto = _texto_pdf(r.content)
            assert "mooduo.com.br" in texto and "Mooduo v" in texto
            assert ("10:35" if baixar == 0 else "10:36") in texto
            if tipo == "nfce":
                assert "VALOR A PAGAR" in texto.upper()
            instante[0] += dt.timedelta(minutes=1)
