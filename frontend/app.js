// bh investment score — leaflet + insights.json
// Estado: configuração → estado mutável → init → carregamento → render → ui

const CONFIG = {
  hexPath: "data/hex_score.geojson",
  insightsPath: "data/insights.json",
  center: [-19.917, -43.935],
  zoom: 12,
  minZoom: 10,
  maxZoom: 18,
};

const PROFILES = ["convenience_retail", "health_services", "urban_services"];

const PROFILE_LABELS = {
  convenience_retail: "Comércio de Conveniência",
  health_services:    "Serviços de Saúde",
  urban_services:     "Serviços Urbanos",
};

const PROFILE_SHORT = {
  convenience_retail: "Conveniência",
  health_services:    "Saúde",
  urban_services:     "Serviços Urbanos",
};

// camadas — `prefix: true` significa que a chave é específica do perfil ativo
const LAYER_CONFIG = {
  opportunity_score: {
    label: "Oportunidade de Investimento", invert: false, prefix: true,
    hint: "Score composto: mercado + acesso + atratividade − concorrência − restrição (ponderado pelo perfil).",
  },
  competition_pressure: {
    label: "Pressão Competitiva", invert: true, prefix: true,
    hint: "Densidade de estabelecimentos do CNAE-alvo (perfil) no hex e no entorno.",
  },
  market_potential: {
    label: "Potencial de Mercado", invert: false, prefix: true,
    hint: "Densidade econômica + demanda populacional (sensível ao perfil).",
  },
  urban_attractiveness: {
    label: "Atratividade Urbana", invert: false, prefix: true,
    hint: "Permissividade de vias + centralidade + densidade viária + amenidades urbanas.",
  },
  restriction_penalty: {
    label: "Penalidade Regulatória", invert: true, prefix: true,
    hint: "Restrições de zoneamento (ZP, ZPAM, ZEIS) e baixa permissividade nas vias do entorno.",
  },
  accessibility_score: {
    label: "Acessibilidade", invert: false, prefix: true,
    hint: "Decaimento de distância a paradas + embarque ponderado + densidade viária.",
  },
  best_fit: {
    label: "Melhor Perfil por Hex", invert: false, prefix: false,
    hint: "Para cada hexágono, qual dos 3 perfis tem o maior score. Cor = perfil dominante.",
    categorical: true,
  },
};

const QUADRANT_COLORS = {
  sweet_spot: "#6f8f6a",
  saturated:  "#B85E45",
  emerging:   "#59758D",
  avoid:      "#ad6a64",
};

const QUADRANT_LABELS = {
  sweet_spot: "Melhor Oportunidade",
  saturated:  "Saturado",
  emerging:   "Emergente",
  avoid:      "Evitar",
};

const PROFILE_COLORS = {
  convenience_retail: "#B85E45",
  health_services:    "#59758D",
  urban_services:     "#5a7a8e",
};

const PALETTES = {
  positive: ["#F0EEE3", "#D2DEE8", "#A4BCCC", "#7898B0", "#59758D"],
  negative: ["#F0EEE3", "#EED2CC", "#E0AB9F", "#CF8371", "#B85E45"],
};

const CLASS_LABELS = {
  alta:  "Alta Oportunidade",
  media: "Média Oportunidade",
  baixa: "Baixa Oportunidade",
};

const HEX_OPACITY_DEFAULT = 0.72;
const HEX_OPACITY_MIN = 0.10;
const HEX_OPACITY_MAX = 1.00;
let HEX_FILL_OPACITY = HEX_OPACITY_DEFAULT;
let HEX_HOVER_OPACITY = Math.min(1, HEX_OPACITY_DEFAULT + 0.18);
let HEX_SELECTED_OPACITY = Math.min(1, HEX_OPACITY_DEFAULT + 0.28);

function setHexOpacity(v) {
  HEX_FILL_OPACITY = v;
  HEX_HOVER_OPACITY = Math.min(1, v + 0.18);
  HEX_SELECTED_OPACITY = Math.min(1, v + 0.28);
  if (hexLayer) {
    hexLayer.eachLayer((lyr) => {
      const isSelected = lyr === selectedLayer;
      lyr.setStyle({ fillOpacity: isSelected ? HEX_SELECTED_OPACITY : HEX_FILL_OPACITY });
    });
  }
  const valEl = document.getElementById("opacity-value");
  if (valEl) valEl.textContent = Math.round(v * 100) + "%";
}

