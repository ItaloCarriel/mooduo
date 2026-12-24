"""Intenções e certificados sintéticos; não emite nem autoriza NF-e."""
import hashlib
from types import SimpleNamespace
from uuid import uuid4

import pytest
from cryptography import x509
from lxml import etree
from psycopg.errors import CheckViolation, UniqueViolation

from mooduo import clock
from mooduo.orm import AccessError
from mooduo.addons.mooduo_entrada import promocoes_brinde_conciliacao as C
from mooduo.addons.mooduo_entrada import promocoes_brinde_intencao as I
from mooduo.addons.mooduo_fiscal_br.emissor.nfe import builder as B
from tests.test_fiscal_nfe import assinador as assinador
from tests.test_promocoes_brinde_admissao import _admin, _admitir, _estoque, _preparar_admissao
from tests.test_promocoes_brinde_conciliacao import _fixture


@pytest.mark.parametrize("ambiente", [1, 2])
def test_identidade_antes_da_comunicacao(assinador, ambiente):
    uso, reg, kw = _fixture(assinador, ambiente=ambiente)
    bruto = reg["xml_assinado"].encode()
    dados = I.identidade(uso, bruto, certificado_der=assinador.certificado_der, **kw)
    assert dados["chave"] == reg["chave"]
    assert dados["ambiente"] == ambiente and dados["ponto_id"] == "ponto-teste"
    assert dados["snapshot_sha256"] == C._vinculo(uso)
    assert dados["xml_sha256"] == hashlib.sha256(bruto).hexdigest()
    assert dados["certificado_sha256"] == hashlib.sha256(assinador.certificado_der).hexdigest()
    assert "protocolo" not in dados and "autorizada" not in dados
    # Bytes de uma mesma árvore ainda são uma intenção distinta.
    outra = I.identidade(uso, bruto + b"\n", certificado_der=assinador.certificado_der, **kw)
    assert outra["xml_sha256"] != dados["xml_sha256"]


@pytest.mark.parametrize("mutacao,erro", [
    ("ficticio", "de prévia"), ("pagamento", "pag diverge"), ("vinculo", "infAdic diverge"),
])
def test_nao_prepara_remessa_divergente(assinador, mutacao, erro):
    def alterar(nf):
        if mutacao == "ficticio":
            nf.serie, nf.numero, nf.codigo_numerico = 999, 1, 12345678
        elif mutacao == "pagamento":
            from decimal import Decimal
            nf.pagamentos = [B.Pagamento("01", Decimal("24.62"))]
        else:
            nf.informacao_complementar = "SEM VINCULO"
    uso, reg, kw = _fixture(assinador, alteracao=alterar)
    with pytest.raises(ValueError, match=erro):
        I.identidade(uso, reg["xml_assinado"].encode(), certificado_der=assinador.certificado_der, **kw)


def test_nao_aceita_certificado_arbitrario_ou_xml_alterado(assinador):
    uso, reg, kw = _fixture(assinador)
    with pytest.raises(ValueError, match="Certificado fiscal"):
        I.identidade(uso, reg["xml_assinado"].encode(), certificado_der=b"outro", **kw)
    raiz = etree.fromstring(reg["xml_assinado"].encode())
    raiz.find(f".//{C.NFE}cProd").text = "ALTERADO"
    with pytest.raises(ValueError, match="Assinatura"):
        I.identidade(uso, etree.tostring(raiz), certificado_der=assinador.certificado_der, **kw)


