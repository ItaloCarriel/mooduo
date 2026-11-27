"""NFS-e emitida no Portal Nacional, trazida pelo ADN por NSU: importa, cancela, não repete e liga à fatura.

O ADN aqui é um dublê (o contrato vem do swagger oficial do ADN Contribuinte): prova o nosso lado, não o servidor real."""

from __future__ import annotations

from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)
import base64
import gzip
from types import SimpleNamespace

import pytest

from mooduo.addons.mooduo_fiscal_br import nfse_distribuicao as ND
from mooduo.orm import Filter

from .test_fiscal_faturamento import _fatura_com_servico

CNPJ_TOMADOR = "98765432000110"


def _xml(chave: str, prestador: str, tomador: str = CNPJ_TOMADOR, numero: int = 7, valor: str = "80.00") -> bytes:
    return f"""<NFSe xmlns="http://www.sped.fazenda.gov.br/nfse" versao="1.01"><infNFSe Id="NFS{chave}">
<nNFSe>{numero}</nNFSe><dhProc>2026-11-24T10:00:00-04:00</dhProc><emit><CNPJ>{prestador}</CNPJ><xNome>PRESTADOR</xNome></emit>
<DPS><infDPS Id="DPS1"><dhEmi>2026-11-24T09:59:00-04:00</dhEmi><serie>1</serie><nDPS>3</nDPS><dCompet>2026-11-24</dCompet>
<toma><CNPJ>{tomador}</CNPJ><xNome>CLIENTE LTDA</xNome></toma>
<valores><vServPrest><vServ>{valor}</vServ></vServPrest></valores></infDPS></DPS></infNFSe></NFSe>""".encode()


def _b64(xml: bytes) -> str:
    return base64.b64encode(gzip.compress(xml)).decode()


class _Resp:
    def __init__(self, status, corpo):
        self.status_code, self._corpo = status, corpo
        self.content = b"x"

    def json(self):
        return self._corpo


class _Adn:
    """Dublê do ADN: devolve o lote para NSU menor que o último e 404 depois dele."""

    def __init__(self, itens):
        self.itens, self.chamadas = itens, []

    def get(self, url, params=None, headers=None, timeout=None):
        nsu = int(url.rsplit("/", 1)[1])
        self.chamadas.append((url, dict(params or {})))
        if not (params or {}).get("cnpjConsulta"):
            return _Resp(400, {"StatusProcessamento": "REJEICAO", "Erros": []})
        restantes = [i for i in self.itens if i["NSU"] > nsu]
        if not restantes:
            return _Resp(404, {"StatusProcessamento": "NENHUM_DOCUMENTO_LOCALIZADO",
                               "Erros": [{"Codigo": "E2220", "Descricao": "Nenhum documento localizado"}]})
        return _Resp(200, {"StatusProcessamento": "DOCUMENTOS_LOCALIZADOS", "LoteDFe": restantes})


def _item(nsu, chave, tipo, xml, evento=None):
    return {"NSU": nsu, "ChaveAcesso": chave, "TipoDocumento": tipo, "TipoEvento": evento, "ArquivoXml": _b64(xml)}


def _preparar(env, monkeypatch, itens):
    adn = _Adn(itens)
    monkeypatch.setattr(ND.fiscal, "contexto_emissao", lambda env, doc: SimpleNamespace(sessao=adn, ambiente=2))
    return adn