// estado
let map, hexLayer, geojsonData, insightsData;
let currentProfile = "convenience_retail";
let currentLayerKey = "opportunity_score";
let selectedLayer = null;
let onlySweetSpots = false;
let layerByHexId = new Map();
let hoverTooltip;

// init
document.addEventListener("DOMContentLoaded", async () => {
  initMap();
  bindControls();
  bindGuide();
  hoverTooltip = document.getElementById("hover-tooltip");
  await Promise.all([loadHex(), loadInsights()]);
  renderLayer();
  buildLegend();
  refreshInsightsUI();
  hideLoader();
  maybeShowGuide();
});

// guia (modal de boas-vindas — interpretação de índices)
const GUIDE_STORAGE_KEY = "bh_invest_guide_seen_v1";

function bindGuide() {
  const modal = document.getElementById("guide-modal");
  if (!modal) return;
  document.getElementById("btn-guide")?.addEventListener("click", () => openGuide(true));
  modal.querySelectorAll("[data-close]").forEach((el) => {
    el.addEventListener("click", closeGuide);
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !modal.classList.contains("hidden")) closeGuide();
  });
}

function maybeShowGuide() {
  try {
    if (localStorage.getItem(GUIDE_STORAGE_KEY) === "1") return;
  } catch (_) { /* ignore */ }
  setTimeout(() => openGuide(false), 350);
}

function openGuide(forceShow) {
  const modal = document.getElementById("guide-modal");
  if (!modal) return;
  if (forceShow) {
    const skip = document.getElementById("guide-skip-next");
    if (skip) skip.checked = false;
  }
  modal.classList.remove("hidden");
  modal.setAttribute("aria-hidden", "false");
}

function closeGuide() {
  const modal = document.getElementById("guide-modal");
  if (!modal) return;
  modal.classList.add("hidden");
  modal.setAttribute("aria-hidden", "true");
  const skip = document.getElementById("guide-skip-next");
  try {
    if (skip && skip.checked) localStorage.setItem(GUIDE_STORAGE_KEY, "1");
    else localStorage.removeItem(GUIDE_STORAGE_KEY);
  } catch (_) { /* ignore */ }
}

function initMap() {
  map = L.map("map", {
    center: CONFIG.center,
    zoom: CONFIG.zoom,
    minZoom: CONFIG.minZoom,
    maxZoom: CONFIG.maxZoom,
    zoomControl: true,
  });

  L.tileLayer("https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png", {
    attribution: '© <a href="https://www.openstreetmap.org/copyright">OSM</a> © <a href="https://carto.com/">CARTO</a>',
    subdomains: "abcd",
    maxZoom: 19,
  }).addTo(map);

  map.on("click", () => {
    if (selectedLayer) { hexLayer.resetStyle(selectedLayer); selectedLayer = null; }
    closePanel();
  });
  map.on("mousemove", (e) => positionTooltip(e.originalEvent));
}

// carregamento de dados
async function loadHex() {
  setLoaderText("Carregando hex_score.geojson…");
  try {
    const resp = await fetch(CONFIG.hexPath);
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    geojsonData = await resp.json();
  } catch (err) {
    setLoaderText("Erro ao carregar hex_score.geojson");
    console.error(err);
    throw err;
  }
}

async function loadInsights() {
  try {
    const resp = await fetch(CONFIG.insightsPath);
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    insightsData = await resp.json();
  } catch (err) {
    console.warn("insights.json indisponível:", err);
    insightsData = null;
  }
}

// renderização do mapa
function getValueForFeature(feature, layerKey, profile) {
  const cfg = LAYER_CONFIG[layerKey];
  const p = feature.properties;
  if (layerKey === "best_fit") return null;
  return cfg.prefix ? p[`${profile}_${layerKey}`] : p[layerKey];
}

function bestProfileForFeature(feature) {
  const p = feature.properties;
  let best = null, bestScore = -Infinity;
  for (const prof of PROFILES) {
    const v = p[`${prof}_opportunity_score`];
    if (v === null || v === undefined) continue;
    if (v > bestScore) { best = prof; bestScore = v; }
  }
  return { best, score: bestScore };
}

function getValues(features, layerKey, profile) {
  return features
    .map(f => getValueForFeature(f, layerKey, profile))
    .filter(v => v !== null && v !== undefined && !isNaN(v));
}

