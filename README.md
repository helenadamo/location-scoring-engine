# bh investment score

<video src="https://raw.githubusercontent.com/helenadamo/bh-investment-score/main/docs/assets/video_demo.mp4" autoplay loop muted playsinline width="100%"></video>

> motor de vocação territorial usando plataforma de dados abertos de belo horizonte. pipeline ETL sobre 12 datasets abertos da PBH, score por perfil de negócio e um dashboard interativo.

---

## sobre o projeto

a maior parte das ferramentas de localização responde a uma pergunta só onde está a concorrência? esse projeto vai um passo além e responde:

> onde estão as áreas de bh com vocação para um tipo específico de investimento, e por quê?

para cada hexágono H3 (resolução 8, ~0,73 km²) eu calculo um *opportunity score* combinando mercado, acessibilidade, atratividade urbana, concorrência e restrição regulatória. o score muda conforme o perfil: varejo, saúde e serviços enxergam o território de formas diferentes, e isso fica explícito nos pesos e na composição das features.

o frontend não recalcula nada. consome dois arquivos pré-computados (`hex_score.geojson` + `insights.json`) e desenha mapa, KPIs e explicabilidade. quem abre pela primeira vez encontra um guia de 30 segundos no botão `i`, no topo da drawer.

---

## como rodar

```bash
python -m venv myenv
myenv\Scripts\activate           # windows
# source myenv/bin/activate      # macos / linux
pip install -r requirements.txt

python src/run_pipeline.py       # pipeline completo

cd frontend
python -m http.server 8000       # http://127.0.0.1:8000/
```

cada módulo roda isolado (`python src/<modulo>.py`), o que ajuda quando você quer só iterar pesos sem refazer extração.

---

## perfis de investimento

são três perfis, cada um com pesos e composição de features próprios. `convenience_retail` cobre minimercado, padaria, farmácia, gente sensível a fluxo (embarque) e densidade, e que penaliza forte concorrência próxima. `health_services` cobre clínicas, laboratórios e odontologia, onde o que pesa é densidade populacional e a presença de UBS pública por perto. `urban_services` cobre lavanderia, manutenção predial, instalação elétrica/hidráulica — mercado pulverizado, em que densidade residencial conta mais.