def test_importa_nfse_do_portal_cancela_e_nao_repete(make_env, monkeypatch):
    with make_env("A") as env:
        cnpj = "".join(ch for ch in env.company.cnpj if ch.isalnum())
        c1, c2, ev = "A" * 50, "B" * 50, "C" * 50
        itens = [
            _item(5, c1, "NFSE", _xml(c1, cnpj)),
            _item(6, c2, "NFSE", _xml(c2, "99888777000166")),               # empresa é a tomadora: não é emissão dela
            _item(7, c1, "EVENTO", b"<evento/>", evento="CANCELAMENTO"),
            _item(8, "D" * 50, "DPS", b"<DPS/>"),
        ]
        adn = _preparar(env, monkeypatch, itens)
        r = ND.importar(env)
        assert (r.importadas, r.como_tomador, r.canceladas, r.ignorados, r.ultimo_nsu) == (1, 1, 1, 1, 8)
        assert all(p["cnpjConsulta"] == cnpj and p["lote"] == "true" for _u, p in adn.chamadas)
        nota = env["fiscal.emitido"].search(Filter.and_(Filter.eq("documento", "nfse_nacional"), Filter.eq("chave", c1)), limit=1)
        assert nota.situacao == "cancelada" and nota.numero == 7 and nota.serie == 1 and nota.ambiente == 2
        assert str(nota.data_documento) == "2026-11-24"
        assert not env["fiscal.emitido"].search(Filter.eq("chave", c2))
        assert ND.ultimo_nsu(env, 2) == 8
        antes = len(adn.chamadas)
        r2 = ND.importar(env)                                              # nada novo: retoma do NSU 8 e para
        assert r2.importadas == 0 and r2.ultimo_nsu == 8 and len(adn.chamadas) == antes + 1
        assert adn.chamadas[-1][0].endswith("/DFe/8")


def test_rejeicao_do_adn_vira_erro_claro(make_env, monkeypatch):
    with make_env("A") as env:
        monkeypatch.setattr(ND.fiscal, "contexto_emissao", lambda env, doc: SimpleNamespace(
            sessao=SimpleNamespace(get=lambda *a, **k: _Resp(400, {"StatusProcessamento": "REJEICAO",
                                                                    "Erros": [{"Codigo": "E2245", "Descricao": "sem procuração"}]})),
            ambiente=2))
        with pytest.raises(ND.NfseDistribuicaoErro, match="E2245: sem procuração"):
            ND.importar(env)


def test_liga_a_nfse_do_portal_a_fatura_de_servico(make_env, monkeypatch):
    with make_env("A") as env:
        ped, fat = _fatura_com_servico(env)                                   # cliente 98765432000110, serviço de R$ 80
        cnpj = "".join(ch for ch in env.company.cnpj if ch.isalnum())
        chave = "E" * 50
        _preparar(env, monkeypatch, [_item(1, chave, "NFSE", _xml(chave, cnpj, valor="80.00"))])
        ND.importar(env)
        nota = env["fiscal.emitido"].search(Filter.eq("chave", chave), limit=1)
        achadas = ND.candidatas(env, nota.id)
        assert fat.id in [c["id"] for c in achadas] and achadas[0]["doc"]
        ND.vincular(env, nota.id, fat.id)
        nota = env["fiscal.emitido"].browse([nota.id])
        assert nota.origem_modelo == "fin.movimento" and str(nota.origem_id) == str(fat.id)
        assert fat.id not in [c["id"] for c in ND.candidatas(env, nota.id)]   # fatura ligada não é candidata de novo
        with pytest.raises(ND.NfseDistribuicaoErro, match="já tem outra"):
            outra = "F" * 50
            _preparar(env, monkeypatch, [_item(2, outra, "NFSE", _xml(outra, cnpj, numero=8))])
            ND.importar(env)
            ND.vincular(env, env["fiscal.emitido"].search(Filter.eq("chave", outra), limit=1).id, fat.id)


def test_tela_do_portal_responde():
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    with TestClient(app) as c:
        c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        assert c.get("/fiscal/nfse-portal").status_code == 200


def test_rejeicao_da_nfse_reaproveita_o_numero_da_dps(make_env, monkeypatch):
    """O 403 do servidor não pode gastar um número de DPS a cada clique no botão da fatura."""
    from mooduo.addons.mooduo_fiscal_br import faturamento as FT

    monkeypatch.setattr(FT, "get_values", lambda env, chaves: {"fiscal.nfse_serie": 1, "fiscal.nfse_ctribnac": "140101",
                                                                "fiscal.nfse_aliquota_iss": None})
    with make_env("A") as env:
        ped, fat = _fatura_com_servico(env)
        d1 = FT.montar_dps_da_fatura(env, fat.id)
        env["fiscal.emitido"].create({"documento": "nfse_nacional", "chave": "DPS" + "1" * 42, "ambiente": 2, "serie": d1.serie,
                                      "numero": d1.numero, "situacao": "assinada", "origem_modelo": "fin.movimento",
                                      "origem_id": str(fat.id)})
        d2 = FT.montar_dps_da_fatura(env, fat.id)
        assert (d2.numero, d2.serie) == (d1.numero, d1.serie)