function colorForValue(value, min, max, palette) {
  if (max === min || isNaN(value) || value === null || value === undefined) return "#dee2e6";
  const t = Math.max(0, Math.min(1, (value - min) / (max - min)));
  const n = palette.length - 1;
  const i = Math.floor(t * n);
  const f = t * n - i;
  if (i >= n) return palette[n];
  return lerpColor(palette[i], palette[i + 1], f);
}

function lerpColor(c1, c2, t) {
  const p = (hex) => parseInt(hex.slice(1), 16);
  const v1 = p(c1), v2 = p(c2);
  const r1 = (v1 >> 16) & 0xff, g1 = (v1 >> 8) & 0xff, b1 = v1 & 0xff;
  const r2 = (v2 >> 16) & 0xff, g2 = (v2 >> 8) & 0xff, b2 = v2 & 0xff;
  const r = Math.round(r1 + (r2 - r1) * t);
  const g = Math.round(g1 + (g2 - g1) * t);
  const b = Math.round(b1 + (b2 - b1) * t);
  return `#${r.toString(16).padStart(2,"0")}${g.toString(16).padStart(2,"0")}${b.toString(16).padStart(2,"0")}`;
}

function styleForFeature(feature, min, max, palette, isCategorical) {
  if (isCategorical) {
    const { best } = bestProfileForFeature(feature);
    return {
      fillColor: PROFILE_COLORS[best] || "#DCDBCE",
      fillOpacity: HEX_FILL_OPACITY,
      color: "rgba(35,57,54,0.10)", weight: 0.4,
    };
  }
  const val = getValueForFeature(feature, currentLayerKey, currentProfile);
  return {
    fillColor: colorForValue(val, min, max, palette),
    fillOpacity: HEX_FILL_OPACITY,
    color: "rgba(35,57,54,0.10)", weight: 0.4,
  };
}

function renderLayer() {
  if (!geojsonData) return;
  if (hexLayer) map.removeLayer(hexLayer);
  layerByHexId = new Map();

  const cfg = LAYER_CONFIG[currentLayerKey];
  const isCategorical = !!cfg.categorical;
  const palette = cfg.invert ? PALETTES.negative : PALETTES.positive;
  let min = 0, max = 1;
  if (!isCategorical) {
    const vals = getValues(geojsonData.features, currentLayerKey, currentProfile);
    min = vals.length ? Math.min(...vals) : 0;
    max = vals.length ? Math.max(...vals) : 1;
  }

  const filterFn = onlySweetSpots
    ? (f) => f.properties[`${currentProfile}_strategic_quadrant`] === "sweet_spot"
    : null;

  hexLayer = L.geoJSON(geojsonData, {
    filter: filterFn ? (f) => filterFn(f) : undefined,
    style: (feature) => styleForFeature(feature, min, max, palette, isCategorical),
    onEachFeature: (feature, layer) => {
      layerByHexId.set(feature.properties.hex_id, layer);
      layer.on({
        mouseover: (e) => onHover(e, feature, layer),
        mousemove: (e) => positionTooltip(e.originalEvent),
        mouseout:  (e) => onHoverOut(e, layer),
        click:     (e) => onClick(e, feature, layer),
      });
    },
  }).addTo(map);

  if (!map._hasFit && hexLayer.getBounds().isValid()) {
    map.fitBounds(hexLayer.getBounds(), { padding: [20, 20] });
    map._hasFit = true;
  }
}

// hover, tooltip, click

function onHover(_e, feature, layer) {
  if (layer === selectedLayer) return;
  layer.setStyle({ fillOpacity: HEX_HOVER_OPACITY, weight: 1, color: "#59758D" });
  showTooltip(feature.properties);
}
function onHoverOut(_e, layer) {
  if (layer !== selectedLayer) hexLayer.resetStyle(layer);
  hideTooltip();
}
function onClick(e, feature, layer) {
  if (selectedLayer) hexLayer.resetStyle(selectedLayer);
  selectedLayer = layer;
  layer.setStyle({ fillOpacity: HEX_SELECTED_OPACITY, weight: 1.8, color: "#3a5063" });
  openPanel(feature.properties);
  L.DomEvent.stopPropagation(e);
}

function flyToHex(hexId) {
  const layer = layerByHexId.get(hexId);
  if (!layer) return;
  map.flyToBounds(layer.getBounds(), { padding: [80, 80], duration: 0.6, maxZoom: 16 });
  if (selectedLayer) hexLayer.resetStyle(selectedLayer);
  selectedLayer = layer;
  layer.setStyle({ fillOpacity: HEX_SELECTED_OPACITY, weight: 1.8, color: "#3a5063" });
  openPanel(layer.feature.properties);
}