a diferenciação não é cosmética. detalhe em [como o score é calculado](#como-o-score-é-calculado).

---

## stack

python 3.11+ com `pandas`, `geopandas`, `shapely`, `pyarrow`, `h3`, `numpy`, `requests`, `fiona`, `pyproj`, `scipy`. frontend em HTML/CSS/JS vanilla + leaflet 1.9, sem build step. parquet/geoparquet entre etapas, geojson + json + csv no consumo final. projeções EPSG:31983 para os cálculos métricos e 4326 no mapa. tipografia manrope + jetbrains mono.

---

## estrutura do repositório

```
bh-investment-score/
├── README.md
├── requirements.txt
├── .gitignore
├── docs/
│   └── architecture.md     decisões de modelagem e fluxo de dados
├── src/                    pipeline python (14 módulos)
├── frontend/
│   ├── index.html          dashboard único
│   ├── app.js              estado, mapa, painel, guia
│   ├── style.css           tema editorial flat + glass
│   └── data/               outputs servidos ao client
└── data/
    ├── raw/                datasets PBH baixados (gitignored)
    ├── processed/          parquet/geoparquet intermediários (gitignored)
    └── outputs/            produtos finais (gitignored — espelhados em frontend/data/)
```

---

## datasets

são 12 datasets do [portal da PBH](https://dados.pbh.gov.br), baixados via CKAN com fallback para URL direta e `curl.exe` (importante no windows). falha em dataset opcional gera um `FAILED_<dataset>.log` mas não derruba o pipeline.

os críticos são atividade econômica (~340k linhas, base da concorrência), bairro oficial, população/domicílios, ponto de ônibus, estimativa de embarque, zoneamento, permissividade e trecho logradouro. os opcionais entram em amenidades e na concorrência específica do perfil saúde: rede de assistência à saúde (UBS), praças, equipamentos culturais e equipamentos esportivos.

os schemas (encoding, separador, geometria) ficam em `PBH_CSV_SCHEMAS` (`src/config.py`) — mudou no portal, ajusta num único lugar.

---

## pipeline ETL

onze etapas em sequência. cada uma grava sua saída e pode rodar isolada:

1. `extract.py` — CKAN → URL direta → `curl.exe`.
2. `standardize.py` — colunas, encoding, projeção EPSG:31983, validação de schema.
3. `generate_grid.py` — grade H3 res 8 dentro da AMC + join com bairros.
4. `enrich_economic.py` — estabelecimentos por hex e perfil, `cnae_diversity`, `competition_pressure`.
5. `enrich_mobility.py` — paradas em 400m e embarques em 800m (via `cKDTree`).
6. `enrich_regulation.py` — sobreposição de zoneamento, `permissividade_score`, `restriction_share`.
7. `enrich_amenities.py` — UBS, praças, equipamentos culturais e esportivos no entorno.
8. `build_features.py` — 5 features finais (0–1) com fórmulas próprias por perfil.
9. `calculate_score.py` — score, percentil, classe, quadrante, explicabilidade.
10. `build_insights.py` — KPIs, top oportunidades, melhores áreas, best fit por bairro.
11. `export_outputs.py` — funde os 3 perfis num único geojson e copia para `frontend/data/`.

logging estruturado em todas as etapas via `utils.setup_logging`.

---

## como o score é calculado

para cada hexágono `h` e perfil `p`:

```
score(h, p) =  w_M(p) · market_potential(h, p)
             + w_A(p) · accessibility_score(h)
             + w_U(p) · urban_attractiveness(h, p)
             − w_C(p) · competition_pressure(h, p)
             − w_R(p) · restriction_penalty(h)
```

o detalhe importante é que as features também mudam por perfil, não só os pesos. `market_potential` para varejo entra mais o embarque; para serviços urbanos entra mais população + domicílios.

os pesos vivem em `config.py → SCORE_WEIGHTS_BY_PROFILE`, na ordem M / A / U / C / R: `convenience_retail` é +0,36 · +0,24 · +0,20 · −0,20 · −0,10; `health_services` é +0,30 · +0,22 · +0,18 · −0,30 · −0,10; `urban_services` é +0,40 · +0,20 · +0,20 · −0,10 · −0,10.

as cinco features estão todas em escala 0–1. `market_potential` (+) reúne pop, domicílios, embarques e complementaridade — o mix muda por perfil. `accessibility_score` (+) é paradas em 400m + embarques em 800m, normalizados. `urban_attractiveness` (+) combina permissividade, centralidade, densidade viária e amenidades. `competition_pressure` (−) conta estabelecimentos-alvo do perfil em raio de vizinhança. `restriction_penalty` (−) é o share de zona restritiva mais um sintético do `regulation_summary`.

os quadrantes estratégicos saem da mediana de mercado e concorrência *dentro do perfil*: `sweet_spot` (melhor oportunidade) é mercado acima e concorrência abaixo; `saturated` é tudo acima; `emerging` é tudo abaixo; `avoid` é mercado abaixo e concorrência acima. usar mediana em vez de threshold fixo evita calibração arbitrária e mantém a classificação robusta a mudanças nos dados.

para cada hex também ficam salvos `top_positive_factor`, `second_positive_factor` e `top_negative_factor`: as features que mais empurraram o score para cima e para baixo. na UI isso vira uma frase no painel direito.

sobre como ler um valor absoluto, a convenção do front e do guia é simples: 0,00–0,30 é fraco, 0,30–0,55 mediano e 0,55–1,00 forte. para comparar áreas, o percentil é mais confiável que o valor bruto.

---

## arquivos gerados

em `data/outputs/` (e cópia em `frontend/data/`):

- `hex_score.geojson` — um feature por hex, com geometria, propriedades compartilhadas e os 3 perfis com prefixo (`convenience_retail_*`, `health_services_*`, `urban_services_*`).
- `bairro_score.geojson` — agregados por bairro (média / máx / p75) por perfil.
- `insights.json` — KPIs cidade-wide, por perfil, top areas, melhores oportunidades e best fit por bairro.
- `top_areas.csv` — versão achatada para abrir em planilha.

snippet resumido do schema:

```jsonc
{
  "hex_id": "88a8101a09fffff",
  "bairro_nome": "Anchieta",
  "zona_principal": "ZAR-2",
  "centrality_share": 0.42,
  "permissividade_score": 0.71,
  "restriction_share": 0.05,
  "total_estabelecimentos": 184,
  "cnae_diversity": 27,
  "embark_total_800m": 4321,
  "ubs_count_800m": 1,
  "populacao": 3120,
  "best_profile": "convenience_retail",
  "best_score": 0.642,

  "convenience_retail_opportunity_score": 0.642,
  "convenience_retail_opportunity_percentile": 0.91,
  "convenience_retail_opportunity_class": "alta",
  "convenience_retail_strategic_quadrant": "sweet_spot",
  "convenience_retail_top_positive_factor": "market_potential",
  "convenience_retail_top_negative_factor": "competition_pressure"
  // idem para health_services_* e urban_services_*
}
```

---

## frontend

single-page, sem framework, sem build. carrega os dois arquivos e monta a experiência inteira no client.

o rail à direita controla as camadas: score do perfil ativo, best fit (pinta cada hex pelo perfil que rende mais ali), e features individuais (mercado, concorrência, restrição, acessibilidade, atratividade) para exploração. um chip "só melhores" isola apenas o quadrante prioritário.

o painel lateral abre em quatro abas: score (5 features + diversidade CNAE + explicabilidade), concorrência (estabelecimentos, CNAEs, UBS), urbano (embarques, paradas, permissividade, regulação) e perfis (comparativo dos 3 no mesmo hex).

o guia onboard fica no botão `i`, no topo da drawer. ele abre um modal explicando em ~30s a escala 0–1, o significado de "top X%", os 4 quadrantes, as cinco features e o fluxo de uso. auto-abre na primeira visita; a preferência de "não mostrar" persiste em `localStorage` (`bh_invest_guide_seen_v1`).

algumas decisões pequenas que mudam bastante o uso: hover dá um mini-tooltip com os 3 scores e clique abre o painel; um slider fino na base ajusta a opacidade dos hexes; o rail à direita recua quando o painel abre, feito só com `:has()` no CSS, sem JS. o mapa é o protagonista, então não tem header. tema editorial flat, teal `#23504D` + cream `#DCDBCE`, com liquid glass discreto.

---

## decisões de projeto

o cálculo todo fica no backend e o frontend só renderiza: performance previsível e o produto inteiro pode ser servido como arquivo estático.

a diferenciação real entre os perfis vem de pesos *e* composição de features mudando juntos. se só os pesos mudassem, varejo, saúde e serviços virariam a mesma camada com cor diferente.

os quadrantes usam mediana em vez de threshold fixo. é robusto a mudanças nos dados e não exige calibração arbitrária: se a cidade inteira ficar mais competitiva, o sweet spot continua sendo "acima da mediana de mercado, abaixo da mediana de concorrência".

o score sai em três escalas: bruto preserva sinal para análise, normalizado colore o mapa, percentil é a leitura mais intuitiva ("top 5%"). cada um resolve um caso de uso.

H3 resolução 8 (~0,73 km²) é granularidade compatível com decisão de localização e operações topológicas baratas — vizinhança, agregação, k-ring.

o pipeline é modular e idempotente: cada etapa grava parquet/geoparquet, IO 5–10x mais rápido que geojson intermediário, e iterar pesos não exige reextrair nada. os schemas ficam centralizados em `config.py`, então mudança no portal PBH cabe num arquivo só.

o download tem fallback em cascata (CKAN → URL direta → `curl.exe`) — resolve TLS/proxy quebrado no windows sem mudar ambiente. e o front carrega um geojson único com prefixos por perfil em vez de três arquivos separados; a duplicação de propriedades compartilhadas é um custo aceitável.

por último, em vez de inflar o dashboard com legendas redundantes, o onboarding cobre tudo num modal só. e algumas coisas que pediriam JS (o rail recuando, o botão `i` se reposicionando) ficam mais limpas resolvidas só no CSS via `:has()`.

---

## limitações e próximos passos

algumas coisas que vale a pena colocar: embarques são estimativa PBH, não fluxo real-time; CNAE captura só economia formal e pode subestimar mercado em regiões periféricas; o zoneamento é o vigente publicado, então projetos em curso (BRT, novos eixos) não entram; o score é snapshot, sem séries temporais; e a população é por setor censitário, alocada para o hex proporcional à área de interseção.

próximos passos naturais: séries temporais (CNAE histórico, embarques mensais) para virar score com tendência; camada de renda média por bairro (RAIS / censo); modelo supervisionado opcional treinado em sucesso/falha de estabelecimentos reais; export para shapefile e MBTiles; CI/CD com atualização semanal; versão mobile do dashboard.
