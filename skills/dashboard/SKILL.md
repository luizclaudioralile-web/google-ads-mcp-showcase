---
name: dashboard
description: Gera dashboard HTML interativo (padrão visual BrandGuard) a partir de JSON de análise CPC, Shield ou PDF/documento. Inclui deploy no Vercel. Chamado automaticamente por /cpc-analysis (Passo 9) e /shield-analysis (Passo 7).
---

# Skill: `/dashboard NomeDoCliente [opções]`

Gera um dashboard HTML interativo seguindo o padrão visual BrandGuard (referência canônica: `ads-mcp-server/stay_cloud_cpc_dashboard.html`) a partir de dados de análise. Faz deploy no Vercel por padrão.

---

## 1. Fontes suportadas

| Fonte           | Detecção                                       | Input esperado                     |
| --------------- | ---------------------------------------------- | ---------------------------------- |
| CPC Analysis    | `--type cpc` ou prefixo `cpc_data_*.json`      | `cpc_data_{slug}_{date}.json`      |
| Shield Analysis | `--type shield` ou prefixo `shield_data_*.json` | `shield_data_{slug}_{date}.json`   |
| PDF/documento   | `--type pdf` ou extensão `.pdf`                | Caminho do arquivo                 |

---

## 2. Argumentos

- **`NomeCliente`** (posicional): nome humano do cliente (ex: "Example Co", "Example Health").
- **`--json <arquivo>`**: caminho do JSON/PDF. Se omitido, busca o mais recente no diretório `ads-mcp-server/`.
- **`--type cpc|shield|pdf`**: tipo da fonte de dados. Default: auto-detectar pela extensão/prefixo.
- **`--no-deploy`**: pula deploy no Vercel, apenas gera o arquivo local.
- **`--password <pwd>`**: sobrescreve a senha padrão.
- **`--logo <url>`**: sobrescreve a logo descoberta.
- **`--color <#HEX>`**: sobrescreve a cor primária descoberta.

**Exemplos de invocação:**

```
/dashboard Example Client
/dashboard "Example Co" --json cpc_data_stay_cloud_09_04_2026.json
/dashboard "Example Health" --type shield --no-deploy
/dashboard BrandX --color "#00A651" --logo "https://brandx.example/logo.svg"
```

---

## 3. Passos de execução

### Passo 1 — Parse

Extraia argumentos da invocação e detecte o tipo automaticamente se `--type` foi omitido:

- Prefixo `cpc_data_` → tipo `cpc`
- Prefixo `shield_data_` → tipo `shield`
- Extensão `.pdf` → tipo `pdf`

Se `--json` não foi fornecido, busque o arquivo mais recente:

```bash
ls -t ads-mcp-server/{type}_data_*{slug}*.json 2>/dev/null | head -1
```

Onde `{slug}` é o nome do cliente em lowercase, sem acentos e sem espaços. Se nenhum arquivo for encontrado, informe o usuário e peça o caminho.

---

### Passo 2 — Leitura dos dados

- **JSON**: `json.load()` direto no arquivo.
- **PDF**: Read multimodal para extrair tabelas, KPIs e bullets. **Nunca inventar números** — usar apenas o que está no documento.

---

### Passo 3 — Branding dinâmico

#### Cor primária

Ordem de precedência:

1. `--color` (argumento explícito)
2. WebFetch no site oficial do cliente → extrair `<meta name="theme-color">`
3. WebSearch `"{cliente} brand color hex"`
4. Fallback: `#192840`

#### Logo

Ordem de precedência:

1. `--logo` (argumento explícito) → `{type: "img", url: "<url>"}`
2. WebFetch no site oficial → SVG/PNG em alta resolução do header → `{type: "img", url: "<url>"}`
3. Font Awesome plausível conforme setor do cliente → `{type: "icon", icon_class: "fas fa-..."}`
4. Fallback: `{type: "letter", letter: "<primeira letra uppercase>", bg: "<primary color>"}`

