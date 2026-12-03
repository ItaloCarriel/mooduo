"""Pet shop: vacinas do animal e os campos do pet (peso e foto) acrescentados ao ativo do módulo de Serviços.

Só existe quando o módulo está instalado: o ativo do Serviços ganha peso e foto, e a vacina é um cadastro à parte.
A foto é reduzida no envio (1024 px, JPEG) para o banco e as listas não ficarem pesados.
"""

from __future__ import annotations

import io
from datetime import datetime, timezone
from decimal import Decimal

from mooduo import clock
from mooduo.orm import Filter, Model, fields, registry

from ..mooduo_core import models as _nucleo  # noqa: F401  (produto e parceiro registrados antes)
from ..mooduo_service import models as _servico  # noqa: F401  (o ativo do Serviços precisa estar registrado antes)

LADO_FOTO = 1024
MAX_FOTO = 10 * 1024 * 1024


class _Empresa(Model):
    _company_scoped = True
    company_id = fields.Many2one("core.company", "Empresa", required=True)


class Vacina(_Empresa):
    _name = "petshop.vacina"
    _description = "Vacina do animal"
    _order = "proxima_em, nome"
    _rec_name = "nome"
    _embedded = True

    ativo_id = fields.Many2one("svc.ativo", "Animal", required=True, check_company=True)
    nome = fields.Char("Vacina", required=True, help="Ex.: V10, antirrábica, gripe canina, vermífugo.")
    aplicada_em = fields.Date("Aplicada em")
    proxima_em = fields.Date("Próxima dose", help="Vence aqui. Vira alerta na Fase 3 (lembrete ao tutor).")
    lote = fields.Char("Lote")
    observacao = fields.Char("Observação")
    ativo = fields.Boolean("Ativa", default=True)


def _vacina_hook(model, vals, rec):
    if "nome" in vals:
        vals["nome"] = str(vals.get("nome") or "").strip()
        if not vals["nome"]:
            raise ValueError("Informe o nome da vacina.")
    ap = vals.get("aplicada_em", getattr(rec, "aplicada_em", None) if rec is not None and len(rec) == 1 else None)
    px = vals.get("proxima_em", getattr(rec, "proxima_em", None) if rec is not None and len(rec) == 1 else None)
    if ap and px and px < ap:
        raise ValueError("A próxima dose não pode ser antes da aplicação.")
    return vals


Vacina._vals_hooks.append(_vacina_hook)


def _foto_jpeg(dados: bytes) -> bytes:
    from PIL import Image, ImageOps, UnidentifiedImageError

    try:
        with Image.open(io.BytesIO(dados)) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
            im.thumbnail((LADO_FOTO, LADO_FOTO))
            out = io.BytesIO()
            im.save(out, "JPEG", quality=82, optimize=True)
            return out.getvalue()
    except (UnidentifiedImageError, OSError, ValueError):
        raise ValueError("Não consegui abrir essa foto. Envie PNG, JPG, WEBP ou GIF.") from None


def _ativo_pet_hook(model, vals, rec):
    if "peso_kg" in vals and vals["peso_kg"] not in (None, ""):
        peso = Decimal(str(vals["peso_kg"]).replace(",", "."))
        if peso <= 0 or peso > 500:
            raise ValueError("Peso: informe um valor entre 0,1 e 500 kg.")
        vals["peso_kg"] = peso
    if vals.get("foto"):
        dados = bytes(vals["foto"])
        if len(dados) > MAX_FOTO:
            raise ValueError("Foto grande demais (máximo 10 MB).")
        vals["foto"] = _foto_jpeg(dados)
    return vals


def _codigo_do_tipo(rec):
    """Código do tipo de ativo ("pet", "veiculo"…): a ficha esconde o que não é do pet."""
    r = rec._records[0] if rec._records else None
    if not r or not r.get("tipo_id"):
        return ""
    tipo = rec.env["svc.ativo_tipo"].browse([r["tipo_id"]])
    return (tipo.codigo or "") if tipo else ""


