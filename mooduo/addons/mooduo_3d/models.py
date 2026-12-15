"""Personalizador 3D (mooduo_3d), etapa E1: os modelos do ORM sobre as tabelas da migração 0001.

O que o banco garante fica em ``migrations/0001_3d.sql``: RLS por empresa (o global, com empresa vazia, é só leitura),
empresa coerente entre modelo, versão, parâmetro, variante, ajuste salvo e projeto, versão publicada imutável e
exportação que não muda nem some (auditoria). Aqui ficam os campos, a recusa clara de gravar no catálogo global e a
regra dos ajustes salvos (D22, em ``acesso.py``).

Etapa E2: a versão só grava receita válida no esquema v1 (``receitas.py``); o hash da receita e as versões do esquema e
do motor saem da própria receita.
"""

from __future__ import annotations

import uuid

from mooduo.orm import AccessError, Model, fields
from mooduo.orm.domain import Filter, Raw

from . import acesso as A3
from . import receitas as R3

ESTADOS_MODELO = [("rascunho", "Rascunho"), ("publicado", "Publicado"), ("arquivado", "Arquivado")]
LICENCAS = [("mooduo", "Mooduo"), ("empresa", "Da empresa"), ("cc_by", "CC BY"), ("cc_by_sa", "CC BY-SA"), ("outra", "Outra")]
TIPOS_PARAMETRO = [("numero", "Número"), ("inteiro", "Inteiro"), ("texto", "Texto"), ("cor", "Cor"), ("escolha", "Escolha"),
                   ("booleano", "Sim ou não"), ("fonte", "Fonte"), ("imagem", "Imagem"), ("forma", "Forma")]
UNIDADES = [("mm", "mm"), ("graus", "graus"), ("%", "%"), ("—", "—")]
SECOES = [("essencial", "Essencial"), ("cores", "Cores"), ("forma", "Forma"), ("avancado", "Avançado")]
DONOS = [("usuario", "Usuário"), ("parceiro", "Cliente"), ("anonimo", "Anônimo (link)")]
ESTADOS_PROJETO = [("rascunho", "Rascunho"), ("salvo", "Salvo"), ("baixado", "Baixado"),
                   ("modelo_arquivado", "Modelo arquivado"), ("encomendado", "Encomendado")]
TIPOS_ATIVO = [("imagem", "Imagem"), ("contorno", "Contorno"), ("fonte", "Fonte"), ("malha_base", "Malha pronta"),
               ("miniatura", "Miniatura")]
ORIGENS_ATIVO = [("cliente", "Cliente"), ("empresa", "Empresa"), ("mooduo", "Mooduo")]
FORMATOS = [("stl", "STL"), ("obj", "OBJ"), ("3mf", "3MF"), ("zip", "ZIP")]

GLOBAL_SO_LEITURA = "O catálogo global da Mooduo é só leitura nas empresas (quem altera é o Curador Mooduo)."


class _Global(Model):
    """Pode ser do catálogo global da Mooduo (empresa vazia) ou da empresa. A empresa lê o global e não o altera."""

    _company_shareable = True
    company_id = fields.Many2one("core.company", "Empresa", help="Vazio: catálogo global da Mooduo (só leitura nas empresas).")

    def _prepare_row(self, row: dict) -> dict:
        row = super()._prepare_row(row)
        if row.get("company_id") is None:
            raise AccessError(f"{self._name}: {GLOBAL_SO_LEITURA}")
        return row

    def write(self, vals):
        if any(r.company_id is None for r in self):
            raise AccessError(f"{self._name}: {GLOBAL_SO_LEITURA}")
        return super().write(vals)


class _Empresa(Model):
    _company_scoped = True
    company_id = fields.Many2one("core.company", "Empresa", required=True)


class Categoria(_Global):
    _name = "m3d.categoria"
    _description = "Categoria de modelos 3D"
    _order = "ordem, nome"

    nome = fields.Char("Nome", required=True, help="Ex.: Chaveiros, Placas, Natal, Troféus.")
    slug = fields.Char("Identificador", required=True, help="Letras minúsculas, números e hífen (ex.: natal).")
    pai_id = fields.Many2one("m3d.categoria", "Categoria acima")
    ordem = fields.Integer("Ordem", default=10)
    icone = fields.Char("Ícone")
    ativo = fields.Boolean("Ativo", default=True)


