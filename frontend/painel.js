// Painel: busca o estado no backend a cada 300 ms e desenha.
// O backend é a fonte da verdade; aqui só desenhamos o que ele manda.

const svg = document.getElementById("grafo");
const LARG = 1000, ALT = 620;
const CORES = ["#2563eb", "#dc2626", "#16a34a", "#9333ea", "#ea580c", "#0891b2", "#c026d3", "#65a30d", "#b45309", "#4f46e5", "#be123c", "#0d9488"];

// Cor de cada tipo de mensagem (as de eleição em vermelho, para chamar atenção).
const CORES_MSG = {
  ELEICAO: "#ef4444", OK: "#f97316", NAO: "#fca5a5", NOVO_SUPERPAR: "#dc2626", CIENTE: "#fda4af",
  PASSA_FICHA: "#eab308", ACEITA: "#eab308", RECUSA: "#fde047",
  JUNTAR: "#0ea5e9", ACEITO: "#0ea5e9", RECUSADO: "#7dd3fc", SAIR: "#0ea5e9", REBAIXADO: "#0284c7",
  PING: "#94a3b8", PONG: "#94a3b8",
};
const COM_ROTULO = new Set(["ELEICAO", "OK", "NOVO_SUPERPAR"]);

let E = null;          // último /estado recebido
let seq = 0;           // número da última mensagem recebida
let relogio = 0;       // diferença entre o relógio do servidor e o do navegador
let mensagens = [];    // mensagens em trânsito (para animar)
let hover = null;      // nó embaixo do mouse

// ================= conversa com o backend =================

