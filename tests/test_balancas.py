"""Balanças (Configurações › Operação › Balanças): adaptadores TCP/IP, teste de conexão, log e telas.

O teste de conexão roda contra um servidor TCP falso (socket local) e contra uma porta fechada. Nenhum teste
envia cadastro de produtos a balança: Toledo e Filizola respondem "protocolo não confirmado".
"""

import re
import socket
import threading
import uuid

import pytest

from mooduo.addons.mooduo_settings.balancas import adaptadores as A
from mooduo.addons.mooduo_settings.balancas import servico
from mooduo.orm import Filter
from mooduo.seed import ADMIN_PASSWORD


@pytest.fixture()
def servidor_falso():
    """Servidor TCP local que aceita conexões; responde com ``resposta`` (ou nada, se ``None``)."""
    servidores = []

    def subir(resposta: bytes | None = b"\x02OK\x03\r\n"):
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("127.0.0.1", 0))
        srv.listen(8)
        srv.settimeout(0.1)
        parar = threading.Event()

        def atender():
            while not parar.is_set():
                try:
                    conn, _ = srv.accept()
                except socket.timeout:
                    continue
                except OSError:
                    break
                with conn:
                    if resposta:
                        conn.sendall(resposta)
                    try:
                        conn.recv(16)  # espera o cliente fechar, como um equipamento ocioso
                    except OSError:
                        pass

        t = threading.Thread(target=atender, daemon=True)
        t.start()
        servidores.append((srv, parar, t))
        return srv.getsockname()[1]

    yield subir
    for srv, parar, t in servidores:
        parar.set()
        t.join(2)
        srv.close()


def _porta_fechada() -> int:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    porta = s.getsockname()[1]
    s.close()  # nada escuta nesta porta agora
    return porta


# --- adaptador TCP genérico (sem banco) ---------------------------------------------------------------------

def test_teste_de_conexao_conecta_no_servidor_falso_e_le_a_resposta(servidor_falso):
    porta = servidor_falso()
    r = A.adaptador_para("tcp", "127.0.0.1", porta, tempo_limite=2).testar_conexao()
    assert r.ok is True
    assert r.dados["bytes"] == 6
    assert "Conectou em 127.0.0.1" in r.mensagem


def test_servidor_que_nao_responde_ainda_conta_como_conectado(servidor_falso):
    porta = servidor_falso(resposta=None)
    r = A.adaptador_para("tcp", "127.0.0.1", porta, tempo_limite=2).testar_conexao()
    assert r.ok is True
    assert r.dados["bytes"] == 0
    assert "não enviou nada" in r.mensagem


def test_porta_fechada_falha_e_diz_qual_porta():
    porta = _porta_fechada()
    # tempo maior que a recusa: em algumas máquinas (ex.: Windows com antivírus) a recusa de loopback leva ~2 s
    r = A.adaptador_para("tcp", "127.0.0.1", porta, tempo_limite=5).testar_conexao()
    assert r.ok is False
    assert "Porta fechada" in r.mensagem
    assert f"127.0.0.1:{porta}" in r.mensagem


def test_tempo_esgotado_falha_sem_travar():
    def conectar_que_expira(endereco, timeout):
        raise TimeoutError("timed out")

    r = A.adaptador_para("tcp", "10.0.0.9", 4001, tempo_limite=1, conectar=conectar_que_expira).testar_conexao()
    assert r.ok is False
    assert "Tempo esgotado" in r.mensagem
    assert "10.0.0.9:4001" in r.mensagem


def test_tempo_limite_chega_ao_socket():
    recebido = {}

    def conectar(endereco, timeout):
        recebido["timeout"] = timeout
        raise ConnectionRefusedError()

    A.adaptador_para("tcp", "10.0.0.9", 4001, tempo_limite=7, conectar=conectar).testar_conexao()
    assert recebido["timeout"] == 7


@pytest.mark.parametrize("chave", ["toledo", "filizola"])
def test_toledo_e_filizola_nao_enviam_plu_nem_leem_peso(chave, servidor_falso):
    porta = servidor_falso()
    b = A.adaptador_para(chave, "127.0.0.1", porta, tempo_limite=2)
    envio = b.enviar_plu([{"codigo": "1", "nome": "Coxão mole", "preco": "39.90"}])
    leitura = b.ler_peso()
    assert envio.ok is False and "protocolo não confirmado" in envio.mensagem
    assert leitura.ok is False and "protocolo não confirmado" in leitura.mensagem
    # o teste de conexão continua valendo para as duas marcas
    assert b.testar_conexao().ok is True


def test_adaptador_desconhecido_e_recusado():
    with pytest.raises(ValueError, match="desconhecido"):
        A.adaptador_para("bematech", "127.0.0.1", 4001)


# --- cadastro, serviço e log (com banco) --------------------------------------------------------------------

