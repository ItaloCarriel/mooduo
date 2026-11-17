# Consulta de CNPJ e CEP (preenchimento automático)

O Mooduo consulta a **Minha Receita** (CNPJ) e o **ViaCEP**, com a **BrasilAPI** de reserva (CEP),
para preencher o cadastro. A consulta só ajuda: sem internet a tela avisa em âmbar
("Sem internet… preencha manualmente") e nada é bloqueado.

## No formulário (arch XML)

```xml
<field name="cnpj" widget="cnpj_lookup"/>
<field name="cep"  widget="cep_lookup" lookup_focus="numero"/>
```

* `cnpj_lookup`: quando a pessoa termina de digitar os 14 números (ou clica na lupa, ou aperta Enter),
  mostra "Buscando dados na Receita…" e preenche **só os campos vazios**. Se algum campo já tinha
  outro valor, aparece o botão "Atualizar com dados da Receita". Se a situação na Receita não for
  ATIVA, aparece um aviso com a situação (ex.: BAIXADA).
* `cep_lookup`: com os 8 números, preenche logradouro, bairro, cidade, UF e código IBGE (se o
  formulário tiver esses campos) e leva o cursor para `lookup_focus` (ex.: `numero`).
* CNPJ inválido nem chega a consultar: aparece "CNPJ inválido: confira os 14 números.".

### Nomes de campo diferentes: `lookup_map`

A API devolve os nomes de campo do Mooduo (abaixo). Se o seu formulário usa outros nomes, faça o
mapeamento `chave_da_api:campo_do_formulario`, separado por vírgula. Use `-` para não preencher.

```xml
<!-- Cliente pessoa jurídica (mooduo_clientes): cidade/estado em vez de municipio/uf -->
<field name="cnpj" widget="cnpj_lookup" lookup_map="municipio:cidade,uf:estado,regime_tributario:-"/>
<field name="cep"  widget="cep_lookup"  lookup_map="municipio:cidade,uf:estado" lookup_focus="numero"/>
```

Campos que não existem no formulário são ignorados. Listas (`select`) só recebem valores que existem
entre as opções (ex.: UF, regime tributário).

**Chaves do CNPJ:** `razao_social`, `nome_fantasia`, `cep`, `logradouro`, `numero`, `complemento`,
`bairro`, `municipio`, `uf`, `municipio_ibge`, `telefone`, `email`, `regime_tributario`
(`simples` | `mei` | `normal`). Extras só para exibir: `situacao`, `ativa`, `cnae_fiscal`,
`cnae_descricao`, `matriz_filial`, `inicio_atividade`.

**Chaves do CEP:** `logradouro`, `bairro`, `municipio`, `uf`, `municipio_ibge`, `complemento`.

## No Studio

Funciona do mesmo jeito em visões criadas no Studio (Configurações › Técnico › Visões): basta usar
`widget="cnpj_lookup"` ou `widget="cep_lookup"` no `<field>` de uma visão de formulário, por
exemplo numa extensão:

```xml
<data>
  <xpath expr="//field[@name='x_cnpj']" position="attributes">
    <attribute name="widget">cnpj_lookup</attribute>
    <attribute name="lookup_map">razao_social:x_name</attribute>
  </xpath>
</data>
```

## API (precisa estar logado)

* `GET /api/br/cnpj/{cnpj}` (aceita com ou sem pontuação)
* `GET /api/br/cep/{cep}`

Resposta: `{"ok": true, "dados": {...}}` ou
`{"ok": false, "tipo": "invalido|nao_encontrado|offline", "mensagem": "…"}` com 422 / 404 / 503.

## No Python

```python
from mooduo.integrations.br_lookup import consultar_cnpj, consultar_cep, ConsultaErro

try:
    dados = consultar_cnpj("33.683.111/0002-80")
except ConsultaErro as e:
    print(e.tipo, e.mensagem)
```

Timeout de 5 s; cache em memória (CNPJ 24 h, CEP 7 dias). Nos testes, troque
`br_lookup.client_factory` por um `httpx.Client(transport=httpx.MockTransport(...))`.
