"""Registro de ponto (REP-P): marcação com foto e GPS, numerada (NSR) e encadeada por hash.

Regras da Portaria MTP 671/2021 que esta camada garante:
* a hora é a do servidor (``clock.now``), nunca a informada pelo aparelho;
* o registro não muda nem some depois de gravado (trigger ``ponto_marcacao_imutavel``);
* a numeração (NSR) é sequencial por empresa, sem buracos, e a cadeia de hash deixa qualquer troca à mostra.

Quem bate o ponto é sempre o próprio usuário: o cadastro de funcionário vem de ``core_user.parceiro_id``.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import uuid
from datetime import timezone
from decimal import Decimal, InvalidOperation

from mooduo import clock

TAMANHO_MAXIMO_FOTO = 2 * 1024 * 1024  # 2 MB, já depois de decodificar
ORIGENS = ("web", "mobile")
TIPOS = ("entrada", "saida")


class PontoErro(ValueError):
    """Mensagem que a tela mostra para a pessoa, sem detalhe técnico."""


def decodificar_foto(data_url: str) -> tuple[bytes, str]:
    """Aceita ``data:image/jpeg;base64,...`` (ou PNG) e confere o conteúdo pelo cabeçalho do arquivo."""
    if not isinstance(data_url, str) or not data_url.startswith("data:"):
        raise PontoErro("A foto é obrigatória para bater o ponto.")
    cabecalho, _, corpo = data_url.partition(",")
    mime = cabecalho[5:].split(";")[0].strip().lower()
    if mime not in ("image/jpeg", "image/png") or ";base64" not in cabecalho:
        raise PontoErro("A foto precisa ser JPEG ou PNG.")
    try:
        dados = base64.b64decode(corpo, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise PontoErro("A foto veio corrompida. Tire outra.") from exc
    if not dados or len(dados) > TAMANHO_MAXIMO_FOTO:
        raise PontoErro("A foto precisa ter até 2 MB.")
    magico_ok = dados.startswith(b"\xff\xd8\xff") if mime == "image/jpeg" else dados.startswith(b"\x89PNG\r\n\x1a\n")
    if not magico_ok:
        raise PontoErro("O arquivo enviado não é uma imagem JPEG ou PNG válida.")
    return dados, mime


def _coordenada(valor, minimo: float, maximo: float, nome: str, casas: int) -> Decimal:
    try:
        d = Decimal(str(valor))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise PontoErro(f"Localização sem {nome} válida. Ative o GPS e tente de novo.") from exc
    if not d.is_finite() or not (Decimal(str(minimo)) <= d <= Decimal(str(maximo))):
        raise PontoErro(f"Localização sem {nome} válida. Ative o GPS e tente de novo.")
    return d.quantize(Decimal(1).scaleb(-casas))


def _texto_campos(momento, nsr, parceiro_id, origem, lat, lon, precisao, foto_sha256, hash_anterior,
                  tipo=None, operacao_id=None) -> str:
    """Forma canônica do registro: o mesmo texto na gravação e na conferência."""
    campos = [
        str(nsr),
        momento.astimezone(timezone.utc).isoformat(timespec="microseconds"),
        str(parceiro_id),
        origem,
        f"{lat:.6f}",
        f"{lon:.6f}",
        "" if precisao is None else f"{precisao:.2f}",
        foto_sha256,
        hash_anterior,
    ]
    if tipo is not None or operacao_id is not None:
        campos.extend(("v2", tipo or "", str(operacao_id or "")))
    return "|".join(campos)


def _hash(texto: str) -> str:
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


def _funcionario_com_vinculo(env, user_id):
    hoje = clock.hoje(env)
    row = env.conn.execute(
        """SELECT p.id FROM core_user u
             JOIN core_parceiro p ON p.id = u.parceiro_id
             JOIN ponto_vinculo v ON v.parceiro_id = p.id AND v.company_id = %s AND v.ativo
              AND v.inicio <= %s AND (v.fim IS NULL OR v.fim >= %s)
            WHERE u.id = %s AND u.ativo AND p.ativo AND p.eh_funcionario
            LIMIT 1""",
        (env.company_id, hoje, hoje, user_id),
    ).fetchone()
    if row is None:
        raise PontoErro("Seu usuário não está ligado a um funcionário com jornada nesta empresa. "
                        "Peça ao RH para cadastrar o vínculo.")
    return row[0]


def registrar(env, *, foto_data_url: str, latitude, longitude, precisao=None, origem: str = "web",
              ip: str | None = None, tipo: str | None = None, operacao_id: uuid.UUID | None = None) -> dict:
    """Grava uma marcação para o usuário do ``env``. Devolve ``{nsr, momento, hash}``.

    Precisa de transação aberta com empresa ativa (``db.env_transaction`` ou ``env_of``).
    """
    if env.company_id is None or env.user_id is None:
        raise PontoErro("Entre em uma empresa para bater o ponto.")
    if origem not in ORIGENS:
        raise PontoErro("Origem de marcação desconhecida.")
    if tipo is not None and tipo not in TIPOS:
        raise PontoErro("Escolha Entrada ou Saída.")
    foto, mime = decodificar_foto(foto_data_url)
    lat = _coordenada(latitude, -90, 90, "latitude", 6)
    lon = _coordenada(longitude, -180, 180, "longitude", 6)
    prec = None
    if precisao not in (None, ""):
        prec = _coordenada(precisao, 0, 100000, "precisão", 2)
    parceiro_id = _funcionario_com_vinculo(env, env.user_id)
    foto_sha = hashlib.sha256(foto).hexdigest()

    conn = env.conn
    conn.execute("INSERT INTO ponto_contador (company_id, ultimo_nsr) VALUES (%s, 0) ON CONFLICT DO NOTHING",
                 (env.company_id,))
    # Serializa a verificação da operação e o NSR na mesma transação.
    conn.execute("SELECT ultimo_nsr FROM ponto_contador WHERE company_id = %s FOR UPDATE",
                 (env.company_id,)).fetchone()
    if operacao_id is not None:
        repetida = conn.execute(
            """SELECT nsr, momento, hash, tipo FROM ponto_marcacao
                WHERE company_id = %s AND parceiro_id = %s AND operacao_id = %s""",
            (env.company_id, parceiro_id, operacao_id),
        ).fetchone()
        if repetida:
            n, m, h, t = repetida
            return {"nsr": n, "momento": m, "hash": h, "tipo": t}

    nsr = conn.execute("UPDATE ponto_contador SET ultimo_nsr = ultimo_nsr + 1 WHERE company_id = %s "
                       "RETURNING ultimo_nsr", (env.company_id,)).fetchone()[0]
    anterior = conn.execute("SELECT hash FROM ponto_marcacao WHERE company_id = %s AND nsr = %s",
                            (env.company_id, nsr - 1)).fetchone() if nsr > 1 else None
    hash_anterior = anterior[0] if anterior else ""

    momento = clock.now()
    texto = _texto_campos(momento, nsr, parceiro_id, origem, lat, lon, prec, foto_sha, hash_anterior, tipo, operacao_id)
    registro_hash = _hash(texto)
    conn.execute(
        """INSERT INTO ponto_marcacao (id, company_id, parceiro_id, nsr, momento, origem, latitude, longitude,
               precisao_m, foto, foto_mime, foto_sha256, usuario_id, ip, hash_anterior, hash, tipo, operacao_id)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (uuid.uuid4(), env.company_id, parceiro_id, nsr, momento, origem, lat, lon, prec, foto, mime,
         foto_sha, env.user_id, ip, hash_anterior, registro_hash, tipo, operacao_id),
    )
    return {"nsr": nsr, "momento": momento, "hash": registro_hash, "tipo": tipo}


