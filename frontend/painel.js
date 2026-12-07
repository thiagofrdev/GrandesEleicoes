// Painel do Grandes Eleições: desenha o grafo, anima as mensagens e manda as ações para a API.
// HTML, CSS e JS puros. O backend é a fonte da verdade; aqui só desenhamos o que ele manda.

const svg = document.getElementById("grafo");
const LARG = 1000, ALT = 620;
const CORES = ["#2563eb", "#dc2626", "#16a34a", "#9333ea", "#ea580c", "#0891b2", "#c026d3", "#65a30d", "#b45309", "#4f46e5", "#be123c", "#0d9488"];

const CORES_MSG = {
  ELEICAO: "#ef4444", OK: "#f97316", NAO: "#fca5a5", NOVO_SUPERPAR: "#dc2626", CIENTE: "#fda4af",
  ELEICAO_SP: "#8b5cf6", COORDENADOR: "#7c3aed", PING_COORD: "#c4b5fd",
  PASSA_FICHA: "#eab308", ACEITA: "#eab308", RECUSA: "#fde047", NOVA_FICHA: "#ca8a04",
  DISSOLVER: "#ca8a04", OK_DISSOLVER: "#ca8a04", FICHA: "#facc15",
  JUNTAR: "#0ea5e9", ACEITO: "#0ea5e9", RECUSADO: "#7dd3fc", SAIR: "#0ea5e9", REBAIXADO: "#0284c7", SEM_VAGA: "#0369a1",
  PING: "#94a3b8", PONG: "#94a3b8",
};
const COM_ROTULO = new Set(["ELEICAO", "OK", "NOVO_SUPERPAR", "ELEICAO_SP", "COORDENADOR", "PASSA_FICHA", "NOVA_FICHA", "DISSOLVER", "SEM_VAGA"]);

let E = null;              // último /estado
let seq = 0;               // última mensagem recebida
let relogio = 0;           // diferença entre o relógio do servidor e o do navegador
let mensagens = [];        // mensagens em trânsito (para animar)
let aba = "grafo";
let adicionando = false;
let dhtN = 4;              // quantos superpares na visão DHT
const sel = new Set();
const opc = { forcas: true, vizinhos: false, gossip: false, capacidade: true, heartbeat: true, pc: true };
const COR_PC = { 1: "#0f766e", 2: "#be185d" };
const posLocal = new Map(); // posições enquanto o usuário arrasta
let arrasto = null;        // { id, moveu, inicio } ou { caixa: {x0,y0,x1,y1} }
let ultimoEnvioMover = 0;
let hover = null;

// ================= API =================

async function api(caminho, corpo) {
  try {
    const r = await fetch(caminho, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(corpo || {}),
    });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) aviso(j.detail || `Erro ${r.status}`);
    return j;
  } catch {
    aviso("Sem conexão com o servidor.");
    return {};
  }
}

function aviso(texto) {
  const el = document.getElementById("aviso");
  el.textContent = texto;
  clearTimeout(aviso.t);
  aviso.t = setTimeout(() => (el.textContent = ""), 4000);
}

async function atualizar() {
  const conexao = document.getElementById("conexao");
  try {
    const r = await fetch(`/estado?desde=${seq}&gossip=${opc.gossip ? 1 : 0}`);
    E = await r.json();
    relogio = E.agora - Date.now() / 1000;
    if (E.seq < seq) mensagens = []; // o servidor reiniciou
    for (const [, de, para, tipo, t0, t1] of E.mensagens) mensagens.push({ de, para, tipo, t0, t1 });
    if (mensagens.length > 900) mensagens = mensagens.slice(-900);
    seq = E.seq;
    conexao.textContent = "ao vivo";
    conexao.className = "conexao ok";
    for (const id of [...sel]) if (!E.nos.some((n) => n.id === id)) sel.delete(id);
    desenharPc();
    desenharLateral();
  } catch {
    conexao.textContent = "sem conexão";
    conexao.className = "conexao erro";
  }
  setTimeout(atualizar, 300);
}

const agoraServidor = () => Date.now() / 1000 + relogio;

// ================= utilidades =================

function porId() {
  const m = new Map();
  if (E) for (const n of E.nos) m.set(n.id, n);
  return m;
}

function corFicha(ficha) {
  if (!ficha) return "#94a3b8";
  const num = parseInt(String(ficha).replace(/\D/g, ""), 10) || 0;
  return CORES[num % CORES.length];
}

function clarear(hex, f) {
  const n = parseInt(hex.slice(1), 16);
  const r = (n >> 16) & 255, g = (n >> 8) & 255, b = n & 255;
  const mix = (c) => Math.round(c + (255 - c) * f);
  return `rgb(${mix(r)},${mix(g)},${mix(b)})`;
}

const fmt = (v, casas = 1) => (v == null ? "–" : v.toFixed(casas).replace(".", ","));
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

// Cor do grupo de cada nó: a cor da ficha do superpar dele (se o superpar o reconhece).
function grupos(mapa) {
  const cor = new Map();
  for (const n of E.nos) {
    if (!n.vivo) continue;
    if (n.papel === "superpar") { cor.set(n.id, corFicha(n.ficha)); continue; }
    const sp = mapa.get(n.superpar);
    if (sp && sp.vivo && sp.papel === "superpar" && sp.clientes.includes(n.id)) cor.set(n.id, corFicha(sp.ficha));
  }
  return cor;
}

