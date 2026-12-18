const sb = window.supabase.createClient(CONFIG.SUPABASE_URL, CONFIG.SUPABASE_KEY);

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmt = (x, d = 1) => Number(x).toFixed(d);
const ROLES = { TOP: "Top", JUNGLE: "Selva", MIDDLE: "Meio", BOTTOM: "Atirador", UTILITY: "Suporte" };

// Referências por função (dano/min, CS/min, visão/min) usadas na nota
const BENCH = {
  TOP: { dpm: 600, cpm: 7.5, vpm: 0.8 },
  JUNGLE: { dpm: 500, cpm: 5.5, vpm: 1.2 },
  MIDDLE: { dpm: 700, cpm: 7.5, vpm: 0.8 },
  BOTTOM: { dpm: 750, cpm: 8, vpm: 0.8 },
  UTILITY: { dpm: 300, cpm: 1.5, vpm: 2.5 },
};
const BENCH_PADRAO = { dpm: 600, cpm: 6, vpm: 1 };

// Nota de uma partida (0 a 100)
function notaPartida(g) {
  const min = Math.max(g.matches.duration_sec / 60, 1);
  const b = BENCH[g.position] || BENCH_PADRAO;
  const kda = (g.kills + g.assists) / Math.max(g.deaths, 1);
  const kp = g.kp ?? 0.5;
  const s =
    30 * Math.min(kda / 6, 1) +
    20 * Math.min(kp, 1) +
    20 * Math.min(g.damage / min / b.dpm, 1) +
    10 * Math.min(g.vision / min / b.vpm, 1) +
    10 * Math.min(g.cs / min / b.cpm, 1) +
    (g.win ? 10 : 0);
  return Math.round(s * 10) / 10;
}

async function fetchAll(table, select, orders) {
  let todos = [], de = 0;
  const passo = 1000;
  while (true) {
    let q = sb.from(table).select(select).range(de, de + passo - 1);
    for (const o of orders) q = q.order(o);
    const { data, error } = await q;
    if (error) throw error;
    todos = todos.concat(data);
    if (data.length < passo) break;
    de += passo;
  }
  return todos;
}

async function carregarDados() {
  const [players, rows] = await Promise.all([
    fetchAll("players", "puuid,riot_name,riot_tag", ["puuid"]),
    fetchAll("match_stats", "*, matches(played_at,duration_sec)", ["match_id", "puuid"]),
  ]);
  const nomes = {};
  players.forEach((p) => (nomes[p.puuid] = `${p.riot_name}`));

  const jogos = rows
    .filter((g) => g.matches)
    .map((g) => {
      const d = new Date(g.matches.played_at);
      return {
        ...g,
        data: d,
        mes: `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`,
        min: Math.max(g.matches.duration_sec / 60, 1),
        score: notaPartida({ ...g }),
      };
    });

  let ddv = "14.24.1";
  try {
    const v = await (await fetch("https://ddragon.leagueoflegends.com/api/versions.json")).json();
    ddv = v[0];
  } catch (e) {}

  return { players, nomes, jogos, ddv };
}

function resumo(gs) {
  const n = gs.length;
  if (!n) return null;
  const soma = (f) => gs.reduce((t, g) => t + f(g), 0);
  const K = soma((g) => g.kills), D = soma((g) => g.deaths), A = soma((g) => g.assists);
  const wins = soma((g) => (g.win ? 1 : 0));
  return {
    n, wins, wr: (wins / n) * 100, K, D, A,
    kda: (K + A) / Math.max(D, 1),
    score: soma((g) => g.score) / n,
    cspm: soma((g) => g.cs / g.min) / n,
    vpm: soma((g) => g.vision / g.min) / n,
    mortes: D / n,
  };
}

function rankear(jogos, minJogos) {
  const por = {};
  jogos.forEach((g) => (por[g.puuid] ||= []).push(g));
  const lista = Object.entries(por).map(([puuid, gs]) => ({ puuid, ...resumo(gs) }));
  return {
    ok: lista.filter((x) => x.n >= minJogos).sort((a, b) => b.score - a.score),
    poucos: lista.filter((x) => x.n < minJogos).sort((a, b) => b.n - a.n),
  };
}