class Modelo(_Global):
    """O "template": o que o cliente escolhe no catálogo. A receita fica nas versões."""

    _name = "m3d.modelo"
    _description = "Modelo 3D"
    _order = "nome"

    codigo = fields.Char("Código", required=True)
    nome = fields.Char("Nome", required=True)
    descricao = fields.Text("Descrição")
    categoria_id = fields.Many2one("m3d.categoria", "Categoria")
    estado = fields.Selection(ESTADOS_MODELO, "Situação", default="rascunho")
    versao_publicada_id = fields.Many2one("m3d.modelo_versao", "Versão publicada")
    miniatura_arquivo_id = fields.UUID("Miniatura")
    tags = fields.Json("Etiquetas")
    destaque = fields.Boolean("Destaque", default=False)
    licenca = fields.Selection(LICENCAS, "Licença", default="empresa")
    autor_nome = fields.Char("Autor")
    produto_id = fields.Many2one("core.produto", "Produto (peça impressa à venda)")
    material_sugerido_produto_id = fields.Many2one("core.produto", "Material sugerido (filamento)")
    slug_publico = fields.Char("Endereço público")
    criado_por = fields.UUID("Criado por")
    criado_em = fields.Datetime("Criado em")
    ativo = fields.Boolean("Ativo", default=True)


class ModeloVersao(_Global):
    """Receita de uma versão do modelo. Imutável depois de publicada (trigger no banco); o projeto aponta para a versão."""

    _name = "m3d.modelo_versao"
    _description = "Versão do modelo 3D"
    _order = "modelo_id, numero"
    _rec_name = "numero"

    modelo_id = fields.Many2one("m3d.modelo", "Modelo", required=True)
    numero = fields.Integer("Versão", required=True)
    receita = fields.Json("Receita", required=True)
    schema_versao = fields.Integer("Versão do esquema", default=1)
    motor_versao = fields.Char("Versão do motor")
    hash_receita = fields.Char("Hash da receita (sha256)")
    publicado_em = fields.Datetime("Publicada em")
    publicado_por = fields.UUID("Publicada por")
    notas = fields.Text("Notas")
    # E5a (migração 0003): o trabalho em andamento do construtor, só na versão em preparo (publicado_em nulo). Pode
    # estar inválido; a receita acima segue sendo a última válida.
    rascunho = fields.Json("Rascunho do construtor")
    rascunho_alterado_em = fields.Datetime("Rascunho alterado em")
    rascunho_por = fields.UUID("Rascunho alterado por")

    def create_batch(self, rows):
        if isinstance(rows, list):
            rows = [_preparar_receita(dict(r)) if isinstance(r, dict) else r for r in rows]
        return super().create_batch(rows)

    def write(self, vals):
        if isinstance(vals, dict) and "receita" in vals:
            vals = _preparar_receita(dict(vals))
        return super().write(vals)


def _preparar_receita(vals: dict) -> dict:
    """E2: a receita só entra válida (esquema v1, ``receitas.validar_receita``; recusa com ReceitaInvalida, que é um
    DomainError com a lista de erros). O hash e as versões do esquema e do motor vêm dela."""
    if "receita" in vals:
        R3.exigir_receita_valida(vals["receita"])
        vals["hash_receita"] = R3.hash_receita(vals["receita"])
        vals["schema_versao"] = int(vals["receita"]["schema"])
        vals.setdefault("motor_versao", R3.motor_versao())
    return vals


class Parametro(_Global):
    """Projeção de receita.parametros (para a tela de administração, busca e relatório). A fonte é a receita."""

    _name = "m3d.parametro"
    _description = "Parâmetro do modelo 3D"
    _order = "versao_id, ordem, chave"
    _rec_name = "rotulo"

    versao_id = fields.Many2one("m3d.modelo_versao", "Versão", required=True)
    chave = fields.Char("Chave", required=True)
    rotulo = fields.Char("Rótulo", required=True)
    tipo = fields.Selection(TIPOS_PARAMETRO, "Tipo", required=True)
    unidade = fields.Selection(UNIDADES, "Unidade")
    minimo = fields.Numeric("Mínimo")
    maximo = fields.Numeric("Máximo")
    passo = fields.Numeric("Passo")
    padrao = fields.Json("Valor padrão")
    opcoes = fields.Json("Opções")
    ajuda = fields.Text("Ajuda", required=True, help="Texto do botão “?” ao lado do campo.")
    plano_exigido = fields.Char("Plano exigido", help="Código técnico do plano que libera o campo (ex.: pro). Vazio: livre.")
    secao = fields.Selection(SECOES, "Seção", default="essencial")
    recolhida = fields.Boolean("Seção recolhida", default=False)
    ordem = fields.Integer("Ordem", default=10)
    obrigatorio = fields.Boolean("Obrigatório", default=False)