**Opções extras para `type: "img"`:**
- `"no_invert": true` — desabilita o filtro `brightness(0) invert(1)` que converte a imagem para branco. Usar quando a imagem já tem cores adequadas para o header (ex: logo branco sobre fundo da cor da marca).
- `"hide_name": true` — não exibe `<span>ClientName</span>` após a imagem. Usar quando a imagem do logo já contém o nome da marca (evita duplicação tipo "BrandX BrandX").

#### Senha

Ordem de precedência:

1. `--password` (argumento explícito)
2. `{ClientPascalCase}BrandGuard` — remover espaços e acentos antes de compor PascalCase.

Exemplos:

| Cliente      | Senha gerada          |
| ------------ | --------------------- |
| Example Co   | `ExampleCoBrandGuard`    |
| Example Health     | `ExampleHealthBrandGuard`      |
| Example Client    | `ExampleClientBrandGuard`    |

---

### Passo 4 — Montar `spec.json`

#### Regras de formatação

**TODOS** os campos textuais destinados a display devem vir pré-formatados em pt-BR **ANTES** de gravar o spec. Convenções de números:

| Valor bruto                        | Campo spec         |
| ---------------------------------- | ------------------ |
| `1234.56` (BRL)                    | `"R$ 1.234,56"`    |
| `0.396` (pct sinalizado)           | `"+39,6%"`         |
| `0.9734` (pct neutro)              | `"97,34%"`         |
| `12345` (inteiro c/ milhar)        | `"12.345"`         |
| `"BRAND_KEYWORDS"` (SCREAMING)     | `"brand keywords"` |
| `"comprar tênis  "` (termo)        | `"comprar tênis"`  |

#### Humanização de termos técnicos do Google Ads

Ao transcrever bullets/resumos (ex: `executive_summary`, `config_issues.detail`), **humanize os identificadores técnicos** antes de gravar no spec:

| Termo cru da API/JSON                 | Como escrever no spec                         |
| ------------------------------------- | --------------------------------------------- |
| `LAST_MONTH`                          | `mês anterior`                                |
| `LAST_30_DAYS`                        | `últimos 30 dias`                             |
| `LAST_7_DAYS`                         | `últimos 7 dias`                              |
| `TARGET_IMPRESSION_SHARE`             | `Target Impression Share` (capitalizado)      |
| `MAXIMIZE_CLICKS`                     | `Maximize Clicks`                             |
| `MAXIMIZE_CONVERSIONS`                | `Maximize Conversions`                        |
| `MANUAL_CPC` / `ENHANCED_CPC`         | `Manual CPC` / `Enhanced CPC`                 |
| Nomes de campanha (`C01_Search_...`)  | `<code>C01_Search_Branded_Exata_SR</code>` — envolver em `<code>` para sinalizar identificador técnico |
| Grupos (`CJ02_Frase`)                 | `<code>CJ02_Frase</code>`                     |

Objetivo: o leitor final é um gestor/cliente, não um engenheiro. Identificadores técnicos (nomes de campanha, IDs) podem aparecer, mas marcados como código para não quebrar a leitura.

#### Padrão `summary-banner` — sub com valor anterior

Cada item do `summary-banner` deve ter `sub` no formato:

```
"Anterior: {valor_formatado} · ▲ {var%}"   ← se métrica piorou
"Anterior: {valor_formatado} · ▼ {var%}"   ← se métrica melhorou
"Anterior: {valor_formatado} · estável"    ← variação ≤ 1%
```

Use ▲ (U+25B2) para piora e ▼ (U+25BC) para melhora. **Direção depende da métrica**: CPC subindo = piora (▲ vermelho); conversões subindo = melhora (▼ verde). Se for um dado de contexto sem comparativo (ex: "Data de inflexão"), use sub descritivo (`"degrau permanente"`, `"spike isolado"`).

#### Padrão `kpi-cards` — sub descritivo

O `sub` de cada KPI card deve ser uma **frase curta explicativa**, não repetição do label nem abreviação. Evite termos técnicos crus.

