"""Cadastro de caixas do PDV: número, série própria da NFC-e, computador vinculado e impressora por tipo de impressão."""

from __future__ import annotations

import uuid

import pytest

from mooduo.addons.mooduo_fiscal_br import faturamento as FT
from mooduo.addons.mooduo_pos_base import terminal as T
from mooduo.addons.mooduo_pos_retail import servico as S
from mooduo.orm import Filter


def _caixa(env, nome="Caixa", **extra):
    return env["fin.caixa"].create({"codigo": f"C{uuid.uuid4().hex[:6].upper()}", "nome": nome, **extra})


def _terminal(env, nome=None):
    token = T.novo_token()
    rec = T.registrar_terminal(env, token, "Mozilla/5.0 (Windows NT 10.0) Chrome/120 Safari/537", "10.0.0.5")
    if nome:
        rec.write({"nome": nome})
    return token, rec


def _abrir(env, caixa):
    return env["fin.sessao_caixa"].create({"caixa_id": caixa.id, "fundo_troco": "50.00"})


# ---------------------------------------------------------------- número e série
def test_caixa_novo_recebe_numero_e_serie_livres_e_cada_um_tem_os_seus(make_env):
    with make_env("A") as env:
        a, b = _caixa(env, "Caixa A"), _caixa(env, "Caixa B")
        assert a.numero and b.numero and a.numero != b.numero
        assert a.serie_nfce and b.serie_nfce and a.serie_nfce != b.serie_nfce
        assert a.nfce_numero_inicial == 1


def test_numero_e_serie_repetidos_na_empresa_sao_recusados(make_env):
    with make_env("A") as env:
        a, b = _caixa(env, "Caixa A"), _caixa(env, "Caixa B")
        with pytest.raises(ValueError, match="série da NFC-e .* já é do caixa Caixa A"):
            b.write({"serie_nfce": a.serie_nfce})
        with pytest.raises(ValueError, match="número .* já é do caixa Caixa A"):
            b.write({"numero": a.numero})


def test_numero_e_serie_em_empresas_diferentes_podem_coincidir(make_env):
    with make_env("A", allowed="AB") as env_a:
        a = _caixa(env_a, "Caixa A", numero=77, serie_nfce=77)
        assert a.serie_nfce == 77
    with make_env("B") as env_b:
        b = _caixa(env_b, "Caixa B", numero=77, serie_nfce=77)
        assert b.serie_nfce == 77


@pytest.mark.parametrize("campo,valor", [("serie_nfce", 0), ("serie_nfce", 890), ("serie_nfce", 999), ("numero", 0),
                                         ("numero", 1000)])
def test_faixas_de_numero_e_serie(make_env, campo, valor):
    with make_env("A") as env:
        with pytest.raises(ValueError, match="use um valor de"):
            _caixa(env, **{campo: valor})


def test_serie_da_venda_e_a_do_caixa_dela(make_env):
    with make_env("A") as env:
        a = _caixa(env, "Caixa A", serie_nfce=21)
        b = _caixa(env, "Caixa B", serie_nfce=22)
        _abrir(env, a), _abrir(env, b)
        va, vb = S.venda_do_caixa(env, a.id), S.venda_do_caixa(env, b.id)
        assert T.serie_da_venda(env, va.id) == 21 and T.serie_da_venda(env, vb.id) == 22
        assert T.serie_do_caixa(env, None) is None


@pytest.mark.skipif(not hasattr(FT, "registrar_serie_pdv"), reason="o faturamento ainda não usa o primeiro número do caixa")
def test_primeiro_numero_da_serie_so_vale_para_a_serie_do_caixa(make_env):
    with make_env("A") as env:
        _caixa(env, "Caixa A", serie_nfce=31, nfce_numero_inicial=500)
        _caixa(env, "Caixa B", serie_nfce=32)
        assert FT.proximo_numero(env, "nfce", 31) == 500            # série nova começa onde o caixa mandou
        assert FT.proximo_numero(env, "nfce", 32) == 1              # a outra série segue a sua própria contagem
        assert FT.proximo_numero(env, "nfe", 31) == 1               # só a NFC-e usa o primeiro número do caixa
        assert FT.proximo_numero(env, "nfce", 33) == 1              # série sem caixa: contagem normal


def test_migracao_deu_numero_e_serie_aos_caixas_existentes(make_env):
    with make_env("A") as env:
        sem = env.conn.execute("SELECT count(*) FROM fin_caixa WHERE numero IS NULL OR serie_nfce IS NULL").fetchone()[0]
        assert sem == 0


