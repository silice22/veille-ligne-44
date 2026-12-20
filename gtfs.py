"""Chargement du GTFS « Horaires SNCF » (open data, sans clé, licence ODbL).

Le zip contient notamment stops.txt, routes.txt, trips.txt, stop_times.txt.
On extrait uniquement ce qui concerne la ligne 44 : les circulations passant
par au moins deux gares de la ligne.

Téléchargement (à faire 1x/jour) : lien du jeu « Horaires SNCF » sur
transport.data.gouv.fr / ressources.data.sncf.com.
"""

import csv
import io
import zipfile
from collections import defaultdict
from pathlib import Path

from gares import index_gare


def charger_gtfs(chemin_zip: str | Path) -> dict:
    """Extrait du GTFS les arrêts et circulations liés à la ligne 44."""
    zf = zipfile.ZipFile(chemin_zip)

    def lignes(nom):
        with zf.open(nom) as f:
            yield from csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig"))

    # 1. gares de la ligne -> stop_id GTFS
    stop_ids = {}  # stop_id -> index ligne 44
    for row in lignes("stops.txt"):
        idx = index_gare(row.get("stop_name", ""))
        if idx >= 0:
            stop_ids[row["stop_id"]] = idx
            # inclut les entrées parent/child (quais)
            if row.get("parent_station"):
                stop_ids[row["parent_station"]] = idx

    # 2. circulations (trips) touchant la ligne : via stop_times
    trips_de_la_ligne = defaultdict(list)  # trip_id -> [(idx_ligne, stop_sequence, heure)]
    champ_heure = None
    for row in lignes("stop_times.txt"):
        sid = row.get("stop_id", "")
        if sid in stop_ids:
            if champ_heure is None:
                champ_heure = "departure_time" if row.get("departure_time") else "arrival_time"
            try:
                seq = int(row.get("stop_sequence", 0))
            except ValueError:
                continue
            trips_de_la_ligne[row["trip_id"]].append(
                (stop_ids[sid], seq, row.get(champ_heure, ""))
            )

    # 3. métadonnées des trips retenus (numéro de train, calendrier)
    trip_meta = {}
    for row in lignes("trips.txt"):
        tid = row.get("trip_id", "")
        if tid in trips_de_la_ligne:
            trip_meta[tid] = {
                "numero": row.get("route_id", ""),
                "service_id": row.get("service_id", ""),
            }

    # 4. normalise : arrêts triés par séquence, une circulation ne compte
    #    que si elle dessert >= 2 gares de la ligne
    circulations = []
    for tid, arrets in trips_de_la_ligne.items():
        arrets_tries = sorted(arrets, key=lambda a: a[1])
        idx_uniques = {a[0] for a in arrets_tries}
        if len(idx_uniques) < 2:
            continue
        circulations.append(
            {
                "trip_id": tid,
                "numero": trip_meta.get(tid, {}).get("numero", tid),
                "arrets": [
                    {
                        "gare_idx": a[0],
                        "sequence": a[1],
                        "heure": a[2][:5],  # HH:MM:SS -> HH:MM
                    }
                    for a in arrets_tries
                ],
            }
        )
    return {"circulations": circulations, "nb_stop_ids": len(stop_ids)}


def circulations_pour_couple(gtfs: dict, depart: str, arrivee: str) -> list[dict]:
    """Circulations théoriques desservant le couple « mon trajet »."""
    a, b = index_gare(depart), index_gare(arrivee)
    resultats = []
    for circ in gtfs["circulations"]:
        pos = {ar["gare_idx"]: ar for ar in circ["arrets"]}
        if a in pos and b in pos and pos[a]["sequence"] < pos[b]["sequence"]:
            resultats.append(
                {
                    "trip_id": circ["trip_id"],
                    "numero": circ["numero"],
                    "heure_depart": pos[a]["heure"],
                    "heure_arrivee": pos[b]["heure"],
                }
            )
    return sorted(resultats, key=lambda c: c["heure_depart"])