Bons exemplos:
- label: `"Orçamento Diário"`, value: `"R$ 200,00"`, sub: `"Sem limitação por budget"`
- label: `"Estratégia de Lance"`, value: `"Target Imp. Share"`, sub: `"Automático — lances ajustados por IS alvo"`
- label: `"IS Perdido (Rank)"`, value: `"34,23%"`, sub: `"Perdido por classificação (concorrência)"`

Ruins (evitar):
- sub: `"TIS"` — abreviação sem contexto
- sub: `"C01 Search Branded"` — identificador técnico cru como descritor
- sub: `"ALTA"` — categoria sem explicação

#### Campo `title` opcional em blocos

Qualquer bloco pode ter `title` (string) e `icon` (Font Awesome class) opcionais. O renderer emite um `<h3 class="block-heading"><i class="..."></i>{title}</h3>` acima do bloco. Útil para agrupar contextualmente. Exemplo:

```json
{ "type": "kpi-cards", "title": "Contexto da Campanha", "icon": "fas fa-cog", "items": [...] }
```

**Não funciona** em `chart-*` (charts já têm título interno), `alert-box`, `html-block`, `table-sortable`, `opportunity-list` (esses têm title próprio via campo `title` regular).

#### Campos opcionais específicos por tipo de bloco

##### `kpi-cards` — item com valor textual longo
Para valores textuais (nomes de campanha, estratégias) que estourariam o `font-size: 28px` padrão, usar `value_size: "text"` → renderer aplica classe `kpi-card--text` (font-size 18px).
```json
{ "label": "Campanha Ativa", "value": "C01_Search_Branded", "sub": "Tipo Search · match exato", "value_size": "text" }
```

##### `kpi-cards` — sub como badge pill colorido
Para destacar variações diretamente no sub (ex: "▲ +63,8% vs período anterior" em pill vermelha), usar `sub_style: "badge-red"|"badge-green"|"badge-gray"`:
```json
{ "label": "CPC após inflexão", "value": "R$ 1,13", "sub": "▲ +63,8% vs período anterior", "sub_style": "badge-red" }
```

##### `issue-cards` — severity
Cada item aceita `severity: "ALTA"|"MÉDIA"|"BAIXA"` → renderer aplica classe `severity-alta|media|baixa` (border-left colorido vermelho/laranja/amarelo) + emite badge de severidade no canto direito do header. Nome da campanha em `campaign` vira badge com ícone 📢.
```json
{ "campaign": "C01_Search_Branded_Exata_SR", "severity": "ALTA", "problem": "Estratégia inadequada", "detail": "..." }
```

##### `correlation-table` — tendência e subtítulo
Cada `row` aceita `trend: "up"|"down"|"flat"` → ícone circular colorido (▲ vermelho / ▼ verde / ● cinza) antes da variação. Campo `variacao_sub` adiciona subtítulo abaixo da variação.
```json
{ "trend": "up", "variacao": "CPC +39,6%", "variacao_sub": "exampleco", "causa": "...", "evidencia": "...", "acao": "..." }
```
O CSS da correlation-table emite fundo colorido diferente por coluna (rosa/amarelo/azul/verde claros) automaticamente.

##### `chart-*` — anotações (inflexão, linha de referência, zona sombreada)
4 campos opcionais no bloco (não no `config`):
- **`inflection_dates: ["26/03", "28/03"]`** — destaca datas específicas com pontos vermelhos maiores. Labels devem casar com `config.data.labels` (mesmo formato).
- **`reference_line: {"value": 0.53, "label": "CPC anterior"}`** — linha horizontal tracejada com label na posição start. Cor cinza por padrão.
- **`shaded_zone: {"from": "26/03", "to": null}`** — box sombreada do X `from` em diante (ou até `to` se informado). Cor `rgba(231,76,60,0.06)` por padrão (vermelho sutil).
- **`explanation`** — string HTML (permitir `<span>`) emitida em `<p class="chart-explanation">` acima do canvas. Útil para legenda como "Pontos vermelhos = inflexão | Linha tracejada = CPC anterior".

O plugin `chartjs-plugin-annotation@3` já está carregado no shell. O renderer traduz os campos para o formato do plugin.