# ---------------------------------------------------------------- computador
def test_computador_novo_fica_pendente_e_so_o_hash_do_token_e_gravado(make_env):
    with make_env("A") as env:
        token, rec = _terminal(env)
        assert rec.estado == "pendente" and rec.token_hash == T.hash_token(token) and token not in rec.token_hash
        assert rec.navegador == "Chrome em Windows" and rec.ultimo_ip == "10.0.0.5"
        de_novo = T.registrar_terminal(env, token, "Mozilla/5.0 (Windows NT 10.0) Chrome/120")
        assert de_novo.id == rec.id                                 # o mesmo navegador é o mesmo computador
        assert T.achar_terminal(env, token).id == rec.id and T.achar_terminal(env, "outro") is None


def test_vincular_computador_ao_caixa_e_trocar_de_caixa(make_env):
    with make_env("A") as env:
        a, b = _caixa(env, "Caixa A"), _caixa(env, "Caixa B")
        _tok, t = _terminal(env)
        T.vincular(env, t.id, a.id)
        assert env["fin.caixa"].browse([a.id]).terminal_id == t.id
        assert env["pos.terminal"].browse([t.id]).estado == "ativo"
        T.vincular(env, t.id, b.id)                                  # um computador opera um caixa só
        assert env["fin.caixa"].browse([a.id]).terminal_id is None
        assert env["fin.caixa"].browse([b.id]).terminal_id == t.id


def test_caixa_trocado_de_computador_devolve_o_antigo_para_pendente(make_env):
    with make_env("A") as env:
        a = _caixa(env, "Caixa A")
        _t1, t1 = _terminal(env)
        _t2, t2 = _terminal(env)
        T.vincular(env, t1.id, a.id)
        T.vincular(env, t2.id, a.id)
        assert env["fin.caixa"].browse([a.id]).terminal_id == t2.id
        assert env["pos.terminal"].browse([t1.id]).estado == "pendente"


def test_computador_nao_opera_dois_caixas_pelo_cadastro_tambem(make_env):
    with make_env("A") as env:
        a, b = _caixa(env, "Caixa A"), _caixa(env, "Caixa B")
        _tok, t = _terminal(env, "PC do balcão")
        a.write({"terminal_id": t.id})
        with pytest.raises(ValueError, match="PC do balcão já opera o caixa Caixa A"):
            b.write({"terminal_id": t.id})


def test_caixa_aberto_nao_troca_nem_perde_o_computador(make_env):
    with make_env("A") as env:
        a = _caixa(env, "Caixa A")
        _t1, t1 = _terminal(env)
        _t2, t2 = _terminal(env)
        T.vincular(env, t1.id, a.id)
        _abrir(env, a)
        with pytest.raises(ValueError, match="está aberto. Feche o caixa antes de trocar"):
            T.vincular(env, t2.id, a.id)
        with pytest.raises(ValueError, match="Feche o caixa antes de tirar"):
            T.desvincular(env, a.id)
        with pytest.raises(ValueError, match="Feche o caixa antes de bloquear"):
            T.bloquear(env, t1.id)
        with pytest.raises(ValueError, match="Feche o caixa antes de desativar"):
            a.write({"ativo": False})


def test_desvincular_bloquear_e_liberar(make_env):
    with make_env("A") as env:
        a = _caixa(env, "Caixa A")
        _tok, t = _terminal(env)
        T.vincular(env, t.id, a.id)
        T.desvincular(env, a.id)
        assert env["fin.caixa"].browse([a.id]).terminal_id is None
        assert env["pos.terminal"].browse([t.id]).estado == "pendente"
        T.bloquear(env, t.id)
        assert env["pos.terminal"].browse([t.id]).estado == "bloqueado"
        with pytest.raises(ValueError, match="bloqueado"):
            T.vincular(env, t.id, a.id)
        T.liberar(env, t.id)
        T.vincular(env, t.id, a.id)
        assert env["pos.terminal"].browse([t.id]).estado == "ativo"


def test_renomear_computador_exige_nome(make_env):
    with make_env("A") as env:
        _tok, t = _terminal(env)
        T.renomear(env, t.id, "  PC do balcão  ")
        assert env["pos.terminal"].browse([t.id]).nome == "PC do balcão"
        with pytest.raises(ValueError, match="nome"):
            T.renomear(env, t.id, "   ")


# ---------------------------------------------------------------- quem pode operar o caixa
def test_sem_computador_vinculado_o_pdv_continua_livre(make_env):
    with make_env("A") as env:
        a = _caixa(env, "Caixa A")
        ligado_antes = T.controle_ativo(env)
        if not ligado_antes:
            assert T.verificar_acesso(env, None, a.id) is None
            assert T.verificar_acesso(env, "qualquer", a.id) is None


