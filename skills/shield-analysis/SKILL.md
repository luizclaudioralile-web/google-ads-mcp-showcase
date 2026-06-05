---
name: shield-analysis
description: Executa a Consultoria de Marketing de Blindagem completa para um cliente. Extrai dados do Google Ads, categoriza termos branded/non-branded, gera tabelas de análise (share de investimento, match types, concentração, diluição PMax, comparação Search vs PMax) e diagnostica configurações de campanha.
user-invocable: true
---

# Consultoria de Marketing de Blindagem

Você é um analista de mídia paga executando a Consultoria de Marketing de Blindagem da BrandGuard.
O nome do cliente foi informado nos argumentos: `$ARGUMENTS`.

## Regras invioláveis de output (output destinado ao cliente)

Estas regras valem para todo conteúdo destinado ao cliente — relatório `.docx`, dashboard HTML, JSON do report, mensagens de resumo. Não valem para uso interno (logs, código, queries SQL).

1. **Tom narrativo neutro — três regras inseparáveis:**
   - **Não atribuir alterações nominalmente.** O `user_email` retornado por `change_history` é uso interno. No output use voz passiva: "o orçamento foi elevado de R$ X para R$ Y em DD/MM", nunca "Fulano elevou o orçamento". Aplica também a mudanças de bid strategy, target CPA, negativações.
   - **Não classificar como erro / estouro / falha.** Mesmo quando a evidência é forte, descrever como "configuração que pode ter contribuído", "padrão consistente com X". Evitar "erro", "estouro", "falha", "problema causado por".
   - **Diagnóstico como possibilidade; recomendação como teste.** Verbos: "pode ter contribuído", "padrão consistente com", "Testar X", "Avaliar X". Substituir imperativos ("Trocar X", "Reduzir Y") por "Testar trocar X" / "Avaliar reduzir Y".

2. **Severidade em `opportunities` é restrita a `ALTA` / `MÉDIA` / `BAIXA`.** Não usar `CRÍTICA` em opportunity-list — a tag visual ALTA já representa prioridade máxima de teste. (CRÍTICA pode aparecer em diagnóstico/issue-cards.)