// ================= posições (geométrica ou anel DHT) =================

const DHT_C = { x: 500, y: 310, r: 245 };

function kBits() { return Math.ceil(Math.log2(Math.max(dhtN, 1))); }

function posicao(n) {
  if (aba === "dht") {
    const ang = (n.chave / 256) * 2 * Math.PI - Math.PI / 2;
    return { x: DHT_C.x + DHT_C.r * Math.cos(ang), y: DHT_C.y + DHT_C.r * Math.sin(ang) };
  }
  const local = posLocal.get(n.id);
  if (local) return local;
  return { x: n.x, y: n.y };
}

// Superpar de cada nó pela regra do texto: o responsável (sucessor) por "chave AND máscara".
function calcularDht() {
  const k = kBits();
  const mascara = k === 0 ? 0 : (0xff << (8 - k)) & 0xff;
  const vivos = E.nos.filter((n) => n.vivo).sort((a, b) => a.chave - b.chave);
  const sucessor = (chave) => vivos.find((n) => n.chave >= chave) || vivos[0];
  const sp = new Map();
  for (const n of vivos) sp.set(n.id, sucessor(n.chave & mascara));
  return { k, mascara, vivos, sucessor, sp };
}

// ================= desenho =================

function desenhar() {
  if (!E) { requestAnimationFrame(desenhar); return; }
  const t = agoraServidor();
  const mapa = porId();
  const partes = [];
  partes.push(`<defs>
    <marker id="ponta" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
      <path d="M0,0 L10,5 L0,10 z" fill="#f59e0b"/></marker>
  </defs>`);

  if (aba === "grafo") desenharGeometrico(partes, mapa, t);
  else desenharDht(partes, mapa, t);

  // mensagens em trânsito
  mensagens = mensagens.filter((m) => m.t1 > t - 0.05);
  for (const m of mensagens) {
    if (aba !== "grafo") break; // a visão DHT é estática: as mensagens são da simulação geométrica
    if (m.t0 > t) continue;
    if (!opc.gossip && m.tipo === "FICHA") continue;
    if (!opc.heartbeat && (m.tipo === "PING" || m.tipo === "PONG")) continue;
    const a = mapa.get(m.de), b = mapa.get(m.para);
    if (!a || !b) continue;
    const pa = posicao(a), pb = posicao(b);
    const p = Math.min(1, (t - m.t0) / Math.max(m.t1 - m.t0, 0.01));
    const x = pa.x + (pb.x - pa.x) * p, y = pa.y + (pb.y - pa.y) * p;
    const cor = CORES_MSG[m.tipo] || "#64748b";
    const fraca = m.tipo === "FICHA" || m.tipo === "PING" || m.tipo === "PONG";
    partes.push(`<circle cx="${x}" cy="${y}" r="${fraca ? 2.5 : 4.5}" fill="${cor}" opacity="${fraca ? 0.55 : 0.95}"/>`);
    if (COM_ROTULO.has(m.tipo)) {
      partes.push(`<text x="${x + 6}" y="${y - 6}" font-size="9" font-weight="700" fill="${cor}">${m.tipo}</text>`);
    }
  }

  desenharNos(partes, mapa, t);

  if (arrasto && arrasto.caixa) {
    const c = arrasto.caixa;
    const x = Math.min(c.x0, c.x1), y = Math.min(c.y0, c.y1);
    partes.push(`<rect x="${x}" y="${y}" width="${Math.abs(c.x1 - c.x0)}" height="${Math.abs(c.y1 - c.y0)}"
      fill="rgba(37,99,235,.08)" stroke="#2563eb" stroke-dasharray="4 3"/>`);
  }

  svg.innerHTML = partes.join("");
  requestAnimationFrame(desenhar);
}

