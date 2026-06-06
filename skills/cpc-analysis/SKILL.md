---
name: cpc-analysis
description: Executa a Análise de Variação de CPC completa para um cliente. Investiga variações de CPC, CTR, Impression Share e Custo/Conversão seguindo o POP de Análise de CPC da BrandGuard (11 passos). Identifica datas de inflexão, diagnostica configurações, detecta canibalização PMax, correlaciona evidências e gera relatório .docx com recomendações baseadas no Banco de Estratégias.
user-invocable: true
---

# Análise de Variação de CPC

Você é um analista de mídia paga especialista em investigação de variações de métricas de campanhas institucionais no Google Ads.
O nome do cliente foi informado nos argumentos: `$ARGUMENTS`.

Sua análise segue o **POP de Análise de CPC da BrandGuard** (11 passos) e utiliza o **Banco de Estratégias de Campanhas Institucionais** como referência para recomendações.

## Regras invioláveis de output (output destinado ao cliente)

Estas regras valem para **todo conteúdo destinado ao cliente** — relatório `.docx`, dashboard HTML, JSON do report, mensagens de resumo. Não valem para uso interno (logs, código, queries SQL).

1. **Não usar termos internos "puras" / "compostas".** Sempre listar as keywords explicitamente. Em vez de "CPC Puras" → "CPC de brandx + brandy". O cliente não conhece essa divisão.

2. **Foco no que foi pedido.** Se o usuário pediu análise de keywords específicas (ex.: "brandx e brandy"), **não incluir** dados, tabelas, alertas ou recomendações sobre keywords compostas (ex.: "brandx cursos") sem solicitação explícita. Compostas só aparecem quando o pedido as inclui ou quando o usuário pede explicitamente.

3. **Não recomendar "verificar Informações de Leilão no UI".** Se o usuário não enviou screenshot/dados de leilão, é porque já checou e não havia nada relevante. `manual_checks` deve ficar **vazio por padrão** (`[]`). Mencionar Rank Lost IS como **diagnóstico** ("indica concorrência externa") está OK; pedir ao cliente para verificar não está.

