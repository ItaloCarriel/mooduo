# Teste grátis: site institucional

Branch isolada sobre o site comercial já aprovado (#399). O app público
não cria empresas, não tem acesso ao Docker, não grava PII localmente e
não envia e-mail. Somente encaminha uma solicitação via TLS e Bearer para
o serviço Cloud, que precisa aplicar validação independente, antiabuso
durável, confirmar o email, provisionar em homologação e expirar o teste.
As PRs #400 (chat) e #401 (páginas dos módulos) permanecem separadas;
integrar depois sobre a mesma base preservando suas alterações.

## Habilitação (não realizada)

- `MOODUO_SITE_TRIAL_ENABLED=1` no serviço público.
- `MOODUO_SITE_TRIAL_URL=https://cloud.mooduo.com.br/internal/trials`
  (único destino HTTPS autorizado, sem redirects).
- `MOODUO_SITE_TRIAL_TOKEN_FILE`: arquivo absoluto de segredo, 0400/0600,
  sem symlink, token aleatório de 32–256 caracteres A-Za-z0-9_-. Só
  o serviço público encaminhador e o serviço Cloud conhecem sua credencial.
- `MOODUO_SITE_TRIAL_MODULES`: allowlist de módulos conforme Cloud,
  separados por vírgula, sem espaços. Apenas categorias previamente
  autorizadas; MCP/WhatsApp e módulos de administração ficam fora.
- Publicação vigente com páginas /privacidade e /termos; hashes dos
  textos legais no aceite.json, o Cloud valida hashes autorizados.
- Somente após teste de ponta a ponta certificado, habilitar
  `MOODUO_SITE_TRIAL_PUBLIC_CTA=1` no publicador da base central e gerar
  novo snapshot; troca o CTA "Ver a demonstração" por "Testar grátis por
  3 dias". O restante do layout nativo permanece intacto.

## Contrato

POST interno HTTPS, JSON:

```json
{
  "company": {"cnpj":"11222333000181","razao_social":"Empresa fictícia","nome_fantasia":"Teste","uf":"RO","municipio":"Porto Velho","ramo":"servicos","telefone":"69999990000"},
  "modules":["mooduo_service"],
  "owner":{"nome":"Pessoa fictícia","email":"cliente@example.invalid"},
  "consent_revision":{"privacy":"sha256 64 hex","terms":"sha256 64 hex"},
  "idempotency_key":"d5a20299-ec28-4fdc-a7ed-26a8a78d6dfa"
}
```

Cloud responde HTTP 202 com request_id opaco, inclusive duplicado, sem
revelar existência de CNPJ/e-mail e sem senha, URL de acesso ou token de
ativação. Qualquer falha fica sem confirmação de criação; o navegador
não recebe credenciais. Nenhuma tentativa cega automática.
O backend resolve código IBGE a partir de UF/município e somente
provisiona quando válido; não confiar no lookup do navegador.

## Segurança e escopo

O site exige Origin fixo, cookie Secure/HttpOnly/SameSite Strict e CSRF
HMAC ligado à revisão legal, janela de 30 min. Limites de corpo,
parâmetros, consentimento, CNPJ, ramo, módulos, e-mail e telefone.
Limite IP apenas defesa adicional por processo; não confiar em header
X-Forwarded-For arbitrário. Provisionador Cloud precisa de rate limit
durável, confirmação e deduplicação; é indispensável antes de habilitar.
CNPJ via integração existente Minha Receita (campos públicos mínimos,
fallback manual); nem e-mail nem telefone da empresa consultada retornam
ao navegador. Integração real externa exige política de egress e
permissões aprovadas no site. Não se promete vínculo de CNPJ pelo lookup.

A UI mostra confirmação genérica após aceitação. Link efetivo, envio,
primeiro acesso, expiração 72h e email resend são responsabilidade
do Cloud e não simulados neste PR. Endereço de instância gerado
automaticamente após validação, não exposto ou enumerável na solicitação.
Validação manual do visual 1440/390 e integração real em homologação
ainda obrigatórias antes de publicar. Não foi feito deploy, envio ou
provisionamento.

A sessão usa UUID v4 aleatório em 32 caracteres hexadecimais (formato
compacto aceito pelo Cloud), e rejeita cookies legados incompatíveis. A
resposta Cloud deve conter `accepted: true` e `request_id` em 64 hex,
sem credencial. Ensaio cruzado local com os dois projetos, banco SQLite
de teste, transporte simulado sem rede e verificador sintético: POST do
wizard aceita no núcleo Cloud, reserva exclusiva do e-mail, confirmação
de uso único, reserva/ativação fictícia, bloqueio ao vencer 72 horas.
Não é validação de SMTP, gateway ou provisionamento Docker real.

Teste de navegador Chromium real opt-in:
`MOODUO_TEST_CHROMIUM=/caminho/chromium pytest tests/test_site_trial.py -k chromium`.
O teste abre 1440 e 390 px, chama lookup sintético, passa as três
etapas e submete o formulário com JS real. Com `Referrer-Policy:
no-referrer` a navegação POST do Chromium tinha Origin null e a
proteção CSRF corretamente recusava. O ajuste para `same-origin`
preserva Origin legítimo sem enviar referer a domínio externo; o
backend continua recusando Origin null/externo. Sem conexão de rede
real ou envio; assets/snapshot de tema são nativos.