async function api(caminho, corpo) {
  try {
    const r = await fetch(caminho, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(corpo || {}),
    });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) aviso(j.detail || `Erro ${r.status}`);
  } catch {
    aviso("Sem conexão com o servidor.");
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
    const r = await fetch(`/estado?desde=${seq}`);
    E = await r.json();
    relogio = E.agora - Date.now() / 1000;
    if (E.seq < seq) mensagens = []; // o servidor recomeçou
    for (const [, de, para, tipo, t0, t1] of E.mensagens) mensagens.push({ de, para, tipo, t0, t1 });
    if (mensagens.length > 900) mensagens = mensagens.slice(-900);
    seq = E.seq;
    conexao.textContent = "ao vivo";
    conexao.className = "conexao ok";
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

// Cor do grupo de cada nó = cor da ficha do superpar dele.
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

// ================= desenho do grafo (60 vezes por segundo) =================

function desenhar() {
  if (!E) { requestAnimationFrame(desenhar); return; }
  const t = agoraServidor();
  const mapa = porId();
  const cor = grupos(mapa);
  const partes = [`<defs>
    <marker id="ponta" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
      <path d="M0,0 L10,5 L0,10 z" fill="#f59e0b"/></marker></defs>`];

  desenharFundo(partes);
  desenharRepulsao(partes);
  desenharLigacoes(partes, mapa, cor);
  desenharMensagens(partes, mapa, t);
  desenharNos(partes, cor, t);

  svg.innerHTML = partes.join("");
  requestAnimationFrame(desenhar);
}

function desenharFundo(partes) {
  partes.push(`<rect x="0" y="0" width="${LARG}" height="${ALT}" fill="#fcfcfd"/>`);
  for (let x = 100; x < LARG; x += 100) partes.push(`<line x1="${x}" y1="0" x2="${x}" y2="${ALT}" stroke="#f1f5f9"/>`);
  for (let y = 100; y < ALT; y += 100) partes.push(`<line x1="0" y1="${y}" x2="${LARG}" y2="${y}" stroke="#f1f5f9"/>`);
}

// Zona de cada ficha (os círculos se sobrepõem quando duas fichas se empurram) e a seta da força.
function desenharRepulsao(partes) {
  const raio = E.metricas.raio;
  for (const n of E.nos) {
    if (!n.vivo || !n.ficha) continue;
    const c = corFicha(n.ficha);
    partes.push(`<circle cx="${n.x}" cy="${n.y}" r="${raio / 2}" fill="${clarear(c, 0.93)}"
      fill-opacity=".55" stroke="${c}" stroke-opacity=".25" stroke-dasharray="5 5"/>`);

    const [fx, fy] = n.forca;
    const mag = Math.hypot(fx, fy);
    if (mag < 0.05) continue;
    const comp = Math.min(80, 14 + 22 * mag);
    const ux = fx / mag, uy = fy / mag;
    const r0 = n.papel === "superpar" ? 20 : 14;
    const forte = mag >= E.config.limiar;
    partes.push(`<line x1="${n.x + ux * r0}" y1="${n.y + uy * r0}" x2="${n.x + ux * (r0 + comp)}" y2="${n.y + uy * (r0 + comp)}"
      stroke="#f59e0b" stroke-width="${forte ? 3 : 2}" stroke-opacity="${forte ? 1 : 0.45}" marker-end="url(#ponta)"/>`);
  }
}

// Linha de cada nó até o seu superpar.
function desenharLigacoes(partes, mapa, cor) {
  for (const n of E.nos) {
    if (!n.vivo || n.papel === "superpar" || !cor.has(n.id)) continue;
    const sp = mapa.get(n.superpar);
    partes.push(`<line x1="${n.x}" y1="${n.y}" x2="${sp.x}" y2="${sp.y}" stroke="${cor.get(n.id)}" stroke-width="1.6" stroke-opacity=".45"/>`);
  }
}

// Pontinhos andando do remetente ao destinatário (a demora é a latência).
function desenharMensagens(partes, mapa, t) {
  mensagens = mensagens.filter((m) => m.t1 > t - 0.05);
  for (const m of mensagens) {
    if (m.t0 > t) continue;
    const a = mapa.get(m.de), b = mapa.get(m.para);
    if (!a || !b) continue;
    const p = Math.min(1, (t - m.t0) / Math.max(m.t1 - m.t0, 0.01));
    const x = a.x + (b.x - a.x) * p, y = a.y + (b.y - a.y) * p;
    const cor = CORES_MSG[m.tipo] || "#64748b";
    const fraca = m.tipo === "PING" || m.tipo === "PONG";
    partes.push(`<circle cx="${x}" cy="${y}" r="${fraca ? 2.5 : 4.5}" fill="${cor}" opacity="${fraca ? 0.55 : 0.95}"/>`);
    if (COM_ROTULO.has(m.tipo)) {
      partes.push(`<text x="${x + 6}" y="${y - 6}" font-size="9" font-weight="700" fill="${cor}">${m.tipo}</text>`);
    }
  }
}

function desenharNos(partes, cor, t) {
  for (const n of E.nos) {
    const ehSp = n.vivo && n.papel === "superpar";
    const corGrupo = cor.get(n.id);
    let r = 10, preench = "#fff", contorno = "#94a3b8", corTexto = "#475569", tamTexto = 10;

    if (!n.vivo) {
      r = 9; preench = "#e5e7eb"; contorno = "#9ca3af"; corTexto = "#9ca3af";
    } else if (ehSp) {
      r = 16; preench = corGrupo || "#64748b"; contorno = "#0f172a"; corTexto = "#fff"; tamTexto = 12;
    } else if (corGrupo) {
      preench = clarear(corGrupo, 0.72); contorno = corGrupo; corTexto = "#111827";
    }

    // anel vermelho piscando: em eleição
    if (n.em_eleicao) {
      const pulso = 0.35 + 0.65 * Math.abs(Math.sin(t * 6));
      partes.push(`<circle cx="${n.x}" cy="${n.y}" r="${r + 8}" fill="none" stroke="#ef4444" stroke-width="3" stroke-opacity="${pulso}"/>`);
    }
    // anel laranja enchendo: segurando a ficha, falta pouco para virar superpar
    if (n.vivo && n.ficha && !ehSp) {
      const prog = Math.max(0, Math.min(1, (t - n.ficha_desde) / E.config.tempo_estavel));
      const rr = r + 5, circ = 2 * Math.PI * rr;
      partes.push(`<circle cx="${n.x}" cy="${n.y}" r="${rr}" fill="none" stroke="#fde68a" stroke-width="3"/>`);
      partes.push(`<circle cx="${n.x}" cy="${n.y}" r="${rr}" fill="none" stroke="#f59e0b" stroke-width="3"
        stroke-dasharray="${circ * prog} ${circ}" transform="rotate(-90 ${n.x} ${n.y})"/>`);
    }
    if (hover === n.id) {
      partes.push(`<circle cx="${n.x}" cy="${n.y}" r="${r + 5}" fill="none" stroke="#6b7280" stroke-width="1.5"/>`);
    }

    partes.push(`<circle cx="${n.x}" cy="${n.y}" r="${r}" fill="${preench}" stroke="${contorno}" stroke-width="${ehSp ? 2.5 : 1.8}"
      ${n.vivo ? "" : 'stroke-dasharray="3 2"'}/>`);
    partes.push(`<text x="${n.x}" y="${n.y + tamTexto / 2.8}" text-anchor="middle" font-size="${tamTexto}" font-weight="700" fill="${corTexto}">${n.id}</text>`);

    // losango da ficha
    if (n.vivo && n.ficha) {
      const dx = n.x + r * 0.75, dy = n.y - r * 0.75;
      partes.push(`<rect x="${dx - 4}" y="${dy - 4}" width="8" height="8" fill="#f59e0b" stroke="#fff" stroke-width="1.2" transform="rotate(45 ${dx} ${dy})"/>`);
    }
    // capacidade: quem tem mais vence a eleição do grupo
    if (n.vivo) {
      partes.push(`<text x="${n.x}" y="${n.y + r + 11}" text-anchor="middle" font-size="9" fill="#6b7280">cap ${n.cap}</text>`);
    }
  }
}

// ================= cartões da lateral =================

function desenharLateral() {
  const m = E.metricas;
  document.getElementById("situacao").innerHTML = `
    <h2>Situação</h2>
    <div class="numeros">
      <div><b>${m.vivos}<span class="de">/${m.total}</span></b><small>nós vivos</small></div>
      <div><b>${m.superpares}</b><small>superpares</small></div>
      <div><b>${m.sem_grupo}</b><small>nós sem grupo</small></div>
    </div>`;
  desenharEleicao();
  desenharRequisitos(m);
  desenharEventos();
}

function desenharEleicao() {
  const el = document.getElementById("eleicao");
  const e = E.eleicao;
  if (!e) {
    el.innerHTML = `<h2>Última eleição</h2>
      <p class="suave">Clique em <b>Derrubar um superpar</b> para ver a eleição acontecer só no grupo dele.</p>`;
    return;
  }
  const n = e.vivos;
  const valentao = n * (n - 1) + (n - 1); // Valentão com todos, pior caso: n(n-1)/2 ELEICAO + n(n-1)/2 OK + (n-1) COORDENADOR
  const linhas = [
    ["Superpar que caiu", `${e.grupo}${e.tamanho != null ? ` (grupo de ${e.tamanho} nós)` : ""}`],
    ["Quem percebeu", e.deteccao ? `nó ${e.detector}, ${fmt(e.deteccao - e.queda)} s depois` : "esperando o heartbeat…"],
    ["Novo superpar", e.fim ? `nó ${e.vencedor} (cap ${e.capacidade})` : "eleição em andamento…"],
    ["Tempo total", e.fim ? `${fmt(e.fim - e.queda)} s` : "–"],
    ["Nós que participaram", `${e.participantes.length} de ${n}`],
  ];
  el.innerHTML = `<h2>Última eleição</h2>` +
    linhas.map(([a, b]) => `<div class="linha-info"><span>${a}</span><span>${b}</span></div>`).join("") +
    `<div class="comparacao ${e.fim ? "verde" : ""}">
       <div><b>${e.mensagens}</b><small>mensagens nesta eleição</small></div>
       <div><b>${valentao}</b><small>um Valentão com os ${n} nós (pior caso)</small></div>
     </div>`;
}

function desenharRequisitos(m) {
  const itens = [
    {
      ok: m.latencia_max != null && m.sem_grupo === 0,
      titulo: "Cada nó perto do seu superpar",
      valor: m.latencia_media == null ? "ninguém em grupo ainda" : `latência média ${Math.round(m.latencia_media)} ms`,
    },
    {
      ok: m.menor_distancia_sp == null || m.menor_distancia_sp >= m.raio * 0.6,
      titulo: "Superpares espalhados",
      valor: m.menor_distancia_sp == null ? "menos de 2 superpares" : `os 2 mais próximos estão a ${Math.round(m.menor_distancia_sp)} px`,
    },
    {
      ok: m.superpares === m.alvo,
      titulo: "Quantidade certa de superpares",
      valor: `${m.superpares} de ${m.alvo} (1 a cada ${Math.round(1 / E.config.proporcao)} nós)`,
    },
    {
      ok: m.maior_grupo <= E.config.limite,
      titulo: "Grupos não lotam",
      valor: `maior grupo: ${m.maior_grupo} nós (limite ${E.config.limite})`,
    },
  ];
  document.getElementById("requisitos").innerHTML = `<h2>Os 4 requisitos do livro</h2>` +
    itens.map((i) => `<div class="req"><span class="marca ${i.ok ? "ok" : "alerta"}">${i.ok ? "✓" : "…"}</span>
      <span class="titulo">${i.titulo}</span><span class="valor">${i.valor}</span></div>`).join("");
}

function desenharEventos() {
  const t = agoraServidor();
  const lista = [...E.eventos].reverse().map((e) => {
    const s = Math.max(0, Math.round(t - e.t));
    const quando = s < 60 ? `${s}s` : `${Math.floor(s / 60)}min`;
    return `<div class="evento ${e.tipo}"><small>${quando}</small>${esc(e.texto)}</div>`;
  }).join("");
  document.getElementById("eventos").innerHTML = `<h2>O que aconteceu</h2><div class="eventos">${lista}</div>`;
}

// ================= cliques =================

function pontoSvg(ev) {
  const pt = svg.createSVGPoint();
  pt.x = ev.clientX;
  pt.y = ev.clientY;
  return pt.matrixTransform(svg.getScreenCTM().inverse());
}

function noEm(ev) {
  if (!E) return null;
  const p = pontoSvg(ev);
  let melhor = null, dmin = 22;
  for (const n of E.nos) {
    const d = Math.hypot(n.x - p.x, n.y - p.y);
    if (d < dmin) { dmin = d; melhor = n; }
  }
  return melhor;
}

svg.addEventListener("click", (ev) => {
  const n = noEm(ev);
  if (n) api(`/nos/${n.id}/${n.vivo ? "derrubar" : "reviver"}`);
});

svg.addEventListener("mousemove", (ev) => {
  const n = noEm(ev);
  hover = n ? n.id : null;
  svg.style.cursor = n ? "pointer" : "default";
});

svg.addEventListener("mouseleave", () => { hover = null; });

async function acao(nome) {
  if (!E) return;
  if (nome === "derrubar-sp") {
    const sps = E.nos.filter((n) => n.vivo && n.papel === "superpar");
    if (!sps.length) return aviso("Não há superpar vivo.");
    const alvo = sps[Math.floor(Math.random() * sps.length)];
    await api(`/nos/${alvo.id}/derrubar`);
  } else if (nome === "reviver-todos") {
    await api("/reviver-todos");
  } else if (nome === "reiniciar") {
    const total = parseInt(document.getElementById("in-total").value, 10) || 30;
    mensagens = [];
    await api("/reiniciar", { total });
  }
}

document.addEventListener("click", (ev) => {
  const b = ev.target.closest("[data-acao]");
  if (b) acao(b.dataset.acao);
});

atualizar();
requestAnimationFrame(desenhar);