def test_computador_so_opera_o_caixa_dele(make_env):
    with make_env("A") as env:
        a, b = _caixa(env, "Caixa A"), _caixa(env, "Caixa B")
        tok_a, t_a = _terminal(env, "PC do balcão")
        tok_b, t_b = _terminal(env, "PC do fundo")
        T.vincular(env, t_a.id, a.id)
        T.vincular(env, t_b.id, b.id)
        assert T.controle_ativo(env)
        assert T.verificar_acesso(env, tok_a, a.id) is None
        assert T.verificar_acesso(env, tok_b, b.id) is None
        motivo = T.verificar_acesso(env, tok_a, b.id)
        assert "opera o Caixa A" in motivo and "Caixa B é de outro computador" in motivo and "PC do fundo" in motivo


def test_caixa_aberto_em_outro_computador_diz_onde_esta_aberto(make_env):
    with make_env("A") as env:
        a, b = _caixa(env, "Caixa A"), _caixa(env, "Caixa B")
        tok_a, t_a = _terminal(env, "PC do balcão")
        _tok_b, t_b = _terminal(env, "PC do fundo")
        T.vincular(env, t_a.id, a.id)
        T.vincular(env, t_b.id, b.id)
        _abrir(env, b)
        assert "Ele está aberto em PC do fundo" in T.verificar_acesso(env, tok_a, b.id)


def test_computador_desconhecido_sem_vinculo_ou_bloqueado_nao_opera(make_env):
    with make_env("A") as env:
        a = _caixa(env, "Caixa A")
        tok_a, t_a = _terminal(env)
        T.vincular(env, t_a.id, a.id)                                # liga o controle
        assert "ainda não está registrado" in T.verificar_acesso(env, "token-que-ninguem-registrou", a.id)
        assert "ainda não está registrado" in T.verificar_acesso(env, None, a.id)
        tok_n, _t_n = _terminal(env)
        assert "não está vinculado a um caixa" in T.verificar_acesso(env, tok_n, a.id)
        T.desvincular(env, a.id)
        T.vincular(env, t_a.id, a.id)
        env["pos.terminal"].browse([t_a.id]).write({"estado": "bloqueado"})
        assert "bloqueado" in T.verificar_acesso(env, tok_a, a.id)


def test_configuracao_desliga_o_controle(make_env):
    from mooduo.addons.mooduo_settings.models import set_values

    with make_env("A") as env:
        a = _caixa(env, "Caixa A")
        _tok, t = _terminal(env)
        T.vincular(env, t.id, a.id)
        assert T.controle_ativo(env)
        set_values(env, {T.CONTROLE: False})
        assert not T.controle_ativo(env)
        assert T.verificar_acesso(env, None, a.id) is None


def test_caixa_inativo_nao_liga_o_controle(make_env):
    with make_env("A") as env:
        antes = T.controle_ativo(env)
        a = _caixa(env, "Caixa A")
        _tok, t = _terminal(env)
        a.write({"terminal_id": t.id})
        a.write({"ativo": False})
        assert T.controle_ativo(env) == antes


# ---------------------------------------------------------------- impressoras
def test_impressora_por_tipo_de_impressao_no_caixa(make_env):
    with make_env("A") as env:
        a = _caixa(env, "Caixa A")
        env["pos.caixa_impressora"].create({"caixa_id": a.id, "tipo": "nfce", "impressora": "  Elgin i9  ",
                                            "papel": "80mm", "copias": 2})
        env["pos.caixa_impressora"].create({"caixa_id": a.id, "tipo": "fechamento", "impressora": "HP LaserJet",
                                            "papel": "a4", "automatico": False})
        env["pos.caixa_impressora"].create({"caixa_id": a.id, "tipo": "sangria"})
        cfg = T.impressoras_do_caixa(env, a.id)
        assert cfg["nfce"] == {"impressora": "Elgin i9", "papel": "80mm", "copias": 2, "automatico": True}
        assert cfg["fechamento"]["impressora"] == "HP LaserJet" and cfg["fechamento"]["automatico"] is False
        assert cfg["sangria"]["impressora"] == ""                    # vazio: impressora padrão do computador
        assert T.impressora_para(env, a.id, "nfce")["copias"] == 2
        assert T.impressora_para(env, a.id, "relatorio") is None