function showTooltip(props) {
  if (!hoverTooltip) return;
  const { best } = bestProfileForFeature({ properties: props });
  const rows = PROFILES.map(prof => {
    const score = props[`${prof}_opportunity_score`];
    const isBest = prof === best;
    return `
      <div class="tt-row ${isBest ? "best" : ""}">
        <span class="tt-dot" style="background:${PROFILE_COLORS[prof]}"></span>
        <span class="tt-name">${PROFILE_SHORT[prof]}</span>
        <span class="tt-val">${score !== null && score !== undefined ? Number(score).toFixed(3) : "—"}</span>
      </div>`;
  }).join("");
  const bairro = props.bairro_nome || "—";
  hoverTooltip.innerHTML = `
    <div class="tt-head">
      <div class="tt-bairro">${bairro}</div>
    </div>
    <div class="tt-body">${rows}</div>
  `;
  hoverTooltip.classList.remove("hidden");
}
function hideTooltip() {
  if (hoverTooltip) hoverTooltip.classList.add("hidden");
}
function positionTooltip(evt) {
  if (!hoverTooltip || hoverTooltip.classList.contains("hidden")) return;
  const x = evt.clientX + 16;
  const y = evt.clientY + 16;
  hoverTooltip.style.left = `${x}px`;
  hoverTooltip.style.top = `${y}px`;
}

// painel lateral de detalhe (com tabs)
function openPanel(props) {
  const p = currentProfile;
  const get = (key) => props[`${p}_${key}`] ?? props[key] ?? null;

  const score      = get("opportunity_score");
  const scoreNorm  = get("opportunity_score_norm");
  const pct        = get("opportunity_percentile");
  const cls        = get("opportunity_class") || "—";
  const quadrant   = get("strategic_quadrant") || "—";
  const market     = get("market_potential");
  const access     = get("accessibility_score");
  const attract    = get("urban_attractiveness");
  const compete    = get("competition_pressure");
  const restrict   = get("restriction_penalty");
  const regSummary = get("regulation_summary") || "atencao";
  const bairro     = props.bairro_nome || "—";
  const hexId      = props.hex_id || "—";

  // Header
  setText("panel-hex-id", hexId);
  setText("panel-bairro", bairro !== "—" ? bairro : "Área sem bairro");
  setText("panel-score", score !== null && score !== undefined ? Number(score).toFixed(3) : "—");
  setText("panel-percentile",
    pct !== null && pct !== undefined
      ? `top ${(100 - pct * 100).toFixed(0)}% da cidade`
      : "—");

  // Best fit: só mostra se o melhor perfil é DIFERENTE do que o user está vendo
  const { best } = bestProfileForFeature({ properties: props });
  const bfStamp = document.getElementById("best-fit-stamp");
  if (best && best !== currentProfile) {
    bfStamp.style.display = "";
    bfStamp.style.borderColor = PROFILE_COLORS[best];
    bfStamp.style.color = PROFILE_COLORS[best];
    setText("best-fit-name", `→ ${PROFILE_SHORT[best]}`);
  } else {
    bfStamp.style.display = "none";
  }

  // Badges
  const cb = document.getElementById("panel-class-badge");
  cb.textContent = CLASS_LABELS[cls] || cls;
  cb.className = `opportunity-badge ${cls}`;

  const qb = document.getElementById("panel-quadrant-badge");
  qb.textContent = QUADRANT_LABELS[quadrant] || quadrant;
  qb.className = `quadrant-badge ${quadrant}`;

  setWidth("panel-score-bar", scoreNorm !== null ? scoreNorm : (pct ?? 0));

  // Tab SCORE: 5 features
  setMetric("m-market",  "mb-market",  market);
  setMetric("m-access",  "mb-access",  access);
  setMetric("m-attract", "mb-attract", attract);
  setMetric("m-compete", "mb-compete", compete);
  setMetric("m-restrict","mb-restrict",restrict);

  const extraCard = document.getElementById("extra-feature-card");
  extraCard.style.display = "";
  setText("extra-feature-label", "Diversidade CNAE");
  const div = props.cnae_diversity;
  setMetric("m-extra", "mb-extra", div !== null && div !== undefined ? div / 30 : null);

  setText("cx-estab", fmtInt(props.total_estabelecimentos));
  setText("cx-cnae", fmtInt(props.cnae_diversity));
  setText("cx-pressure", compete !== null && compete !== undefined ? compete.toFixed(3) : "—");
  setBarById("cx-pressure-bar", compete, true);
  setText("cx-ubs", fmtInt(props.ubs_count_800m));

  setText("ur-embark", fmtInt(props.embark_total_800m));
  setText("ur-stops", fmtInt(props.bus_stop_count_400m));
  const perm = props.permissividade_score;
  setText("ur-perm", perm !== null && perm !== undefined ? Number(perm).toFixed(2) : "—");
  setBarById("ur-perm-bar", perm);
  const cent = props.centrality_share;
  setText("ur-cent", cent !== null && cent !== undefined
    ? `${(cent * 100).toFixed(0)}%` : "—");

  // Regulação
  const regTag = document.getElementById("regulation-tag");
  const regIcons = { favoravel: "✓", atencao: "!", restrita: "⊘" };
  const regTexts = {
    favoravel: "Favorável ao uso pretendido",
    atencao:   "Atenção regulatória",
    restrita:  "Zona Restrita",
  };
  regTag.className = `regulation-tag ${regSummary}`;
  setText("regulation-icon", regIcons[regSummary] || "·");
  setText("regulation-text", regTexts[regSummary] || regSummary);

  // Tab PERFIS: comparativo dos 3
  renderProfilesStack(props);

  document.getElementById("side-panel").classList.remove("hidden");
}

