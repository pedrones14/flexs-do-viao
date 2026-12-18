import os
import time
import requests
from collections import Counter
from datetime import datetime, timezone

RIOT = os.environ["RIOT_API_KEY"].strip()
SB_URL = os.environ["SUPABASE_URL"].strip().rstrip("/")
SB_KEY = os.environ["SB_SECRET_KEY"].strip()

REGIAO = "https://americas.api.riotgames.com"
FLEX = 440
QTD_PARTIDAS = 20   # quantas partidas recentes olhar por jogador
MIN_NO_TIME = 5     # quantos cadastrados precisam estar no MESMO time (5 = time fechado)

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
    if len(jogadores) < MIN_NO_TIME:
        print(f"Só {len(jogadores)} jogador(es) cadastrado(s). "
              f"Para o filtro de time fechado são necessários pelo menos {MIN_NO_TIME}.")
        return
    puuids = {j["puuid"] for j in jogadores}

    # 1) Lista as partidas recentes de flex de cada jogador e conta quantos cadastrados
    #    aparecem em cada uma. Só interessa quem aparece em MIN_NO_TIME ou mais históricos.
    contagem = Counter()
    for j in jogadores:
        r = riot_get(
            f"{REGIAO}/lol/match/v5/matches/by-puuid/{j['puuid']}/ids",
            {"queue": FLEX, "start": 0, "count": QTD_PARTIDAS},
        )
        if r.status_code != 200:
            print(f"Erro ao listar partidas de {j['riot_name']}: {r.status_code}")
            continue
        contagem.update(set(r.json()))

    lista = [m for m, c in contagem.items() if c >= MIN_NO_TIME]
    if not lista:
        print("Nenhuma partida de flex com time fechado encontrada.")
        return

    # 2) Separa só as que ainda não estão no banco
    ja_salvas = set()
    for i in range(0, len(lista), 50):
        bloco = lista[i:i + 50]
        filtro = "in.(" + ",".join(bloco) + ")"
        for linha in sb_get("matches", {"select": "match_id", "match_id": filtro}):
            ja_salvas.add(linha["match_id"])

    novas = [m for m in lista if m not in ja_salvas]
    print(f"{len(novas)} partidas candidatas para conferir.")

    # 3) Baixa cada uma e só salva se um time tiver MIN_NO_TIME cadastrados
    salvas = 0
    for match_id in novas:
        r = riot_get(f"{REGIAO}/lol/match/v5/matches/{match_id}")
        if r.status_code != 200:
            print(f"Erro na partida {match_id}: {r.status_code}")
            continue
        info = r.json()["info"]

        # ignora remakes (partidas muito curtas)
        if info.get("gameDuration", 0) < 300:
            continue

        # procura o time (100 ou 200) com cadastrados suficientes
        membros = []
        for time_id in (100, 200):
            doTime = [
                p for p in info["participants"]
                if p["teamId"] == time_id and p["puuid"] in puuids
            ]
            if len(doTime) >= MIN_NO_TIME:
                membros = doTime
                break
        if not membros:
            continue  # não é time fechado

        jogou_em = datetime.fromtimestamp(
            info["gameCreation"] / 1000, tz=timezone.utc
        ).isoformat()

        stats = []
        for p in membros:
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
        sb_insert("match_stats", stats, "match_id,puuid")
        salvas += 1

    print(f"Coleta finalizada. {salvas} partida(s) de time fechado salva(s).")


if __name__ == "__main__":
    main()