def verificar_cadeia(env) -> list[str]:
    """Confere a numeração e a cadeia de hash da empresa do ``env``. Lista vazia = íntegra."""
    problemas: list[str] = []
    linhas = env.conn.execute(
        """SELECT nsr, momento, parceiro_id, origem, latitude, longitude, precisao_m, foto_sha256,
                  hash_anterior, hash, tipo, operacao_id
             FROM ponto_marcacao WHERE company_id = %s ORDER BY nsr""",
        (env.company_id,),
    ).fetchall()
    esperado_nsr = 1
    anterior_hash = ""
    for nsr, momento, parceiro, origem, lat, lon, prec, foto_sha, hash_ant, hash_gravado, tipo, operacao_id in linhas:
        if nsr != esperado_nsr:
            problemas.append(f"NSR {esperado_nsr} ausente (encontrado {nsr})")
            esperado_nsr = nsr
        if hash_ant != anterior_hash:
            problemas.append(f"NSR {nsr}: hash anterior não confere")
        recalculado = _hash(_texto_campos(momento, nsr, parceiro, origem, lat, lon, prec, foto_sha, hash_ant,
                                         tipo, operacao_id))
        if recalculado != hash_gravado:
            problemas.append(f"NSR {nsr}: conteúdo alterado")
        anterior_hash = hash_gravado
        esperado_nsr = nsr + 1
    return problemas