function renderProfilesStack(props) {
  const stack = document.getElementById("profiles-stack");
  stack.innerHTML = "";
  const { best } = bestProfileForFeature({ properties: props });

  // pega o range de scores deste hex para normalizar a barra
  const scores = PROFILES.map(prof => props[`${prof}_opportunity_score`] ?? 0);
  const maxScore = Math.max(...scores, 0.0001);

  PROFILES.forEach(prof => {
    const score = props[`${prof}_opportunity_score`];
    const cls = props[`${prof}_opportunity_class`] || "—";
    const quad = props[`${prof}_strategic_quadrant`] || "—";
    const compete = props[`${prof}_competition_pressure`] ?? 0;
    const market = props[`${prof}_market_potential`] ?? 0;
    const isBest = prof === best;
    const isCurr = prof === currentProfile;
    const widthPct = score ? (score / maxScore) * 100 : 0;
    const card = document.createElement("div");
    card.className = `profile-card ${isBest ? "best" : ""} ${isCurr ? "current" : ""}`;
    card.style.borderLeftColor = PROFILE_COLORS[prof];
    card.innerHTML = `
      <div class="pc-head">
        <div class="pc-name">
          <span class="pc-dot" style="background:${PROFILE_COLORS[prof]}"></span>
          ${PROFILE_LABELS[prof]}
          ${isBest ? '<span class="pc-best-tag">★ best fit</span>' : ""}
        </div>
        <div class="pc-score">${score !== null && score !== undefined ? Number(score).toFixed(3) : "—"}</div>
      </div>
      <div class="pc-bar"><div class="pc-bar-fill" style="width:${widthPct}%; background:${PROFILE_COLORS[prof]}"></div></div>
      <div class="pc-foot">
        <span class="qd-tag ${quad}">${QUADRANT_LABELS[quad] || ""}</span>
        <span class="pc-mini">M ${market.toFixed(2)} · C ${compete.toFixed(2)}</span>
        <span class="pc-class pc-class-${cls}">${CLASS_LABELS[cls] || ""}</span>
      </div>
    `;
    card.addEventListener("click", () => switchProfile(prof));
    stack.appendChild(card);
  });
}

function closePanel() {
  document.getElementById("side-panel").classList.add("hidden");
}

// helpers de UI

function setText(id, val) { const el = document.getElementById(id); if (el) el.textContent = val; }
function setWidth(id, val) {
  const el = document.getElementById(id);
  if (el) el.style.width = val !== null && val !== undefined ? `${(val * 100).toFixed(1)}%` : "0%";
}
function setMetric(valueId, barId, val) {
  setText(valueId, val !== null && val !== undefined ? Number(val).toFixed(2) : "—");
  setWidth(barId, val);
}
function setBarById(id, val, isNeg = false) {
  const el = document.getElementById(id);
  if (!el) return;
  el.style.width = val !== null && val !== undefined ? `${Math.min(100, Math.max(0, val * 100)).toFixed(1)}%` : "0%";
  el.style.background = isNeg ? "var(--red)" : "var(--accent)";
}
function fmtInt(v) {
  if (v === null || v === undefined || isNaN(v)) return "—";
  return Number(v).toLocaleString("pt-BR", { maximumFractionDigits: 0 });
}