Exemplo completo:
```json
{
  "type": "chart-mixed", "id": "chart_cpc_daily",
  "title": "CPC Diário — exampleco",
  "explanation": "<span class=\"legend-dot\"></span>Pontos vermelhos = inflexão &middot; - - - Linha tracejada = CPC anterior (R$ 0,53)",
  "inflection_dates": ["26/03", "28/03", "04/04", "05/04", "09/04"],
  "reference_line": { "value": 0.53, "label": "CPC anterior: R$ 0,53" },
  "shaded_zone": { "from": "26/03" },
  "config": { ...Chart.js config... }
}
```

**Exceção de formatação**: blocos `chart-*` recebem **números brutos** em `config.data.datasets[*].data`. O Chart.js formata via `callbacks.label` / `ticks.callback` no próprio config.

---

#### 4a. Mapeamento CPC → spec (5 abas fixas)

**Input**: `cpc_data_{slug}_{date}.json` com keys: `client`, `customer_id`, `analysis_date`, `period_current`, `period_previous`, `brand_keywords`, `thresholds`, `executive_summary`, `variations`, `daily_timeline`, `config_issues`, `cannibalization`, `search_term_variations`, `correlation_matrix`, `opportunities`, `manual_checks`, `context`.

**IMPORTANTE**: ignorar `manual_checks` — decisão do projeto.

##### Aba 1 — Visão Geral

- **id**: `"overview"`
- **icon**: `"fas fa-chart-pie"`
- Blocos (nesta ordem, **todos obrigatórios**):
  1. `summary-banner` com 4 items: CPC médio, IS, Custo/Conv, Data de inflexão. **Cada sub no padrão "Anterior: X · ▲/▼ Y%"**.
  2. `evolution-cards` com cada variação principal de `variations` (CPC, IS, Custo/Conv) como card "from → to" + badge colorido de severidade. **NÃO remover**: summary-banner e evolution-cards são complementares (banner = hero numérico, cards = transição antes/depois).
  3. `alert-box` com `variant: "auto"` (renderiza dark) — `title: "Resumo Executivo"`, bullets de `executive_summary` humanizados.
  4. `kpi-cards` **com `title: "Contexto da Campanha"` e `icon: "fas fa-cog"`** — cards de contexto operacional (Campanha Ativa, Estratégia de Lance, Orçamento Diário, Quality Score, IS Perdido Rank, IS Perdido Budget). Valores textuais longos (nome de campanha, estratégia) usam `value_size: "text"`.

##### Aba 2 — Evolução CPC

- **id**: `"evolution"`
- **icon**: `"fas fa-chart-line"`
- Blocos:
  1. `kpi-cards` com 3 cards descritivos: "CPC médio — antes da inflexão (11/03 a 25/03)" (sub: "N dias · Média estável"), "CPC médio — após inflexão (26/03 a 09/04)" (sub: "▲ +XX,X% vs período anterior" **com `sub_style: "badge-red"`**), "Data de inflexão detectada" (sub: 'Padrão "degrau" — elevação permanente do patamar de CPC'). **Usar kpi-cards, não evolution-cards** — os valores de antes/depois são independentes, não uma transição linear; e a descrição rica no sub exige espaço. Evolution-cards ficam na Visão Geral, não aqui.
  2. `chart-mixed` (line CPC + bar cliques) com `daily_timeline`. **Obrigatório**:
     - `explanation` com legenda no topo
     - `inflection_dates` com as datas de inflexão (bolinhas vermelhas)
     - `reference_line` no CPC do período anterior (linha tracejada)
     - `shaded_zone` começando na primeira data de inflexão (zona sombreada à direita)
  3. `alert-box` com `variant: "auto"` (renderiza light) — análise da inflexão.

##### Aba 3 — Diagnóstico

