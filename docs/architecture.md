# arquitetura — bh investment score

> notas técnicas sobre fluxo de dados, decisões de modelagem e pontos de engenharia.

---

## 1. fluxo de dados

```
┌──────────────────────┐
│ portal dados abertos │
│ PBH (CKAN + URLs)    │
└──────────┬───────────┘
           │  download com retry exponencial e fallback (CKAN → URL → curl)
           ▼
      data/raw/
           │  snake_case · EPSG:31983 · validação de schema
           ▼
   data/processed/   (parquet / geoparquet)
           │
           ├─► generate_grid (H3 res 8) ─► hex_grid.geojson + hex_bairro.parquet
           │
           ├─► enrich_economic           ─► hex_economic.parquet
           ├─► enrich_mobility (cKDTree) ─► hex_mobility.parquet
           ├─► enrich_regulation         ─► hex_regulation.parquet
           └─► enrich_amenities (cKDTree)─► hex_amenities.parquet
                       │
                       ▼
                 build_features
                       │
                       ▼
              hex_features_{profile}.parquet  (×3 perfis)
                       │
                       ▼
                 calculate_score
                  · normalização min-max + percentil + z-score
                  · quadrantes BCG (mediana dinâmica)
                  · top fatores explicáveis (positivos e negativo)
                       │
                       ▼
              hex_scored_{profile}.parquet
                       │
       ┌───────────────┴───────────────┐
       ▼                               ▼
  build_insights                 export_outputs
  insights.json                  hex_score.geojson
                                 bairro_score.geojson
                                 top_areas.csv
                                          │
                                          ▼
                                  frontend/data/  (leaflet)
```

---

## 2. decisões de modelagem

### 2.1 grade hexagonal H3

vizinhança uniforme (6 vizinhos equidistantes) deixa as análises espaciais menos enviesadas que em grade quadrada. multi-resolução nativa (facilita zoom-out futuro), identificadores curtos e ótimos para join, e a resolução 8 (~0,73 km², lado ~450m) é granularidade boa para análise intra-urbana mantendo o total em ordem de milhares de hexes para BH.

### 2.2 cálculo separado por perfil

os mesmos componentes urbanos (acessibilidade, regulação) entram com peso diferente dependendo do tipo de negócio. mais do que isso, a *composição* das features também muda: `market_potential` para varejo entra mais embarque (fluxo de pedestres); para serviços urbanos entra mais população + domicílios (clientela residencial).

pesos vivem em `config.SCORE_WEIGHTS_BY_PROFILE`, CNAEs por perfil em `config.PROFILE_RULES`. o output produz um valor comparável dentro do mesmo perfil — não é leitura cross-perfil direta.

### 2.3 três escalas de score

| escala | quando usar | exemplo |
|---|---|---|
| `opportunity_score` (bruto) | logs, debugging, comparação inter-perfil | "0.42" |
| `opportunity_score_norm` (min-max) | coloração de mapa | gradiente verde |
| `opportunity_percentile` (rank) | comunicar com stakeholder | "top 10% da cidade" |

### 2.4 classificação por percentil

bins fixos (ex.: `> 0.7 = alta`) são frágeis — dependem de uma distribuição que pode mudar entre rodadas e perfis. percentil garante distribuição estável: top 20% sempre é "alta", bottom 25% sempre é "baixa". também é mais defensável em apresentação ("estamos olhando os 20% melhores", não "acima de um threshold arbitrário").

### 2.5 quadrantes estratégicos

stakeholder consome categorias acionáveis, não números. um framework BCG aplicado ao território cobre isso: cruzar `market_potential × competition_pressure` gera quatro quadrantes prontos para ação:

- **melhor oportunidade** (`sweet_spot`) — mercado acima e concorrência abaixo da mediana.
- **saturado** — mercado quente, mas o jogo está disputado.
- **emergente** — potencial latente, monitorar.
- **evitar** — risco/retorno desfavorável.

usar a mediana *dentro do perfil* (em vez de threshold fixo) deixa a classificação robusta a mudanças nos dados.

### 2.6 pré-computar tudo em arquivos