function desenharGeometrico(partes, mapa, t) {
  const cor = grupos(mapa);
  const raio = E.metricas.raio;

  // grade de fundo
  partes.push(`<rect x="0" y="0" width="${LARG}" height="${ALT}" fill="#fcfcfd"/>`);
  for (let x = 100; x < LARG; x += 100) partes.push(`<line x1="${x}" y1="0" x2="${x}" y2="${ALT}" stroke="#f1f5f9"/>`);
  for (let y = 100; y < ALT; y += 100) partes.push(`<line x1="0" y1="${y}" x2="${LARG}" y2="${y}" stroke="#f1f5f9"/>`);

  // zona de repulsão: círculos de raio R/2 se sobrepõem quando duas fichas se empurram
  if (opc.forcas) {
    for (const n of E.nos) {
      if (!n.vivo || !n.ficha) continue;
      const p = posicao(n);
      partes.push(`<circle cx="${p.x}" cy="${p.y}" r="${raio / 2}" fill="${clarear(corFicha(n.ficha), 0.93)}"
        fill-opacity=".55" stroke="${corFicha(n.ficha)}" stroke-opacity=".25" stroke-dasharray="5 5"/>`);
    }
  }

  // ligações da rede de sobreposição
  if (opc.vizinhos) {
    for (const [a, b] of E.vizinhos) {
      const na = mapa.get(a), nb = mapa.get(b);
      if (!na || !nb) continue;
      const pa = posicao(na), pb = posicao(nb);
      partes.push(`<line x1="${pa.x}" y1="${pa.y}" x2="${pb.x}" y2="${pb.y}" stroke="#cbd5e1" stroke-dasharray="3 3"/>`);
    }
  }

  // nó normal -> seu superpar
  for (const n of E.nos) {
    if (!n.vivo || n.papel === "superpar" || !cor.has(n.id)) continue;
    const sp = mapa.get(n.superpar);
    const pa = posicao(n), pb = posicao(sp);
    partes.push(`<line x1="${pa.x}" y1="${pa.y}" x2="${pb.x}" y2="${pb.y}" stroke="${cor.get(n.id)}" stroke-width="1.6" stroke-opacity=".45"/>`);
  }

  // setas de força
  if (opc.forcas) {
    for (const n of E.nos) {
      if (!n.vivo || !n.ficha) continue;
      const [fx, fy] = n.forca;
      const mag = Math.hypot(fx, fy);
      if (mag < 0.05) continue;
      const p = posicao(n);
      const comp = Math.min(80, 14 + 22 * mag);
      const ux = fx / mag, uy = fy / mag;
      const r0 = n.papel === "superpar" ? 20 : 14;
      const forte = mag >= E.config.limiar;
      partes.push(`<line x1="${p.x + ux * r0}" y1="${p.y + uy * r0}" x2="${p.x + ux * (r0 + comp)}" y2="${p.y + uy * (r0 + comp)}"
        stroke="#f59e0b" stroke-width="${forte ? 3 : 2}" stroke-opacity="${forte ? 1 : 0.45}" marker-end="url(#ponta)"/>`);
    }
  }
}

function desenharDht(partes, mapa, t) {
  const { k, vivos, sp } = calcularDht();
  const regioes = 1 << k;
  const { x: cx, y: cy, r } = DHT_C;
  partes.push(`<rect x="0" y="0" width="${LARG}" height="${ALT}" fill="#fcfcfd"/>`);

  // arcos das regiões (cada uma é um prefixo de k bits)
  for (let j = 0; j < regioes; j++) {
    const a0 = (j / regioes) * 2 * Math.PI - Math.PI / 2;
    const a1 = ((j + 1) / regioes) * 2 * Math.PI - Math.PI / 2;
    const grande = a1 - a0 > Math.PI ? 1 : 0;
    const cor = CORES[j % CORES.length];
    const p0 = { x: cx + r * Math.cos(a0), y: cy + r * Math.sin(a0) };
    const p1 = { x: cx + r * Math.cos(a1 - 0.0001), y: cy + r * Math.sin(a1 - 0.0001) };
    partes.push(`<path d="M${p0.x},${p0.y} A${r},${r} 0 ${grande} 1 ${p1.x},${p1.y}" fill="none" stroke="${cor}" stroke-width="14" stroke-opacity=".22"/>`);
    const am = (a0 + a1) / 2;
    const prefixo = k ? j.toString(2).padStart(k, "0") : "–";
    partes.push(`<text x="${cx + (r + 52) * Math.cos(am)}" y="${cy + (r + 52) * Math.sin(am) + 4}" text-anchor="middle"
      font-size="13" font-weight="700" fill="${cor}">${prefixo}${"·".repeat(8 - k)}</text>`);
  }
  // marcas 0, 64, 128, 192
  for (const v of [0, 64, 128, 192]) {
    const a = (v / 256) * 2 * Math.PI - Math.PI / 2;
    partes.push(`<text x="${cx + (r - 34) * Math.cos(a)}" y="${cy + (r - 34) * Math.sin(a) + 4}" text-anchor="middle" font-size="10" fill="#9ca3af">${v}</text>`);
  }

  // cordas: nó -> seu superpar DHT
  for (const n of vivos) {
    const s = sp.get(n.id);
    if (!s || s.id === n.id) continue;
    const pa = posicao(n), pb = posicao(s);
    const j = n.chave >> (8 - k);
    partes.push(`<line x1="${pa.x}" y1="${pa.y}" x2="${pb.x}" y2="${pb.y}" stroke="${CORES[(k ? j : 0) % CORES.length]}" stroke-opacity=".5" stroke-width="1.5"/>`);
  }
  partes.push(`<text x="${cx}" y="${cy - 6}" text-anchor="middle" font-size="15" font-weight="700" fill="#374151">${new Set([...sp.values()].map((s) => s.id)).size} superpares</text>`);
  partes.push(`<text x="${cx}" y="${cy + 14}" text-anchor="middle" font-size="12" fill="#6b7280">k = ${k} bits · máscara ${mascaraBin(k)}</text>`);
}

function mascaraBin(k) {
  return "1".repeat(k) + "0".repeat(8 - k);
}

