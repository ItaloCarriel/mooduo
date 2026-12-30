"""PDV varejo: o caixa do terminal usa um ponto de estoque e a linha da venda aponta a baixa.

O bloqueio de venda sem estoque é configuração da empresa (padrão: não bloqueia;
a quantidade sai do saldo do sistema). A balança de checkout está no caixa, na base.
"""

from __future__ import annotations

from mooduo.addons.mooduo_pos_base.models import Caixa, VendaItem
from mooduo.orm import fields

if "ponto_estoque_id" not in Caixa._fields:
    Caixa._add_field("ponto_estoque_id", fields.Many2one(
        "estoque.ponto", "Ponto de estoque", check_company=True,
        help="De onde este terminal tira a mercadoria. Sem escolha, a venda usa o ponto padrão da empresa."))

if "validar_estoque" not in Caixa._fields:
    Caixa._add_field("validar_estoque", fields.Boolean(
        "Validar estoque neste caixa", default=False,
        help="Marcado, impede vender sem saldo. Desmarcado, segue a regra geral do PDV da empresa, que por padrão permite saldo negativo."))

if "movimento_estoque_id" not in VendaItem._fields:
    VendaItem._add_field("movimento_estoque_id", fields.Many2one(
        "estoque.movimento", "Baixa de estoque",
        help="Movimento gerado ao finalizar. O cancelamento estorna este movimento."))


from mooduo.addons.mooduo_pos_base.models import Venda  # noqa: E402

if "uuid_local" not in Venda._fields:
    Venda._add_field("uuid_local", fields.UUID(
        "Identificador do PDV offline",
        help="Gerado no navegador quando a venda foi feita sem conexão. Evita duplicar a venda no envio."))

if "aviso_sincronizacao" not in Venda._fields:
    Venda._add_field("aviso_sincronizacao", fields.Text(
        "Aviso da sincronização",
        help="Preenchido quando uma venda feita offline chega com diferença em relação ao cadastro (ex.: preço mudou)."))

for _campo, _def in (
    ("vendida_em", fields.Datetime(
        "Vendida em (no caixa)",
        help="Hora em que o caixa fez a venda sem conexão. É o dhEmi da NFC-e de contingência, não a hora do envio.")),
    ("recuperada_de_sessao_id", fields.Many2one(
        "fin.sessao_caixa", "Recuperada da sessão",
        help="A venda offline chegou depois que esta sessão foi fechada. Fica nela, para o gerente conciliar.")),
    ("recuperada_em", fields.Datetime("Recuperada em")),
    ("conciliacao", fields.Selection([("pendente", "Pendente"), ("conciliada", "Conciliada")], "Conciliação")),
    ("conciliada_por", fields.Many2one("core.user", "Conciliada por")),
    ("conciliada_em", fields.Datetime("Conciliada em")),
    ("conciliacao_nota", fields.Text("Nota da conciliação")),
    ("pendencia_fiscal", fields.Text(
        "Pendência fiscal",
        help="Por que a NFC-e desta venda não saiu sozinha (ex.: relógio do caixa errado, cadastro incompleto).")),
):
    if _campo not in Venda._fields:
        Venda._add_field(_campo, _def)
