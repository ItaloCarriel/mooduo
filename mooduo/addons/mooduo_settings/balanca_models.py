"""Balanças (Configurações › Balanças): cadastro e log de testes e envios.

A balança é cadastrada com IP e porta TCP. O adaptador (``balancas/adaptadores.py``) é escolhido pela marca.
O log guarda cada teste de conexão e cada envio: data, balança, operação, resultado e mensagem de erro.
"""

from __future__ import annotations

import ipaddress

from mooduo import clock
from mooduo.orm import Model, fields

MARCAS = [("generico", "Genérica (TCP/IP)"), ("toledo", "Toledo"), ("filizola", "Filizola")]
# marca → adaptador: o adaptador é o que fala com o equipamento; a marca é só o cadastro.
ADAPTADOR_DA_MARCA = {"generico": "tcp", "toledo": "toledo", "filizola": "filizola"}
OPERACOES = [("teste_conexao", "Teste de conexão"), ("leitura_peso", "Leitura de peso"), ("envio_plu", "Envio de PLU")]


def validar_ip(ip: str) -> str:
    limpo = (ip or "").strip()
    try:
        ipaddress.ip_address(limpo)
    except ValueError:
        raise ValueError("IP: informe um endereço IPv4 válido, por exemplo 192.168.0.50.") from None
    return limpo


def _balanca_hook(model, vals, rec):
    if "ip" in vals:
        vals["ip"] = validar_ip(vals["ip"])
    if "porta" in vals and vals["porta"] not in (None, ""):
        porta = int(vals["porta"])
        if not 1 <= porta <= 65535:
            raise ValueError("Porta: informe um número entre 1 e 65535.")
        vals["porta"] = porta
    if "tempo_limite" in vals and vals["tempo_limite"] not in (None, ""):
        tempo = int(vals["tempo_limite"])
        if not 1 <= tempo <= 60:
            raise ValueError("Tempo limite: informe de 1 a 60 segundos.")
        vals["tempo_limite"] = tempo
    if "marca" in vals and vals["marca"]:
        vals["adaptador"] = ADAPTADOR_DA_MARCA[vals["marca"]]
    return vals


class Balanca(Model):
    _name = "settings.balanca"
    _table = "settings_balanca"
    _description = "Balança"
    _order = "nome"
    _rec_name = "nome"
    _company_scoped = True

    company_id = fields.Many2one("core.company", "Empresa", required=True)
    nome = fields.Char("Nome", required=True)
    marca = fields.Selection(MARCAS, "Marca", required=True, default="generico")
    modelo = fields.Char("Modelo")
    adaptador = fields.Char("Adaptador", default="tcp",
                            help="Definido pela marca. Diz qual protocolo o Mooduo usa para falar com a balança.")
    ip = fields.Char("IP", required=True, help="Endereço na rede local, por exemplo 192.168.0.50.")
    porta = fields.Integer("Porta TCP", required=True, default=4001,
                           help="Porta configurada no equipamento. Confira no manual da balança.")
    tempo_limite = fields.Integer("Tempo limite (s)", required=True, default=5,
                                  help="Segundos para abrir a conexão e aguardar resposta.")
    ativo = fields.Boolean("Ativo", default=True)
    # Gravados pelo teste de conexão; na ficha aparecem como somente leitura (readonly="1" na visão).
    ultimo_teste_em = fields.Datetime("Último teste")
    ultimo_resultado = fields.Selection([("ok", "Conectou"), ("erro", "Falhou")], "Resultado do último teste")
    ultima_mensagem = fields.Text("Mensagem do último teste")


Balanca._vals_hooks.append(_balanca_hook)


class BalancaLog(Model):
    """Registro de cada teste e envio. Só o sistema grava; na tela é só leitura (readonly="1" na visão)."""

    _name = "settings.balanca_log"
    _table = "settings_balanca_log"
    _description = "Log de balança"
    _order = "criado_em desc"
    _rec_name = "mensagem"
    _company_scoped = True

    company_id = fields.Many2one("core.company", "Empresa", required=True)
    balanca_id = fields.Many2one("settings.balanca", "Balança", required=True)
    operacao = fields.Selection(OPERACOES, "Operação", required=True)
    resultado = fields.Selection([("ok", "OK"), ("erro", "Erro")], "Resultado", required=True)
    mensagem = fields.Text("Mensagem")
    criado_em = fields.Datetime("Data e hora", required=True)
    usuario_id = fields.UUID("Usuário")


def registrar(env, balanca, operacao: str, ok: bool, mensagem: str) -> None:
    """Grava uma linha no log da balança. ``mensagem`` vai inteira, sem cortar o erro."""
    env["settings.balanca_log"].create({
        "balanca_id": balanca.id,
        "operacao": operacao,
        "resultado": "ok" if ok else "erro",
        "mensagem": (mensagem or "").strip(),
        "criado_em": clock.now(),
        "usuario_id": env.user_id,
    })