- **id**: `"diagnosis"`
- **icon**: `"fas fa-stethoscope"`
- Blocos:
  1. `issue-cards` **com `title: "Problemas de Configuração"` e `icon: "fas fa-triangle-exclamation"`** a partir de `config_issues`. Cada item com `campaign`, `severity` (ALTA/MÉDIA/BAIXA do JSON), `problem` (titulo), `detail`.
  2. `correlation-table` **com `title: "Matriz de Correlação"` e `icon: "fas fa-diagram-project"`** a partir de `correlation_matrix`. Cada row com `trend: "up"|"down"|"flat"` (derivar de sinal da variação), `variacao` (título curto tipo "CPC +39,6%"), `variacao_sub` (contexto tipo "exampleco"), `causa`, `evidencia`, `acao`.

**Referência visual canônica**: `ads-mcp-server/tests/fixtures/stay_cloud_spec.json` — é o template para CPC. Copie a estrutura antes de adaptar para outro cliente.

##### Aba 4 — Termos de Busca / Evolução Mensal

Duas variantes, usar conforme o contexto:

**Variante A — Termos de Busca** (análise com múltiplos termos):
- **id**: `"terms"`
- **icon**: `"fas fa-magnifying-glass"`
- **Se `search_term_variations` vazio** → aba com `blocks: []` (omitida automaticamente pelo renderer)
- Blocos:
  - `table-sortable` com top termos (colunas: Termo, CPC anterior, CPC atual, Delta%, Custo, Cliques)
  - `chart-bar` comparativo CPC anterior vs atual
  - `chart-doughnut` distribuição de custo

**Variante B — Evolução Mensal** (análise de keyword única — preferir quando há apenas 1 keyword):
- **id**: `"terms"` (mantém mesmo id para compatibilidade)
- **icon**: `"fas fa-magnifying-glass"`
- **label**: `"Evolução Mensal"`
- Blocos:
  - `table-sortable` com evolução mensal (colunas: Mês, CPC, CPA, CR, Conversões, Cliques, Custo, Concorrente share). A coluna Concorrente é opcional — incluir quando dados de Informações de Leilão foram fornecidos.
  - `chart-bar` CPC vs CPA mensal (mostra visualmente que CPC subiu mas CPA ficou estável)
  - `chart-bar` Taxa de Conversão mensal (mostra o CR acompanhando o CPC)

##### Aba 5 — Recomendações

- **id**: `"opportunities"`
- **icon**: `"fas fa-lightbulb"`
- Blocos:
  - `opportunity-list` a partir de `opportunities`. Cada item DEVE ter três campos:
    - `severity`: `"ALTA"` | `"MÉDIA"` | `"BAIXA"` (não usar `"CRÍTICA"` — ver Regra inviolável 6 em `/cpc-analysis`)
    - `title`: resumo curto da ação (≤ 80 chars), termina com ponto.
    - `description`: detalhamento completo. Se a recomendação tiver só uma frase, repetir o `title` em `description` (o renderer não tem fallback — title sem description ficará visualmente vazio).

**Como mapear `opportunities` (lista de strings emitida por `/cpc-analysis`) para esses campos:**
1. Extrair a tag entre colchetes (`[ALTA]`, `[MÉDIA]`, `[BAIXA]`) → `severity`
2. Pegar a primeira sentença (até o primeiro `". "`) → `title`
3. Usar o restante → `description`. Se não houver restante, copiar o `title` em `description`.

**Exemplo:**
```python
# opportunities[i] = "[ALTA] Testar separar campanha core de 'brandx' em exata. O cálculo usa 80% do CPC médio dos 14 dias."
{
  "severity": "ALTA",
  "title": "Testar separar campanha core de 'brandx' em exata.",
  "description": "O cálculo usa 80% do CPC médio dos 14 dias."
}
```

**Anti-padrão (NÃO fazer):**
```json
{ "severity": "ALTA", "text": "..." }   ← campo `text` não existe no contrato. Renderer ignora e o item sai sem texto visível.
```

---

#### 4b. Mapeamento Shield → spec (4-5 abas)

**Input**: `shield_data_{slug}_{date}.json` com keys: `quarterly`, `match_types`, `search_term_concentration`, `top10_search`, `pmax_dilution` (pode ser `null`), `opportunities`, `executive_summary`, etc.

##### Aba 1 — Visão Geral