// painel de insights (esquerda)

function refreshInsightsUI() {
  if (!insightsData) {
    document.getElementById("insights-panel").classList.add("disabled");
    return;
  }
  const p = currentProfile;
  const block = insightsData.by_profile[p];
  if (!block) return;

  document.getElementById("insights-profile-label").textContent = block.label;

  renderKPIs(insightsData.city_kpis, block.kpis);
  renderQuadrants(block.kpis.quadrant_counts);
  renderProfileCompare(insightsData.by_profile);
  renderTopHex(block.top_hex);
  renderTopSweet(block.top_sweet_spots);
}

function renderKPIs(city, profileKpis) {
  const grid = document.getElementById("kpi-grid");
  const totalHex = city.total_hex || 0;
  const cls = profileKpis.class_counts || {};
  const qd = profileKpis.quadrant_counts || {};
  const altaPct = totalHex ? ((cls.alta || 0) * 100 / totalHex).toFixed(0) : 0;
  const sweetPct = totalHex ? ((qd.sweet_spot || 0) * 100 / totalHex).toFixed(0) : 0;
  const satPct = totalHex ? ((qd.saturated || 0) * 100 / totalHex).toFixed(0) : 0;
  const ctx = profileKpis.context_means || {};
  const fm = profileKpis.feature_means || {};
  const cnaeMean = fm.cnae_diversity ?? ctx.cnae_diversity ?? 0;
  const estabMean = ctx.total_estabelecimentos ?? 0;
  const embMean = ctx.embark_total_800m ?? 0;

  const kpis = [
    { label: "Hex c/ alta oportunidade", value: cls.alta || 0, sub: `${altaPct}% da cidade` },
    { label: "Melhores Oportunidades",   value: qd.sweet_spot || 0, sub: `${sweetPct}% da cidade`, accent: "green" },
    { label: "Áreas Saturadas",          value: qd.saturated || 0, sub: `${satPct}% da cidade`, accent: "orange" },
    { label: "Score médio",              value: (profileKpis.score_mean ?? 0).toFixed(3), sub: `mediana ${(profileKpis.score_p50 ?? 0).toFixed(3)}` },
    { label: "Concorrência média",       value: (fm.competition_pressure ?? 0).toFixed(3), sub: `${cnaeMean.toFixed(1)} CNAEs/hex`, accent: "red" },
    { label: "Densidade econômica",      value: estabMean.toFixed(0), sub: `μ ${fmtInt(embMean)} embarques/hex`, accent: "green" },
  ];
  grid.innerHTML = kpis.map(k => `
    <div class="kpi-card ${k.accent || ""}">
      <span class="kpi-dot"></span>
      <div class="kpi-value">${k.value}</div>
      <div class="kpi-label">${k.label}</div>
      <div class="kpi-sub">${k.sub}</div>
    </div>
  `).join("");
}

function renderQuadrants(counts) {
  const order = ["sweet_spot", "saturated", "emerging", "avoid"];
  const total = order.reduce((acc, k) => acc + (counts[k] || 0), 0);
  const bar = document.getElementById("quadrant-bar");
  bar.innerHTML = "";
  order.forEach(k => {
    const pct = total ? (counts[k] || 0) * 100 / total : 0;
    if (pct === 0) return;
    const seg = document.createElement("div");
    seg.className = "quadrant-seg";
    seg.style.width = `${pct}%`;
    seg.style.background = QUADRANT_COLORS[k];
    seg.title = `${QUADRANT_LABELS[k]}: ${counts[k]} hex (${pct.toFixed(1)}%)`;
    bar.appendChild(seg);
  });
  const legend = document.getElementById("quadrant-legend");
  legend.innerHTML = order.map(k => `
    <div class="qd-item">
      <span class="qd-dot" style="background:${QUADRANT_COLORS[k]}"></span>
      <span class="qd-name">${QUADRANT_LABELS[k]}</span>
      <span class="qd-count">${counts[k] || 0}</span>
    </div>
  `).join("");
}