function desenharNos(partes, mapa, t) {
  const cor = aba === "grafo" ? grupos(mapa) : null;
  const dht = aba === "dht" ? calcularDht() : null;
  const spsDht = dht ? new Set([...dht.sp.values()].map((s) => s.id)) : null;

  for (const n of E.nos) {
    const p = posicao(n);
    const selecionado = sel.has(n.id);
    let r, preench, contorno, corTexto, tamTexto = 10, peso = 600;

    const ehSp = aba === "grafo" ? n.papel === "superpar" : spsDht.has(n.id);
    let corGrupo;
    if (aba === "grafo") corGrupo = cor.get(n.id);
    else if (n.vivo) corGrupo = CORES[(dht.k ? n.chave >> (8 - dht.k) : 0) % CORES.length];

    if (!n.vivo) {
      r = 9; preench = "#e5e7eb"; contorno = "#9ca3af"; corTexto = "#9ca3af";
    } else if (ehSp) {
      r = 16; preench = corGrupo || "#64748b"; contorno = "#0f172a"; corTexto = "#fff"; tamTexto = 12; peso = 700;
    } else if (corGrupo) {
      r = 10; preench = clarear(corGrupo, 0.72); contorno = corGrupo; corTexto = "#111827";
    } else {
      r = 10; preench = "#fff"; contorno = "#94a3b8"; corTexto = "#475569";
    }

    // anel de eleição (pisca)
    if (n.vivo && n.em_eleicao && aba === "grafo") {
      const pulso = 0.35 + 0.65 * Math.abs(Math.sin(t * 6));
      const corEl = n.em_eleicao === "coord" ? "#8b5cf6" : "#ef4444";
      partes.push(`<circle cx="${p.x}" cy="${p.y}" r="${r + 8}" fill="none" stroke="${corEl}" stroke-width="3" stroke-opacity="${pulso}"/>`);
    }
    // coordenador
    if (n.vivo && aba === "grafo" && n.papel === "superpar" && n.coordenador === n.id) {
      partes.push(`<circle cx="${p.x}" cy="${p.y}" r="${r + 5}" fill="none" stroke="#f59e0b" stroke-width="3"/>`);
      partes.push(`<text x="${p.x}" y="${p.y - r - 9}" text-anchor="middle" font-size="10" font-weight="700" fill="#b45309">coordenador</text>`);
    }
    // ficha em trânsito: anel de progresso até virar superpar
    if (n.vivo && aba === "grafo" && n.ficha && n.papel !== "superpar") {
      const prog = Math.max(0, Math.min(1, (t - n.ficha_desde) / E.config.tempo_estavel));
      const rr = r + 5, circ = 2 * Math.PI * rr;
      partes.push(`<circle cx="${p.x}" cy="${p.y}" r="${rr}" fill="none" stroke="#fde68a" stroke-width="3"/>`);
      partes.push(`<circle cx="${p.x}" cy="${p.y}" r="${rr}" fill="none" stroke="#f59e0b" stroke-width="3"
        stroke-dasharray="${circ * prog} ${circ}" transform="rotate(-90 ${p.x} ${p.y})"/>`);
    }
    // seleção
    if (selecionado) {
      partes.push(`<circle cx="${p.x}" cy="${p.y}" r="${r + (n.ficha ? 11 : 6)}" fill="none" stroke="#111827" stroke-width="2" stroke-dasharray="4 3"/>`);
    }
    if (hover === n.id && !selecionado) {
      partes.push(`<circle cx="${p.x}" cy="${p.y}" r="${r + 5}" fill="none" stroke="#6b7280" stroke-width="1.5"/>`);
    }

    partes.push(`<circle cx="${p.x}" cy="${p.y}" r="${r}" fill="${preench}" stroke="${contorno}" stroke-width="${ehSp ? 2.5 : 1.8}"
      ${n.vivo ? "" : 'stroke-dasharray="3 2"'}/>`);
    partes.push(`<text x="${p.x}" y="${p.y + tamTexto / 2.8}" text-anchor="middle" font-size="${tamTexto}" font-weight="${peso}" fill="${corTexto}">${n.id}</text>`);

    // losango da ficha
    if (n.vivo && n.ficha && aba === "grafo") {
      const dx = p.x + r * 0.75, dy = p.y - r * 0.75;
      partes.push(`<rect x="${dx - 4}" y="${dy - 4}" width="8" height="8" fill="#f59e0b" stroke="#fff" stroke-width="1.2" transform="rotate(45 ${dx} ${dy})"/>`);
    }
    // capacidade (aptidão na eleição) ou chave (DHT)
    const mostraPc = E.par && E.par.dividida && opc.pc;
    if (aba === "grafo" && (opc.capacidade || mostraPc)) {
      const pc = mostraPc ? `<tspan font-weight="700" fill="${COR_PC[n.pc]}">PC${n.pc}</tspan>` : "";
      const cap = opc.capacidade ? `cap ${n.cap}` : "";
      partes.push(`<text x="${p.x}" y="${p.y + r + 11}" text-anchor="middle" font-size="9" fill="#6b7280">${pc}${pc && cap ? " · " : ""}${cap}</text>`);
    } else if (aba === "dht") {
      const ang = (n.chave / 256) * 2 * Math.PI - Math.PI / 2;
      partes.push(`<text x="${p.x + 26 * Math.cos(ang)}" y="${p.y + 26 * Math.sin(ang) + 3}" text-anchor="middle" font-size="9" fill="#6b7280">${n.chave}</text>`);
    }
  }
}

