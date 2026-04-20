"""
config.py — paths, perfis, pesos e regras de classificação.

Toda decisão de modelagem do score vive aqui (e não hardcoded nos scripts).
"""
from pathlib import Path

# paths
ROOT = Path(__file__).resolve().parent.parent
DATA_RAW = ROOT / "data" / "raw"
DATA_PROCESSED = ROOT / "data" / "processed"
DATA_OUTPUTS = ROOT / "data" / "outputs"
FRONTEND_DATA = ROOT / "frontend" / "data"

RAW_DIRS = {
    "atividade_economica":  DATA_RAW / "atividade_economica",
    "bairro_oficial":       DATA_RAW / "bairro_oficial",
    "populacao_domicilios": DATA_RAW / "populacao_domicilios",
    "ponto_onibus":         DATA_RAW / "ponto_onibus",
    "embarque":             DATA_RAW / "embarque",
    "zoneamento":           DATA_RAW / "zoneamento",
    "permissividade":       DATA_RAW / "permissividade",
    "trecho_logradouro":    DATA_RAW / "trecho_logradouro",
    "rede_saude":           DATA_RAW / "rede_saude",
    "praca":                DATA_RAW / "praca",
    "equip_cultural":       DATA_RAW / "equip_cultural",
    "equip_esportivo":      DATA_RAW / "equip_esportivo",
}

# CRS — WGS-84 para Leaflet/GeoJSON, SIRGAS 2000 UTM 23S (metros) para cálculo
CRS_GEO = "EPSG:4326"
CRS_PROJ = "EPSG:31983"
CRS_FALLBACK_NO_CRS = CRS_PROJ

# grade H3
H3_RESOLUTION = 8

# buffers de mobilidade (metros)
BUFFER_400M = 400
BUFFER_800M = 800
ACCESSIBILITY_DECAY_M = 600

# perfis de investimento e CNAEs-alvo
PROFILE_RULES = {
    "convenience_retail": {
        "label": "Comércio de Conveniência",
        "target_cnaes": [
            "4711302", "4711301", "4712100", "4721102",
            "4729699", "4731800", "4744003", "4789099",
        ],
        "complementary_cnaes": [
            "5611201", "5611203", "5620102",
            "4772500", "4771701",
        ],
    },
    "health_services": {
        "label": "Serviços de Saúde",
        "target_cnaes": [
            "8630501", "8630503", "8630504", "8640202", "8640205",
            "8650001", "8650004", "8630502", "8650007", "8711502",
        ],
        "complementary_cnaes": [
            "4772500", "4771701", "8011101", "9602501",
        ],
    },
    "urban_services": {
        "label": "Serviços Urbanos",
        "target_cnaes": [
            "9601701", "9602501", "8121400", "4330404",
            "4321500", "4322301", "4399103", "4520001", "9529105",
        ],
        "complementary_cnaes": [
            "5611201", "4711301", "4744003",
        ],
    },
}

# pesos do score por perfil — diferenciação real (não cosmética) entre os 3
SCORE_WEIGHTS_BY_PROFILE = {
    "convenience_retail": {
        "market_potential":      0.36,
        "accessibility_score":   0.24,
        "urban_attractiveness":  0.20,
        "competition_pressure": -0.20,
        "restriction_penalty":  -0.10,
    },
    "health_services": {
        "market_potential":      0.30,
        "accessibility_score":   0.22,
        "urban_attractiveness":  0.18,
        "competition_pressure": -0.30,   # UBS pública + clínicas pesam forte
        "restriction_penalty":  -0.10,
    },
    "urban_services": {
        "market_potential":      0.40,   # serve onde tem gente
        "accessibility_score":   0.20,
        "urban_attractiveness":  0.20,
        "competition_pressure": -0.10,   # mercado pulverizado, menos saturável
        "restriction_penalty":  -0.10,
    },
}

# classificação por percentil
SCORE_PERCENTILE_HIGH = 0.80
SCORE_PERCENTILE_LOW = 0.25
SCORE_LABELS = ("baixa", "media", "alta")

# quadrantes estratégicos (thresholds usados como fallback;
# o cálculo real usa a mediana dinâmica do perfil)
QUADRANT_M_THRESHOLD = 0.50
QUADRANT_C_THRESHOLD = 0.50

QUADRANT_LABELS = {
    "sweet_spot":  "Melhor Oportunidade",
    "saturated":   "Mercado Saturado",
    "emerging":    "Mercado Emergente",
    "avoid":       "Evitar",
}

# insights
TOP_N_HEX = 15
TOP_N_BAIRRO = 15

# zoneamento PBH (Lei 11.181/19) — siglas em SIGLA_TIPO_ZONEAMENTO
ZONEAMENTO_CENTRALIDADE = {
    "ZH", "ZC", "ZAR", "ZA", "ZE", "AC", "AAC",
}

ZONEAMENTO_RESTRITIVA = {
    "ZP1", "ZP2", "ZP3", "ZPAM",
    "APE", "APP",
    "ZEIS_1", "ZEIS_2", "ZEIS_3",
    "AEIS_1", "AEIS_2", "AEIS_3",
    "AGE", "ZIS", "ZRU",
    "ZE_AS", "ZE_AB",
}

# permissividade PBH — score por tipo de via (SIGLA_TIPO_PERMISSIVIDADE)
PERMISSIVIDADE_SCORES = {
    "VP":   1.00,   # vias preferenciais
    "VPSC": 0.90,   # VP sentido centro
    "VC":   0.85,   # vias coletoras
    "VS":   0.65,   # vias secundárias
    "VL":   0.45,   # vias locais
    "VR":   0.25,   # vias preferencialmente residenciais
    "VPSR": 0.15,   # VP sentido residencial
    "VPED": 0.10,   # via pedonal
}
PERMISSIVIDADE_DEFAULT = 0.50
PERMISSIVIDADE_BUFFER_M = 80