def _balanca(env, **kw):
    dados = {"nome": f"Balança {uuid.uuid4().hex[:6]}", "marca": "generico", "modelo": "prix_3_fit", "ip": "127.0.0.1",
             "porta": 4001, "tempo_limite": 5, "ativo": True}
    dados.update(kw)
    return env["settings.balanca"].create(dados)


def test_cadastro_valida_ip_porta_e_tempo(make_env):
    with make_env("A") as env:
        with pytest.raises(ValueError, match="IP"):
            _balanca(env, ip="300.1.1.1")
        with pytest.raises(ValueError, match="IP"):
            _balanca(env, ip="balanca.local")
        with pytest.raises(ValueError, match="Porta"):
            _balanca(env, porta=70000)
        with pytest.raises(ValueError, match="Tempo limite"):
            _balanca(env, tempo_limite=0)


def test_marca_define_o_adaptador(make_env):
    with make_env("A") as env:
        assert _balanca(env, marca="generico").adaptador == "tcp"
        assert _balanca(env, marca="toledo").adaptador == "toledo"
        assert _balanca(env, marca="filizola").adaptador == "filizola"


def test_teste_de_conexao_grava_resultado_e_log(make_env, servidor_falso):
    porta = servidor_falso()
    with make_env("A") as env:
        b = _balanca(env, porta=porta)
        r = servico.testar_conexao(env, b)
        assert r.ok is True
        b = env["settings.balanca"].browse([b.id])
        assert b.ultimo_resultado == "ok"
        assert b.ultimo_teste_em is not None
        log = list(env["settings.balanca_log"].search(Filter.eq("balanca_id", b.id), limit=10))
        assert len(log) == 1
        assert (log[0].operacao, log[0].resultado) == ("teste_conexao", "ok")
        assert "Conectou" in log[0].mensagem
        assert log[0].criado_em is not None


def test_porta_fechada_grava_erro_no_log_com_a_mensagem(make_env):
    with make_env("A") as env:
        b = _balanca(env, porta=_porta_fechada())
        r = servico.testar_conexao(env, b)
        assert r.ok is False
        b = env["settings.balanca"].browse([b.id])
        assert b.ultimo_resultado == "erro"
        assert "Porta fechada" in b.ultima_mensagem
        log = list(env["settings.balanca_log"].search(Filter.eq("balanca_id", b.id), limit=10))
        assert (log[0].operacao, log[0].resultado) == ("teste_conexao", "erro")
        assert "Porta fechada" in log[0].mensagem


def test_envio_de_plu_recusado_fica_no_log(make_env):
    with make_env("A") as env:
        b = _balanca(env, marca="toledo")
        r = servico.enviar_plu(env, b, [{"codigo": "1", "nome": "Coxão mole", "preco": "39.90"}])
        assert r.ok is False
        log = list(env["settings.balanca_log"].search(Filter.eq("balanca_id", b.id), limit=10))
        assert (log[0].operacao, log[0].resultado) == ("envio_plu", "erro")
        assert "protocolo não confirmado" in log[0].mensagem


def test_tempo_esgotado_entra_no_log(make_env):
    def conectar_que_expira(endereco, timeout):
        raise TimeoutError("timed out")

    with make_env("A") as env:
        b = _balanca(env, ip="10.0.0.9")
        r = servico.testar_conexao(env, b, conectar=conectar_que_expira)
        assert r.ok is False and "Tempo esgotado" in r.mensagem
        log = list(env["settings.balanca_log"].search(Filter.eq("balanca_id", b.id), limit=10))
        assert "Tempo esgotado" in log[0].mensagem


# --- telas (cadastro, Testar conexão e log) -----------------------------------------------------------------

def test_telas_de_balancas_e_fluxo_de_teste_pela_web(servidor_falso):
    from fastapi.testclient import TestClient

    from mooduo.web import app as W

    porta = servidor_falso()
    nome = f"Balança web {uuid.uuid4().hex[:6]}"
    with TestClient(W.app) as c:
        c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        assert c.get("/configuracoes/balancas").status_code == 200
        log = c.get("/configuracoes/balancas/log")
        assert log.status_code == 200
        assert "Novo" not in log.text  # o log não tem botão de criar

        r = c.post("/configuracoes/balancas", data={"nome": nome, "marca": "generico", "modelo": "prix_3_fit",
                                                    "ip": "127.0.0.1", "porta": str(porta), "tempo_limite": "5",
                                                    "ativo": "on"}, follow_redirects=False)
        assert r.status_code == 303, r.text[:500]
        rid = r.headers["location"].rstrip("/").split("/")[-1]

        ficha = c.get(f"/configuracoes/balancas/{rid}")
        assert ficha.status_code == 200 and "Testar conexão" in ficha.text

        r = c.post(f"/configuracoes/balancas/{rid}/testar", follow_redirects=False)
        assert r.status_code == 303
        ficha = c.get(f"/configuracoes/balancas/{rid}").text
        assert "Conectou em 127.0.0.1" in ficha

        log = c.get("/configuracoes/balancas/log").text
        assert nome in log and "Teste de conexão" in log
        achou = re.search(r"/configuracoes/balancas/log/([0-9a-f-]{36})", log)
        assert achou, "a lista do log deve linkar cada registro"
        detalhe = c.get(f"/configuracoes/balancas/log/{achou.group(1)}")
        assert detalhe.status_code == 200
        assert "Salvar" not in detalhe.text  # registro do log é só leitura


