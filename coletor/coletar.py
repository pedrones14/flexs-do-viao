import os
import time
import requests
from datetime import datetime, timezone

RIOT = os.environ["RIOT_API_KEY"]
SB_URL = os.environ["SUPABASE_URL"].rstrip("/")
SB_KEY = os.environ["SB_SECRET_KEY"]

REGIAO = "https://americas.api.riotgames.com"
FLEX = 440
QTD_PARTIDAS = 20  # quantas partidas recentes olhar por jogador

HEAD_SB = {"apikey": SB_KEY, "Content-Type": "application/json"}


def riot_get(url, params=None):
    """Chama a Riot respeitando o limite (100 chamadas a cada 2 minutos)."""
    while True:
        r = requests.get(url, headers={"X-Riot-Token": RIOT}, params=params, timeout=30)
        if r.status_code == 429:
            espera = int(r.headers.get("Retry-After", "10"))
            print(f"Limite atingido, esperando {espera}s...")
            time.sleep(espera + 1)
            continue
        time.sleep(1.3)  # ~46 chamadas por minuto, dentro do limite
        return r


def sb_get(tabela, params):
    r = requests.get(f"{SB_URL}/rest/v1/{tabela}", headers=HEAD_SB, params=params, timeout=30)
    r.raise_for_status()
    return r.json()


def sb_insert(tabela, linhas, conflito):
    if not linhas:
        return
    h = {**HEAD_SB, "Prefer": "resolution=ignore-duplicates,return=minimal"}
    r = requests.post(
        f"{SB_URL}/rest/v1/{tabela}",
        headers=h,
        params={"on_conflict": conflito},
        json=linhas,
        timeout=30,
    )
    r.raise_for_status()


def main():
    jogadores = sb_get("players", {"select": "puuid,riot_name"})
    if not jogadores:
        print("Nenhum jogador cadastrado ainda.")
        return
    puuids = {j["puuid"] for j in jogadores}

    # 1) Descobre as partidas recentes de flex de cada jogador
    candidatas = set()
    for j in jogadores:
        r = riot_get(
            f"{REGIAO}/lol/match/v5/matches/by-puuid/{j['puuid']}/ids",
            {"queue": FLEX, "start": 0, "count": QTD_PARTIDAS},
        )
        if r.status_code != 200:
            print(f"Erro ao listar partidas de {j['riot_name']}: {r.status_code}")
            continue
        candidatas.update(r.json())

    if not candidatas:
        print("Sem partidas de flex.")
        return

    # 2) Separa só as que ainda não estão no banco
    ja_salvas = set()
    lista = list(candidatas)
    for i in range(0, len(lista), 50):
        bloco = lista[i:i + 50]
        filtro = "in.(" + ",".join(bloco) + ")"
        for linha in sb_get("matches", {"select": "match_id", "match_id": filtro}):
            ja_salvas.add(linha["match_id"])

    novas = [m for m in lista if m not in ja_salvas]
    print(f"{len(novas)} partidas novas para salvar.")

    # 3) Baixa e salva cada partida nova
    for match_id in novas:
        r = riot_get(f"{REGIAO}/lol/match/v5/matches/{match_id}")
        if r.status_code != 200:
            print(f"Erro na partida {match_id}: {r.status_code}")
            continue
        info = r.json()["info"]

        # ignora remakes (partidas muito curtas)
        if info.get("gameDuration", 0) < 300:
            continue

        jogou_em = datetime.fromtimestamp(
            info["gameCreation"] / 1000, tz=timezone.utc
        ).isoformat()

        sb_insert(
            "matches",
            [{
                "match_id": match_id,
                "played_at": jogou_em,
                "duration_sec": info["gameDuration"],
                "queue_id": info["queueId"],
            }],
            "match_id",
        )

        stats = []
        for p in info["participants"]:
            if p["puuid"] not in puuids:
                continue  # só guarda quem é do grupo
            stats.append({
                "match_id": match_id,
                "puuid": p["puuid"],
                "champion": p["championName"],
                "position": p.get("teamPosition") or p.get("individualPosition"),
                "kills": p["kills"],
                "deaths": p["deaths"],
                "assists": p["assists"],
                "cs": p["totalMinionsKilled"] + p.get("neutralMinionsKilled", 0),
                "damage": p["totalDamageDealtToChampions"],
                "damage_taken": p["totalDamageTaken"],
                "gold": p["goldEarned"],
                "vision": p["visionScore"],
                "kp": (p.get("challenges") or {}).get("killParticipation"),
                "win": p["win"],
            })
        sb_insert("match_stats", stats, "match_id,puuid")

    print("Coleta finalizada.")


if __name__ == "__main__":
    main()
