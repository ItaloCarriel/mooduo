"""Controle durável de consultas CBS; laboratório apenas, sem rotas/cron.

Usa conexão PostgreSQL própria (autocommit, transação por operação) para que
uma intenção seja realmente confirmada ANTES de chamar a Receita. A camada
web futura não pode emprestar a conexão da transação HTTP.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
from contextlib import contextmanager
from datetime import timedelta
from uuid import UUID, uuid4

import httpx
from cryptography.fernet import Fernet, InvalidToken
from psycopg import errors
from psycopg.pq import TransactionStatus

from mooduo.integrations.apuracao_cbs import (
    ClienteApuracaoCBS, ConsultaCBS, CredencialCBS, EscopoCBS, FalhaCBS,
    SituacaoCBS, TipoConsultaCBS,
)

_ABERTAS = ("incerta", "pendente", "processando", "concluida")
_SITUACOES = {
    SituacaoCBS.PENDENTE: "pendente",
    SituacaoCBS.EM_PROCESSAMENTO: "processando",
    SituacaoCBS.CONCLUIDA: "concluida",
    SituacaoCBS.ERRO: "erro",
    SituacaoCBS.EXPIRADA: "expirada",
}
_RECUSAS = {400: "REQUISICAO_INVALIDA", 401: "NAO_AUTORIZADO",
            403: "NAO_AUTORIZADO", 429: "COTA_ESGOTADA"}


class CodecCBS:
    """Cifra autenticada no padrão Fernet nativo, chave derivada e vinculada ao escopo.

    A mestra é a MOODUO_SECRET_KEY do servidor, nunca argumento de uma rota pública.
    Não existe fallback de segredo ou texto em claro.
    """

    def __init__(self, mestra: str):
        if not isinstance(mestra, str) or len(mestra) < 32:
            raise FalhaCBS("CIFRA_INDISPONIVEL")
        self._mestra = mestra.encode("utf-8")

    def _fernet(self, escopo: EscopoCBS, uid: UUID, finalidade: str) -> Fernet:
        contexto = f"mooduo:rtc-cbs:v1:{finalidade}:{escopo.empresa_id}:{escopo.cnpj_base}:{escopo.ambiente}:{uid}"
        return Fernet(base64.urlsafe_b64encode(hmac.digest(self._mestra, contexto.encode(), hashlib.sha256)))

    def cifrar(self, escopo: EscopoCBS, uid: UUID, finalidade: str, original: bytes) -> bytes:
        return self._fernet(escopo, uid, finalidade).encrypt(original)

    def decifrar(self, escopo: EscopoCBS, uid: UUID, finalidade: str, segredo: bytes) -> bytes:
        try:
            return self._fernet(escopo, uid, finalidade).decrypt(bytes(segredo))
        except (InvalidToken, ValueError, TypeError):
            raise FalhaCBS("CIFRA_INDISPONIVEL") from None

    def fingerprint(self, finalidade: str, texto: str) -> str:
        # Deduplicação sem expor identificador da credencial nem tíquete.
        chave = hmac.digest(self._mestra, f"mooduo:rtc-cbs:indice:{finalidade}".encode(), hashlib.sha256)
        return hmac.digest(chave, texto.encode(), hashlib.sha256).hex()


class RepositorioCBS:
    """Controle persistente, restrito a usuário humano administrador da matriz.

    Factory de conexão dedicada e escopo são fornecidos pelo servidor após
    autorização da sessão. Nenhum dado da tela define a conexão ou ator.
    """

    def __init__(self, *, escopo: EscopoCBS, ator: UUID, intencao: UUID, conectar, codec: CodecCBS):
        if not isinstance(escopo, EscopoCBS) or not isinstance(ator, UUID) or not isinstance(intencao, UUID):
            raise FalhaCBS("ESCOPO_INVALIDO")
        self.escopo, self.ator, self.intencao = escopo, ator, intencao
        self._conectar, self._codec = conectar, codec
        self._ultima_credencial = None
        self._reserva_propria = False

    @contextmanager
    def _tx(self):
        if os.getenv("MOODUO_RTC_CBS_LAB") != "1":
            raise FalhaCBS("LAB_DESATIVADO")
        conn = self._conectar()
        # Não fechar nem commitar por engano uma conexão emprestada por uma
        # transação externa; factory deve fornecer conexão nova e própria.
        if conn.autocommit is not True or conn.info.transaction_status != TransactionStatus.IDLE:
            raise FalhaCBS("CONEXAO_NAO_DEDICADA")
        try:
            with conn.transaction():
                banco = conn.execute("SELECT current_database()").fetchone()[0]
                if not banco.startswith("mooduo_test"):
                    raise FalhaCBS("LAB_FORA_DO_BANCO")
                # Mesmo contexto SET LOCAL que o Environment nativo, reduzido à empresa ativa.
                conn.execute("""SELECT set_config('mooduo.allowed_company_ids', %s, true),
                                       set_config('mooduo.user_id', %s, true),
                                       set_config('mooduo.rtc_cbs_company', %s, true)""",
                             ("{" + str(self.escopo.empresa_id) + "}", str(self.ator), str(self.escopo.empresa_id)))
                autorizada = conn.execute("""
                    SELECT 1 FROM core_user u JOIN core_user_company uc ON uc.user_id=u.id
                    JOIN core_company c ON c.id=uc.company_id
                    WHERE u.id=%s AND c.id=%s AND c.cnpj_raiz=%s AND c.ativo AND c.parent_id IS NULL
                      AND u.is_admin AND u.ativo AND NOT u.portal AND mooduo_rtc_cbs_acesso(c.id)
                """, (self.ator, self.escopo.empresa_id, self.escopo.cnpj_base)).fetchone()
                if not autorizada:
                    raise FalhaCBS("ACESSO_NEGADO")
                yield conn
        finally:
            conn.close()

    def _exigir_escopo(self, escopo):
        if escopo != self.escopo:
            raise FalhaCBS("ESCOPO_INVALIDO")

    def _auditar(self, conn, alvo, acao):
        conn.execute("INSERT INTO rtc_cbs_auditoria (company_id,alvo_id,ator_id,acao) VALUES (%s,%s,%s,%s)",
                     (self.escopo.empresa_id, alvo, self.ator, acao))

    def _ativa(self, conn, *, bloquear=False):
        row = conn.execute("""
            SELECT id, segredo_enc, versao FROM rtc_cbs_credencial
            WHERE company_id=%s AND cnpj_base=%s AND ambiente=%s AND ativa
        """ + (" FOR UPDATE" if bloquear else ""),
            (self.escopo.empresa_id, self.escopo.cnpj_base, self.escopo.ambiente.value)).fetchone()
        if not row:
            raise FalhaCBS("CREDENCIAL_NAO_CONFIGURADA")
        return row

    def definir_credencial(self, *, ni_consumidor: str, client_id: str, client_secret: str) -> UUID:
        # valida sem mostrar dados ao usuário
        identificador = uuid4()
        prova = CredencialCBS(self.escopo, identificador, ni_consumidor, client_id, client_secret)
        fpr = self._codec.fingerprint("client-id", prova.client_id)
        blob = json.dumps({"ni": prova.ni_consumidor, "id": prova.client_id, "secret": prova.client_secret},
                          ensure_ascii=True, separators=(",", ":")).encode()
        try:
            with self._tx() as conn:
                # Serializa alterações das credenciais da mesma empresa entre ambientes.
                conn.execute("SELECT id FROM core_company WHERE id=%s FOR UPDATE",
                             (self.escopo.empresa_id,)).fetchone()
                row = conn.execute("""
                    SELECT id, segredo_enc FROM rtc_cbs_credencial WHERE company_id=%s AND cnpj_base=%s
                      AND ambiente=%s AND client_fingerprint=%s FOR UPDATE
                """, (self.escopo.empresa_id, self.escopo.cnpj_base, self.escopo.ambiente.value, fpr)).fetchone()
                # Exige chave-mestra antiga utilizável antes de trocar identificadores.
                anteriores = conn.execute("""
                    SELECT id, segredo_enc FROM rtc_cbs_credencial WHERE company_id=%s AND ambiente=%s
                      AND ativa FOR UPDATE
                """, (self.escopo.empresa_id, self.escopo.ambiente.value)).fetchall()
                for anterior, segredo in anteriores:
                    self._codec.decifrar(self.escopo, anterior, "credencial", segredo)
                    if not row or anterior != row[0]:
                        conn.execute("""UPDATE rtc_cbs_credencial SET ativa=false, segredo_enc=NULL,
                                          versao=versao+1, atualizado_em=clock_timestamp() WHERE id=%s""", (anterior,))
                        self._auditar(conn, anterior, "credencial_revogada")
                uid = row[0] if row else identificador
                segredo = self._codec.cifrar(self.escopo, uid, "credencial", blob)
                if row:
                    # Mesmo Client ID preserva ID e cota ao renovar segredo.
                    conn.execute("""UPDATE rtc_cbs_credencial SET ativa=true, segredo_enc=%s,
                                      versao=versao+1, atualizado_em=clock_timestamp() WHERE id=%s""", (segredo, uid))
                else:
                    conn.execute("""
                        INSERT INTO rtc_cbs_credencial
                            (id,company_id,cnpj_base,ambiente,client_fingerprint,segredo_enc,ativa,cadastrado_por)
                        VALUES (%s,%s,%s,%s,%s,%s,true,%s)
                    """, (uid, self.escopo.empresa_id, self.escopo.cnpj_base, self.escopo.ambiente.value,
                          fpr, segredo, self.ator))
                self._auditar(conn, uid, "credencial_alterada" if row else "credencial_cadastrada")
                return uid
        except errors.UniqueViolation:
            # Deduplicação global conservadora: não reutilizar Client ID em outro
            # ambiente/CNPJ sem validar a política de cota e representação da RFB.
            raise FalhaCBS("CREDENCIAL_JA_VINCULADA") from None

    def revogar_credencial(self):
        with self._tx() as conn:
            uid, _enc, _versao = self._ativa(conn, bloquear=True)
            conn.execute("""UPDATE rtc_cbs_credencial SET ativa=false, segredo_enc=NULL,
                              versao=versao+1, atualizado_em=clock_timestamp() WHERE id=%s""", (uid,))
            self._auditar(conn, uid, "credencial_revogada")

    def status_credencial(self) -> bool:
        """Único status para futura tela: definido ou não; não devolve valor nem cifra."""
        with self._tx() as conn:
            try:
                self._ativa(conn)
                return True
            except FalhaCBS as exc:
                if exc.codigo != "CREDENCIAL_NAO_CONFIGURADA":
                    raise
                return False

    def resolver(self, escopo: EscopoCBS) -> CredencialCBS:
        self._exigir_escopo(escopo)
        with self._tx() as conn:
            uid, enc, versao = self._ativa(conn)
            try:
                dados = json.loads(self._codec.decifrar(escopo, uid, "credencial", enc))
                cred = CredencialCBS(escopo, uid, dados["ni"], dados["id"], dados["secret"])
            except (KeyError, TypeError, ValueError, UnicodeError):
                raise FalhaCBS("CIFRA_INDISPONIVEL") from None
            self._ultima_credencial = (uid, versao)
            return cred

    def reservar(self, escopo, credencial_id, tipo, agora):
        self._exigir_escopo(escopo)
        if not isinstance(tipo, TipoConsultaCBS):
            raise FalhaCBS("TIPO_CONSULTA_INVALIDO")
        self._reserva_propria = False
        try:
            with self._tx() as conn:
                uid, _, versao = self._ativa(conn, bloquear=True)
                if uid != credencial_id or (uid, versao) != self._ultima_credencial:
                    raise FalhaCBS("CREDENCIAL_ALTERADA")
                # Relógio do banco, não hora fornecida pelo chamador. A documentação
                # diz meia-noite; janela conservadora adicional de 24h evita
                # exceder 4 mesmo se a zona oficial de reinício diferir de Brasília.
                momento, dia = conn.execute("""SELECT clock_timestamp(),
                    (clock_timestamp() AT TIME ZONE 'America/Sao_Paulo')::date""").fetchone()
                if conn.execute("SELECT 1 FROM rtc_cbs_consulta WHERE id=%s", (self.intencao,)).fetchone():
                    raise FalhaCBS("CONSULTA_JA_RESERVADA")
                if conn.execute("""
                    SELECT 1 FROM rtc_cbs_consulta WHERE company_id=%s AND ambiente=%s AND tipo=%s
                       AND estado=ANY(%s)
                """, (escopo.empresa_id, escopo.ambiente.value, tipo.value, list(_ABERTAS))).fetchone():
                    raise FalhaCBS("CONSULTA_ANTERIOR_NAO_RESOLVIDA")
                qtd = conn.execute("""
                    SELECT count(*) FROM rtc_cbs_consulta WHERE credencial_id=%s AND tipo=%s
                      AND (dia_cota=%s OR reservada_em>=%s)
                """, (uid, tipo.value, dia, momento - timedelta(hours=24))).fetchone()[0]
                if qtd >= 4:
                    raise FalhaCBS("COTA_LOCAL_ESGOTADA")
                conn.execute("""
                    INSERT INTO rtc_cbs_consulta
                      (id,company_id,cnpj_base,ambiente,credencial_id,tipo,dia_cota,reservada_em,solicitada_por)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """, (self.intencao, escopo.empresa_id, escopo.cnpj_base, escopo.ambiente.value,
                      credencial_id, tipo.value, dia, momento, self.ator))
                self._auditar(conn, self.intencao, "reservada")
            # Chega aqui somente DEPOIS do COMMIT da transação independente.
            self._reserva_propria = True
            return self.intencao
        except errors.UniqueViolation:
            raise FalhaCBS("CONSULTA_ANTERIOR_NAO_RESOLVIDA") from None

    def confirmar(self, consulta):
        self._exigir_escopo(consulta.escopo)
        if consulta.id != self.intencao or not self._reserva_propria:
            raise FalhaCBS("CONSULTA_FORA_DO_ESCOPO")
        try:
            with self._tx() as conn:
                row = conn.execute("""
                    UPDATE rtc_cbs_consulta SET estado='pendente', tiquete_enc=%s, tiquete_fingerprint=%s,
                       eta_segundos=%s, atualizado_em=clock_timestamp(),
                       proxima_consulta_em=clock_timestamp() + make_interval(secs => %s)
                    WHERE id=%s AND company_id=%s AND credencial_id=%s AND tipo=%s AND estado='incerta'
                      AND solicitada_por=%s RETURNING id
                """, (self._codec.cifrar(self.escopo, consulta.id, "tiquete", consulta.tiquete.encode()),
                      self._codec.fingerprint("tiquete", consulta.tiquete), consulta.eta_segundos,
                      min(max(consulta.eta_segundos, 30), 14400), consulta.id,
                      self.escopo.empresa_id, consulta.credencial_id, consulta.tipo.value, self.ator)).fetchone()
                if not row:
                    raise FalhaCBS("CONFIRMACAO_NAO_VINCULADA")
                self._auditar(conn, consulta.id, "confirmada")
        except errors.UniqueViolation:
            raise FalhaCBS("TIQUETE_JA_VINCULADO") from None

    def registrar_recusa(self, exc: FalhaCBS):
        # Só respostas determinísticas de abertura reconhecidas; timeout,
        # erro interno e malformação deixam a intenção incerta e bloqueada.
        if not self._reserva_propria or _RECUSAS.get(exc.status_http) != exc.codigo:
            return
        with self._tx() as conn:
            row = conn.execute("""UPDATE rtc_cbs_consulta SET estado='rejeitada', codigo_local=%s,
                                    atualizado_em=clock_timestamp()
                                  WHERE id=%s AND company_id=%s AND solicitada_por=%s AND estado='incerta'
                                  RETURNING id""",
                               (exc.codigo, self.intencao, self.escopo.empresa_id, self.ator)).fetchone()
            if row:
                self._auditar(conn, self.intencao, "rejeitada")

    def _consulta_row(self, conn, uid, *, bloquear=False):
        if not isinstance(uid, UUID):
            raise FalhaCBS("CONSULTA_INVALIDA")
        row = conn.execute("""
            SELECT credencial_id,tipo,tiquete_enc,reservada_em,eta_segundos,estado,
                   lease_id,lease_ate,proxima_consulta_em
              FROM rtc_cbs_consulta WHERE id=%s AND company_id=%s AND cnpj_base=%s AND ambiente=%s
        """ + (" FOR UPDATE" if bloquear else ""),
            (uid, self.escopo.empresa_id, self.escopo.cnpj_base, self.escopo.ambiente.value)).fetchone()
        if row is None:
            raise FalhaCBS("CONSULTA_FORA_DO_ESCOPO")
        return row

    def carregar(self, escopo, consulta_id):
        self._exigir_escopo(escopo)
        with self._tx() as conn:
            credencial, tipo, tiquete, momento, eta, *_ = self._consulta_row(conn, consulta_id)
            if not tiquete or self._ativa(conn)[0] != credencial:
                raise FalhaCBS("CONSULTA_NAO_DISPONIVEL")
            token = self._codec.decifrar(escopo, consulta_id, "tiquete", tiquete).decode("utf-8")
            return ConsultaCBS(consulta_id, escopo, credencial, TipoConsultaCBS(tipo), token, momento, eta)

    def estado(self, consulta_id):
        """Metadado seguro, sem tíquete, conteúdo ou CNPJ de terceiros."""
        with self._tx() as conn:
            return self._consulta_row(conn, consulta_id)[5]

    def adquirir(self, consulta_id, acao):
        if acao not in ("poll", "download"):
            raise FalhaCBS("OPERACAO_INVALIDA")
        with self._tx() as conn:
            cred = self._ativa(conn, bloquear=True)[0]
            row = self._consulta_row(conn, consulta_id, bloquear=True)
            agora = conn.execute("SELECT clock_timestamp()").fetchone()[0]
            if cred != row[0]:
                raise FalhaCBS("CONSULTA_NAO_DISPONIVEL")
            if row[6] and row[7] > agora:
                raise FalhaCBS("CONSULTA_EM_USO")
            if acao == "poll" and row[5] not in ("pendente", "processando"):
                raise FalhaCBS("POLL_NAO_DISPONIVEL")
            if acao == "download" and row[5] != "concluida":
                raise FalhaCBS("DOWNLOAD_NAO_DISPONIVEL")
            if row[8] > agora:
                raise FalhaCBS("AGUARDE_NOVA_CONSULTA")
            lease = uuid4()
            conn.execute("""UPDATE rtc_cbs_consulta SET lease_id=%s,lease_tipo=%s,
                              lease_ate=clock_timestamp()+interval '5 minutes', atualizado_em=clock_timestamp()
                            WHERE id=%s AND company_id=%s""",
                         (lease, acao, consulta_id, self.escopo.empresa_id))
            return lease

    def concluir_poll(self, uid, lease, situacao):
        novo = _SITUACOES.get(situacao)
        if novo is None:
            raise FalhaCBS("SITUACAO_RETORNO_INVALIDA")
        with self._tx() as conn:
            if not conn.execute("""
                UPDATE rtc_cbs_consulta SET estado=%s,lease_id=NULL,lease_tipo=NULL,lease_ate=NULL,
                  atualizado_em=clock_timestamp(),proxima_consulta_em=clock_timestamp()+make_interval(secs => %s)
                WHERE id=%s AND company_id=%s AND lease_id=%s AND lease_tipo='poll'
                  AND lease_ate>clock_timestamp()
                  AND (estado='pendente' OR (estado='processando' AND %s<>'pendente')) RETURNING id
            """, (novo, 0 if novo == "concluida" else 60, uid, self.escopo.empresa_id, lease, novo)).fetchone():
                raise FalhaCBS("LEASE_OU_SITUACAO_INVALIDA")
            self._auditar(conn, uid, "poll")

    def concluir_download(self, uid, lease, original):
        if not isinstance(original, bytes) or not 1 <= len(original) <= 128 * 1024 * 1024:
            raise FalhaCBS("LIMITE_RETORNO")
        with self._tx() as conn:
            if not conn.execute("""
                UPDATE rtc_cbs_consulta SET estado='baixada',arquivo_enc=%s,arquivo_sha256=%s,arquivo_bytes=%s,
                   lease_id=NULL,lease_tipo=NULL,lease_ate=NULL,atualizado_em=clock_timestamp()
                WHERE id=%s AND company_id=%s AND lease_id=%s AND lease_tipo='download'
                  AND lease_ate>clock_timestamp() AND estado='concluida' RETURNING id
            """, (self._codec.cifrar(self.escopo, uid, "arquivo", original),
                  hashlib.sha256(original).hexdigest(), len(original),
                  uid, self.escopo.empresa_id, lease)).fetchone():
                raise FalhaCBS("LEASE_OU_SITUACAO_INVALIDA")
            self._auditar(conn, uid, "download")

    def liberar_com_falha(self, uid, lease):
        with self._tx() as conn:
            if conn.execute("""
                UPDATE rtc_cbs_consulta SET lease_id=NULL,lease_tipo=NULL,lease_ate=NULL,
                  atualizado_em=clock_timestamp(),proxima_consulta_em=clock_timestamp()+interval '5 minutes'
                WHERE id=%s AND company_id=%s AND lease_id=%s AND lease_ate>clock_timestamp() RETURNING id
            """, (uid, self.escopo.empresa_id, lease)).fetchone():
                self._auditar(conn, uid, "falha_consulta")


class ServicoCBS:
    """Orquestra o protótipo de leitura; somente transporte mocked é admitido nesta fase."""

    def __init__(self, repositorio: RepositorioCBS, *, transport: httpx.MockTransport,
                 download_hosts: frozenset[str]):
        if not isinstance(transport, httpx.MockTransport):
            raise FalhaCBS("LAB_SEM_REDE_REAL")
        self.repo = repositorio
        self._cliente = ClienteApuracaoCBS(self.repo.escopo, self.repo.resolver, self.repo,
                                           transport=transport, download_hosts=download_hosts)

    def abrir(self, tipo):
        # Uma falha de autenticação desta chamada nunca resolve uma intenção
        # incerta de chamada anterior, mesmo reutilizando a instância do serviço.
        self.repo._reserva_propria = False
        try:
            return self._cliente.abrir(tipo).id
        except FalhaCBS as exc:
            self.repo.registrar_recusa(exc)
            raise
        finally:
            self.repo._reserva_propria = False

    def consultar(self, uid):
        lease = self.repo.adquirir(uid, "poll")
        try:
            situacao = self._cliente.situacao(uid)
            self.repo.concluir_poll(uid, lease, situacao)
            return situacao
        except Exception:
            self.repo.liberar_com_falha(uid, lease)
            raise

    def baixar(self, uid):
        lease = self.repo.adquirir(uid, "download")
        try:
            resultado = self._cliente.baixar_artefato(uid)
            self.repo.concluir_download(uid, lease, resultado.original)
            return uid  # sem expor payload sigiloso ao chamador
        except Exception:
            self.repo.liberar_com_falha(uid, lease)
            raise