- `kpi-cards` com % branded, conversões, cliques
- `alert-box` com `variant: "auto"` (renderiza dark) — resumo executivo

##### Aba 2 — Análise Trimestral

- `chart-bar` stacked Branded vs Não-Branded por trimestre a partir de `quarterly`

##### Aba 3 — Termos & Match Types

- `table-sortable` com `match_types`
- `table-sortable` com `top10_search`
- `alert-box` com `variant: "auto"` (renderiza light) — análise de concentração

##### Aba 4 — PMax

- `table-sortable` com diluição PMax
- **Se `pmax_dilution == null`** → aba com `blocks: []` (omitida automaticamente)

##### Aba 5 — Recomendações

- `opportunity-list` a partir de `opportunities`

---

#### 4c. Mapeamento PDF → spec (heurísticas)

Ler PDF via Read multimodal. Identificar padrões e mapear para blocos:

| Padrão encontrado no PDF                                         | Bloco gerado        |
| ---------------------------------------------------------------- | -------------------- |
| Tabela com colunas Variação/Causa/Evidência/Ação                 | `correlation-table`  |
| Lista com `[ALTA]` / `[MÉDIA]` / `[BAIXA]` / `[CRÍTICA]`       | `opportunity-list`   |
| Heading contendo "executivo\|summary\|sumário\|resumo"           | `alert-box` com `variant: "dark"` **EXPLÍCITO** |
| Demais listas de bullets                                         | `alert-box` com `variant: "auto"` (renderer resolve) |
| Outras tabelas                                                   | `table-sortable`     |
| 3-5 KPIs destacados no topo                                     | `summary-banner`     |
| Número + label + variação% + valor anterior                     | item em `evolution-cards` |
| Número + label isolado                                           | item em `kpi-cards`  |
| Campanha + problema + detalhe                                    | item em `issue-cards` |
| Série temporal                                                   | `chart-line` ou `chart-mixed` |
| Barras comparativas                                              | `chart-bar`          |
| Distribuição/proporção                                           | `chart-doughnut`     |
| Nada se encaixa                                                  | `html-block` (HTML raw) |

**Número de abas** = número de seções identificadas no PDF. Cada aba tem `id` em `snake_case` derivado do heading da seção.

---

### Passo 5 — Renderizar

Grave o spec via Write tool em `/tmp/spec_{slug}.json` (**NUNCA via `python -c`** — caracteres especiais são corrompidos pelo encoding do terminal Windows).

Execute o gerador:

```bash
cd "."
source ads-mcp-server/venv/Scripts/activate
python ads-mcp-server/dashboard_generator.py \
  --spec-file /tmp/spec_{slug}.json \
  --templates-dir .claude/skills/dashboard/templates \
  --output ads-mcp-server/dashboards/{slug}_dashboard.html
```

O renderer falha automaticamente se sobrar placeholder `{{[A-Z_]+}}` no output — isso é validação interna.

---

### Passo 6 — Deploy (se não `--no-deploy`)

```python
from vercel_deploy import deploy_to_vercel
url = deploy_to_vercel(output_path, client_name, period_label, report_type="cpc"|"shield"|"pdf")
```

Se `deploy_to_vercel()` lançar `EnvironmentError`, exiba a mensagem de erro e entregue apenas o arquivo local.

---

### Passo 7 — Output final

Exibir ao usuário:

```
Dashboard publicado:
   URL: <url retornada pelo Vercel>
   Senha: <password>
   Arquivo local: <caminho absoluto do HTML>
```

Se `--no-deploy` foi usado, omitir a linha de URL.

---

## 4. Política

Futuras skills que precisarem de dashboard devem invocar `/dashboard` explicitamente no fluxo — **nunca via hook**. Hooks causariam disparo duplicado em testes parciais.

---

## 5. Referências

- **Dashboard canônico**: `ads-mcp-server/stay_cloud_cpc_dashboard.html`
- **Fixture de spec para testes**: `ads-mcp-server/tests/fixtures/smoke_spec.json`
- **Templates do renderer**: `.claude/skills/dashboard/templates/`