def _codigo_do_tipo_da_ordem(rec):
    r = rec._records[0] if rec._records else None
    if not r or not r.get("tipo_id"):
        return ""
    tipo = rec.env["svc.tipo"].browse([r["tipo_id"]])
    return (tipo.codigo or "") if tipo else ""


def _imagem_padrao_do_pet(name: str, valores: dict):
    """Sem foto, o pet mostra o avatar do tipo: cachorro ou gato (pela espécie)."""
    if name != "foto" or valores.get("tipo_codigo") != "pet":
        return None
    especie = str((valores.get("atributos") or {}).get("especie") or "").lower()
    return "/petshop/avatar/gato" if especie.startswith("gat") else "/petshop/avatar/cao"


def _historico_do_pet(rec):
    """Linha do tempo do pet: atendimentos e termos, do mais recente para o mais antigo.
    Cada linha é 'tipo|quando|título|situação'; o formulário desenha a cronologia. Lê o banco direto (sem ciclo entre pet e OS)."""
    r = rec._records[0] if rec._records else None
    if not r or not r.get("id"):
        return ""
    conn = rec.env.conn

    def limpa(txt) -> str:
        return str(txt or "").replace("|", "/").replace(chr(10), " ").strip()

    itens = []  # (momento, tipo, quando, título, situação)
    for nome, entrada, estado, situacao in conn.execute(
            """SELECT o.nome, o.data_entrada, o.estado, coalesce(s.nome, '')
                 FROM svc_ordem o LEFT JOIN svc_situacao s ON s.id = o.situacao_id
                WHERE o.ativo_id = %s ORDER BY o.data_entrada DESC NULLS LAST LIMIT 200""", (r["id"],)).fetchall():
        quando = clock.local(entrada, rec.env).strftime("%d/%m/%Y %H:%M") if entrada else "—"
        itens.append((entrada, "atendimento", quando, nome or "Atendimento", situacao or estado or ""))
    for nome, criado, estado, assinado in conn.execute(
            """SELECT nome, criado_em, estado, assinado_em FROM petshop_documento
                WHERE ativo_id = %s ORDER BY criado_em DESC NULLS LAST LIMIT 200""", (r["id"],)).fetchall():
        momento = assinado or criado
        quando = (clock.local(assinado, rec.env).strftime("%d/%m/%Y %H:%M") if assinado
                  else (clock.local(criado, rec.env).strftime("%d/%m/%Y") if criado else "—"))
        situ = "assinado" if estado == "assinado" else ("cancelado" if estado == "cancelado" else "aguardando assinatura")
        itens.append((momento, "termo", quando, nome or "Termo", situ))
    if not itens:
        return ""
    def momento(v):  # data, data-hora com ou sem fuso: tudo vira datetime com fuso (UTC) para ordenar
        if v is None:
            v = datetime.min
        elif not isinstance(v, datetime):
            v = datetime.combine(v, datetime.min.time())
        return v if v.tzinfo else v.replace(tzinfo=timezone.utc)

    itens.sort(key=lambda i: momento(i[0]), reverse=True)
    return chr(10).join(f"{tipo}|{limpa(quando)}|{limpa(titulo)}|{limpa(situ)}"
                        for _m, tipo, quando, titulo, situ in itens)