def test_intencao_uma_por_uso_eventos_sem_autorizacao(make_env):
    # Só metadados de teste para exercitar constraints; sem alocar numeração
    # ou criar fiscal_emitido, e sem representar uma autorização verdadeira.
    with make_env("A") as env:
        ponto, produto, _, itens, ctx, plano, prova = _preparar_admissao(env)
        _estoque(env, ponto, produto)
        uso = _admitir(env, uuid4().hex, itens, ctx, plano, ponto, prova=prova)
        admin = _admin(env)
        admin.apply_db_context()
        emissao = clock.now()
        cnpj = env.conn.execute("SELECT cnpj FROM core_company WHERE id=%s", (env.company_id,)).fetchone()[0]
        chave = B.chave_acesso("RO", emissao, cnpj, 55, 1, 155, 1, 87654321)
        bruto = b"fixture de constraints, nao e documento fiscal"
        sha = hashlib.sha256(bruto).hexdigest()
        vals = (env.company_id, uso["id"], ponto, 2, cnpj, 1, 155, chave, emissao,
                "fixture", C._vinculo(uso), sha, "b" * 64, admin.user_id)
        sql = ("INSERT INTO estoque_brinde_intencao_emissao(company_id,uso_id,ponto_id,ambiente,emitente_cnpj,"
               "serie,numero,chave,emissao,pacote_xsd,snapshot_sha256,xml_sha256,certificado_sha256,autor_id) "
               "VALUES(" + ",".join(["%s"] * len(vals)) + ")")
        env.conn.execute(sql, vals)
        with pytest.raises(UniqueViolation), env.conn.transaction():
            env.conn.execute(sql, vals)
        evento = "INSERT INTO estoque_brinde_intencao_evento(company_id,uso_id,acao,autor_id) VALUES(%s,%s,%s,%s)"
        def evento_sql(acao):
            env.conn.execute(evento, (env.company_id, uso["id"], acao, admin.user_id))
        with pytest.raises(CheckViolation), env.conn.transaction():
            evento_sql("retorno_desconhecido")
        with pytest.raises(CheckViolation), env.conn.transaction():
            evento_sql("envio_iniciado")
        inserir = ("INSERT INTO estoque_brinde_xml_preparado(company_id,uso_id,xml_sha256,xml_assinado,autor_id) "
                   "VALUES(%s,%s,%s,%s,%s)")
        with pytest.raises(CheckViolation), env.conn.transaction():
            env.conn.execute(inserir, (env.company_id, uso["id"], sha, b"outros bytes", admin.user_id))
        env.conn.execute(inserir, (env.company_id, uso["id"], sha, bruto, admin.user_id))
        evento_sql("envio_iniciado")
        evento_sql("retorno_desconhecido")
        with pytest.raises(UniqueViolation), env.conn.transaction():
            evento_sql("envio_iniciado")
        with pytest.raises(CheckViolation), env.conn.transaction():
            evento_sql("autorizada")
        # RLS sem política UPDATE/DELETE: linhas são imutáveis mesmo para admin.
        env.conn.execute("UPDATE estoque_brinde_intencao_emissao SET xml_sha256=%s WHERE uso_id=%s",
                         ("c" * 64, uso["id"]))
        assert env.conn.execute("SELECT xml_sha256 FROM estoque_brinde_intencao_emissao WHERE uso_id=%s",
                                (uso["id"],)).fetchone()[0] == sha
        env.conn.execute("DELETE FROM estoque_brinde_intencao_evento WHERE uso_id=%s", (uso["id"],))
        assert env.conn.execute("SELECT count(*) FROM estoque_brinde_intencao_evento WHERE uso_id=%s",
                                (uso["id"],)).fetchone()[0] == 2
        assert env.conn.execute("SELECT estado FROM catalogo_promocao_uso WHERE id=%s",
                                (uso["id"],)).fetchone()[0] == "reservado"
        assert env.conn.execute("SELECT count(*) FROM estoque_promocao_brinde WHERE uso_id=%s",
                                (uso["id"],)).fetchone()[0] == 1