def test_um_tipo_de_impressao_so_tem_uma_impressora_por_caixa(make_env):
    with make_env("A") as env:
        a, b = _caixa(env, "Caixa A"), _caixa(env, "Caixa B")
        env["pos.caixa_impressora"].create({"caixa_id": a.id, "tipo": "nfce", "impressora": "Elgin"})
        with pytest.raises(ValueError, match="Cupom NFC-e .* já tem impressora"):
            env["pos.caixa_impressora"].create({"caixa_id": a.id, "tipo": "nfce", "impressora": "Outra"})
        env["pos.caixa_impressora"].create({"caixa_id": b.id, "tipo": "nfce", "impressora": "Outra"})   # outro caixa pode


def test_copias_da_impressao_de_1_a_5(make_env):
    with make_env("A") as env:
        a = _caixa(env, "Caixa A")
        for c in (0, 6):
            with pytest.raises(ValueError, match="Cópias"):
                env["pos.caixa_impressora"].create({"caixa_id": a.id, "tipo": "comprovante", "copias": c})


def test_impressoras_editadas_dentro_do_formulario_do_caixa(make_env):
    with make_env("A") as env:
        a = _caixa(env, "Caixa A")
        a.write({"impressora_ids": [("create", {"tipo": "nfce", "impressora": "Elgin", "papel": "58mm"})]})
        assert T.impressoras_do_caixa(env, a.id)["nfce"]["papel"] == "58mm"

def test_caixa_antigo_sem_numero_ganha_numero_e_a_serie_que_a_empresa_ja_usava(make_env):
    with make_env("A") as env:
        a, b = _caixa(env, "Caixa A"), _caixa(env, "Caixa B")
        env.conn.execute("UPDATE fin_caixa SET numero = NULL, serie_nfce = NULL WHERE id = ANY(%s)", ([a.id, b.id],))
        serie_da_empresa = FT.serie_padrao(env, "nfce")
        # outros testes podem ter gravado caixas na empresa A: a numeração continua depois do maior número
        maior, outros_com_serie = env.conn.execute(
            "SELECT coalesce(max(numero), 0), count(serie_nfce) FROM fin_caixa WHERE company_id = %s AND NOT id = ANY(%s)",
            (env.company_id, [a.id, b.id])).fetchone()
        assert T.garantir_numeracao(env) == 2
        a, b = env["fin.caixa"].browse([a.id]), env["fin.caixa"].browse([b.id])
        assert {a.numero, b.numero} == {maior + 1, maior + 2} and a.serie_nfce != b.serie_nfce
        if not outros_com_serie:
            assert serie_da_empresa in (a.serie_nfce, b.serie_nfce)   # o mais antigo mantém a série em uso
        assert T.garantir_numeracao(env) == 0                          # só numera uma vez


# ---------------------------------------------------------------- vínculo pelo cadastro do caixa (sem tela de Computadores)
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0 Safari/537.36"


def test_botao_vincular_cadastra_o_computador_liga_ao_caixa_e_guarda_os_dados_no_caixa(make_env):
    with make_env("A") as env:
        a = _caixa(env, "Caixa A")
        caixa, terminal, token, trocou = T.vincular_este_computador(env, a.id, None, UA, "192.168.0.20")
        terminal = env["pos.terminal"].browse([terminal.id])
        assert trocou and token and caixa.terminal_id == terminal.id and terminal.estado == "ativo"
        assert terminal.token_hash == T.hash_token(token) and token not in terminal.token_hash   # só o hash fica
        assert caixa.ip_local == "192.168.0.20"                          # IP de quem clicou (navegador na rede)
        assert caixa.nome_computador == "Chrome em Windows"
        assert caixa.identificador_dispositivo == T.impressao_digital(token)
        assert T.caixa_do_terminal(env, T.reconhecer_terminal(env, token, UA, "192.168.0.20")).id == a.id


def test_clicar_de_novo_no_mesmo_computador_so_atualiza_os_dados_e_nao_cria_outro(make_env):
    with make_env("A") as env:
        a = _caixa(env, "Caixa A")
        _c, t1, token, _ = T.vincular_este_computador(env, a.id, None, UA, "192.168.0.20")
        caixa, t2, token2, trocou = T.vincular_este_computador(env, a.id, token, UA, "192.168.0.25")
        assert t2.id == t1.id and token2 == token and not trocou
        assert caixa.ip_local == "192.168.0.25"                          # o IP novo substitui o antigo
        assert env["pos.terminal"].search_count(Filter.eq("company_id", env.company_id)) == 1