def _acrescentar_campos_do_pet() -> None:
    """Peso e foto entram no ativo do Serviços quando este módulo está instalado (nada muda para quem não instalou)."""
    ativo = registry.get("svc.ativo")
    if "peso_kg" not in ativo._fields:
        ativo._add_field("peso_kg", fields.Numeric("Peso (kg)", digits=(7, 3),
                                                  help="Atualizado a cada atendimento. Serve para o preço e para a ficha."))
    if "foto" not in ativo._fields:
        ativo._add_field("foto", fields.Binary("Foto do animal"))
    ordem = registry.get("svc.ordem")
    if "tipo_codigo" not in ordem._fields:
        ordem._add_field("tipo_codigo", fields.Char("Código do tipo", compute=_codigo_do_tipo_da_ordem, depends=("tipo_id",)))
    for nome, rotulo, tipo in (
            ("queixa", "Queixa do tutor", fields.Text),
            ("exame_clinico", "Exame clínico", fields.Text),
            ("diagnostico", "Diagnóstico", fields.Text),
            ("prescricao", "Prescrição e orientações", fields.Text)):
        if nome not in ordem._fields:
            ordem._add_field(nome, tipo(rotulo))
    if "peso_consulta" not in ordem._fields:
        ordem._add_field("peso_consulta", fields.Numeric("Peso na consulta (kg)", digits=(7, 3)))
    if "temperatura" not in ordem._fields:
        ordem._add_field("temperatura", fields.Numeric("Temperatura (°C)", digits=(4, 1)))
    if "retorno_em" not in ordem._fields:
        ordem._add_field("retorno_em", fields.Date("Retorno em", help="Vira aviso no Pet shop para marcar o retorno."))
    produto = registry.get("core.produto")
    if "farmaco" not in produto._fields:
        produto._add_field("farmaco", fields.Selection(
            [("nenhum", "Nenhum"), ("medicamento", "Medicamento"), ("vacina", "Vacina")],
            "Tipo na clínica", default="nenhum",
            help="Medicamento e vacina aplicados numa consulta ou banho vão para o histórico do pet. Vacina entra na ficha de vacinas."))
    if "tipo_codigo" not in ativo._fields:
        ativo._add_field("tipo_codigo", fields.Char(
            "Código do tipo", compute=_codigo_do_tipo, depends=("tipo_id",)))
    ativo._imagem_padrao = _imagem_padrao_do_pet
    if "historico" not in ativo._fields:
        ativo._add_field("historico", fields.Text("Histórico", compute=_historico_do_pet, depends=("id",)))
    if "pacote_venda_ids" not in ativo._fields:
        ativo._add_field("pacote_venda_ids", fields.One2many("petshop.pacote_venda", "ativo_id", "Pacotes", editable=False))
    if "vacina_ids" not in ativo._fields:
        ativo._add_field("vacina_ids", fields.One2many("petshop.vacina", "ativo_id", "Vacinas", editable=True))
    if _ativo_pet_hook not in ativo._vals_hooks:
        ativo._vals_hooks.append(_ativo_pet_hook)


_acrescentar_campos_do_pet()


def _observacoes_do_pet(rec):
    """Observações do animal que a OS mostra para toda a equipe (alergias, cuidados, observação do cadastro)."""
    ativo = rec._records[0].get("ativo_id") if rec._records else None
    if not ativo:
        return ""
    pet = rec.env["svc.ativo"].browse([ativo])
    if not pet:
        return ""
    partes = []
    atr = pet.atributos or {}
    if atr.get("alergias"):
        partes.append("Alergias/cuidados: " + str(atr["alergias"]))
    if pet.observacao:
        partes.append(str(pet.observacao))
    return " | ".join(partes)


def _acrescentar_no_servico() -> None:
    """A OS mostra as observações do pet (somente leitura); a conferência de vacinas vencidas também aparece ali."""
    ordem = registry.get("svc.ordem")
    if "observacoes_pet" not in ordem._fields:
        ordem._add_field("observacoes_pet", fields.Text(
            "Observações do pet", compute=_observacoes_do_pet, depends=("ativo_id",)))


_acrescentar_no_servico()


def vacinas_vencendo(env, dias: int = 30) -> list:
    """Vacinas com dose a vencer em até ``dias`` (base da Fase 3: alerta e lembrete)."""
    limite = clock.hoje(env)
    from datetime import timedelta

    return list(env["petshop.vacina"].search(
        Filter.and_(Filter.eq("ativo", True), Filter.not_null("proxima_em"),
                    Filter.le("proxima_em", limite + timedelta(days=dias))), order="proxima_em", limit=500))

from . import pacotes  # noqa: E402,F401  (pacotes, vendas, saldo e uso por OS fechada)
from . import documentos  # noqa: E402,F401  (termos e documentos com assinatura)

from . import atendimentos  # noqa: E402,F401  (consulta, banho e tosa registrados na OS do pet; vacina aplicada)