function renderProfileCompare(byProfile) {
  const wrap = document.getElementById("profile-compare");
  wrap.innerHTML = "";
  // pega max de score_mean entre perfis para normalizar
  const maxMean = Math.max(...PROFILES.map(p => byProfile[p]?.kpis.score_mean || 0)) || 0.0001;
  PROFILES.forEach(prof => {
    const k = byProfile[prof]?.kpis;
    if (!k) return;
    const isCurr = prof === currentProfile;
    const widthPct = (k.score_mean / maxMean) * 100;
    const sweetCount = k.quadrant_counts?.sweet_spot || 0;
    const compMean = k.feature_means?.competition_pressure || 0;
    const row = document.createElement("button");
    row.className = `cmp-row ${isCurr ? "active" : ""}`;
    row.innerHTML = `
      <div class="cmp-head">
        <span class="cmp-dot" style="background:${PROFILE_COLORS[prof]}"></span>
        <span class="cmp-name">${PROFILE_SHORT[prof]}</span>
        <span class="cmp-mean">μ ${k.score_mean.toFixed(3)}</span>
      </div>
      <div class="cmp-bar"><div style="width:${widthPct}%; background:${PROFILE_COLORS[prof]}"></div></div>
      <div class="cmp-foot">
        <span>${sweetCount} top áreas</span>
        <span>concorrência ${compMean.toFixed(2)}</span>
      </div>
    `;
    row.addEventListener("click", () => switchProfile(prof));
    wrap.appendChild(row);
  });
}

function renderTopHex(items) {
  const list = document.getElementById("top-hex-list");
  list.innerHTML = "";
  items.slice(0, 8).forEach((it, i) => {
    const li = document.createElement("li");
    li.className = "ranked-item";
    li.innerHTML = `
      <span class="rank">${i + 1}</span>
      <div class="ranked-info">
        <div class="ranked-bairro">${it.bairro || "—"}</div>
        <div class="ranked-meta">
          <span class="ranked-score">${(it.opportunity_score ?? 0).toFixed(3)}</span>
          <span class="qd-tag ${it.strategic_quadrant}">${QUADRANT_LABELS[it.strategic_quadrant] || ""}</span>
        </div>
      </div>
    `;
    li.addEventListener("click", () => flyToHex(it.hex_id));
    list.appendChild(li);
  });
}

function renderTopSweet(items) {
  const list = document.getElementById("top-sweet-list");
  list.innerHTML = "";
  if (!items.length) {
    list.innerHTML = `<li class="empty">Nenhuma melhor oportunidade identificada para este perfil.</li>`;
    return;
  }
  items.slice(0, 6).forEach((it) => {
    const li = document.createElement("li");
    li.className = "ranked-item compact";
    li.innerHTML = `
      <div class="ranked-info">
        <div class="ranked-bairro">${it.bairro || "—"}</div>
        <div class="ranked-meta tiny">
          M ${(it.market_potential ?? 0).toFixed(2)} ·
          A ${(it.accessibility_score ?? 0).toFixed(2)} ·
          C ${(it.competition_pressure ?? 0).toFixed(2)}
        </div>
      </div>
      <span class="ranked-score sweet">${(it.opportunity_score ?? 0).toFixed(3)}</span>
    `;
    li.addEventListener("click", () => flyToHex(it.hex_id));
    list.appendChild(li);
  });
}

// legenda

function buildLegend() {
  const title = document.getElementById("legend-title");
  const items = document.getElementById("legend-items");
  const cfg = LAYER_CONFIG[currentLayerKey];

  title.textContent = cfg.label;
  items.innerHTML = "";

  if (cfg.categorical) {
    PROFILES.forEach(prof => {
      const div = document.createElement("div");
      div.className = "legend-item";
      div.innerHTML = `<div class="legend-swatch" style="background:${PROFILE_COLORS[prof]}"></div><span>${PROFILE_SHORT[prof]}</span>`;
      items.appendChild(div);
    });
    return;
  }
  const palette = cfg.invert ? PALETTES.negative : PALETTES.positive;
  const labels = ["Muito baixo", "Baixo", "Médio", "Alto", "Muito alto"];
  palette.forEach((color, i) => {
    const div = document.createElement("div");
    div.className = "legend-item";
    div.innerHTML = `<div class="legend-swatch" style="background:${color}"></div><span>${labels[i]}</span>`;
    items.appendChild(div);
  });
}

// controles

const PROFILE_LABELS_SHORT = {
  convenience_retail: { num: "01", name: "Conveniência" },
  health_services:    { num: "02", name: "Saúde" },
  urban_services:     { num: "03", name: "Serviços Urbanos" },
};