def test_outro_computador_assume_o_caixa_fechado_e_o_antigo_volta_a_pendente(make_env):
    with make_env("A") as env:
        a = _caixa(env, "Caixa A")
        _c, antigo, _t, _ = T.vincular_este_computador(env, a.id, None, UA, "10.0.0.1")
        caixa, novo, _t2, trocou = T.vincular_este_computador(env, a.id, None, UA, "10.0.0.2")
        assert trocou and caixa.terminal_id == novo.id and novo.id != antigo.id
        assert env["pos.terminal"].browse([antigo.id]).estado == "pendente"
        assert caixa.ip_local == "10.0.0.2"


def test_caixa_aberto_nao_troca_de_computador_pelo_botao(make_env):
    with make_env("A") as env:
        a = _caixa(env, "Caixa A")
        T.vincular_este_computador(env, a.id, None, UA, "10.0.0.1")
        _abrir(env, a)
        with pytest.raises(ValueError, match="está aberto"):
            T.vincular_este_computador(env, a.id, None, UA, "10.0.0.2")


def test_computador_bloqueado_nao_vincula_pelo_botao(make_env):
    with make_env("A") as env:
        a = _caixa(env, "Caixa A")
        token, t = _terminal(env)
        T.bloquear(env, t.id)
        with pytest.raises(ValueError, match="bloqueado"):
            T.vincular_este_computador(env, a.id, token, UA, "10.0.0.1")


def test_navegador_no_proprio_servidor_usa_o_nome_da_maquina_e_nao_o_loopback(make_env):
    import socket

    dados = T.dados_do_computador("tok", UA, "127.0.0.1")
    assert dados["nome_computador"] == (socket.gethostname() or "Chrome em Windows")[:60]
    assert dados["ip_local"]                                              # a interface do servidor (ou o loopback sem rede)
    assert dados["identificador_dispositivo"] == T.hash_token("tok")[:32]


def test_aviso_de_ip_so_quando_o_ip_mudou_e_nunca_bloqueia(make_env):
    with make_env("A") as env:
        a = _caixa(env, "Caixa A")
        caixa, _t, token, _ = T.vincular_este_computador(env, a.id, None, UA, "192.168.0.20")
        assert T.aviso_de_ip(caixa, "192.168.0.20") is None
        assert T.aviso_de_ip(caixa, "127.0.0.1") is None                 # o próprio servidor
        assert "192.168.0.99" in T.aviso_de_ip(caixa, "192.168.0.99")
        assert T.verificar_acesso(env, token, a.id) is None             # IP diferente não tira o acesso: o token reconhece


def test_reconhecer_nao_cadastra_computador_nenhum(make_env):
    with make_env("A") as env:
        antes = env["pos.terminal"].search_count(Filter.eq("company_id", env.company_id))
        for _ in range(5):
            assert T.reconhecer_terminal(env, T.novo_token(), UA, "10.0.0.7") is None
        assert T.reconhecer_terminal(env, None, UA, "10.0.0.7") is None
        assert env["pos.terminal"].search_count(Filter.eq("company_id", env.company_id)) == antes


def test_arquivar_pendentes_tira_da_lista_sem_apagar_e_poupa_quem_tem_caixa(make_env):
    with make_env("A") as env:
        a = _caixa(env, "Caixa A")
        T.vincular_este_computador(env, a.id, None, UA, "10.0.0.1")
        pendentes = [_terminal(env)[1] for _ in range(3)]
        assert T.arquivar_pendentes(env) == 3
        for p in pendentes:
            reg = env["pos.terminal"].browse([p.id])
            assert reg and reg.ativo is False and reg.estado == "pendente"   # continua no banco
        a = env["fin.caixa"].browse([a.id])
        assert env["pos.terminal"].browse([a.terminal_id]).ativo is not False
        assert T.arquivar_pendentes(env) == 0


def test_computador_arquivado_volta_sozinho_ao_ser_vinculado(make_env):
    with make_env("A") as env:
        a = _caixa(env, "Caixa A")
        token, t = _terminal(env)
        T.arquivar_pendentes(env)
        assert env["pos.terminal"].browse([t.id]).ativo is False
        _c, t2, _tok, _ = T.vincular_este_computador(env, a.id, token, UA, "10.0.0.1")
        assert t2.id == t.id and env["pos.terminal"].browse([t.id]).ativo is True


def test_computador_arquivado_nao_aparece_como_destino_de_caixa_aberto(make_env):
    with make_env("A") as env:
        a = _caixa(env, "Caixa A")
        _token, t = _terminal(env)
        assert t.id in {uuid.UUID(str(d["id"])) for d in T.destinos_para_transferir(env, a.id)}
        T.arquivar_pendentes(env)
        assert t.id not in {uuid.UUID(str(d["id"])) for d in T.destinos_para_transferir(env, a.id)}