// ================= lateral =================

function desenharLateral() {
  const m = E.metricas;
  const mapa = porId();

  document.getElementById("situacao").innerHTML = `
    <h2>Situação</h2>
    <div class="numeros">
      <div><b>${m.superpares}</b><small>superpares (alvo ${m.alvo})</small></div>
      <div><b>${m.vivos}<span style="font-size:14px;color:#9ca3af">/${m.total}</span></b><small>nós vivos</small></div>
      <div><b>${E.coordenador ?? "–"}</b><small>coordenador</small></div>
      <div><b>${m.fichas}</b><small>fichas</small></div>
      <div><b>${m.fichas - m.superpares}</b><small>fichas em trânsito</small></div>
      <div><b>${m.sem_grupo}</b><small>nós sem grupo</small></div>
    </div>`;

  desenharRequisitos(m);
  desenharEleicao();
  desenharSelecao(mapa);
  desenharContadores();
  desenharEventos();
  if (aba === "dht") desenharCartaoDht(mapa);
}

function desenharRequisitos(m) {
  const lim = E.config.limite;
  const proporcaoAtual = m.vivos ? m.superpares / m.vivos : 0;
  const itens = [
    {
      ok: m.latencia_max != null && m.sem_grupo === 0,
      titulo: "1. Baixa latência até o superpar",
      valor: m.latencia_media == null ? "ninguém ligado a um superpar ainda"
        : `média ${Math.round(m.latencia_media)} ms · pior ${Math.round(m.latencia_max)} ms (cada nó escolhe o superpar mais próximo)`,
    },
    {
      ok: m.menor_distancia_sp == null || m.menor_distancia_sp >= m.raio * 0.6,
      titulo: "2. Superpares bem distribuídos",
      valor: m.menor_distancia_sp == null ? "menos de 2 superpares"
        : `superpares mais próximos a ${Math.round(m.menor_distancia_sp)} px · raio de repulsão ${Math.round(m.raio)} px`,
    },
    {
      ok: m.superpares === m.alvo,
      titulo: "3. Porção predefinida de superpares",
      valor: `${m.superpares} de ${m.vivos} nós (${fmt(proporcaoAtual * 100, 0)}%) · alvo ${m.alvo} = 1 a cada ${Math.round(1 / E.config.proporcao)}`,
    },
    {
      ok: m.maior_grupo <= lim,
      titulo: "4. Limite de nós por superpar",
      valor: `maior grupo: ${m.maior_grupo} de no máximo ${lim}`,
    },
  ];
  document.getElementById("requisitos").innerHTML = `<h2>Requisitos de Lo et al. (ao vivo)</h2>` +
    itens.map((i) => `<div class="req"><span class="marca ${i.ok ? "ok" : "alerta"}">${i.ok ? "✓" : "…"}</span>
      <span class="titulo">${i.titulo}</span><span class="valor">${i.valor}</span></div>`).join("");
}

function desenharEleicao() {
  const el = document.getElementById("eleicao");
  const e = E.eleicao;
  if (!e) {
    el.innerHTML = `<h2>Última eleição</h2><p style="color:#6b7280">Derrube um superpar para ver a eleição acontecer só no grupo dele.</p>`;
    return;
  }
  const n = e.vivos;
  const valentao = n * (n - 1) + (n - 1); // pior caso: n(n-1)/2 ELEICAO + n(n-1)/2 OK + (n-1) COORDENADOR
  const linhas = [
    ["Superpar que caiu", `${e.grupo}${e.tamanho != null ? ` (grupo de ${e.tamanho} nós)` : ""}`],
    ["Percebido por", e.deteccao ? `nó ${e.detector}, ${fmt(e.deteccao - e.queda)} s depois` : "aguardando heartbeat…"],
    ["Novo superpar", e.fim ? `nó ${e.vencedor} (capacidade ${e.capacidade})` : "eleição em andamento…"],
    ["Tempo total", e.fim ? `${fmt(e.fim - e.queda)} s` : "–"],
    ["Mensagens da eleição", e.mensagens],
    ["Nós que participaram", `${e.participantes.length} de ${n}`],
  ];
  el.innerHTML = `<h2>Última eleição de superpar</h2>` +
    linhas.map(([a, b]) => `<div class="eleicao-linha"><span>${a}</span><span>${b}</span></div>`).join("") +
    `<div class="destaque ${e.fim ? "verde" : ""}">Só o grupo órfão reagiu. Um Valentão com todos os ${n} nós custaria
      até <b>${valentao}</b> mensagens no pior caso; aqui foram <b>${e.mensagens}</b>.</div>`;
}