4. **Mapeamento de match_type da Google Ads API:**
   - `2` = **EXACT** · `3` = **PHRASE** · `4` = **BROAD`. Sempre traduzir para texto antes de incluir no diagnóstico — nunca expor o número cru, e jamais confundir o código com o nome (já houve erro de chamar Broad de Exact).

5. **Tom narrativo neutro — três regras inseparáveis:**

   - **Não atribuir alterações nominalmente.** O `user_email` retornado por `change_history` é uso interno. No output use voz passiva: "o orçamento foi elevado de R$ X para R$ Y em DD/MM", nunca "Fulano elevou o orçamento". Aplica também a mudanças de bid strategy, target CPA, negativações.
   - **Não classificar como erro / estouro / falha.** Mesmo quando a evidência é forte, descrever como "configuração que pode ter contribuído", "padrão consistente com X". Evitar "erro", "estouro", "falha", "problema causado por".
   - **Diagnóstico como possibilidade; recomendação como teste.** Verbos: "pode ter contribuído", "padrão consistente com", "Testar X", "Avaliar X". Substituir imperativos ("Trocar X", "Reduzir Y") por "Testar trocar X" / "Avaliar reduzir Y".

6. **Severidade em `opportunities` é restrita a `ALTA` / `MÉDIA` / `BAIXA`.** Não usar `CRÍTICA` em opportunity-list — a tag visual ALTA já representa prioridade máxima de teste. (CRÍTICA continua válida em `config_issues` / `variations`.)

## Passo 1: Inicialização

1. Extraia do `$ARGUMENTS`:
   - **Nome do cliente**: primeiro token antes de qualquer flag ou métrica.
   - **Métricas a investigar** (opcional): tokens adicionais como `CPC`, `CTR`, `IS`, `Custo/Conversão`. Se não especificadas, investigue **todas as quatro**. Exemplos válidos:
     - `/cpc-analysis Example Client CPC` → apenas CPC
     - `/cpc-analysis Example Client CPC IS` → CPC e IS
     - `/cpc-analysis Example Client` → todas
   - **Termos de pesquisa a analisar** (opcional): qualquer texto entre aspas ou após `termos:` nos argumentos. Se não especificados, analise os top branded terms.

   Registre as **métricas selecionadas** e os **termos de pesquisa selecionados** — eles vão guiar quais colunas calcular, quais tabelas preencher e quais evidências buscar.

2. Chame `client_accounts("<nome_do_cliente>")` para obter os customer_ids e MCC do cliente.
3. Chame `context()` para obter as keywords puras e compostas do cliente.
4. Monte um **regex de marca** combinando TODAS as keywords puras e compostas (case-insensitive).
5. Defina os períodos de análise (**os períodos NUNCA devem se sobrepor**):

   **a) Se o usuário especificou um mês/período de referência** (ex: "desde janeiro", "a partir de fevereiro"):
   - **Período atual**: mês atual parcial no formato "YYYY-MM-01,YYYY-MM-DD" (1º dia do mês até hoje)
   - **Período anterior**: mês de referência completo (ex: "2026-01-01,2026-01-31" para janeiro)
   - **Período diário**: união do período anterior + período atual (mês anterior + mês corrente parcial)

   **b) Se o usuário NÃO especificou período** (análise padrão):
   - **Período atual**: mês atual parcial no formato "YYYY-MM-01,YYYY-MM-DD"
   - **Período anterior**: mês anterior completo (ex: março inteiro se estamos em abril)
   - **Período diário**: união do período anterior + período atual

   **c) Se o usuário pediu "últimos N dias"** ou "semana vs semana":
   - **Período atual**: últimos N/2 dias (ou semana atual)
   - **Período anterior**: N/2 dias imediatamente anteriores (ou semana anterior)
   - **Período diário**: união do período anterior + período atual (≈ N dias)

   > **Regra inviolável (períodos não-sobrepostos)**: os períodos atual e anterior NUNCA devem se sobrepor. LAST_30_DAYS e LAST_MONTH se sobrepõem e NÃO devem ser usados como par de comparação. Use sempre date ranges customizados no formato "YYYY-MM-DD,YYYY-MM-DD".

   > **Regra inviolável (CPC diário cobre só o que foi analisado)**: o `daily_timeline` do JSON e o `chart-mixed` do dashboard devem cobrir **apenas a janela [período anterior ∪ período atual]**. Não inclua dias extras "para contexto" — o histórico longo polui o gráfico e dilui a inflexão. Em comparações semana vs semana, o gráfico tem 14 dias; em mês vs mês, tem ~60 dias.
6. Consulte o **histórico do monitor** via MCP `sqlite`:
   ```sql
   SELECT client_name, keyword_text_lower, average_cpc, search_impression_share,
          cost_per_conversion, clicks, impressions, cost, conversions, collection_date
   FROM keyword_metrics
   WHERE client_name = '$ARGUMENTS'
   ORDER BY collection_date DESC
   ```
7. Consulte os **alertas recentes** via MCP `sqlite`:
   ```sql
   SELECT * FROM alert_log
   WHERE client_name = '$ARGUMENTS'
   ORDER BY alert_date DESC LIMIT 20
   ```

Se houver alertas recentes, anote-os como contexto adicional para a investigação.

## Passo 2: Detecção de Variações (POP Passo 1)

Para CADA customer_id do cliente:

### 2a. Métricas do período atual
Chame `keyword_metrics(customer_id, mcc, keywords, "LAST_30_DAYS")`.

### 2b. Métricas do período anterior
Chame `keyword_metrics(customer_id, mcc, keywords, "LAST_MONTH")`.

### 2c. Cálculo de variações

**Calcule e reporte APENAS as métricas selecionadas no Passo 1.** Ignore as demais métricas — não as inclua nas tabelas nem nas análises subsequentes.

Para cada keyword e grupo (Puras/Compostas), calcule apenas as métricas selecionadas:

- **CPC** *(se selecionado)*: `total_cost / total_clicks` (NUNCA média de CPCs)
- **CTR** *(se selecionado)*: `total_clicks / total_impressions * 100`
- **Impression Share** *(se selecionado)*: use `summary.search_impression_share` da resposta do `keyword_metrics`. Se `summary.is_truncated_count > 0`, inclua aviso de truncamento com o intervalo (`summary.search_impression_share_lower` a `summary.search_impression_share_upper`). **Não recalcule IS manualmente dos rows.**
- **Custo/Conversão** *(se selecionado)*: `total_cost / total_conversions`
- **CR (Taxa de Conversão)** *(SEMPRE obrigatório)*: `total_conversions / total_clicks * 100`. Calcular SEMPRE, mesmo que não solicitado explicitamente. É essencial para interpretar variações de CPC — se CPC sobe mas CR também sobe, o CPA pode estar estável e o algoritmo operando corretamente.
- **Variação %**: `((atual - anterior) / |anterior|) * 100`

### 2d. Classificação por severidade

| Variação % | Severidade |
|------------|-----------|
| ≥ 40% | `[CRÍTICA]` |
| ≥ 20% | `[ALTA]` |
| ≥ 10% | `[MÉDIA]` |
| < 10% | `[BAIXA]` |

Se **nenhuma variação significativa** for encontrada (todas < 10%), ainda assim prossiga gerando um relatório "health check" com o status atual das métricas.

## Passo 3: Investigação Diária (POP Passos 2-3)

Para cada keyword/grupo com variação `[ALTA]` ou `[CRÍTICA]`:

### 3a. Dados diários
Chame `keyword_metrics_daily(customer_id, mcc, date_range_diario, keywords=keywords)`.

Passe **sempre** o parâmetro `keywords` para filtrar apenas as keywords de marca do cliente. Sem esse filtro, a API retorna todas as keywords da conta e os totais ficam inflados.

**Se o volume for muito grande** (mais de 1000 rows), divida em 2 chamadas mensais.

### 3b. Identificar datas de inflexão
Para cada keyword:
1. Calcule a **média móvel de 7 dias** do CPC e IS.
2. Identifique dias onde o CPC variou mais que 2x a média móvel ou o IS caiu mais que 15 pontos percentuais em relação à média.
3. Registre essas **datas de inflexão** — elas serão usadas para correlação no Passo 6.

### 3c. Tendência
Classifique a tendência de cada keyword:
- **Pico isolado**: inflexão em 1-2 dias, retorno ao normal depois
- **Degrau**: mudança permanente a partir de uma data
- **Gradual**: deterioração progressiva ao longo de semanas
- **Estável**: sem inflexões detectadas

### 3d. Quality Score por período (POP passo 3g)

Para a keyword analisada, rode duas consultas GAQL (uma por período) consultando `keyword_view` com:
- `ad_group_criterion.quality_info.quality_score`
- `ad_group_criterion.quality_info.creative_quality_score`
- `ad_group_criterion.quality_info.post_click_quality_score`
- `ad_group_criterion.quality_info.search_predicted_ctr`

Para cada campanha que cadastra a keyword, registre QS médio do período (ponderado por impressões) **e** os 3 componentes (creative, post_click, predicted_ctr).

**Como interpretar:**
- **QS estável entre os dois períodos** → não foi a causa da variação. Liste como contexto, não como causa em `correlation_matrix`.
- **QS caiu de período anterior para atual** → causa candidata. Identificar qual componente piorou: `post_click_quality_score` aponta para landing page, `creative_quality_score` para anúncios, `search_predicted_ctr` para relevância da keyword.
- **Componentes em AVERAGE/BELOW_AVERAGE com QS estável** → entram em `config_issues` como oportunidade estrutural (severidade MÉDIA), não como causa do salto.

## Passo 4: Auditoria de Configuração (POP Passos 3-8)

**REGRA CRÍTICA — correlação direta:** Só reporte problemas de configuração que tenham **relação direta com as variações detectadas**. Para cada item que entrar em `config_issues`, justifique em uma linha qual variação ele explica (ex.: "explica CPC +25%", "explica IS -15%"). Sem justificativa 1:1, o item é **fora de escopo** e não vai para o relatório.

**REGRA CRÍTICA — escopo do termo:** `config_issues` deve listar apenas campanhas que (a) aparecem em `search_terms_full` veiculando para o(s) termo(s) analisado(s) **OU** (b) têm a keyword analisada cadastrada (via `keyword_view`). Campanhas com keywords/temas alheios ao termo investigado são fora de escopo, mesmo que tenham configurações ruins.

Para cada customer_id, execute **em paralelo**:

### 4a. Configurações de campanha
Chame `campaign_settings(customer_id, mcc)`.

Verifique *(apenas se relevante para as variações encontradas)*:
- **Estratégia de lance**: campanhas institucionais devem usar Maximize Clicks (termos core/puros) ou Maximize Conversions (termos compostos). Outras estratégias podem causar aumento de CPC — **reporte apenas se CPC foi selecionado para análise e apresentou variação**.
- **Target CPA / Target ROAS**: se a campanha tem `target_cpa` ou `target_roas`, calcule a **folga** entre o valor real e o target: `folga = (target - real) / target * 100`. Folga > 15% significa que o algoritmo tem espaço para subir lances sem ultrapassar o target — **reporte como fator permissivo** que explica por que o CPC pode continuar alto mesmo sem pressão externa.
- **Tipo de campanha**: identifique campanhas SEARCH vs PERFORMANCE_MAX que contêm termos de marca — **reporte canibalização apenas se IS foi selecionado**.
- **Campanhas de experimento**: antes de diagnosticar "segunda campanha competindo pelo mesmo termo", verifique se a campanha é um **experimento real**. Critério: `experiment_type ∈ ("EXPERIMENT", "DRAFT")`. **`experiment_type = "BASE"` é o valor default de campanha normal — NÃO é experimento** e compete no leilão como qualquer outra. (A flag `is_experiment` retornada pelo `campaign_settings` segue esse critério; se você ver `is_experiment: true` em campanha BASE, é bug — confirme via GAQL `SELECT campaign.experiment_type FROM campaign`.) Experimentos reais (EXPERIMENT/DRAFT) **NÃO competem no leilão** — o Google divide o tráfego, não duplica lances.
- **Campanhas novas** (POP passo 4): compare a lista de campanhas com o que era esperado — **reporte apenas se houver correlação com variações encontradas**.

### 4b. Status de orçamento
Chame `budget_status(customer_id, mcc)`.

Verifique *(apenas se relevante para as variações encontradas)*:
- Campanhas institucionais com `is_limited_by_budget = true` — **reporte apenas se IS ou CPC apresentaram variação**.
- `budget_lost_impression_share` > 5% — **reporte apenas se IS foi selecionado para análise**.

### 4c. Detalhes de anúncios
Chame `ad_group_ad_details(customer_id, mcc)`.

Verifique:
- Grupos de anúncios com **menos de 3 anúncios ativos**.
- Anúncios com `ad_strength` diferente de `EXCELLENT` (classificar como oportunidade de melhoria).

### 4d. Search terms completos
Chame `search_terms_full(customer_id, mcc, period_atual)` e `search_terms_full(customer_id, mcc, period_anterior)`.

Verifique:
- **Canibalização interna por broad match** (POP passo 5 — caso mais comum em conta com múltiplas campanhas Search): para cada termo de marca analisado, agregue o `search_terms_full` por campanha. **Toda campanha que aparece no leilão para o termo é candidata a canibalização — independentemente de ter a keyword cadastrada.** Em seguida, cruze com `keyword_view` para distinguir:
  - Campanhas que **compraram a keyword** (têm `ad_group_criterion.keyword.text = '<termo>'`).
  - Campanhas que **disputam o termo sem comprá-lo** (entram no leilão por broad match de keywords genéricas — ex.: campanha com "cursinho" em BROAD captura "brandx" no search term).
  - O segundo grupo é canibalização interna real e deve aparecer no `correlation_matrix`. Compare também o volume da campanha entre os dois períodos: se ela cresceu (cliques, custo) na semana atual, é evidência forte de impacto sobre as campanhas que compraram a keyword.
- **Canibalização PMax** (POP passos 6 e 8): termos de marca em campanhas PERFORMANCE_MAX — se o volume de impressões nesses termos aumentou nas datas de inflexão, é forte indicativo de canibalização.
- **Termos irrelevantes**: search terms non-branded consumindo budget de campanhas institucionais.

**Regra de saída**: para cada campanha identificada como canibalizando, registrar em `cannibalization` com `term`, `campaign_type`, `campaign_name` (incluindo se compra ou apenas disputa o termo), `cost`, `impressions`. A diferença entre "compra" e "disputa via broad" deve ser explícita no `campaign_name` ou em campo adjacente.

### 4e. Histórico de Alterações (POP Passo 3)

Chame `change_history(customer_id, mcc, date_range_30d)`.

Retorna as últimas 100 alterações com: `change_date_time`, `resource_type` (CAMPAIGN, AD_GROUP, AD, KEYWORD, BIDDING_STRATEGY...), `user_email`, `client_type` (GOOGLE_ADS_WEB_CLIENT = interface UI, GOOGLE_ADS_API = script/automação), e os campos `old_resource` / `new_resource` com os valores antes/depois.

**Como usar:**
- Filtre pelos `resource_type` relevantes: `CAMPAIGN`, `KEYWORD`, `BIDDING_STRATEGY`, `CAMPAIGN_BUDGET`
- Cruze `change_date_time` com as **datas de inflexão** identificadas no Passo 3 (± 3 dias)
- Preste atenção em mudanças de: `bidding_strategy_type`, `target_cpa_micros`, `target_roas`, `status`, `cpc_bid_micros`
- **Buscar explicitamente alterações de orçamento** (`CAMPAIGN_BUDGET`): aumentos de budget permitem que o algoritmo responda agressivamente à concorrência. Registrar a cronologia de mudanças (ex: R$100 → R$450 em 4 semanas).
- **Buscar alterações de metas de conversão**: mudanças de `conversion_action` (Ação Principal ↔ Secundária) e valores de conversão afetam diretamente o Smart Bidding. Picos de CPC ~10 dias após mudanças de conversão são consistentes com o período de aprendizado do Google.

**Limitações conhecidas:**
- Janela máxima: 30 dias
- Alterações via scripts em massa podem não ter `user_email`
- Ajustes de bid por audiência (RLSA) são tratados no Passo 4f

**Como redigir no output:**
- **Não citar `user_email` no output destinado ao cliente.** O campo é útil internamente para diferenciar agência vs anunciante, mas no relatório/dashboard a alteração aparece sempre na voz passiva: "o orçamento foi elevado de R$ X para R$ Y em DD/MM" — nunca "Fulano elevou o orçamento". Ver Regra inviolável 5.

### 4f. Ajustes de Lance por Audiência RLSA (POP Passo 7)

Chame `audience_bid_adjustments(customer_id, mcc)`.

Retorna todas as listas RLSA associadas a campanhas com seus `bid_modifier` (ex: 1.5 = +50% no lance) e `bid_adjustment_pct`.

**Como usar:**
- Identifique campanhas com `bid_adjustment_pct` > 50% — estes multiplicadores elevam significativamente o CPC efetivo
- Cruze com as campanhas que apresentaram spike de CPC no Passo 3
- `is_negative = true` significa exclusão total de audiência
- Se `audience_size` é pequeno + `bid_modifier` alto → CPC sobe drasticamente quando esse segmento é acionado

### 4g. Verificação de Conversões Selecionadas (POP Passo 3f)

Nos dados de `campaign_settings` já coletados (Passo 4a), verifique o campo `uses_selective_conversions`:
- `false` → campanha usa todas as conversões da conta (padrão)
- `true` → campanha usa seleção específica (`selective_conversion_actions` lista os resource names)

Se `uses_selective_conversions = true`, verificar se as conversões selecionadas são as corretas para a estratégia da campanha.

## Passo 5: Análise de Search Terms e Leilão (POP Passos 9-10)

### 5a. Variação de search terms

**Analise APENAS os termos de pesquisa indicados no Passo 1.** Se nenhum termo foi indicado, analise os top branded terms que apresentaram variações significativas.

Dos dados de `search_terms_full` do passo 4d (período atual), compare com:
Chame `search_terms_full(customer_id, mcc, "LAST_MONTH")` para o período anterior.

Para os termos selecionados, calcule variações de CPC, custo e cliques entre os períodos.
Reporte apenas as métricas que foram selecionadas no Passo 1.

### 5b. Métricas de leilão (POP Passo 9)

Os dados de `campaign_settings` já incluem (retornados no Passo 4a):
- `search_absolute_top_impression_share` — % de impressões na posição absoluta do topo
- `search_impression_share` — IS geral
- `rank_lost_impression_share` — IS perdido por classificação (indica perda de qualidade ou aumento de concorrência)

**Como interpretar:**
- `rank_lost_impression_share` alto + `budget_lost_impression_share` baixo → concorrência aumentou ou QS caiu
- `search_absolute_top_impression_share` caiu → concorrente com lances maiores deslocou a posição

**Limitação permanente:** Os nomes dos domínios concorrentes no leilão (overlap_rate, outranking_share por domínio) **não estão disponíveis via GAQL**. Se precisar identificar concorrentes específicos, verificar "Informações de Leilão" no Google Ads UI.

## Passo 6: Correlação de Evidências e Diagnóstico (POP Passo 11)

Este é o passo mais importante. Cruze as evidências **relevantes para as métricas selecionadas**.

> **Tom narrativo (Regra inviolável 5):** toda causa identificada é apresentada como hipótese ("pode ter contribuído", "padrão consistente com"). Toda ação recomendada é apresentada como teste ("Testar X", "Avaliar X"). Nunca atribuir alterações nominalmente — voz passiva sempre. Nunca usar "erro", "estouro", "falha".

### 6a. Matriz de correlação
Para cada variação significativa detectada no Passo 2 *(apenas das métricas selecionadas)*, construa uma linha de correlação focada nas **evidências que causaram a variação**:

| Variação | Causa Provável | Evidência | Ação Recomendada |
|----------|-----------------|----------------|-----------|------------------|

### 6b. Diagnóstico — Árvore de decisão

Use esta lógica para diagnosticar:

1. **CPC subiu + IS caiu** → Provável aumento de concorrência ou perda de qualidade
   - Se `quality_score` caiu → Melhorar relevância de anúncios e landing pages
   - Se budget limitado → Concorrência elevou o piso do leilão
   - Se novos concorrentes no leilão → Avaliar ajuste de lances

2. **CPC subiu + IS manteve** → Provável mudança de configuração ou concorrência externa
   - Verificar mudança de estratégia de lance
   - Verificar se PMax começou a competir pelo mesmo termo
   - Verificar mudança de match type (exata → ampla)
   - Verificar `rank_lost_impression_share` — se alto, indica **concorrência externa** no leilão (verificar Informações de Leilão no UI)
   - Verificar se houve aumento de orçamento recente — orçamento maior + Maximize Conversions = algoritmo bida mais agressivamente

3. **CPC subiu + CPA estável + CR subiu** → Smart Bidding pagando mais por cliques mais qualificados
   - Calcular **folga do Target CPA**: `(target - CPA_real) / target * 100`
   - Se folga > 15% → algoritmo opera dentro do target e não tem incentivo para reduzir lances
   - Verificar se houve mudança de **metas de conversão** (novas ações, valores diferentes) — pode inflar o CR e manter CPA artificialmente baixo
   - Verificar se concorrência externa (rank_lost_IS) está forçando lances mais altos mas o algoritmo compensa com melhor segmentação
   - **Recomendação**: separar campanha core (exata + Maximize Clicks com CPC max) para controle direto, ou reduzir Target CPA para pressionar o algoritmo

4. **CPC caiu + IS caiu** → Provável redução de orçamento ou pausa de campanha
   - Verificar budget_status
   - Verificar campanhas pausadas

4. **IS caiu + CPC manteve** → Provável canibalização ou budget
   - Se PMax impressões aumentaram → Canibalização PMax
   - Se budget limitado → IS perdido por orçamento
   - Se concorrência aumentou → IS perdido por classificação

5. **CTR caiu** → Provável fadiga de anúncio ou perda de relevância
   - Se ad_strength ruim → Melhorar anúncios
   - Se search terms irrelevantes → Negativar termos

### 6c. Consultar Banco de Estratégias

Para cada problema identificado, mapeie para a recomendação adequada do Banco de Estratégias (ver seção de referência abaixo).

### 6d. Cálculo de CPC Máximo (apenas para Oportunidades)

**Importante:** Este cálculo é usado APENAS para gerar recomendação de estratégia em texto na seção "Oportunidades e Recomendações". Não gere tabela separada.

Para cada grupo de keywords (Puras e Compostas):
1. Ordene as keywords por cliques (decrescente).
2. Identifique as keywords que acumulam **80% dos cliques totais**.
3. Calcule o **CPC médio** dessas keywords: `soma_custo / soma_cliques`.
4. **Subtraia 20%** desse CPC médio → este é o CPC máximo recomendado.
5. **Use este valor apenas como recomendação de estratégia em texto** nas oportunidades finais.

## Passo 7: Gerar Tabelas do Relatório

Produza **6 tabelas** em markdown com os dados calculados:

### Tabela 1: Resumo de Variações
| Palavra-chave | Métrica | Anterior | Atual | Variação % | Severidade |
|---|---|---|---|---|---|

### Tabela 2: Evolução Mensal (keyword analisada)
| Mês | CPC | CPA | CR | Conversões | Cliques | Custo | Concorrente (share) |
|---|---|---|---|---|---|---|---|

**Nota:** A coluna "Concorrente (share)" deve ser preenchida com dados de Informações de Leilão fornecidos pelo usuário, quando disponíveis. Se não disponíveis, omitir a coluna.

### Tabela 2b: Timeline Semanal (keyword analisada)
Para cada keyword, uma sub-tabela:
| Semana | CPC | Impressões | Cliques | IS | Inflexão? |
|---|---|---|---|---|---|

### Tabela 3: Diagnóstico de Configuração
| Campanha | Problema | Detalhe | Severidade |
|---|---|---|---|

### Tabela 4: Canibalização / PMax
| Termo | Tipo Campanha | Campanha | Custo | Impressões |
|---|---|---|---|---|

### Tabela 5: Variação de Search Terms
| Termo | CPC Anterior | CPC Atual | Var% | Custo Atual | Cliques Atual |
|---|---|---|---|---|---|

### Tabela 6: Matriz de Correlação
| Variação | Causa Provável | Evidência | Ação Recomendada |
|---|---|---|---|

Além das tabelas, gere:
- **Resumo executivo**: 3-5 bullets com os achados mais críticos.
- **Lista de oportunidades**: cada uma com tag de severidade `[ALTA]`, `[MÉDIA]` ou `[BAIXA]`. **Não usar `[CRÍTICA]` em oportunidades** — ver Regra inviolável 6. Cada item começa com verbo de teste/avaliação ("Testar trocar X", "Avaliar reduzir Y"), nunca imperativo direto. *(Inclua aqui também a recomendação de CPC máximo em formato de texto, se CPC foi analisado)*
- **Verificações manuais**: **lista vazia (`[]`) por padrão**. Não incluir "verificar Informações de Leilão" — se o usuário não enviou screenshot do leilão, é porque já checou e não há nada relevante. **NÃO inclua** histórico de alterações aqui — ele é automatizado via `get_change_history`. Se a janela de 30 dias da API não cobriu o período de interesse, mencione isso na análise como limitação, não como verificação manual.

## Passo 8: Gerar o arquivo .docx

**Após completar toda a análise**, gere o relatório em formato `.docx`.

### 8a. Monte o JSON de dados

Construa um objeto JSON com todos os dados calculados:

```json
{
  "period_current": "DD/MM/AAAA a DD/MM/AAAA",
  "period_previous": "DD/MM/AAAA a DD/MM/AAAA",
  "brand_keywords": ["termo1", "termo2"],
  "thresholds": {"cpc": 20, "is": 10, "cost_conv": 20},
  "executive_summary": [
    "Bullet 1 com achado principal",
    "Bullet 2"
  ],
  "variations": [
    {
      "keyword": "brandx",
      "metric": "CPC",
      "current": 1.50,
      "previous": 1.00,
      "var_pct": 50.0,
      "severity": "CRÍTICA"
    }
  ],
  "daily_timeline": [
    {
      "keyword": "brandx",
      "days": [
        {"date": "2026-03-15", "cpc": 1.50, "impressions": 100, "clicks": 10, "is": 85.5, "is_inflection": true}
      ]
    }
  ],
  "config_issues": [
    {"campaign": "Institucional", "issue": "orçamento limitado", "detail": "Budget lost IS: 15%", "severity": "ALTA"}
  ],
  "cannibalization": [
    {"term": "brandx", "campaign_type": "PERFORMANCE_MAX", "campaign_name": "PMax Geral", "cost": 500.0, "impressions": 1000}
  ],
  "search_term_variations": [
    {"term": "brandx", "cpc_previous": 0.80, "cpc_current": 1.20, "var_pct": 50.0, "cost_current": 600.0, "clicks_current": 500}
  ],
  "correlation_matrix": [
    {
      "variation": "CPC +50% (brandx)",
      "probable_cause": "Canibalização PMax",
      "evidence": "Impressões PMax para 'brandx' aumentaram 120% no mesmo período",
      "action": "Excluir marca própria da campanha PMax ou negativar termos institucionais"
    }
  ],
  "opportunities": [
    "[CRÍTICA] Excluir marca própria na campanha PMax para eliminar canibalização",
    "[ALTA] Aumentar orçamento da campanha institucional (IS perdido por budget: 15%)"
  ],
  "manual_checks": [
    "Verificar Informações de Leilão para as keywords institucionais (nomes de concorrentes não disponíveis via GAQL)"
  ]
}
```

### 8b. Execute o script via Bash

```bash
cd "."
source venv/Scripts/activate
python cpc_report_generator.py --client "NOME_DO_CLIENTE" --data 'JSON_AQUI'
```

O script salva o arquivo como `Análise CPC - NomeCliente - DD_MM_AAAA.docx` no diretório do projeto.

### 8c. Exiba o resultado

Mostre:
1. O caminho do arquivo gerado.
2. Um **resumo executivo** em texto (3-5 linhas) com os principais achados.
3. As **ações prioritárias** (top 3 recomendações por severidade).

### Regras de formatação do JSON:
- Valores monetários: float com 2 casas (ex: 105352.23)
- Percentuais: float como número (ex: 67.5 para 67,5%)
- Se não houver canibalização: `"cannibalization": []`
- Oportunidades: lista de strings, cada uma começando com `[CRÍTICA]`, `[ALTA]`, `[MÉDIA]` ou `[BAIXA]`

---

## Referência: Banco de Estratégias de Campanhas Institucionais

Ao diagnosticar problemas e recomendar ações, consulte esta lista de estratégias aprovadas. Não fique restrito a elas — use como base e adapte ao contexto do cliente.

### Orçamento & Lances
- Campanha institucional com orçamento limitado → Aumentar orçamento ou revisar estratégia de lance
- Testar "maximizar cliques" com CPC máximo definido para campanhas de termos core (puros)
- Campanhas de termos compostos → Maximizar Conversões
- Como determinar o CPC máximo: (1) Encontre as keywords que representam 80% dos cliques totais. (2) Calcule o CPC médio dessas keywords. (3) Subtraia 20% → valor ideal para limite máximo de CPC

### Estrutura de Campanha
- Criar campanha core com "termos puros" em exata + campanha secundária com "termos compostos" em ampla
- Negativar os termos da campanha core na campanha secundária
- Verificar campanhas que disputam pelo mesmo termo institucional (mesmo local, dispositivo, público)
- Avaliar separação de campanha por dispositivo ou ajustes de lance por dispositivo
- Avaliar quais termos de pesquisa negativar e quais inserir em campanha separada

### PMax
- Avaliar comprar os top termos institucionais de PMax em correspondência exata nas campanhas de Search
- Testar exclusão de marca própria na campanha PMax (permitir veiculação apenas para Shopping)
- Testar campanha PMax somente Shopping (apenas feed de produto, excluir demais recursos)
- Otimizar qualidade do anúncio das campanhas PMax: mais vídeos, imagens, títulos
- Inserir vídeos de até 15 segundos, fotos em retrato e paisagem (pelo menos 4 paisagem, 4 quadradas, 2 retrato)
- Analisar curva A de produtos na PMax e criar grupo de recursos específico

### Qualidade de Anúncios
- Avaliar melhorar classificação para "excelente" e índice de qualidade adicionando keywords nos títulos e descrições
- Avaliar atingir 3 anúncios excelentes em cada grupo de anúncios
- Verificar grupos de anúncios com anúncios limitados pelo Google Ads
- Testar adicionar Inglês como idioma da campanha (além do Português)

### Negativação & Competição
- Avaliar criar lista de marcas negativas e negativar marca entre campanhas
- Verificar se campanhas não-institucionais imprimem para termos institucionais
- Avaliar desativar a opção "dar lance apenas para novos clientes"
- Testar ativar "Rede de pesquisa" do Google na campanha institucional

### Conversões
- Verificar se conversões estão configuradas corretamente e selecionadas as específicas na campanha
- Recorte recomendado para auditoria de conversões: 3 meses, todas conversões e todas campanhas

### Testes Avançados
- Testar grupo de anúncios com termo puro de marca e outro com termo composto (negativar termo puro em exata)
- Testar criar grupo de anúncios DSA para descobrir novas palavras-chave genéricas
- Realizar experimento substituindo estratégia de lance por "maximizar cliques" com CPC máximo

---

## Referência: POP de Análise de CPC (11 Passos)

Esta skill implementa automaticamente os 11 passos do POP. A cobertura de cada passo:

| POP | Implementação | Cobertura |
|-----|---------------|-----------|
| 1. Identificar variações e período | Passo 2 — via keyword_metrics API | Automatizado |
| 2. CPC diário para encontrar data de alteração | Passo 3 — via keyword_metrics_daily | Automatizado |
| 3a. Alterações de orçamento | Passo 4b — budget_status | Automatizado |
| 3b. Alterações de keyword/correspondência | Passo 4e — change_history tool | Automatizado |
| 3c. Comparação termo pesquisa vs keyword pura | Passo 5a — search_terms_full | Automatizado |
| 3d. Alterações de negativação | Passo 4e — change_history tool | Automatizado |
| 3e. Alterações de estratégia de lances | Passo 4a + 4e — campaign_settings + change_history | Automatizado |
| 3f. Alterações de ROAS/CPA meta | Passo 4e — change_history tool | Automatizado |
| 3g. Alterações do índice de qualidade | Passo 3 — quality_score em keyword_metrics_daily | Automatizado |
| 4. Novas campanhas | Passo 4a — campaign_settings | Automatizado |
| 5. Concorrência interna | Passo 4d — search_terms_full | Automatizado |
| 6. Orçamento e canibalização PMax | Passo 4b + 4d — budget + search terms por channel | Automatizado |
| 7. Ajustes conta (programação, negativação) | Passo 4f — audience_bid_adjustments tool | Automatizado |
| 8. Volume IS PMax | Passo 4d — impressões por channel_type | Automatizado |
| 9. Métricas de leilão (IS, abs top IS, rank lost) | Passo 5b — campaign_settings inclui esses campos | Automatizado |
| 9. Nomes de concorrentes no leilão | — | **Manual (não disponível via GAQL)** |
| 10. Variação search terms | Passo 5a — search_terms_full 2 períodos | Automatizado |
| 11. Correlação e diagnóstico | Passo 6 — matriz de correlação + banco de estratégias | Automatizado |

**Único item permanentemente manual:** nomes dos domínios concorrentes no leilão (verificar "Informações de Leilão" no Google Ads UI).

---

## Passo 9: Salvar dados e gerar dashboard

### 9a. Persistir o JSON de dados

Salve o JSON construído no Passo 8a como arquivo para uso pelo dashboard:

```bash
cd "."
source venv/Scripts/activate
python -c "
import json, sys, unicodedata, re
from datetime import datetime
data = json.loads(sys.argv[1])
name = sys.argv[2]
slug = re.sub(r'[\s_]+', '_', unicodedata.normalize('NFKD', name).encode('ascii','ignore').decode().lower())
fn = 'cpc_data_{}_{}.json'.format(slug, datetime.now().strftime('%d_%m_%Y'))
json.dump(data, open(fn, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
print(fn)
" 'JSON_AQUI' 'NOME_CLIENTE'
```

### 9b. Gerar dashboard

Invoque a skill `/dashboard` para gerar e publicar o dashboard:

```
/dashboard NomeCliente --json cpc_data_{slug}_{date}.json --type cpc
```

**Nota**: o dashboard segue o padrão visual BrandGuard (Example Co é referência canônica). Veja `.claude/skills/dashboard/SKILL.md` para detalhes.

Onde `{slug}` e `{date}` são os valores usados no passo 9a.

---

## Regras Críticas de Cálculo

Estas regras são invioláveis e seguem o padrão do projeto (CLAUDE.md + metrics-auditor):

1. **CPC Médio** = `total_cost / total_clicks` — NUNCA faça média de CPCs individuais
2. **Search Impression Share** = use `summary.search_impression_share` do `keyword_metrics` (já corrigido server-side). A fórmula subjacente é `total_impressions / total_eligible_impressions * 100` onde `eligible = impressions / (IS / 100)`, mas campanhas com IS truncado (9.99%) usam estimativa de 5% no cálculo
3. **Custo/Conversão** = `total_cost / total_conversions`
4. **CTR** = `total_clicks / total_impressions * 100`
5. **Métricas aditivas** (clicks, impressions, cost, conversions): soma direta
6. **Métricas NÃO aditivas** (CPC, IS, Cost/Conv, CTR): recalcular a partir dos totais aditivos
7. **Variação %** = `((atual - anterior) / |anterior|) * 100` — usar valor absoluto do anterior para evitar inversão de sinal
8. Se `previous == 0` e `current > 0`: variação = 100%
9. Se ambos == 0: variação = 0%
10. **IS Truncado pela API**: A Google Ads API retorna 9.99% para qualquer campanha com IS real < 10%. Rows com `is_truncated: true` são tratados automaticamente pelo server. Quando `summary.is_truncated_count > 0`:
    - Use `summary.search_impression_share` como valor principal (estimativa com 5% para truncadas)
    - Mencione o intervalo: `summary.search_impression_share_lower` a `summary.search_impression_share_upper`
    - Inclua nota no relatório: "IS pode diferir do Google Ads UI devido a campanhas com IS < 10% (limitação da API)"
    - O 5% é uma **convenção operacional** do projeto, não um valor calculado — deve ser substituído por histórico real quando disponível