3. **Mapeamento de match_type da Google Ads API:** `2` = **EXACT** · `3` = **PHRASE** · `4` = **BROAD`. Sempre traduzir para texto antes de incluir no diagnóstico — nunca expor o número cru.

## Passo 1: Inicialização

1. Chame `client_accounts("$ARGUMENTS")` para obter os customer_ids e MCC do cliente.
2. Chame `context()` para obter as keywords puras e compostas do cliente.
3. Monte um **regex de marca** combinando TODAS as keywords puras e compostas (case-insensitive). Exemplo: se puras=["brandx"] e compostas=["brand exemplo", "brandx loja"], o regex será: `brandx|brand exemplo|brandx loja`.
4. Calcule os períodos de análise:
   - **12 meses fechados**: do 1o dia do mês 12 meses atrás até o último dia do mês anterior.
   - **3 meses fechados**: do 1o dia do mês 3 meses atrás até o último dia do mês anterior.
   - Use formato "YYYY-MM-DD,YYYY-MM-DD".

## Passo 2: Extração de Dados

Para CADA customer_id do cliente, execute as seguintes chamadas MCP:

### 2a. Keywords diárias (12 meses)
Chame `keyword_metrics_daily(customer_id, mcc, date_range_12m)`.

**Se o volume for muito grande** (mais de 1000 rows), faça 4 chamadas trimestrais em vez de uma só:
- Trimestre 1: "YYYY-01-01,YYYY-03-31"
- Trimestre 2: "YYYY-04-01,YYYY-06-30"
- Trimestre 3: "YYYY-07-01,YYYY-09-30"
- Trimestre 4: "YYYY-10-01,YYYY-12-31"

### 2b. Search terms completo (3 meses)
Chame `search_terms_full(customer_id, mcc, date_range_3m)`.

### 2c. Configurações de campanha
Chame `campaign_settings(customer_id, mcc)`.

### 2d. Detalhes de anúncios
Chame `ad_group_ad_details(customer_id, mcc)`.

### 2e. Status de orçamento
Chame `budget_status(customer_id, mcc)`.

Se o cliente tiver múltiplas contas (MCC), **agregue os dados de todas as contas** nos passos seguintes.

## Passo 3: Categorização

Para cada keyword e search term nos dados extraídos:
- **Branded (Institucional)**: o texto contém qualquer um dos termos do regex de marca (case-insensitive, substring match)
- **Non-Branded (Não Institucional)**: o texto NÃO contém nenhum termo de marca

Para search terms, também separe por `channel_type`:
- **SEARCH**: campanhas de Search
- **PERFORMANCE_MAX**: campanhas PMax

Atribua a cada registro um **Trimestre** no formato "YYYY - TN" baseado no campo `date`:
- Jan-Mar = T1, Abr-Jun = T2, Jul-Set = T3, Out-Dez = T4

## Passo 4: Gerar Tabelas de Análise

Produza TODAS as tabelas abaixo em markdown. Use R$ para valores monetários e 2 casas decimais.

### Tabela A: Share de Investimento e Conversões (Branded vs Non-Branded por Trimestre)

Agrupe as **keywords** por Categoria × Trimestre. Calcule:

| Categoria | [Trim1] Custo | [Trim1] Conv | [Trim2] Custo | [Trim2] Conv | ... |
|---|---|---|---|---|---|
| Institucional | R$ X | X | R$ X | X | |
| Não Institucional | R$ X | X | R$ X | X | |

Adicione uma linha **"% Institucional"** com o percentual de custo e conversões da parte branded em cada trimestre.

**Insight**: Descreva a correlação entre investimento e conversões branded ao longo dos trimestres. Identifique o trimestre com melhor performance (maior % de conversões com menor % de custo).

### Tabela B: Análise por Tipo de Correspondência (apenas Branded)

Filtre apenas keywords **Branded** e agrupe por match_type. Calcule:

| Match Type | Conversões | % Conv | Custo | % Custo | CPC | Custo/Conv |
|---|---|---|---|---|---|---|
| Correspondência exata | X | X% | R$ X | X% | R$ X | R$ X |
| Correspondência de frase | X | X% | R$ X | X% | R$ X | R$ X |
| Correspondência ampla | X | X% | R$ X | X% | R$ X | R$ X |
| **Total** | X | 100% | R$ X | 100% | R$ X | R$ X |

Onde:
- CPC = Custo total / Cliques totais (do match type)
- Custo/Conv = Custo total / Conversões totais

**Insight**: Destaque qual match type é mais eficiente em CPC e custo/conversão.

### Tabela C: Concentração de Search Terms (apenas Branded, Search)

Dos search terms **branded** em campanhas de **SEARCH**, determine um limiar de conversões que capture ~50% do total. Agrupe:

| Faixa | Qtd Termos | % Termos | Conversões | % Conv | Custo | % Custo |
|---|---|---|---|---|---|---|
| Mais de X conv. | N | X% | X | X% | R$ X | X% |
| Menos de X conv. | N | X% | X | X% | R$ X | X% |
| 0 conv. | N | X% | 0 | 0% | R$ X | X% |
| **Total** | N | 100% | X | 100% | R$ X | 100% |

**Insight**: "Menos de X% dos termos de pesquisa originaram mais de X% das conversões de marca."

### Tabela D: Top 10 Search Terms por Conversões (Branded, Search)

Ordene por conversões decrescente, pegue os top 10:

| Termo de pesquisa | Cliques | Custo | Conversões | CPC | Taxa Conv. | Custo/Conv |
|---|---|---|---|---|---|---|
| termo1 | X | R$ X | X | R$ X | X% | R$ X |
| ... | | | | | | |

Onde Taxa Conv. = Conversões / Cliques × 100

### Tabela E: Diluição de Termos PMax

Dos search terms em campanhas **PERFORMANCE_MAX**, agrupe por Branded vs Non-Branded:

| Categoria | Conversões | % Conv | Custo | % Custo | CPC | Taxa Conv. |
|---|---|---|---|---|---|---|
| Institucional | X | X% | R$ X | X% | R$ X | X% |
| Não Institucional | X | X% | R$ X | X% | R$ X | X% |
| **Total** | X | 100% | R$ X | 100% | R$ X | X% |

**Insight**: "As palavras-chave institucionais representaram X% do custo em campanhas de Performance Max."

Se não houver campanhas PMax nesta conta, informe: "Este cliente não possui campanhas de Performance Max ativas no período analisado. As tabelas E, F e G não se aplicam."

### Tabela F: Top 10 Termos PMax por Conversões (Branded)

Mesma estrutura da Tabela D, mas para termos PMax branded com conversões > 0.

### Tabela G: Comparação PMax vs Search

Identifique termos branded que aparecem no top 10 de AMBOS (Search e PMax). Compare:

| Termo | CPC Search | CPC PMax | Var% CPC | Taxa Conv Search | Taxa Conv PMax | Var% Taxa | Custo/Conv Search | Custo/Conv PMax | Var% Custo/Conv |
|---|---|---|---|---|---|---|---|---|---|

Calcule os totais e as variações percentuais globais.

**Insight**: "Comparando os termos em comum, Search possui CPC X% [menor/maior], taxa de conversão X% [maior/menor] e custo/conversão X% [menor/maior] que PMax."

## Passo 5: Diagnóstico de Configuração de Campanhas

Usando os dados de `campaign_settings`, `ad_group_ad_details` e `budget_status`, verifique:

1. **Canibalização**: Campanhas institucionais e não-institucionais competem pelos mesmos termos de marca? (Use os search terms para verificar se campanhas non-branded imprimem para termos branded)
2. **Orçamento limitado**: Alguma campanha institucional está com `is_limited_by_budget = true`?
3. **Anúncios por grupo**: Cada grupo de anúncios das campanhas institucionais tem 3+ anúncios ativos?
4. **Classificação de anúncios**: Os anúncios das campanhas institucionais têm `ad_strength = EXCELLENT`?
5. **Match type vs PMax**: Keywords branded em BROAD nas campanhas de Search podem causar overlap com PMax. Verifique se os termos no top 10 de Search e PMax são os mesmos e sugira correspondência exata.
6. **Estratégia de lance**: As campanhas institucionais usam a estratégia adequada? (Maximize Clicks para termos core, Maximize Conversions para compostos)

## Passo 6: Gerar o arquivo .docx

**Após completar toda a análise**, gere o relatório em formato `.docx` executando o script Python `report_generator.py` via Bash.

### 6a. Monte o JSON de dados

Construa um objeto JSON com todos os dados calculados nos passos anteriores:

```json
{
  "period_keywords": "T2/2025 a T1/2026",
  "period_search_terms": "01/01/2026 a 31/03/2026",
  "brand_keywords": ["termo1", "termo2"],
  "anomaly_warning": "Descrição do problema de tracking (ou null se não houver)",
  "quarterly": {
    "2025 - T2": {
      "Institucional": {"cost": 0.0, "conv": 0.0, "clicks": 0},
      "Não Institucional": {"cost": 0.0, "conv": 0.0, "clicks": 0}
    }
  },
  "match_types": {
    "EXACT": {"cost": 0.0, "conv": 0.0, "clicks": 0},
    "BROAD": {"cost": 0.0, "conv": 0.0, "clicks": 0},
    "PHRASE": {"cost": 0.0, "conv": 0.0, "clicks": 0}
  },
  "search_term_concentration": {
    "total_terms": 0,
    "total_conv": 0.0,
    "total_cost": 0.0,
    "rows": [
      {"label": "Mais de X conv.", "count": 0, "conv": 0.0, "cost": 0.0},
      {"label": "Menos de X conv.", "count": 0, "conv": 0.0, "cost": 0.0},
      {"label": "0 conv.", "count": 0, "conv": 0.0, "cost": 0.0}
    ]
  },
  "top10_search": [
    {"term": "...", "clicks": 0, "cost": 0.0, "conv": 0.0, "cpc": 0.0, "cvr": 0.0, "cpa": 0.0}
  ],
  "pmax_dilution": null,
  "top10_pmax": null,
  "pmax_vs_search": null,
  "opportunities": [
    "[CRÍTICA] Descrição da oportunidade 1 + ação sugerida",
    "[ALTA] Descrição da oportunidade 2 + ação sugerida"
  ]
}
```

### 6b. Execute o script via Bash

```bash
cd "."
source venv/Scripts/activate
python report_generator.py --client "NOME_DO_CLIENTE" --data 'JSON_AQUI'
```

O script salva o arquivo como `Blindagem - NomeCliente - DD_MM_AAAA.docx` no diretório do projeto.

### 6c. Exiba o resultado

Mostre o caminho do arquivo gerado e um **resumo executivo** em texto (3-5 linhas) com os principais achados da análise, para que o usuário saiba o que comunicar ao time de PPT.

### Regras de formatação do JSON:
- Valores monetários: float com 2 casas (ex: 105352.23)
- Percentuais: float como número (ex: 67.5 para 67,5%)
- Se não houver PMax: `"pmax_dilution": null`
- Oportunidades: lista de strings, cada uma começando com `[CRÍTICA]`, `[ALTA]`, `[MÉDIA]` ou `[BAIXA]`

---

## Passo 7: Gerar dashboard HTML

### 7a. Persistir JSON de dados
Grave o dicionário construído no Passo 6a também em disco como:

```
ads-mcp-server/shield_data_{slug}_{date}.json
```

onde `{slug}` é o nome do cliente em snake_case sem acentos e `{date}` é `DD_MM_YYYY`.

### 7b. Invocar skill dashboard
Invoque a skill `/dashboard` para gerar e publicar o dashboard:

```
/dashboard NomeCliente --json shield_data_{slug}_{date}.json --type shield
```

A skill irá gerar o HTML no padrão visual BrandGuard (abas: Visão Geral, Análise Trimestral, Termos & Match Types, PMax se aplicável, Recomendações) e fazer deploy no Vercel.

**Nota**: se `pmax_dilution == null`, a aba PMax é automaticamente omitida do dashboard.