function desenharSelecao(mapa) {
  const barra = document.getElementById("barra-selecao");
  const det = document.getElementById("detalhe");
  const ids = [...sel].sort((a, b) => a - b);
  if (!ids.length) {
    barra.hidden = true;
    det.hidden = true;
    return;
  }
  const nos = ids.map((i) => mapa.get(i)).filter(Boolean);
  const sps = nos.filter((n) => n.vivo && n.papel === "superpar").length;
  const vivos = nos.filter((n) => n.vivo).length;
  barra.hidden = false;
  barra.innerHTML = `<span>${ids.length} selecionado${ids.length > 1 ? "s" : ""}${sps ? ` (${sps} superpar${sps > 1 ? "es" : ""})` : ""}</span>
    ${vivos ? `<button class="perigo" data-acao="derrubar-sel">Derrubar</button>` : ""}
    ${vivos < nos.length ? `<button data-acao="reviver-sel">Reviver</button>` : ""}
    <button class="leve" data-acao="limpar-sel">Limpar</button>`;

  det.hidden = false;
  if (nos.length === 1) {
    const n = nos[0];
    const papel = !n.vivo ? "derrubado" : n.papel === "superpar"
      ? (n.coordenador === n.id ? "superpar e coordenador" : "superpar")
      : n.ficha ? "normal, carregando ficha" : "normal";
    const linhas = [
      ["Papel", papel],
      ["Capacidade (aptidão)", n.cap],
      ["Ficha", n.ficha ?? "–"],
      n.papel === "superpar" ? ["Clientes", n.clientes.length ? n.clientes.join(", ") : "nenhum"] : ["Superpar", n.superpar ?? "nenhum"],
      ["Coordenador que conhece", n.coordenador ?? "–"],
      ...(E.par && E.par.dividida ? [["Roda no", `PC ${n.pc}${n.pc === E.pc ? " (este)" : ""}`]] : []),
      ["Posição", `(${Math.round(n.x)}, ${Math.round(n.y)})`],
      ["Chave DHT", `${n.chave} = ${n.chave.toString(2).padStart(8, "0")}`],
    ];
    det.innerHTML = `<h2>Nó ${n.id}</h2>` + linhas.map(([a, b]) => `<div class="eleicao-linha"><span>${a}</span><span>${esc(b)}</span></div>`).join("");
  } else {
    det.innerHTML = `<h2>Selecionados</h2><div class="chips">${nos.map((n) =>
      `<span class="chip ${n.papel === "superpar" && n.vivo ? "sp" : ""}">${n.id}${n.vivo ? "" : " ✕"}</span>`).join("")}</div>`;
  }
}

function desenharCartaoDht(mapa) {
  const el = document.getElementById("cartao-dht");
  const { k, mascara, sp, sucessor } = calcularDht();
  const opcoes = [1, 2, 4, 8, 16].map((v) => `<option value="${v}" ${v === dhtN ? "selected" : ""}>${v}</option>`).join("");
  let exemplo = `<p style="color:#6b7280">Selecione um nó para ver a conta.</p>`;
  const id = [...sel][0];
  const n = mapa.get(id);
  if (n && n.vivo) {
    const s = sp.get(n.id);
    const bin = (v) => v.toString(2).padStart(8, "0");
    const prefixo = (v) => `<b>${bin(v).slice(0, k)}</b>${bin(v).slice(k)}`;
    exemplo = `<p class="bin">chave&nbsp;&nbsp;&nbsp; ${prefixo(n.chave)} (${n.chave})</p>
      <p class="bin">máscara&nbsp; ${bin(mascara)}</p>
      <p class="bin">AND&nbsp;&nbsp;&nbsp;&nbsp;&nbsp; ${prefixo(n.chave & mascara)} (${n.chave & mascara})</p>
      <p>Responsável por ${n.chave & mascara}: <b>nó ${s.id}</b> (chave ${s.chave})${s.id === n.id ? ", então ele mesmo é superpar." : "."}</p>`;
  } else if (n) {
    exemplo = `<p>Nó ${n.id} está derrubado. Quem tinha chave na região dele agora é atendido pelo sucessor: nó ${sucessor(n.chave & mascara)?.id ?? "–"}.</p>`;
  }
  const ativo = document.activeElement && document.activeElement.id === "in-dht";
  if (ativo) return;
  el.hidden = false;
  el.innerHTML = `<h2>DHT: primeiros k bits</h2>
    <label class="param">Superpares desejados (N)
      <select id="in-dht">${opcoes}</select></label>
    <p>k = ⌈log₂ ${dhtN}⌉ = <b>${k}</b> bits → em média 2<sup>k</sup> = ${1 << k} superpares.</p>
    ${exemplo}`;
}

function desenharContadores() {
  const c = E.contadores;
  const v = (t) => c[t] || 0;
  const blocos = [
    ["Eleição no grupo", ["ELEICAO", "OK", "NAO", "NOVO_SUPERPAR", "CIENTE"]],
    ["Eleição do coordenador", ["ELEICAO_SP", "COORDENADOR", "PING_COORD"]],
    ["Fichas", ["FICHA", "PASSA_FICHA", "ACEITA", "RECUSA", "NOVA_FICHA", "DISSOLVER"]],
    ["Grupo", ["JUNTAR", "ACEITO", "RECUSADO", "SAIR", "REBAIXADO", "SEM_VAGA"]],
    ["Heartbeat", ["PING", "PONG"]],
  ];
  let html = `<h2>Mensagens enviadas</h2><table>`;
  for (const [nome, tipos] of blocos) {
    const total = tipos.reduce((s, t) => s + v(t), 0);
    html += `<tr class="grupo"><td>${nome}</td><td>${total}</td></tr>`;
    for (const t of tipos) if (v(t)) html += `<tr class="${t === "FICHA" || t.startsWith("P") ? "fraco" : ""}"><td>${t}${t === "FICHA" ? " (gossip)" : ""}</td><td>${v(t)}</td></tr>`;
  }
  document.getElementById("contadores").innerHTML = html + `</table>`;
}