o front fica leve (sem cálculo no browser) e previsível (mesmos números pra todo mundo). stakeholder vê painel pronto, e cabe agendar re-execução do pipeline (cron / GitHub Action) sem mexer em servidor.

---

## 3. datasets — status e fallback

| dataset | crítico? | uso | fallback se ausente |
|---|---|---|---|
| `bairro_oficial` | sim | limite municipal, agregação | pipeline interrompe |
| `atividade_economica` | sim | concorrência, diversidade CNAE | features econômicas zeradas, score reduzido |
| `populacao_domicilios` | sim | potencial de mercado | componente zerado |
| `ponto_onibus` | sim | acessibilidade | accessibility = 0 |
| `embarque` | sim | proxy de fluxo | substituído por contagem de paradas |
| `zoneamento` | sim | restrição regulatória | classificação neutra (`atencao`) |
| `permissividade` | sim | atratividade regulatória | score 0,5 (neutro) |
| `trecho_logradouro` | sim | densidade viária | comprimento = 0 |
| `rede_saude` (UBS) | opcional | concorrência específica do perfil saúde | UBS count = 0 |
| `praca` | opcional | amenidade urbana | componente zerado |
| `equip_cultural` | opcional | amenidade urbana | componente zerado |
| `equip_esportivo` | opcional | amenidade urbana | componente zerado |

falhas são registradas em `data/raw/FAILED_{key}.log` para auditoria.

---

## 4. simplificações conhecidas

| simplificação | próximo passo natural |
|---|---|
| sem dimensão temporal | adicionar séries (CNAE histórico, embarques mensais) |
| sem renda média por bairro | incluir RAIS / Censo IBGE 2022 |
| H3 single-res (8) | multi-res: zoom-out agrega para res 7 dinamicamente |
| permissividade por keyword | mapeamento explícito com tabela auxiliar PBH |
| CNAE list por perfil hardcoded | ler de planilha externa parametrizável |
| pesos manuais | calibrar com modelo supervisionado em sucesso/falha real |

---

## 5. pontos de engenharia

- **idempotência** — cada etapa pode rodar isolada e sobrescreve seu próprio output.
- **validação de schema** — `validate_columns` loga aviso quando colunas críticas faltam, em vez de quebrar silenciosamente.
- **logging estruturado** — cada estágio loga sucesso/falha, contagens e duração via `setup_logging`.
- **compatibilidade h3** — shim para v3 e v4, código resiliente a upgrade da lib.
- **defesa contra dados ausentes** — cada enrich preenche colunas críticas com defaults documentados.
- **reprodutibilidade** — dependências pinadas em `requirements.txt`; sem sampling aleatório no pipeline.
- **fallback em cascata para download** — CKAN API → URL direta → `curl.exe`. resolve TLS/proxy quebrado no windows sem mudar ambiente.

---

## 6. como ler os outputs

### `insights.json`

agregado executivo. estrutura abreviada:

```json
{
  "generated_at": "2026-04-19T...",
  "city_kpis": { "total_hex": 6478, "total_bairros": 487, "h3_resolution": 8 },
  "quadrant_labels": { "sweet_spot": "Melhor Oportunidade", ... },
  "by_profile": {
    "convenience_retail": {
      "label": "Comércio de Conveniência",
      "score_mean": 0.32, "score_p75": 0.51, "score_p90": 0.66,
      "class_counts":    { "alta": 247, "media": 678, "baixa": 309 },
      "quadrant_counts": { "sweet_spot": 38, "saturated": 92, ... },
      "top_hex":          [ ... ],
      "top_sweet_spots":  [ ... ],
      "top_bairros":      [ ... ],
      "feature_means":    { ... },
      "context_means":    { ... },
      "feature_correlations": { ... }
    }
  },
  "best_fit_by_bairro": [ { "bairro_nome": "...", "best_profile": "health_services", ... } ]
}
```

### `hex_score.geojson`

geometria por hexágono, com `{profile}_{column}` para cada perfil. consumido pelo front e por análises externas (QGIS, power BI).

### `bairro_score.geojson`

um polígono por bairro com agregados (média, máx, p75, contagem) por perfil.

### `top_areas.csv`

tabela longa com os top hexes por perfil. pronto para excel / sheets.