def test_persistencia_privada_sem_comunicacao_e_retry_exato(make_env, monkeypatch, assinador):
    from mooduo.addons.mooduo_dfe import servico as DFE
    from mooduo.addons.mooduo_entrada import promocoes_brinde_nfe as N
    from mooduo.addons.mooduo_entrada import promocoes_brinde_montagem as M
    from mooduo.addons.mooduo_entrada import promocoes_brinde_assinatura as A
    from mooduo.addons.mooduo_entrada import promocoes_brinde_captura as CP
    from mooduo.addons.mooduo_entrada import promocoes_brinde_execucao as EX
    from mooduo.addons.mooduo_entrada import promocoes_brinde_atestado as AT
    from mooduo.addons.mooduo_entrada import promocoes_brinde_worker as W
    from mooduo.addons.mooduo_entrada import promocoes_brinde_conciliar_atestado as V
    from mooduo.addons.mooduo_entrada import promocoes_brinde_adocao as AD
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.serialization import pkcs12
    from mooduo.addons.mooduo_dfe.sefaz.certificado import Certificado
    from mooduo.addons.mooduo_entrada import promocoes_brindes as P
    from mooduo.addons.mooduo_catalogo import promocoes_uso as U
    from mooduo.addons.mooduo_core.documentos import so_digitos
    from mooduo.addons.mooduo_entrada import promocoes_brinde_tentativa as T
    from mooduo.addons.mooduo_entrada import promocoes_brinde_numero as Q
    from mooduo.addons.mooduo_fiscal_br import faturamento as FT, servico as S
    from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroFiscal
    from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import assinatura, matriz

    with make_env("A") as env:
        ponto, produto, _, itens, ctx, plano, prova = _preparar_admissao(env)
        _estoque(env, ponto, produto)
        env.conn.execute("UPDATE core_company SET inscricao_estadual='00000000000000',"
                         "logradouro='Rua Teste',numero='1',bairro='Teste',cep='76800000',"
                         "fiscal_emite_nfe=true WHERE id=%s", (env.company_id,))
        doc, _ = prova
        ref = uuid4().hex
        uso = _admitir(env, ref, itens, ctx, plano, ponto, prova=prova)
        admin = _admin(env)
        admin.apply_db_context()
        # Apenas certificado efêmero e identidade do emitente da fixture.
        # Nenhuma chave privada real, SOAP, alocação de série ou protocolo.
        emit = N._emitente(admin)
        cert = SimpleNamespace(cnpj=emit.cnpj, certificado_x509=x509.load_der_x509_certificate(assinador.certificado_der),
                               chave_privada=assinador._chave)
        # Contexto TLS criado pelo mesmo carregador A1, exclusivamente com
        # certificado efêmero local. Não há conexão ou handshake.
        pfx = pkcs12.serialize_key_and_certificates(b"fixture", cert.chave_privada, cert.certificado_x509,
                                                  None, serialization.BestAvailableEncryption(b"fixture-pass"))
        cert.contexto_ssl = Certificado("", "fixture-pass", bruto=pfx).contexto_ssl
        monkeypatch.setattr(DFE, "carregar_certificado", lambda e: cert)
        monkeypatch.setattr(S, "ambiente_configurado", lambda e: 2)
        # Usa a sequência verdadeira do banco DESCARTÁVEL da suíte. O
        # operador ordinário vê o número ocupado sem poder reservá-lo.
        proximo = FT.proximo_numero(admin, "nfe", 1)
        reservado = Q.reservar_numero(admin, ctx.canal, ref, documento=doc)
        assert reservado["numero"] == proximo and not reservado["permite_consumir"]
        assert Q.reservar_numero(admin, ctx.canal, ref, documento=doc) == reservado
        assert FT.proximo_numero(admin, "nfe", 1) == proximo + 1
        with pytest.raises(CheckViolation, match="reservado"):
            with env.conn.transaction():
                env.conn.execute("INSERT INTO fiscal_emitido(id,company_id,documento,chave,ambiente,serie,numero) "
                                 "VALUES(%s,%s,'nfe',%s,1,1,%s)",
                                 (uuid4(), env.company_id, uuid4().hex, proximo))
        with pytest.raises(ErroFiscal, match="reservado"):
            S.exigir_numero_inutilizavel(admin, "nfe", 1, proximo)
        assert env.conn.execute("DELETE FROM fiscal_brinde_numero WHERE company_id=%s AND uso_id=%s",
                                (env.company_id, uso["id"])).rowcount == 0
        env.apply_db_context()
        assert FT.proximo_numero(env, "nfe", 1) == proximo + 1
        with pytest.raises(AccessError):
            Q.reservar_numero(env, ctx.canal, ref, documento=doc)
        admin.apply_db_context()
        raiz, chave = M.preparar_xml(admin, ctx.canal, ref, documento=doc)
        raiz2, chave2 = M.preparar_xml(admin, ctx.canal, ref, documento=doc)
        assert chave == chave2 and etree.tostring(raiz) == etree.tostring(raiz2)
        assert env.conn.execute("DELETE FROM fiscal_brinde_semente WHERE uso_id=%s", (uso["id"],)).rowcount == 0
        inf = C._um(raiz, "infNFe")
        ide = C._um(inf, "ide")
        from datetime import datetime
        emissao = datetime.fromisoformat(C._texto(ide, "dhEmi"))
        assert int(C._texto(ide,"nNF")) == proximo
        assert C._texto(C._um(inf,"infAdic"),"infCpl") == C._informacao(uso)
        assinatura.assinar(raiz, id_referencia="NFe" + chave, assinador=assinador,
                           algoritmo=matriz.pacote_vigente("nfe", emissao).algoritmo_assinatura)
        bruto = etree.tostring(raiz, encoding="UTF-8", xml_declaration=True)
        def guardar(xml):
            return I.persistir_preparacao(admin, ctx.canal, ref, documento=doc, xml_assinado=xml)
        antes = env.conn.execute("SELECT count(*) FROM fiscal_emitido").fetchone()[0]
        # Mesmo cenário e número, porém uma chave diferente, assinada
        # pelo mesmo certificado sintético, não substitui a montagem.
        alternativa, _ = M.preparar_xml(admin, ctx.canal, ref, documento=doc)
        alt_inf = C._um(alternativa, "infNFe")
        alt_ide = C._um(alt_inf, "ide")
        cnf = 87654321 if C._texto(alt_ide, "cNF") != "87654321" else 87654322
        alt_chave = B.chave_acesso(emit.endereco.uf, emissao, emit.cnpj, 55, 1, proximo, 1, cnf)
        alt_inf.set("Id", "NFe" + alt_chave)
        C._um(alt_ide, "cNF").text = str(cnf)
        C._um(alt_ide, "cDV").text = alt_chave[-1]
        assinatura.assinar(alternativa, id_referencia="NFe" + alt_chave, assinador=assinador,
                           algoritmo=matriz.pacote_vigente("nfe", emissao).algoritmo_assinatura)
        with pytest.raises(ValueError, match="montagem fiscal congelada"):
            guardar(etree.tostring(alternativa, encoding="UTF-8", xml_declaration=True))
        # A entrada real privada prepara a montagem e assina com a chave
        # efêmera da fixture; o wrapper externo não aceita um savepoint.
        with pytest.raises(RuntimeError, match="conexão independente"):
            A.preparar_assinado(env.conn, empresa=env.company_id, autor=admin.user_id,
                                 canal=ctx.canal, referencia=ref)
        def falha(*a, **kw):
            raise ValueError("falha sintetica de assinatura")
        with monkeypatch.context() as m:
            m.setattr(A, "_assinar_montagem", falha)
            with pytest.raises(ValueError, match="falha sintetica"):
                A._preparar_assinado(admin, ctx.canal, ref)
        assert not env.conn.execute("SELECT 1 FROM estoque_brinde_intencao_emissao WHERE uso_id=%s",
                                    (uso["id"],)).fetchone()
        preparado = A._preparar_assinado(admin, ctx.canal, ref)
        assert preparado == {"uso_id": str(uso["id"]), "ambiente": 2,
                             "xml_sha256": hashlib.sha256(bruto).hexdigest(),
                             "estado": "xml_preparado", "permite_consumir": False}
        with monkeypatch.context() as m:
            m.setattr(A, "_assinar_montagem", falha)
            assert A._preparar_assinado(admin, ctx.canal, ref) == preparado
        dados = guardar(bruto)
        assert dados["chave"] == chave and dados["xml_sha256"] == hashlib.sha256(bruto).hexdigest()
        assert guardar(bruto) == dados
        assert env.conn.execute("SELECT xml_assinado FROM estoque_brinde_xml_preparado WHERE uso_id=%s",
                                (uso["id"],)).fetchone()[0] == bruto
        with pytest.raises(ValueError, match="outra intenção"):
            guardar(bruto + b"\n")
        monkeypatch.setattr(S, "ambiente_configurado", lambda e: 1)
        with pytest.raises(ValueError, match="somente em homologação"):
            guardar(bruto)
        monkeypatch.setattr(S, "ambiente_configurado", lambda e: 2)
        cert.cnpj = ""
        with pytest.raises(ValueError, match="CNPJ compatível"):
            guardar(bruto)
        assert env.conn.execute("SELECT count(*) FROM fiscal_emitido").fetchone()[0] == antes
        assert env.conn.execute("SELECT count(*) FROM estoque_brinde_intencao_evento WHERE uso_id=%s",
                                (uso["id"],)).fetchone()[0] == 0
        # Exercita o núcleo transacional com rollback no banco de testes.
        # O wrapper durável recusa este savepoint: nunca retorna claim de rede
        # antes do COMMIT de topo. Não chama o autorizador.
        cert.cnpj = emit.cnpj
        with pytest.raises(RuntimeError, match="conexão independente"):
            T.preparar_claim(env.conn, empresa=env.company_id, autor=admin.user_id,
                             canal=ctx.canal, referencia=ref, operacao="autorizacao")
        with pytest.raises(ValueError, match="resultado desconhecido"):
            T._preparar_claim(admin, ctx.canal, ref, operacao="consulta")
        claim = T._preparar_claim(admin, ctx.canal, ref, operacao="autorizacao")
        assert claim["estado"] == "intencao_registrada" and claim["permite_consumir"] is False
        assert claim["xml_sha256"] == dados["xml_sha256"]
        # Somente metadados e bytes de fixture, na tabela de laboratório,
        # sem simular autorização fiscal nem gravar fiscal_emitido.
        corpo = b"HTTP 503 SINTETICO"
        uso_atual = U._buscar(admin, env.company_id, ctx.canal, ref)
        tentativa = U._rows(admin, "SELECT * FROM estoque_brinde_tentativa WHERE id=%s",
                            (claim["tentativa_id"],))[0]
        destino, r = P._dados_destino_fiscal(admin, doc)
        end = B.Endereco(r["logradouro"], r["numero"], r["bairro"], r["municipio_ibge"],
                         r["cidade"], r["estado"], so_digitos(r["cep"]))
        dest = B.Destinatario(r["cpf_cnpj"], r["nome"], end, ind_ie=destino["ind_ie"],
                             ie=so_digitos(r["inscricao_estadual"]) if destino["ind_ie"] == 1 else "")
        agora = clock.now().astimezone(clock.fuso(admin))
        captura = CP.capturar_sintetico(uso_atual, bruto, dados, tentativa, fixture=CP.FixtureResposta(503, corpo),
                                       recebido_em=agora, certificado_der=assinador.certificado_der, ambiente=2,
                                       emitente=emit, destinatario=dest, destino=destino, agora=agora)
        # A cerca é testada num savepoint descartável, nunca envia rede.
        with pytest.raises(RuntimeError, match="conexão independente"):
            EX.reservar_execucao(env.conn, empresa=env.company_id, autor=admin.user_id,
                                 canal=ctx.canal, referencia=ref, tentativa_id=claim["tentativa_id"])
        with pytest.raises(ValueError, match="não pertence"):
            EX._reservar_execucao(admin, ctx.canal, ref, tentativa_id=uuid4())
        with pytest.raises(RuntimeError, match="rollback do laboratório"), env.conn.transaction():
            preparado, envelope, url, acao, tls = W._preparar(admin, ctx.canal, ref, claim["tentativa_id"])
            exe = {"execucao_id": str(preparado["id"])}
            assert hashlib.sha256(envelope).hexdigest() == claim["requisicao_sha256"]
            assert hashlib.sha256(url.encode()).hexdigest() == claim["destino_sha256"]
            assert acao and preparado["certificado_sha256"] == dados["certificado_sha256"]
            W._conferir_tls(tls)
            with pytest.raises(ValueError, match="já comprometida"):
                EX._reservar_execucao(admin, ctx.canal, ref, tentativa_id=claim["tentativa_id"])
            with pytest.raises(CheckViolation, match="Laboratório incompatível"), env.conn.transaction():
                CP.guardar_captura_sintetica(admin, captura)
            assert env.conn.execute("UPDATE estoque_brinde_execucao SET id=%s WHERE id=%s",
                                    (uuid4(), exe["execucao_id"])).rowcount == 0
            # Candidato persistido não é confiável só por estar na tabela.
            # A chave efêmera pertence exclusivamente a este laboratório.
            x = U._rows(admin, "SELECT * FROM estoque_brinde_execucao WHERE id=%s", (exe["execucao_id"],))[0]
            key = Ed25519PrivateKey.generate()
            public = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
            monkeypatch.setenv(AT._ENV_CHAVE, public.hex())
            rec = {k: x[k] for k in (*AT._IDS[1:], *AT._HASHES, "operacao")}
            rec.update(execucao_id=x["id"], execucao_criada_em=x["criado_em"], recebido_em=clock.now(),
                       origem="worker_mtls_v1", chave_atestado_sha256=hashlib.sha256(public).hexdigest(),
                       status_http=503, estado_transporte="resposta", resposta=corpo,
                       resposta_sha256=hashlib.sha256(corpo).hexdigest(), autor_id=admin.user_id)
            rec["assinatura"] = key.sign(AT._payload(rec))
            campos = tuple(rec)
            query = ("INSERT INTO estoque_brinde_retorno_atestado(" + ",".join(campos) + ") VALUES(" +
                     ",".join(["%s"]*len(campos)) + ")")
            with pytest.raises(CheckViolation, match="diverge da execução"), env.conn.transaction():
                errado = {**rec, "destino_sha256": "0"*64}
                env.conn.execute(query, tuple(errado.values()))
            with pytest.raises(RuntimeError, match="descartar candidato"), env.conn.transaction():
                falso = {**rec, "assinatura": b"x"*64}
                env.conn.execute(query, tuple(falso.values()))
                gravado = U._rows(admin, "SELECT * FROM estoque_brinde_retorno_atestado WHERE execucao_id=%s",
                                   (x["id"],))[0]
                with pytest.raises(ValueError, match="Assinatura"):
                    AT.verificar_atestado(x, gravado, agora=clock.now())
                raise RuntimeError("descartar candidato")
            persistido = W._guardar(admin, rec)
            assert persistido["atestado_worker_verificado"] and not persistido["permite_consumir"]
            gravado = U._rows(admin, "SELECT * FROM estoque_brinde_retorno_atestado WHERE execucao_id=%s",
                               (x["id"],))[0]
            atestado = AT.verificar_atestado(x, gravado, agora=clock.now())
            assert atestado["atestado_worker_verificado"] and not atestado["permite_consumir"]
            conciliado = V._conciliar(admin, ctx.canal, ref)
            assert conciliado["estado"] == "aguardando_capturas"
            assert conciliado["capturas"]["autorizacao"]["estado"] == "retorno_desconhecido"
            assert not conciliado["permite_consumir"]
            with pytest.raises(RuntimeError, match="conexão independente"):
                V.conciliar(env.conn, empresa=env.company_id, autor=admin.user_id,
                            canal=ctx.canal, referencia=ref)

            with pytest.raises(UniqueViolation), env.conn.transaction():
                env.conn.execute(query, tuple(rec.values()))
            assert env.conn.execute("UPDATE estoque_brinde_retorno_atestado SET assinatura=%s "
                                    "WHERE execucao_id=%s", (b"x"*64, x["id"])).rowcount == 0
            env.apply_db_context()
            assert not env.conn.execute("SELECT resposta FROM estoque_brinde_retorno_atestado WHERE execucao_id=%s",
                                        (x["id"],)).fetchone()
            admin.apply_db_context()
            assert env.conn.execute("SELECT 1 FROM estoque_brinde_intencao_evento WHERE company_id=%s "
                                    "AND uso_id=%s AND acao='retorno_desconhecido'",
                                    (env.company_id, uso["id"])).fetchone()
            c = T._preparar_claim(admin, ctx.canal, ref, operacao="consulta")
            ex_consulta = EX._reservar_execucao(admin, ctx.canal, ref, tentativa_id=c["tentativa_id"])
            assert ex_consulta["operacao"] == "consulta" and ex_consulta["execucao_id"] != exe["execucao_id"]
            assert not ex_consulta["permite_consumir"]
            xc = U._rows(admin, "SELECT * FROM estoque_brinde_execucao WHERE id=%s",
                         (ex_consulta["execucao_id"],))[0]
            rc = {k: xc[k] for k in (*AT._IDS[1:], *AT._HASHES, "operacao")}
            rc.update(execucao_id=xc["id"], execucao_criada_em=xc["criado_em"], recebido_em=clock.now(),
                      origem="worker_mtls_v1", chave_atestado_sha256=hashlib.sha256(public).hexdigest(),
                      status_http=503, estado_transporte="resposta", resposta=corpo,
                      resposta_sha256=hashlib.sha256(corpo).hexdigest())
            rc["assinatura"] = key.sign(AT._payload(rc))
            W._guardar(admin, rc)
            conciliado = V._conciliar(admin, ctx.canal, ref)
            assert conciliado["atestado_duplo_verificado"]
            assert conciliado["estado"] == "retornos_requerem_revisao"
            assert not conciliado["evidencia_autorizacao"] and not conciliado["permite_consumir"]
            with pytest.raises(ValueError, match="inconclusivo"):
                AD._preparar(admin, ctx.canal, ref)

            raise RuntimeError("rollback do laboratório")
        assert not env.conn.execute("SELECT id FROM estoque_brinde_execucao WHERE tentativa_id=%s",
                                    (claim["tentativa_id"],)).fetchone()
        # Segundo cenário no mesmo banco descartável: dois retornos SOAP
        # fictícios assinados apenas por chave efêmera, jamais transmitidos.
        with pytest.raises(RuntimeError, match="rollback adoção fictícia"), env.conn.transaction():
            from copy import deepcopy
            from mooduo.addons.mooduo_fiscal_br.emissor.nfe import transmitter as NF
            from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.transporte import NS_SOAP12

            xa, _, _, _, _ = W._preparar(admin, ctx.canal, ref, claim["tentativa_id"])
            dt = xa["criado_em"].astimezone(clock.fuso(admin)).replace(microsecond=0)
            prot = etree.Element(C.NFE+"protNFe", nsmap={None: NF.NS}, versao="4.00")
            ip = etree.SubElement(prot, C.NFE+"infProt")
            digest = C._xml(bruto, "NFe").findtext(f"{C.DS}Signature/{C.DS}SignedInfo/{C.DS}Reference/{C.DS}DigestValue")
            for k,v in (("tpAmb","2"),("verAplic","FIXTURE"),("chNFe",chave),("dhRecbto",dt.isoformat()),
                        ("nProt","111260000000001"),("digVal",digest),("cStat","100"),("xMotivo","SINTETICO SEM VALOR FISCAL")):
                etree.SubElement(ip,C.NFE+k).text=v

            def resposta(x):
                op = x["operacao"]
                soap = "{"+NS_SOAP12+"}"
                raiz = etree.Element(soap+"Envelope")
                wrap = etree.SubElement(etree.SubElement(raiz,soap+"Body"),"{"+NF.WSDL+NF.SERVICOS[op]+"}nfeResultMsg")
                ret = etree.SubElement(wrap,C.NFE+("retEnviNFe" if op=="autorizacao" else "retConsSitNFe"),
                                       nsmap={None:NF.NS},versao="4.00")
                for k,v in (("tpAmb","2"),("verAplic","FIXTURE"),("cStat","104" if op=="autorizacao" else "100"),
                            ("xMotivo","SINTETICO SEM VALOR FISCAL"),("cUF",chave[:2]),("dhRecbto",dt.isoformat())):
                    etree.SubElement(ret,C.NFE+k).text=v
                if op=="consulta":
                    etree.SubElement(ret,C.NFE+"chNFe").text=chave
                ret.append(deepcopy(prot))
                body = etree.tostring(raiz)
                a = {k:x[k] for k in (*AT._IDS[1:],*AT._HASHES,"operacao")}
                a.update(execucao_id=x["id"],execucao_criada_em=x["criado_em"],recebido_em=clock.now(),
                         origem="worker_mtls_v1",chave_atestado_sha256=hashlib.sha256(public).hexdigest(),
                         status_http=200,estado_transporte="resposta",resposta=body,
                         resposta_sha256=hashlib.sha256(body).hexdigest())
                a["assinatura"]=key.sign(AT._payload(a))
                W._guardar(admin,a)
            resposta(xa)
            cc = T._preparar_claim(admin,ctx.canal,ref,operacao="consulta")
            xc, _, _, _, _ = W._preparar(admin,ctx.canal,ref,cc["tentativa_id"])
            resposta(xc)
            dados = AD._montar_candidato(*V._ler_contexto(admin,ctx.canal,ref))
            campos = tuple(dados)
            sql = ("INSERT INTO estoque_brinde_adocao_preparada("+",".join(campos)+",autor_id) VALUES("+
                   ",".join(["%s"]*(len(campos)+1))+")")
            with pytest.raises(CheckViolation,match="sem par"), env.conn.transaction():
                falso={**dados,"resposta_consulta_sha256":"f"*64}
                env.conn.execute(sql,(*falso.values(),admin.user_id))
            res = AD._preparar(admin,ctx.canal,ref)
            assert res == AD._preparar(admin,ctx.canal,ref)
            assert res["estado"]=="adocao_preparada_nao_aplicada" and not res["permite_consumir"]
            assert env.conn.execute("SELECT proc_sha256 FROM estoque_brinde_adocao_preparada WHERE uso_id=%s",
                                    (uso["id"],)).fetchone()[0]==res["proc_sha256"]
            assert env.conn.execute("UPDATE estoque_brinde_adocao_preparada SET cstat=150 WHERE uso_id=%s",
                                    (uso["id"],)).rowcount==0
            env.apply_db_context()
            assert not env.conn.execute("SELECT 1 FROM estoque_brinde_adocao_preparada WHERE uso_id=%s",
                                        (uso["id"],)).fetchone()
            admin.apply_db_context()
            assert env.conn.execute("SELECT count(*) FROM fiscal_emitido").fetchone()[0]==antes
            with pytest.raises(CheckViolation, match="indisponível"), env.conn.transaction():
                env.conn.execute("INSERT INTO fiscal_emitido(id,company_id,documento,chave,ambiente,serie,numero,origem_modelo,origem_id) "
                                 "VALUES(%s,%s,'nfe',%s,2,1,%s,%s,%s)",
                                 (uuid4(),env.company_id,chave,proximo,C._ORIGEM,uso["id"]))
            raise RuntimeError("rollback adoção fictícia")
        assert not env.conn.execute("SELECT 1 FROM estoque_brinde_adocao_preparada WHERE uso_id=%s",
                                    (uso["id"],)).fetchone()
        resultado = CP.guardar_captura_sintetica(admin, captura)
        with pytest.raises(ValueError, match="laboratório"):
            EX._reservar_execucao(admin, ctx.canal, ref, tentativa_id=claim["tentativa_id"])
        assert not resultado["evidencia_autenticada"] and not resultado["permite_consumir"]
        assert env.conn.execute("SELECT resposta FROM estoque_brinde_captura_sintetica WHERE tentativa_id=%s",
                                (claim["tentativa_id"],)).fetchone()[0] == corpo
        with pytest.raises(UniqueViolation), env.conn.transaction():
            CP.guardar_captura_sintetica(admin, captura)
        assert env.conn.execute("UPDATE estoque_brinde_captura_sintetica SET evidencia_autenticada=true "
                                "WHERE tentativa_id=%s", (claim["tentativa_id"],)).rowcount == 0
        with pytest.raises(ValueError, match="já iniciado"):
            T._preparar_claim(admin, ctx.canal, ref, operacao="autorizacao")
        # Simula a marca de incerteza, jamais um retorno externo.
        env.conn.execute("INSERT INTO estoque_brinde_intencao_evento(company_id,uso_id,acao,autor_id) "
                         "VALUES(%s,%s,'retorno_desconhecido',%s)", (env.company_id, uso["id"], admin.user_id))
        consulta = T._preparar_claim(admin, ctx.canal, ref, operacao="consulta")
        assert consulta["xml_sha256"] == claim["xml_sha256"]
        assert consulta["requisicao_sha256"] != claim["requisicao_sha256"]
        assert consulta["permite_consumir"] is False
        with pytest.raises(ValueError, match="laboratório"):
            EX._reservar_execucao(admin, ctx.canal, ref, tentativa_id=consulta["tentativa_id"])
        with pytest.raises(ValueError, match="já preparada"):
            T._preparar_claim(admin, ctx.canal, ref, operacao="consulta")
        assert env.conn.execute("SELECT count(*) FROM estoque_brinde_tentativa WHERE uso_id=%s",
                                (uso["id"],)).fetchone()[0] == 2
        assert env.conn.execute("SELECT estado FROM catalogo_promocao_uso WHERE id=%s",
                                (uso["id"],)).fetchone()[0] == "reservado"
        assert env.conn.execute("SELECT count(*) FROM fiscal_emitido").fetchone()[0] == antes
        env.apply_db_context()
        assert not env.conn.execute("SELECT id FROM estoque_brinde_tentativa WHERE uso_id=%s",
                                    (uso["id"],)).fetchone()
        assert not env.conn.execute("SELECT resposta FROM estoque_brinde_captura_sintetica WHERE uso_id=%s",
                                    (uso["id"],)).fetchone()
        assert not env.conn.execute("SELECT chave FROM fiscal_brinde_semente WHERE uso_id=%s",
                                    (uso["id"],)).fetchone()
        assert not env.conn.execute("SELECT xml_assinado FROM estoque_brinde_xml_preparado WHERE uso_id=%s",
                                    (uso["id"],)).fetchone()
        with pytest.raises(AccessError):
            I.persistir_preparacao(env, ctx.canal, ref, documento=doc, xml_assinado=bruto)