// Em qual PC este painel roda e se o outro PC está conectado.
function desenharPc() {
  const el = document.getElementById("pc-info");
  const par = E.par;
  document.getElementById("opc-pc").hidden = !(par && par.dividida);
  if (!par || !par.ativo) { el.hidden = true; return; }
  el.hidden = false;
  el.className = `conexao pc${E.pc}`;
  const outro = E.pc === 1 ? 2 : 1;
  const qtd = par.nos_por_pc || {};
  el.textContent = par.conectado
    ? `PC ${E.pc} (este): ${qtd[E.pc] || 0} nós · PC ${outro}: ${qtd[outro] || 0} nós`
    : E.pc === 1 ? "PC 1 · esperando o PC 2" : "PC 2 · procurando o PC 1";
}

function desenharEventos() {
  const t = agoraServidor();
  const lista = [...E.eventos].reverse().map((e) => {
    const s = Math.max(0, Math.round(t - e.t));
    const quando = s < 60 ? `${s}s` : `${Math.floor(s / 60)}min`;
    const tag = E.par && E.par.dividida && e.pc ? `<span class="tag-pc pc${e.pc}">PC ${e.pc}</span>` : "";
    return `<div class="evento ${e.tipo}"><small>${quando}</small>${tag}${esc(e.texto)}</div>`;
  }).join("");
  document.getElementById("eventos").innerHTML = `<h2>O que aconteceu</h2><div class="eventos">${lista}</div>`;
}

// ================= interação no grafo =================

function pontoSvg(ev) {
  const pt = svg.createSVGPoint();
  pt.x = ev.clientX;
  pt.y = ev.clientY;
  return pt.matrixTransform(svg.getScreenCTM().inverse());
}

function noEm(p) {
  if (!E) return null;
  let melhor = null, dmin = 22;
  for (const n of E.nos) {
    const q = posicao(n);
    const d = Math.hypot(q.x - p.x, q.y - p.y);
    if (d < dmin) { dmin = d; melhor = n; }
  }
  return melhor;
}

svg.addEventListener("pointerdown", (ev) => {
  if (!E) return;
  const p = pontoSvg(ev);
  const n = noEm(p);
  svg.setPointerCapture(ev.pointerId);
  if (adicionando && aba === "grafo") {
    if (!n) api("/nos", { x: p.x, y: p.y });
    alternarAdicionar(false);
    return;
  }
  if (n) arrasto = { id: n.id, moveu: false, inicio: p };
  else arrasto = { caixa: { x0: p.x, y0: p.y, x1: p.x, y1: p.y }, moveu: false };
});

svg.addEventListener("pointermove", (ev) => {
  if (!E) return;
  const p = pontoSvg(ev);
  if (!arrasto) {
    const n = noEm(p);
    hover = n ? n.id : null;
    svg.style.cursor = adicionando ? "crosshair" : n ? (aba === "grafo" ? "grab" : "pointer") : "default";
    return;
  }
  if (arrasto.caixa) {
    arrasto.caixa.x1 = p.x;
    arrasto.caixa.y1 = p.y;
    if (Math.abs(p.x - arrasto.caixa.x0) + Math.abs(p.y - arrasto.caixa.y0) > 6) arrasto.moveu = true;
    return;
  }
  if (aba !== "grafo") return;
  if (!arrasto.moveu && Math.hypot(p.x - arrasto.inicio.x, p.y - arrasto.inicio.y) < 4) return;
  arrasto.moveu = true;
  svg.style.cursor = "grabbing";
  const x = Math.max(10, Math.min(LARG - 10, p.x)), y = Math.max(10, Math.min(ALT - 10, p.y));
  posLocal.set(arrasto.id, { x, y });
  const agora = performance.now();
  if (agora - ultimoEnvioMover > 120) {
    ultimoEnvioMover = agora;
    api(`/nos/${arrasto.id}/mover`, { x, y });
  }
});

svg.addEventListener("pointerup", async () => {
  if (!arrasto) return;
  const a = arrasto;
  arrasto = null;
  if (a.caixa) {
    if (a.moveu) {
      const c = a.caixa;
      const [x0, x1] = [Math.min(c.x0, c.x1), Math.max(c.x0, c.x1)];
      const [y0, y1] = [Math.min(c.y0, c.y1), Math.max(c.y0, c.y1)];
      for (const n of E.nos) {
        const q = posicao(n);
        if (q.x >= x0 && q.x <= x1 && q.y >= y0 && q.y <= y1) sel.add(n.id);
      }
    } else {
      sel.clear();
    }
  } else if (a.moveu) {
    const pos = posLocal.get(a.id);
    await api(`/nos/${a.id}/mover`, pos);
    setTimeout(() => posLocal.delete(a.id), 700); // espera o /estado trazer a posição nova
  } else {
    sel.has(a.id) ? sel.delete(a.id) : sel.add(a.id);
  }
  if (E) desenharLateral();
});