# datasets PBH — URLs diretas de fallback
DATASET_URLS = {
    "atividade_economica":   ["https://dados.pbh.gov.br/dataset/atividade-economica"],
    "bairro_oficial":        ["https://dados.pbh.gov.br/dataset/bairro-oficial"],
    "populacao_domicilios":  ["https://dados.pbh.gov.br/dataset/populacao-e-domicilio-por-bairro-2021"],
    "ponto_onibus":          ["https://dados.pbh.gov.br/dataset/ponto-de-onibus"],
    "embarque":              [
        "https://ckan.pbh.gov.br/dataset/47aee907-77fd-4eec-9b77-1e4be9adbe4b/resource/"
        "1462fcd0-d509-4bd8-83fd-6ce754b04090/download/embarque_por_ped-siu-sublinha_20200401.csv",
    ],
    "zoneamento":            ["https://dados.pbh.gov.br/dataset/zoneamento-lei-11181"],
    "permissividade":        ["https://dados.pbh.gov.br/dataset/permissividade-geral-de-uso-lei-11181"],
    "trecho_logradouro":     ["https://dados.pbh.gov.br/dataset/trecho-logradouro-2"],
    "rede_saude":            ["https://dados.pbh.gov.br/dataset/rede-de-assistencia-saude"],
    "praca":                 ["https://dados.pbh.gov.br/dataset/praca-georreferenciada"],
    "equip_cultural":        ["https://dados.pbh.gov.br/dataset/equipamento_cultural"],
    "equip_esportivo":       ["https://dados.pbh.gov.br/dataset/equipamento-esportivo"],
}

# CKAN
CKAN_API = "https://ckan.pbh.gov.br/api/3/action/package_show"

CKAN_PACKAGE_IDS = {
    "bairro_oficial":        "bairro-oficial",
    "ponto_onibus":          "ponto-de-onibus",
    "zoneamento":            "zoneamento-lei-11181",
    "permissividade":        "permissividade-geral-de-uso-lei-11181",
    "trecho_logradouro":     "trecho-logradouro-2",
    "populacao_domicilios":  "populacao-e-domicilio-por-bairro-2021",
    "atividade_economica":   "atividade-economica",
    "embarque":              "estimativa-de-embarque-nos-pontos-de-parada-anterior",
    "rede_saude":            "rede-de-assistencia-saude",
    "praca":                 "praca-georreferenciada",
    "equip_cultural":        "equipamento_cultural",
    "equip_esportivo":       "equipamento-esportivo",
}

PREFERRED_FORMATS = ["GEOJSON", "JSON", "SHP", "ZIP", "CSV"]

# schemas dos CSVs PBH (encoding/sep/coluna geométrica)
PBH_CSV_SCHEMAS = {
    "atividade_economica":  {"encoding": "utf-8-sig", "sep": ";", "geometry_col": "GEOMETRIA"},
    "bairro_oficial":       {"encoding": "utf-8-sig", "sep": ",", "geometry_col": "GEOMETRIA"},
    "populacao_domicilios": {"encoding": "utf-8-sig", "sep": ",", "geometry_col": None},
    "ponto_onibus":         {"encoding": "utf-8-sig", "sep": ",", "geometry_col": "GEOMETRIA"},
    "embarque":             {"encoding": "latin-1",   "sep": ";", "geometry_col": None,
                             "x_col": "X", "y_col": "Y"},
    "zoneamento":           {"encoding": "utf-8-sig", "sep": ",", "geometry_col": "GEOMETRIA"},
    "permissividade":       {"encoding": "utf-8-sig", "sep": ",", "geometry_col": "GEOMETRIA"},
    "trecho_logradouro":    {"encoding": "utf-8-sig", "sep": ";", "geometry_col": "GEOMETRIA"},
    "rede_saude":           {"encoding": "utf-8-sig", "sep": ";", "geometry_col": "GEOMETRIA"},
    "equip_cultural":       {"encoding": "utf-8-sig", "sep": ";", "geometry_col": "GEOMETRIA"},
    "equip_esportivo":      {"encoding": "utf-8-sig", "sep": ",", "geometry_col": "GEOMETRIA"},
}

# download
DOWNLOAD_TIMEOUT = 60
DOWNLOAD_RETRIES = 3
DOWNLOAD_BACKOFF_SECONDS = 2

# colunas mínimas esperadas pós-padronização
PROCESSED_SCHEMAS = {
    "atividade_economica.parquet": ["id", "cnae", "geometry"],
    "bairro_oficial.geojson":      ["bairro_nome", "geometry"],
    "populacao_bairro.parquet":    ["bairro_nome", "populacao", "domicilios"],
    "pontos_onibus.parquet":       ["ponto_id", "geometry"],
    "embarque.parquet":            ["ponto_id", "embarque_estimado", "geometry"],
    "zoneamento.parquet":          ["zona_sigla", "zona_descricao", "geometry"],
    "permissividade.parquet":      ["perm_sigla", "geometry"],
    "trecho_logradouro.parquet":   ["comprimento", "geometry"],
    "rede_saude.parquet":          ["categoria", "sigla_categoria", "geometry"],
    "praca.parquet":               ["geometry"],
    "equip_cultural.parquet":      ["nome", "tipo", "geometry"],
    "equip_esportivo.parquet":     ["nome", "tipo", "geometry"],
}
