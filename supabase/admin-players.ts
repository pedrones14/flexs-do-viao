// CÓPIA DE REFERÊNCIA. Este arquivo NÃO roda no GitHub.
// O código que vale é o que está publicado no Supabase (Edge Functions > admin-players).
import { createClient } from "https://esm.sh/@supabase/supabase-js@2";

const cors = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers": "authorization, content-type, apikey, x-client-info",
};

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { ...cors, "Content-Type": "application/json" },
  });

Deno.serve(async (req) => {
  if (req.method === "OPTIONS") return new Response("ok", { headers: cors });

  try {
    const sb = createClient(
      Deno.env.get("SUPABASE_URL")!,
      Deno.env.get("SB_SECRET_KEY")!,
    );

    // 1) Só deixa passar quem estiver logado (o admin)
    const token = (req.headers.get("Authorization") || "").replace("Bearer ", "");
    const { data: { user }, error: userErr } = await sb.auth.getUser(token);
    if (userErr || !user) return json({ error: "Não autorizado" }, 401);

    const body = await req.json();

    // 2) Remover jogador
    if (body.action === "remove") {
      await sb.from("match_stats").delete().eq("puuid", body.puuid);
      const { error } = await sb.from("players").delete().eq("puuid", body.puuid);
      if (error) return json({ error: error.message }, 400);
      return json({ ok: true });
    }

    // 3) Adicionar jogador
    const nome = String(body.nome || "").trim();
    const tag = String(body.tag || "").trim().replace("#", "");
    if (!nome || !tag) return json({ error: "Informe nome e tag" }, 400);

    const url =
      `https://americas.api.riotgames.com/riot/account/v1/accounts/by-riot-id/` +
      `${encodeURIComponent(nome)}/${encodeURIComponent(tag)}`;

    const r = await fetch(url, {
      headers: { "X-Riot-Token": Deno.env.get("RIOT_API_KEY")! },
    });

    if (r.status === 404) return json({ error: "Jogador não encontrado na Riot" }, 404);
    if (!r.ok) return json({ error: `Erro da Riot (${r.status})` }, 502);

    const conta = await r.json();

    const { error } = await sb.from("players").upsert({
      puuid: conta.puuid,
      riot_name: conta.gameName,
      riot_tag: conta.tagLine,
    });
    if (error) return json({ error: error.message }, 400);

    return json({ ok: true, jogador: `${conta.gameName}#${conta.tagLine}` });
  } catch (e) {
    return json({ error: String(e) }, 500);
  }
});