class Preset(_Empresa):
    """Ajuste salvo. Sem usuário = Padrão da empresa. Regra de quem grava: D22 (``acesso.conferir_preset``)."""

    _name = "m3d.preset"
    _description = "Ajuste salvo do modelo 3D"
    _order = "nome"

    modelo_id = fields.Many2one("m3d.modelo", "Modelo", required=True)
    usuario_id = fields.UUID("Usuário", help="Vazio: Padrão da empresa.")
    nome = fields.Char("Nome", required=True)
    valores = fields.Json("Valores")
    bloqueado = fields.Boolean("Cadeado", default=False, help="Só o Administrador do Personalizador 3D altera.")
    padrao_da_casa = fields.Boolean("Padrão da empresa", default=False)
    criado_em = fields.Datetime("Criado em")
    ativo = fields.Boolean("Ativo", default=True)

    def create_batch(self, rows):
        for r in rows if isinstance(rows, list) else []:
            A3.conferir_preset(self.env, r)
        return super().create_batch(rows)

    def write(self, vals):
        for rec in self:
            novo = {k: vals.get(k, getattr(rec, k)) for k in ("usuario_id", "padrao_da_casa")}
            novo["bloqueado"] = vals.get("bloqueado", False)
            A3.conferir_preset(self.env, novo, rec)
        return super().write(vals)


class ModeloOculto(_Empresa):
    """Modelo global que a empresa escondeu do catálogo dela (só o Administrador, etapa E4)."""

    _name = "m3d.modelo_oculto"
    _description = "Modelo global oculto na empresa"
    _rec_name = "modelo_id"

    modelo_id = fields.Many2one("m3d.modelo", "Modelo", required=True)
    ocultado_por = fields.UUID("Ocultado por")
    ocultado_em = fields.Datetime("Ocultado em")
    ativo = fields.Boolean("Ativo", default=True)


class Variante(_Global):
    _name = "m3d.variante"
    _description = "Variante do modelo 3D"
    _order = "modelo_id, ordem, nome"

    modelo_id = fields.Many2one("m3d.modelo", "Modelo", required=True)
    nome = fields.Char("Nome", required=True, help="Ex.: Chaveiro 5 cm, Placa grande.")
    valores = fields.Json("Valores")
    produto_id = fields.Many2one("core.produto", "Produto")
    miniatura_arquivo_id = fields.UUID("Miniatura")
    ordem = fields.Integer("Ordem", default=10)
    padrao = fields.Boolean("Variante padrão", default=False)
    ativo = fields.Boolean("Ativo", default=True)


class Projeto(_Empresa):
    """A personalização salva do cliente: modelo, versão, valores e imagens."""

    _name = "m3d.projeto"
    _description = "Projeto 3D personalizado"
    _order = "alterado_em desc, id desc"

    modelo_id = fields.Many2one("m3d.modelo", "Modelo", required=True)
    versao_id = fields.Many2one("m3d.modelo_versao", "Versão", required=True)
    variante_id = fields.Many2one("m3d.variante", "Variante")
    nome = fields.Char("Nome", required=True)
    valores = fields.Json("Valores")
    ativos = fields.Json("Imagens e arquivos")
    miniatura_arquivo_id = fields.UUID("Miniatura")
    dono_tipo = fields.Selection(DONOS, "Dono", default="usuario")
    usuario_id = fields.UUID("Usuário")
    parceiro_id = fields.Many2one("core.parceiro", "Cliente")
    token_hash = fields.Char("Hash do link do cliente")
    estado = fields.Selection(ESTADOS_PROJETO, "Situação", default="rascunho")
    expira_em = fields.Datetime("Expira em")
    criado_em = fields.Datetime("Criado em")
    alterado_em = fields.Datetime("Alterado em")
    ativo = fields.Boolean("Ativo", default=True)

    def _rule_domain(self):
        """D27: o Usuário vê, altera e duplica só os próprios projetos; o Administrador do Personalizador 3D (e o
        sistema) vê todos os da empresa. A regra fica no modelo para valer em qualquer rota, no MCP e nas etapas
        seguintes (venda, exportação), como a D22 faz com os ajustes salvos."""
        dom = super()._rule_domain()
        env = self.env
        if env.user_id is None or A3.e_administrador(env.acesso):
            return dom
        return Filter.and_(dom, Filter.eq("usuario_id", str(env.user_id)))

    def create_batch(self, rows):
        env = self.env
        if env.user_id is not None and not A3.e_administrador(env.acesso):
            for r in rows if isinstance(rows, list) else []:
                if str(r.get("usuario_id") or "") != str(env.user_id):
                    raise AccessError("Você só cria projetos para você mesmo.")
        return super().create_batch(rows)


