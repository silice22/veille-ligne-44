"""Chargement du GTFS « Horaires SNCF » (open data, sans clé, licence ODbL).

Le zip contient notamment stops.txt, routes.txt, trips.txt, stop_times.txt,
calendar.txt et calendar_dates.txt. On extrait uniquement ce qui concerne la
ligne 44 : les circulations passant par au moins deux gares de la ligne.

Téléchargement (à faire 1x/semaine) : lien du jeu « Horaires SNCF » sur
transport.data.gouv.fr / eu.ftp.opendatasoft.com/sncf/plandata/.
"""

import csv
import io
import re
import zipfile
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

from gares import index_gare

# "865872", "TER 866..." -> numéro de train dans un trip_id ou un texte
RE_NUMERO = re.compile(r"\b(\d{5,6})\b")


def charger_gtfs(chemin_zip: str | Path, verbose: bool = False) -> dict:
    """Extrait du GTFS les arrêts et circulations liés à la ligne 44."""
    zf = zipfile.ZipFile(chemin_zip)
    noms_fichiers = set(zf.namelist())

    def lignes(nom):
        if nom not in noms_fichiers:
            return
        with zf.open(nom) as f:
            yield from csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig"))

    # 0. routes -> nom lisible (route_short_name / route_long_name)
    routes = {}
    for row in lignes("routes.txt"):
        routes[row.get("route_id", "")] = (
            row.get("route_short_name") or row.get("route_long_name") or ""
        )

    # 1. gares de la ligne -> stop_id GTFS
    stop_ids = {}  # stop_id -> index ligne 44
    for row in lignes("stops.txt"):
        idx = index_gare(row.get("stop_name", ""))
        if idx >= 0:
            stop_ids[row["stop_id"]] = idx
            # inclut les entrées parent/child (quais)
            if row.get("parent_station"):
                stop_ids[row["parent_station"]] = idx
    if verbose:
        print(f"[gtfs] {len(stop_ids)} stop_id de la ligne 44")

    # 2. calendrier : service_id actifs par date (généré à la demande)
    calendrier = _charger_calendrier(zf, noms_fichiers)

    # 3. circulations (trips) touchant la ligne : via stop_times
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
    if verbose:
        print(f"[gtfs] {len(trips_de_la_ligne)} trips touchent la ligne 44")

    # 4. métadonnées des trips retenus (numéro de train, calendrier)
    trip_meta = {}
    for row in lignes("trips.txt"):
        tid = row.get("trip_id", "")
        if tid in trips_de_la_ligne:
            trip_meta[tid] = {
                "numero": _numero_depuis_trip(tid, row, routes),
                "service_id": row.get("service_id", ""),
            }

    # 5. normalise : arrêts triés par séquence, une circulation ne compte
    #    que si elle dessert >= 2 gares de la ligne
    circulations = []
    for tid, arrets in trips_de_la_ligne.items():
        arrets_tries = sorted(arrets, key=lambda a: a[1])
        idx_uniques = {a[0] for a in arrets_tries}
        if len(idx_uniques) < 2:
            continue
        meta = trip_meta.get(tid, {})
        circulations.append(
            {
                "trip_id": tid,
                "numero": meta.get("numero", tid),
                "service_id": meta.get("service_id", ""),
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
    return {
        "circulations": circulations,
        "nb_stop_ids": len(stop_ids),
        "calendrier": calendrier,  # service_id -> set de dates "YYYY-MM-DD"
    }


def _numero_depuis_trip(tid: str, row: dict, routes: dict) -> str:
    """Numéro de train : groupe de 5-6 chiffres du trip_id, sinon route."""
    m = RE_NUMERO.search(tid or "")
    if m:
        return m.group(1)
    for champ in ("trip_short_name", "trip_headsign"):
        m = RE_NUMERO.search(row.get(champ) or "")
        if m:
            return m.group(1)
    return routes.get(row.get("route_id", ""), "") or tid


def _charger_calendrier(zf, noms_fichiers) -> dict:
    """service_id -> ensemble des dates actives (calendar + calendar_dates).

    On matérialise les dates uniquement sur la fenêtre utile (aujourd'hui
    -> +62 jours) pour ne pas gonfler la mémoire.
    """
    debut = date.today() - timedelta(days=7)
    nb_jours = 400
    fenetre = [debut + timedelta(days=i) for i in range(nb_jours)]
    services = defaultdict(set)  # service_id -> dates actives

    jours = ["monday", "tuesday", "wednesday", "thursday",
             "friday", "saturday", "sunday"]
    for row in _lignes(zf, noms_fichiers, "calendar.txt"):
        sid = row.get("service_id", "")
        try:
            d_de = _date_gtfs(row.get("start_date", ""))
            d_fin = _date_gtfs(row.get("end_date", ""))
        except ValueError:
            continue
        actifs = [j for j in jours if row.get(j, "0").strip() == "1"]
        if not actifs:
            continue
        for d in fenetre:
            if d_de <= d <= d_fin and jours[d.weekday()] in actifs:
                services[sid].add(d.isoformat())

    for row in _lignes(zf, noms_fichiers, "calendar_dates.txt"):
        sid = row.get("service_id", "")
        try:
            d = _date_gtfs(row.get("date", ""))
        except ValueError:
            continue
        if d < debut or d >= debut + timedelta(days=nb_jours):
            continue
        if row.get("exception_type", "1").strip() == "2":
            services[sid].discard(d.isoformat())  # service retiré ce jour-là
        else:
            services[sid].add(d.isoformat())  # service ajouté ce jour-là
    return dict(services)


def _lignes(zf, noms_fichiers, nom):
    if nom not in noms_fichiers:
        return []
    with zf.open(nom) as f:
        return list(csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig")))


def _date_gtfs(v: str) -> date:
    """'20261221' -> date."""
    v = (v or "").strip()
    if len(v) != 8 or not v.isdigit():
        raise ValueError(f"date GTFS invalide : {v!r}")
    return date(int(v[0:4]), int(v[4:6]), int(v[6:8]))


def circulations_pour_couple(gtfs: dict, depart: str, arrivee: str,
                             date_cible: str | None = None) -> list[dict]:
    """Circulations théoriques desservant le couple « mon trajet ».

    Si `date_cible` ("YYYY-MM-DD") est fournie, ne garde que les circulations
    prévues ce jour-là d'après le calendrier GTFS.
    """
    a, b = index_gare(depart), index_gare(arrivee)
    resultats = []
    calendrier = gtfs.get("calendrier") or {}
    for circ in gtfs["circulations"]:
        if date_cible and circ.get("service_id"):
            if date_cible not in calendrier.get(circ["service_id"], set()):
                continue
        pos = {ar["gare_idx"]: ar for ar in circ["arrets"]}
        if a in pos and b in pos and pos[a]["sequence"] < pos[b]["sequence"]:
            resultats.append(
                {
                    "trip_id": circ["trip_id"],
                    "numero": circ["numero"],
                    "service_id": circ.get("service_id", ""),
                    "heure_depart": pos[a]["heure"],
                    "heure_arrivee": pos[b]["heure"],
                }
            )
    return sorted(resultats, key=lambda c: c["heure_depart"])