function switchProfile(prof) {
  currentProfile = prof;
  document.querySelectorAll("[data-profile]").forEach(b => {
    b.classList.toggle("active", b.dataset.profile === prof);
  });
  const lbl = PROFILE_LABELS_SHORT[prof];
  if (lbl) {
    const num = document.getElementById("ps-trigger-num");
    const name = document.getElementById("ps-trigger-name");
    if (num) num.textContent = lbl.num;
    if (name) name.textContent = lbl.name;
  }
  closeProfileMenu();
  renderLayer();
  buildLegend();
  refreshInsightsUI();
  if (selectedLayer) openPanel(selectedLayer.feature.properties);
}

function openProfileMenu() {
  const menu = document.getElementById("ps-menu");
  const trig = document.getElementById("ps-trigger");
  if (!menu || !trig) return;
  menu.hidden = false;
  trig.setAttribute("aria-expanded", "true");
  trig.classList.add("open");
}
function closeProfileMenu() {
  const menu = document.getElementById("ps-menu");
  const trig = document.getElementById("ps-trigger");
  if (!menu || !trig) return;
  menu.hidden = true;
  trig.setAttribute("aria-expanded", "false");
  trig.classList.remove("open");
}
function toggleProfileMenu() {
  const menu = document.getElementById("ps-menu");
  if (!menu) return;
  if (menu.hidden) openProfileMenu(); else closeProfileMenu();
}

function bindControls() {
  const trig = document.getElementById("ps-trigger");
  if (trig) trig.addEventListener("click", (e) => { e.stopPropagation(); toggleProfileMenu(); });
  document.querySelectorAll(".ps-item[data-profile]").forEach((btn) => {
    btn.addEventListener("click", () => switchProfile(btn.dataset.profile));
  });
  document.addEventListener("click", (e) => {
    const sel = document.getElementById("profile-selector");
    if (sel && !sel.contains(e.target)) closeProfileMenu();
  });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeProfileMenu(); });

  document.querySelectorAll(".lr-link[data-layer]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".lr-link[data-layer]").forEach(b => b.classList.remove("active"));
      btn.classList.add("active");
      currentLayerKey = btn.dataset.layer;
      renderLayer();
      buildLegend();
    });
  });

  const sweetBtn = document.getElementById("btn-sweet-spots");
  sweetBtn.addEventListener("click", () => {
    onlySweetSpots = !onlySweetSpots;
    sweetBtn.classList.toggle("on", onlySweetSpots);
    sweetBtn.innerHTML = onlySweetSpots
      ? `<span class="lr-chip-dot"></span><em>Mostrar</em> Todos`
      : `<span class="lr-chip-dot"></span><em>Só</em> Melhores`;
    renderLayer();
  });

  document.getElementById("panel-close").addEventListener("click", () => {
    if (selectedLayer) { hexLayer.resetStyle(selectedLayer); selectedLayer = null; }
    closePanel();
  });

  // Tabs do side panel
  document.querySelectorAll(".tab-btn").forEach(btn => {
    btn.addEventListener("click", () => {
      const t = btn.dataset.tab;
      document.querySelectorAll(".tab-btn").forEach(b => b.classList.toggle("active", b === btn));
      document.querySelectorAll(".tab-content").forEach(c => {
        c.classList.toggle("active", c.id === `tab-${t}`);
      });
    });
  });

  const insightsToggle = document.getElementById("insights-toggle");
  insightsToggle.addEventListener("click", () => {
    document.getElementById("insights-panel").classList.toggle("collapsed");
    insightsToggle.textContent =
      document.getElementById("insights-panel").classList.contains("collapsed") ? "›" : "‹";
  });

  const opacitySlider = document.getElementById("opacity-slider");
  if (opacitySlider) {
    opacitySlider.addEventListener("input", (e) => {
      setHexOpacity(Number(e.target.value) / 100);
    });
  }
}

// loading overlay

function setLoaderText(text) {
  // intentionally minimal; only used to display fatal errors
  const main = document.querySelector("#loading-overlay .loader-text");
  if (main && /erro/i.test(text)) main.textContent = text;
}
function hideLoader() {
  const overlay = document.getElementById("loading-overlay");
  if (overlay) {
    overlay.classList.add("fade-out");
    setTimeout(() => overlay.remove(), 450);
  }
}