class Ativo(_Global):
    """Imagem enviada, contorno, fonte ou malha pronta (o arquivo fica em msg_arquivo)."""

    _name = "m3d.ativo"
    _description = "Arquivo do Personalizador 3D"
    _order = "nome"

    arquivo_id = fields.UUID("Arquivo")
    tipo = fields.Selection(TIPOS_ATIVO, "Tipo", required=True)
    nome = fields.Char("Nome", required=True)
    mime = fields.Char("Tipo do arquivo")
    bytes = fields.Integer("Tamanho (bytes)")
    largura = fields.Integer("Largura (px)")
    altura = fields.Integer("Altura (px)")
    sha256 = fields.Char("sha256")
    origem = fields.Selection(ORIGENS_ATIVO, "Origem", default="empresa")
    licenca = fields.Char("Licença")
    declarou_direitos = fields.Boolean("Declarou ter direito de uso", default=False)
    declarou_em = fields.Datetime("Declarou em")
    contorno = fields.Json("Contorno (caminhos 2D)")
    removido_em = fields.Datetime("Removido em")
    ativo = fields.Boolean("Ativo", default=True)


class Exportacao(_Empresa):
    """Registro de cada arquivo gerado (auditoria e produção). Não muda nem é apagado (trigger no banco)."""

    _name = "m3d.exportacao"
    _description = "Exportação 3D"
    _order = "gerado_em desc, id desc"
    _rec_name = "formato"

    projeto_id = fields.Many2one("m3d.projeto", "Projeto", required=True)
    versao_id = fields.Many2one("m3d.modelo_versao", "Versão", required=True)
    formato = fields.Selection(FORMATOS, "Formato", required=True)
    triangulos = fields.Integer("Triângulos")
    partes = fields.Integer("Partes")
    bytes = fields.Integer("Tamanho (bytes)")
    sha256 = fields.Char("sha256")
    valores_hash = fields.Char("Hash dos valores")
    motor_versao = fields.Char("Versão do motor")
    arquivo_id = fields.UUID("Arquivo guardado")
    gerado_por = fields.UUID("Gerado por")
    gerado_em = fields.Datetime("Gerado em")

    def _projetos_do_usuario(self, ids: list[str]) -> set[str]:
        """Dos ids pedidos, os projetos que são do usuário (consulta só esses ids, não a lista inteira dele)."""
        if not ids:
            return set()
        rows = self.env.conn.execute("SELECT id::text FROM m3d_projeto WHERE usuario_id = %s AND id = ANY(%s::uuid[])",
                                     (str(self.env.user_id), ids)).fetchall()
        return {r[0] for r in rows}

    def _rule_domain(self):
        """D27 também na exportação (A3 do #361): o Usuário vê só as exportações dos próprios projetos; o Administrador
        do Personalizador 3D (e o sistema) vê todas as da empresa. O RLS do banco continua por empresa."""
        dom = super()._rule_domain()
        env = self.env
        if env.user_id is None or A3.e_administrador(env.acesso):
            return dom
        # A15 do #362: subconsulta no banco em vez de carregar a lista de projetos do usuário para o Python.
        return Filter.and_(dom, Raw("t.projeto_id IN (SELECT p.id FROM m3d_projeto p WHERE p.usuario_id = %s)",
                                    (str(env.user_id),)))

    def create_batch(self, rows):
        env = self.env
        if env.user_id is not None and not A3.e_administrador(env.acesso):
            lista = rows if isinstance(rows, list) else []
            pedidos = []
            for r in lista:
                try:
                    pedidos.append(str(uuid.UUID(str(r.get("projeto_id") or ""))))
                except ValueError:
                    raise AccessError("Você só registra exportação dos seus projetos.") from None
            meus = self._projetos_do_usuario(sorted(set(pedidos)))
            for pid in pedidos:
                if pid not in meus:
                    raise AccessError("Você só registra exportação dos seus projetos.")
        return super().create_batch(rows)