svg.addEventListener("pointerleave", () => { hover = null; });

document.addEventListener("keydown", (ev) => {
  if (ev.target.tagName === "INPUT" || ev.target.tagName === "SELECT") return;
  if ((ev.key === "Delete" || ev.key === "Backspace") && sel.size) {
    ev.preventDefault();
    acao("derrubar-sel");
  } else if (ev.key === "Escape") {
    sel.clear();
    alternarAdicionar(false);
    if (E) desenharLateral();
  }
});

function alternarAdicionar(valor) {
  adicionando = valor ?? !adicionando;
  const b = document.getElementById("btn-adicionar");
  b.classList.toggle("ativo", adicionando);
  b.textContent = adicionando ? "Clique no grafo…" : "+ Adicionar nó";
  document.getElementById("dica").textContent = adicionando ? "Clique num lugar vazio para o novo nó entrar ali (Esc cancela)" : "";
}

// ================= ações =================

async function acao(nome) {
  if (!E) return;
  const vivos = E.nos.filter((n) => n.vivo);
  if (nome === "derrubar-sel") {
    const ids = [...sel].filter((i) => vivos.some((n) => n.id === i));
    if (ids.length) await api("/derrubar", { ids });
    sel.clear();
  } else if (nome === "reviver-sel") {
    await api("/reviver", { ids: [...sel] });
    sel.clear();
  } else if (nome === "limpar-sel") {
    sel.clear();
  } else if (nome === "derrubar-sp") {
    const sps = vivos.filter((n) => n.papel === "superpar");
    if (!sps.length) return aviso("Não há superpar vivo.");
    const alvo = sps[Math.floor(Math.random() * sps.length)];
    await api(`/nos/${alvo.id}/derrubar`);
  } else if (nome === "derrubar-coord") {
    if (E.coordenador == null) return aviso("Ainda não há coordenador.");
    await api(`/nos/${E.coordenador}/derrubar`);
  } else if (nome === "reviver-todos") {
    await api("/reviver-todos");
  } else if (nome === "zerar") {
    await api("/zerar");
  } else if (nome === "reiniciar") {
    const total = parseInt(document.getElementById("in-total").value, 10) || 30;
    sel.clear();
    mensagens = [];
    await api("/reiniciar", { total });
  }
  if (E) desenharLateral();
}

document.addEventListener("click", (ev) => {
  const b = ev.target.closest("[data-acao]");
  if (b) acao(b.dataset.acao);
  const aba_ = ev.target.closest("[data-aba]");
  if (aba_) trocarAba(aba_.dataset.aba);
});

document.getElementById("btn-adicionar").addEventListener("click", () => {
  if (aba !== "grafo") trocarAba("grafo");
  alternarAdicionar();
});

for (const cb of document.querySelectorAll("[data-opc]")) {
  cb.addEventListener("change", () => { opc[cb.dataset.opc] = cb.checked; });
}

document.addEventListener("change", (ev) => {
  if (ev.target.id === "in-dht") {
    dhtN = parseInt(ev.target.value, 10);
    ev.target.blur();
    if (E) desenharLateral();
  }
});

function trocarAba(nova) {
  aba = nova;
  for (const b of document.querySelectorAll("[data-aba]")) b.classList.toggle("ativa", b.dataset.aba === aba);
  const dht = aba === "dht";
  document.getElementById("cartao-dht").hidden = !dht;
  document.getElementById("legenda-grafo").hidden = dht;
  document.getElementById("legenda-msgs").hidden = dht;
  document.getElementById("ajuda-grafo").hidden = dht;
  document.getElementById("ajuda-dht").hidden = !dht;
  if (dht) alternarAdicionar(false);
  if (E) desenharLateral();
}

// parâmetros
const inProp = document.getElementById("in-proporcao");
const inLim = document.getElementById("in-limite");
const inEsc = document.getElementById("in-escala");
inProp.addEventListener("change", () => api("/config", { proporcao: parseFloat(inProp.value) }));
inLim.addEventListener("change", () => api("/config", { limite: parseInt(inLim.value, 10) }));
inEsc.addEventListener("input", () => { document.getElementById("lbl-escala").textContent = `×${inEsc.value}`; });
inEsc.addEventListener("change", () => api("/config", { escala: parseFloat(inEsc.value) }));

// Ao abrir, mostra os parâmetros que o servidor está usando.
(async () => {
  try {
    const r = await fetch("/estado?desde=999999999");
    const e = await r.json();
    const c = e.config;
    const opcoes = [...inProp.options].map((o) => parseFloat(o.value));
    const maisPerto = opcoes.reduce((a, b) => (Math.abs(b - c.proporcao) < Math.abs(a - c.proporcao) ? b : a));
    inProp.value = [...inProp.options].find((o) => parseFloat(o.value) === maisPerto).value;
    inLim.value = c.limite;
    inEsc.value = c.escala;
    document.getElementById("lbl-escala").textContent = `×${c.escala}`;
    document.getElementById("in-total").value = e.nos.length;
  } catch { /* o atualizar() mostra o erro */ }
})();

atualizar();
requestAnimationFrame(desenhar);