def test_teste_pela_web_com_porta_fechada_mostra_erro():
    from fastapi.testclient import TestClient

    from mooduo.web import app as W

    nome = f"Balança fechada {uuid.uuid4().hex[:6]}"
    with TestClient(W.app) as c:
        c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        r = c.post("/configuracoes/balancas", data={"nome": nome, "marca": "generico", "ip": "127.0.0.1",
                                                    "porta": str(_porta_fechada()), "tempo_limite": "5", "ativo": "on"},
                   follow_redirects=False)
        rid = r.headers["location"].rstrip("/").split("/")[-1]
        c.post(f"/configuracoes/balancas/{rid}/testar", follow_redirects=False)
        ficha = c.get(f"/configuracoes/balancas/{rid}").text
        assert "Porta fechada" in ficha


# --- modelo em lista, agendamento de envio e prévia de etiqueta ---------------------------------------------

def test_modelo_da_balanca_aceita_so_as_opcoes_da_lista(make_env):
    with make_env("A") as env:
        b = _balanca(env, modelo="prix_iii")
        assert b.modelo == "prix_iii"
        with pytest.raises(ValueError, match="Modelo"):
            _balanca(env, modelo="Teste")


def test_agendar_envio_grava_sem_falar_com_a_balanca(make_env):
    from datetime import datetime, timezone

    with make_env("A") as env:
        b = _balanca(env)
        quando = datetime(2026, 12, 10, 8, 30, tzinfo=timezone.utc)
        ag = servico.agendar_envio(env, b, quando, recorrencia="diaria", observacao="carga da manhã")
        assert ag.situacao == "agendado"
        assert ag.recorrencia == "diaria"
        assert ag.conteudo == "carga_produtos"
        log = list(env["settings.balanca_log"].search(Filter.eq("balanca_id", b.id), limit=10))
        assert len(log) == 1
        assert log[0].operacao == "agendamento_envio"
        assert "Nada é transmitido" in log[0].mensagem

        servico.cancelar_agendamento(env, ag)
        ag = env["settings.balanca_agendamento"].browse([ag.id])
        assert ag.situacao == "cancelado"
        log = list(env["settings.balanca_log"].search(Filter.eq("balanca_id", b.id), limit=10))
        assert len(log) == 2
        assert any("cancelado" in (item.mensagem or "") for item in log)


def test_telas_de_agendamento_e_etiqueta_pela_web():
    from fastapi.testclient import TestClient

    from mooduo.web import app as W

    nome = f"Balança agenda {uuid.uuid4().hex[:6]}"
    with TestClient(W.app) as c:
        c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        r = c.post("/configuracoes/balancas", data={
            "nome": nome, "marca": "toledo", "modelo": "toledo_9091", "ip": "127.0.0.1",
            "porta": "4001", "tempo_limite": "5", "ativo": "on",
        }, follow_redirects=False)
        assert r.status_code == 303, r.text[:500]
        rid = r.headers["location"].rstrip("/").split("/")[-1]

        ficha = c.get(f"/configuracoes/balancas/{rid}")
        assert ficha.status_code == 200
        assert "Testar conexão" in ficha.text
        assert "Agendar envio" in ficha.text
        assert "Visualizar modelo de etiquetas" in ficha.text
        assert 'value="toledo_9091"' in ficha.text
        assert "Toledo 9091" in ficha.text

        tela = c.get(f"/configuracoes/balancas/{rid}/agendar")
        assert tela.status_code == 200
        assert "Nada é transmitido à balança" in tela.text

        r = c.post(f"/configuracoes/balancas/{rid}/agendar", data={
            "enviar_em": "2026-12-10T08:30",
            "recorrencia": "semanal",
            "conteudo": "carga_produtos",
            "observacao": "segunda de manhã",
        }, follow_redirects=False)
        assert r.status_code == 303, r.text[:500]

        tela = c.get(f"/configuracoes/balancas/{rid}/agendar").text
        assert "Toda semana" in tela
        assert "segunda de manhã" in tela
        assert "Agendado" in tela

        etiquetas = c.get(f"/configuracoes/balancas/{rid}/etiquetas")
        assert etiquetas.status_code == 200
        assert "Prévia com dados de exemplo" in etiquetas.text
        assert "Coxão mole" in etiquetas.text
        assert "Com código de barras" in etiquetas.text

        r = c.post(f"/configuracoes/balancas/{rid}/etiquetas", data={"modelo_etiqueta": "validade"},
                   follow_redirects=False)
        assert r.status_code == 303
        etiquetas = c.get(f"/configuracoes/balancas/{rid}/etiquetas").text
        assert "escolhido" in etiquetas
