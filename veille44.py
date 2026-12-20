"""Veille Ligne 44 — version locale TOUT-EN-UN (fichier unique).

TER Nouvelle-Aquitaine · Bordeaux St-Jean – Agen · 25 gares
Python 3, aucune dépendance externe, aucune clé API (données open ODbL).

Usage :
    python3 veille44.py tests      # 23 tests (réseau simulé)
    python3 veille44.py web        # application sur http://localhost:8080
    python3 veille44.py complet    # web + collecteur + API + alertes

Place ce fichier dans le même dossier que index.html (l'application web),
téléchargeable depuis le canvas « application web statique ».
Sources : Train Nomade (temps réel), SIRI SX Lite (travaux), GTFS « Horaires
SNCF » (théorique) — licence ODbL, attribution « données SNCF / TER
Nouvelle-Aquitaine » obligatoire.
"""

from __future__ import annotations


# ===========================================================================
# MODULE : gares.py
# ===========================================================================
"""Gares de la ligne 44 (TER Nouvelle-Aquitaine), ordre Bordeaux -> Agen.

L'ordre du tableau sert à déterminer le sens des circulations et à
résoudre les noms de gares des flux ouverts (GTFS, Train Nomade).
"""

GARES_LIGNE_44 = [
    "Bordeaux Saint-Jean",
    "Bègles",
    "Villenave-d'Ornon",
    "Cadaujac",
    "Saint-Médard-d'Eyrans",
    "Beautiran",
    "Portets",
    "Arbanats",
    "Podensac",
    "Cérons",
    "Barsac",
    "Preignac",
    "Langon",
    "Saint-Macaire",
    "Saint-Pierre-d'Aurillac",
    "Caudrot",
    "Gironde-sur-Dropt",
    "La Réole",
    "Lamothe-Landerron",
    "Sainte-Bazeille",
    "Marmande",
    "Tonneins",
    "Aiguillon",
    "Port-Sainte-Marie",
    "Agen",
]

# alias tolérés pour la résolution par nom
ALIAS = {
    "bordeaux": "Bordeaux Saint-Jean",
    "bordeaux st jean": "Bordeaux Saint-Jean",
    "agen": "Agen",
    "st-médard-d'eyrans": "Saint-Médard-d'Eyrans",
    "port-ste-marie": "Port-Sainte-Marie",
    "port sainte marie": "Port-Sainte-Marie",
    "ste-bazeille": "Sainte-Bazeille",
    "gironde": "Gironde-sur-Dropt",
    "la réole": "La Réole",
}


def normalise(nom: str) -> str:
    """Minuscule, sans tirets ni apostrophes, pour comparaison robuste."""
    s = nom.lower().replace("-", " ").replace("'", " ").replace("’", " ")
    return " ".join(s.split())


def index_gare(nom: str) -> int:
    """Index de la gare dans la ligne, ou -1 si inconnue."""
    brut = nom.lower().strip()
    if brut in ALIAS:
        n = normalise(ALIAS[brut])  # cible d'alias résolue directement
    else:
        n = normalise(nom)
    for i, g in enumerate(GARES_LIGNE_44):
        if normalise(g) == n:
            return i
    # correspondance partielle (ex. "Bordeaux St Jean (Gironde)")
    n_nettoye = n.split(" (")[0]
    for i, g in enumerate(GARES_LIGNE_44):
        if n_nettoye and (n_nettoye in normalise(g) or normalise(g) in n_nettoye):
            return i
    return -1


def dessert_couple(trajet_dep: str, trajet_arr: str, arrets: list[str]) -> bool:
    """True si une circulation dessert le couple de gares dans l'ordre du voyage.

    `arrets` est la liste ordonnée des gares desservies par le train, dans
    l'ordre de circulation : le train doit desservir la gare de départ,
    puis la gare d'arrivée (peu importe le sens de la ligne).
    """
    a = index_gare(trajet_dep)
    b = index_gare(trajet_arr)
    if a < 0 or b < 0 or a == b:
        return False
    pos_a = pos_b = None
    for pos, s in enumerate(arrets):
        i = index_gare(s)
        if i == a and pos_a is None:
            pos_a = pos
        elif i == b and pos_b is None:
            pos_b = pos
    return pos_a is not None and pos_b is not None and pos_a < pos_b

# ===========================================================================
# MODULE : gtfs.py
# ===========================================================================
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

# ===========================================================================
# MODULE : connecteur.py
# ===========================================================================
"""Connecteurs de données pour la veille ligne 44 — architecture SANS CLÉ.

Fonctionnement par défaut (aucune inscription, aucune clé, licence ODbL) :
  - Théorique  : GTFS « Horaires SNCF » (open data, cf. gtfs.py)
  - Temps réel : Train Nomade (trainnomade.fr/api, JSON ouvert sans clé,
                 relevé toutes les 2 min sur le flux GTFS-RT/SIRI SNCF)
  - Travaux    : SIRI SX Lite / GTFS-RT SA (cf. travaux.py)

Option (confort seulement) : jeton API SNCF (api.sncf.com) en source primaire
des départs en gare, avec repli automatique sur Train Nomade.

Chaque relevé renvoyé indique sa source et son heure (traçabilité affichée
à l'utilisateur, cf. cahier des charges §5 bis).
"""


import base64
import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field

SNCF_API_BASE = "https://api.sncf.com/v1/coverage/sncf"
TRAINNOMADE_API = "https://api.trainnomade.fr/sncf.json"  # GET, sans clé, CORS ouvert

# Codes UIC des 25 gares de la ligne 44 (Train Nomade, desserte-gares.csv)
UIC_LIGNE_44 = {
    "87581009": "Bordeaux Saint-Jean", "87581801": "Bègles",
    "87581835": "Villenave-d'Ornon", "87582684": "Cadaujac",
    "87582692": "Saint-Médard-d'Eyrans", "87582700": "Beautiran",
    "87582718": "Portets", "87582726": "Arbanats", "87582734": "Podensac",
    "87582742": "Cérons", "87582759": "Barsac", "87582767": "Preignac",
    "87582775": "Langon", "87582825": "Saint-Macaire",
    "87582833": "Saint-Pierre-d'Aurillac", "87582841": "Caudrot",
    "87582858": "Gironde-sur-Dropt", "87582866": "La Réole",
    "87582882": "Lamothe-Landerron", "87586479": "Sainte-Bazeille",
    "87586545": "Marmande", "87586651": "Tonneins", "87586693": "Aiguillon",
    "87586107": "Port-Sainte-Marie", "87586008": "Agen",
}


# --------------------------------------------------------------------------
# Cache + compteur de quota (utile seulement si jeton API SNCF fourni)
# --------------------------------------------------------------------------

class QuotaError(RuntimeError):
    pass


@dataclass
class Cache:
    ttl: float
    store: dict = field(default_factory=dict)

    def get(self, key: str):
        hit = self.store.get(key)
        if not hit:
            return None
        value, expires = hit
        if time.time() > expires:
            self.store.pop(key, None)
            return None
        return value

    def set(self, key: str, value):
        self.store[key] = (value, time.time() + self.ttl)


class QuotaCompteur:
    """Compteur de quota API SNCF : N requêtes / fenêtre glissante de 12 h."""

    def __init__(self, limite: int = 5000, fenetre_s: int = 12 * 3600):
        self.limite = limite
        self.fenetre = fenetre_s
        self.appels: list[float] = []

    def _purger(self):
        limite_t = time.time() - self.fenetre
        self.appels = [t for t in self.appels if t > limite_t]

    @property
    def restant(self) -> int:
        self._purger()
        return self.limite - len(self.appels)

    @property
    def utilise(self) -> float:
        return len(self.appels) / self.limite

    def consommer(self):
        self._purger()
        if len(self.appels) >= self.limite:
            raise QuotaError(f"Quota API SNCF épuisé ({self.limite} req/12h)")
        self.appels.append(time.time())
        if self.utilise >= 0.8:
            print(f"[quota] {self.utilise:.0%} du quota SNCF utilisé")


# --------------------------------------------------------------------------
# HTTP utilitaire
# --------------------------------------------------------------------------

def _get(url: str, token: str | None = None, timeout: int = 15) -> dict:
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    if token:  # auth Basic : username = jeton, mot de passe vide (doc API SNCF)
        cred = base64.b64encode(f"{token}:".encode()).decode()
        req.add_header("Authorization", f"Basic {cred}")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode())
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError) as e:
        raise ConnectionError(f"échec {url}: {e}") from e


# --------------------------------------------------------------------------
# Connecteur API SNCF (OPTIONNEL : confort, départs en gare)
# --------------------------------------------------------------------------

class ConnecteurSNCF:
    """Prochains départs d'une gare via l'API SNCF (si jeton fourni).

    GET /stop_areas/{id}/departures?data_freshness=realtime&count=20
    """

    def __init__(self, token: str, cache_ttl_s: int = 60):
        self.token = token
        self.cache = Cache(cache_ttl_s)
        self.quota = QuotaCompteur()

    def departures(self, stop_area_id: str) -> list[dict]:
        cle = f"dep:{stop_area_id}"
        hit = self.cache.get(cle)
        if hit is not None:
            return hit
        url = (
            f"{SNCF_API_BASE}/stop_areas/{urllib.request.quote(stop_area_id)}"
            f"/departures?data_freshness=realtime&count=20"
        )
        self.quota.consommer()
        data = _get(url, token=self.token)
        releves = []
        for dep in data.get("departures", []):
            releves.append(
                {
                    "train": (dep.get("display_informations") or {}).get("headsign", "?"),
                    "destination": _libelle(dep.get("route", {}).get("direction", "")),
                    "heure_theorique": (dep.get("stop_date_time", {}).get("base_departure_date_time", ""))[9:13],
                    "retard_min": _retard(dep),
                    "voie": dep.get("stop_point", {}).get("name", ""),
                    "statut": dep.get("stop_date_time", {}).get("departure_status", ""),
                    "source": "API SNCF",
                    "releve_a": time.strftime("%H:%M"),
                }
            )
        self.cache.set(cle, releves)
        return releves


def _libelle(direction: str) -> str:
    """'Bordeaux Saint-Jean (Gironde)' -> 'Bordeaux Saint-Jean'."""
    return direction.split(" (")[0].strip() if direction else "?"


def _retard(dep: dict) -> int | None:
    theorie = (dep.get("stop_date_time") or {}).get("base_departure_date_time", "")
    reel = (dep.get("stop_date_time") or {}).get("departure_date_time", "")
    if len(theorie) >= 13 and len(reel) >= 13:
        try:
            h1 = int(theorie[9:11]) * 3600 + int(theorie[11:13]) * 60
            h2 = int(reel[9:11]) * 3600 + int(reel[11:13]) * 60
            return max(0, (h2 - h1) // 60)
        except ValueError:
            pass
    return None


# --------------------------------------------------------------------------
# Connecteur Train Nomade (PRIMAIRE par défaut, sans clé)
# --------------------------------------------------------------------------

class ConnecteurTrainNomade:
    """Tous les trains SNCF du jour (retards, voies, suppressions).

    Filtre local sur la ligne 44, sans quota ni inscription.
    """

    def __init__(self, cache_ttl_s: int = 120):
        self.cache = Cache(cache_ttl_s)

    def trains_du_jour(self, gares_ligne: list[str]) -> list[dict]:
        hit = self.cache.get("jour")
        if hit is None:
            hit = _get(TRAINNOMADE_API)
            self.cache.set("jour", hit)
        releves = []
        trains = hit.get("trains") if isinstance(hit, dict) else None
        if not isinstance(trains, dict):
            return releves  # format inattendu (ancienne adresse ou API changée)
        for numero, t in trains.items():
            arrets = [
                UIC_LIGNE_44[str(a["s"])]
                for a in t.get("ar", [])
                if str(a.get("s", "")) in UIC_LIGNE_44
            ]
            if not arrets:
                continue  # circulation hors ligne 44
            releves.append(
                {
                    "train": numero,
                    "arrets": arrets,
                    "retard_min": round((t.get("r") or 0) / 60),
                    "supprime": t.get("an") == 1,
                    "source": "Train Nomade",
                    "releve_a": time.strftime("%H:%M"),
                }
            )
        return releves


# --------------------------------------------------------------------------
# Collecteur : sans clé par défaut, API SNCF optionnelle
# --------------------------------------------------------------------------

class Collecteur:
    """Temps réel sans clé via Train Nomade ; si un jeton SNCF est fourni,
    il sert en source primaire (confort « départs en gare ») avec repli
    automatique sur Train Nomade en cas de quota ou d'erreur réseau."""

    def __init__(self, token: str | None, gares_ligne: list[str]):
        self.sncf = ConnecteurSNCF(token) if token else None
        self.nomade = ConnecteurTrainNomade()
        self.gares = gares_ligne

    def prochains_departs(self, stop_area_id: str) -> tuple[list[dict], str]:
        if self.sncf is not None:
            try:
                return self.sncf.departures(stop_area_id), "API SNCF"
            except (QuotaError, ConnectionError) as e:
                print(f"[repli] bascule sur Train Nomade ({e})")
        releves = self.nomade.trains_du_jour(self.gares)
        return releves, "Train Nomade"

# ===========================================================================
# MODULE : travaux.py
# ===========================================================================
"""Veille travaux & incidents : flux SIRI SX Lite / GTFS-RT Service Alerts.

Source ouverte (sans clé, ODbL) :
  https://proxy.transport.data.gouv.fr/resource/sncf-siri-lite-situation-exchange
  https://proxy.transport.data.gouv.fr/resource/sncf-gtfs-rt-service-alerts

Le SIRI SX Lite est du XML -> parsable avec la stdlib (xml.etree), ce qui
garde le module sans dépendance. Le parseur est volontairement tolérant :
en cas de changement de format, il ignore l'élément non reconnu plutôt
que de planter, et un compteur d'alertes non reconnues permet de
détecter une évolution du schéma (cf. cahier des charges §8).
"""


import re
import time
import urllib.request
import xml.etree.ElementTree as ET


SIRI_SX_URL = (
    "https://proxy.transport.data.gouv.fr/resource/"
    "sncf-siri-lite-situation-exchange"
)


def _texte(elem, *chemins) -> str:
    """Premier texte non vide parmi les chemins, tolérant aux namespaces."""
    for chemin in chemins:
        for e in elem.iter():
            if e.tag.split("}")[-1] == chemin.split("/")[-1] and (e.text or "").strip():
                return e.text.strip()
    return ""


def _texte_fr(elem, tag: str) -> str:
    """Variante FR d'un champ multilingue (Summary/Description SIRI : FR, DE, EN, IT, NL...)."""
    candidats = [
        e for e in elem.iter()
        if e.tag.split("}")[-1] == tag and (e.text or "").strip()
    ]
    fr = [e for e in candidats if (e.get("{http://www.w3.org/XML/1998/namespace}lang", "") or "").lower().startswith("fr")]
    sans_langue = [e for e in candidats if not e.get("{http://www.w3.org/XML/1998/namespace}lang")]
    for groupe in (fr, sans_langue, candidats):
        if groupe:
            return groupe[0].text.strip()
    return ""


def _parse_date_siri(v: str) -> str:
    """'2027-01-16T15:00:00+01:00' -> 'sam. 16 janv., 15:00' / brut sinon."""
    try:
        annee = int(v[0:4]); mois = int(v[5:7]); jour = int(v[8:10]); heure = v[11:16]
        jours = ["lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim."]
        mois_fr = ["janv.", "févr.", "mars", "avr.", "mai", "juin",
                   "juil.", "août", "sept.", "oct.", "nov.", "déc."]
        import datetime
        d = datetime.date(annee, mois, jour)
        return f"{jours[d.weekday()]} {jour} {mois_fr[mois-1]}, {heure}"
    except (ValueError, IndexError):
        return v or "?"


def _gares_concernees(pt: ET.Element) -> list[str]:
    """Gares de la ligne 44 mentionnées dans le bloc <Affects> de la situation."""
    affects = [e for e in pt.iter() if e.tag.split("}")[-1] == "Affects"]
    trouves = []
    for bloc in affects:
        for e in bloc.iter():
            nom = (e.text or "").strip()
            if nom and index_gare(nom) >= 0 and nom not in trouves:
                trouves.append(nom)
    return trouves


def parse_siri_sx(xml: str, gares_ligne: list[str] | None = None) -> tuple[list[dict], int]:
    """Parse un livrable SIRI SX Lite -> (événements ligne 44, non_reconnus).

    Ne retient que les situations affectant au moins une gare de la ligne.
    """
    gares_ligne = gares_ligne or GARES_LIGNE_44
    racine = ET.fromstring(xml)
    evenements, non_reconnus = [], 0
    for pt in racine.iter():
        if pt.tag.split("}")[-1] != "PtSituationElement":
            continue
        titre = _texte_fr(pt, "Summary") or "Incident signalé"
        periode_de = _texte(pt, "StartTime")
        periode_a = _texte(pt, "EndTime")
        periode = (
            f"{_parse_date_siri(periode_de)} → {_parse_date_siri(periode_a)}"
            if periode_de or periode_a
            else "période non précisée"
        )
        gares = _gares_concernees(pt)
        texte_complet = " ".join((e.text or "") for e in pt.iter()).lower()
        concerne_ligne = bool(gares) or bool(
            re.search(r"ligne\s*44|bordeaux[^a-zà-ÿœ0-9]*(agen|libourne)|agen[^a-zà-ÿœ0-9]*bordeaux",
                      texte_complet)
        )
        if not concerne_ligne:
            non_reconnus += 1
            continue
        # gravité heuristique : mot-clé dans le titre/description
        texte = (titre + " " + _texte_fr(pt, "Description")).lower()
        if any(m in texte for m in ("interruption", "supprim", "non desservie", "non desservi")):
            gravite = "rouge"
        elif any(m in texte for m in ("travaux", "retard", "substitution", "autocar",
                                       "grève", "mouvement social")):
            gravite = "orange"
        else:
            gravite = "info"
        evenements.append(
            {
                "titre": titre,
                "periode": periode,
                "gares": gares,
                "substitution": _texte_fr(pt, "Description"),
                "source": "SIRI SX Lite SNCF (open data)",
                "gravite": gravite,
                "releve_a": time.strftime("%d/%m/%Y %H:%M"),
            }
        )
    return evenements, non_reconnus


class ConnecteurTravaux:
    """Télécharge le flux SIRI SX Lite (cache 6 h) et le filtre sur la ligne."""

    def __init__(self, url: str = SIRI_SX_URL, cache_ttl_s: int = 6 * 3600):
        self.url = url
        self.cache = Cache(cache_ttl_s)

    def evenements_ligne_44(self) -> tuple[list[dict], int]:
        hit = self.cache.get("sx")
        if hit is None:
            req = urllib.request.Request(self.url, headers={"Accept": "application/xml"})
            with urllib.request.urlopen(req, timeout=30) as resp:
                xml = resp.read().decode("utf-8", errors="replace")
            hit = parse_siri_sx(xml)
            self.cache.set("sx", hit)
        return hit

# ===========================================================================
# MODULE : db.py
# ===========================================================================
"""Base SQLite : circulations relevées, événements (travaux), abonnements,
notifications envoyées. Schéma conforme au cahier des charges §3 (M1/M4/M5).
"""

import sqlite3
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS circulations (
    id INTEGER PRIMARY KEY,
    jour TEXT NOT NULL,             -- YYYY-MM-DD
    numero TEXT NOT NULL,           -- ex. 441201
    gare TEXT NOT NULL,             -- gare du relevé
    heure_theorique TEXT,           -- HH:MM
    heure_reelle TEXT,              -- HH:MM
    retard_min INTEGER,
    statut TEXT,                    -- a l'heure / retarde / supprime
    source TEXT NOT NULL,           -- Train Nomade / API SNCF
    releve_a TEXT NOT NULL,         -- heure du relevé
    UNIQUE(jour, numero, gare, heure_theorique)
);
CREATE TABLE IF NOT EXISTS evenements (
    id INTEGER PRIMARY KEY,
    titre TEXT NOT NULL,
    periode TEXT NOT NULL,
    gares TEXT NOT NULL,            -- JSON list
    substitution TEXT,
    source TEXT NOT NULL,
    gravite TEXT,                   -- rouge / orange / info
    vu_le TEXT NOT NULL,            -- date de dernier relevé de la source
    UNIQUE(titre, periode)
);
CREATE TABLE IF NOT EXISTS abonnements (
    id INTEGER PRIMARY KEY,
    email TEXT NOT NULL,
    gare_depart TEXT NOT NULL,
    gare_arrivee TEXT NOT NULL,     -- aller surveillé ; retour = inverse
    seuil_retard_min INTEGER DEFAULT 5,
    actif INTEGER DEFAULT 1,
    cree_le TEXT NOT NULL,
    UNIQUE(email, gare_depart, gare_arrivee)
);
CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY,
    jour TEXT NOT NULL,
    email TEXT NOT NULL,
    numero TEXT NOT NULL,
    motif TEXT NOT NULL,            -- retard / suppression / travaux
    detail TEXT,
    UNIQUE(jour, email, numero, motif)
);
"""


def ouvrir(chemin: str = "veille44.db") -> sqlite3.Connection:
    # check_same_thread=False : l'API HTTP sert la connexion depuis son
    # propre thread ; le débit de cette appli ne justifie pas de lock.
    con = sqlite3.connect(chemin, check_same_thread=False)
    con.executescript(SCHEMA)
    return con


def enregistrer_releve(con: sqlite3.Connection, r: dict, gare: str, jour: str | None = None) -> bool:
    jour = jour or time.strftime("%Y-%m-%d")
    cur = con.execute(
        """INSERT OR REPLACE INTO circulations
           (jour, numero, gare, heure_theorique, heure_reelle, retard_min, statut, source, releve_a)
           VALUES (?,?,?,?,?,?,?,?,?)""",
        (
            jour,
            str(r.get("train") or r.get("numero", "?")),
            gare,
            r.get("heure_theorique"),
            r.get("heure_reelle"),
            r.get("retard_min"),
            r.get("statut", "supprime" if r.get("supprime") else None),
            r.get("source", "?"),
            r.get("releve_a", time.strftime("%H:%M")),
        ),
    )
    return cur.rowcount > 0


def enregistrer_evenement(con: sqlite3.Connection, ev: dict) -> bool:
    """Insère un événement travaux/incident ; True si nouveau ou modifié."""
    cur = con.execute(
        """INSERT OR REPLACE INTO evenements
           (titre, periode, gares, substitution, source, gravite, vu_le)
           VALUES (?,?,?,?,?,?,?)""",
        (
            ev["titre"],
            ev["periode"],
            f"[{', '.join(ev.get('gares', []))}]",
            ev.get("substitution"),
            ev["source"],
            ev.get("gravite", "info"),
            time.strftime("%Y-%m-%d"),
        ),
    )
    return cur.rowcount > 0


def evenements(con: sqlite3.Connection) -> list[dict]:
    rows = con.execute(
        "SELECT titre, periode, gares, substitution, source, gravite FROM evenements ORDER BY id"
    ).fetchall()
    return [
        {
            "titre": r[0],
            "periode": r[1],
            "gares": [g for g in r[2].strip("[]").split(", ") if g],
            "substitution": r[3],
            "source": r[4],
            "gravite": r[5],
        }
        for r in rows
    ]


def abonnements_actifs(con: sqlite3.Connection) -> list[dict]:
    rows = con.execute(
        "SELECT email, gare_depart, gare_arrivee, seuil_retard_min FROM abonnements WHERE actif = 1"
    ).fetchall()
    return [
        {"email": r[0], "depart": r[1], "arrivee": r[2], "seuil": r[3]}
        for r in rows
    ]


def ajouter_abonnement(con: sqlite3.Connection, email: str, depart: str, arrivee: str,
                       seuil: int = 5) -> bool:
    cur = con.execute(
        "INSERT OR REPLACE INTO abonnements (email, gare_depart, gare_arrivee, seuil_retard_min, cree_le)"
        " VALUES (?,?,?,?,?)",
        (email, depart, arrivee, seuil, time.strftime("%Y-%m-%d")),
    )
    return cur.rowcount > 0


def notification_deja_envoyee(con: sqlite3.Connection, email: str, numero: str,
                              motif: str, jour: str | None = None) -> bool:
    jour = jour or time.strftime("%Y-%m-%d")
    return con.execute(
        "SELECT 1 FROM notifications WHERE jour = ? AND email = ? AND numero = ? AND motif = ?",
        (jour, email, numero, motif),
    ).fetchone() is not None


def marquer_notification(con: sqlite3.Connection, email: str, numero: str, motif: str,
                         detail: str = "", jour: str | None = None) -> None:
    jour = jour or time.strftime("%Y-%m-%d")
    con.execute(
        "INSERT OR IGNORE INTO notifications (jour, email, numero, motif, detail) VALUES (?,?,?,?,?)",
        (jour, email, numero, motif, detail),
    )


def ponctualite(con: sqlite3.Connection, gare: str | None = None, jours: int = 30) -> dict:
    """Taux de ponctualité (retard < 6 min = ponctuel, convention TER)."""
    clause = "WHERE gare = ? AND jour >= date('now', ?)" if gare else "WHERE jour >= date('now', ?)"
    params = [gare, f"-{jours} days"] if gare else [f"-{jours} days"]
    total = con.execute(f"SELECT COUNT(*) FROM circulations {clause}", params).fetchone()[0]
    if not total:
        return {"total": 0}
    ponctuels = con.execute(
        f"SELECT COUNT(*) FROM circulations {clause} "
        "AND (retard_min IS NULL OR retard_min < 6) AND statut != 'supprime'",
        params,
    ).fetchone()[0]
    supprimes = con.execute(
        f"SELECT COUNT(*) FROM circulations {clause} AND statut = 'supprime'", params
    ).fetchone()[0]
    retard_moyen = con.execute(
        f"SELECT AVG(retard_min) FROM circulations {clause} AND retard_min IS NOT NULL", params
    ).fetchone()[0]
    return {
        "total": total,
        "ponctualite_pct": round(100 * ponctuels / total, 1),
        "suppressions": supprimes,
        "retard_moyen_min": round(retard_moyen or 0, 1),
    }

# ===========================================================================
# MODULE : alertes.py
# ===========================================================================
"""Module d'alertes (M5) : notifications email des abonnés.

Déclenché par le collecteur après chaque passage : pour chaque abonnement
actif (couple de gares, aller ET retour), on vérifie les circulations du
moment et on envoie un email si :
  - retard > seuil de l'abonnement,
  - suppression d'une circulation desservant le couple,
  - nouvel événement travaux affectant une des deux gares.

Anti-spam : une notification identique (email, train, motif) n'est envoyée
qu'une fois par jour (table `notifications`).

Envoi SMTP avec la stdlib (smtplib + email.mime). Configuration par
variables d'environnement :
  SMTP_HOTE, SMTP_PORT, SMTP_USER, SMTP_PASS, EMAIL_DE

Sans SMTP configuré, le module fonctionne en mode « journal » : les alertes
sont écrites dans la base et affichées dans les logs (utile en dev et
pour les tests).
"""


import os
import smtplib
import sqlite3
from email.mime.text import MIMEText



class EnvoiEmail:
    """Enveloppe SMTP, ou mode journal si non configuré."""

    def __init__(self):
        self.hote = os.environ.get("SMTP_HOTE", "")
        self.port = int(os.environ.get("SMTP_PORT", "587"))
        self.user = os.environ.get("SMTP_USER", "")
        self.password = os.environ.get("SMTP_PASS", "")
        self.depuis = os.environ.get("EMAIL_DE", "veille-ligne44@example.fr")

    @property
    def configure(self) -> bool:
        return bool(self.hote)

    def envoyer(self, destinataire: str, sujet: str, corps: str) -> bool:
        if not self.configure:
            print(f"[alerte:journal] à {destinataire} — {sujet}")
            return True  # mode journal : considéré traité (pas de spam)
        msg = MIMEText(corps, "plain", "utf-8")
        msg["Subject"] = sujet
        msg["From"] = f"Veille Ligne 44 <{self.depuis}>"
        msg["To"] = destinataire
        try:
            with smtplib.SMTP(self.hote, self.port, timeout=20) as s:
                s.starttls()
                if self.user:
                    s.login(self.user, self.password)
                s.sendmail(self.depuis, [destinataire], msg.as_string())
            return True
        except (smtplib.SMTPException, OSError) as e:
            print(f"[alerte:échec SMTP] {e}")
            return False


def _trains_du_couple(releves: list[dict], depart: str, arrivee: str) -> list[dict]:
    """Circulations du moment desservant le couple, aller et retour."""
    aller = [r for r in releves if dessert_couple(depart, arrivee, r.get("arrets", []))]
    retour = [r for r in releves if dessert_couple(arrivee, depart, r.get("arrets", []))]
    for r in aller:
        r["_sens"] = f"{depart} → {arrivee}"
    for r in retour:
        r["_sens"] = f"{arrivee} → {depart}"
    return aller + retour


def _evenements_pour_couple(evenements: list[dict], depart: str, arrivee: str) -> list[dict]:
    a, b = index_gare(depart), index_gare(arrivee)
    return [
        ev for ev in evenements
        if any(index_gare(g) in (a, b) for g in ev.get("gares", []))
    ]


def _notifier(con, envoi: EnvoiEmail, email: str, numero: str, motif: str, sujet: str, corps: str) -> bool:
    """Envoie si pas déjà envoyé aujourd'hui ; marque la notification."""
    if db.notification_deja_envoyee(con, email, numero, motif):
        return False
    if envoi.envoyer(email, sujet, corps):
        db.marquer_notification(con, email, numero, motif, detail=sujet)
        return True
    return False


def verifier_abonnes(con: sqlite3.Connection, releves: list[dict],
                    evenements: list[dict] | None = None, envoi: EnvoiEmail | None = None) -> int:
    """Passe de vérification des abonnements. Renvoie le nombre d'alertes émises."""
    envoi = envoi or EnvoiEmail()
    evenements = evenements or []
    abonnes = db.abonnements_actifs(con)
    emis = 0
    for ab in abonnes:
        # 1. retards et suppressions sur les circulations du couple
        for t in _trains_du_couple(releves, ab["depart"], ab["arrivee"]):
            numero = str(t.get("train", "?"))
            if t.get("supprime"):
                if _notifier(
                    con, envoi, ab["email"], numero, "suppression",
                    f"[Ligne 44] Train {numero} supprimé ({t['_sens']})",
                    f"Le train {numero} desservant {t['_sens']} est supprimé aujourd'hui.\n"
                    f"Source : {t.get('source')} à {t.get('releve_a')}.",
                ):
                    emis += 1
            elif (t.get("retard_min") or 0) > ab["seuil"]:
                if _notifier(
                    con, envoi, ab["email"], numero, "retard",
                    f"[Ligne 44] Train {numero} retardé de {t['retard_min']} min ({t['_sens']})",
                    f"Le train {numero} desservant {t['_sens']} accuse "
                    f"{t['retard_min']} min de retard (seuil : {ab['seuil']} min).\n"
                    f"Source : {t.get('source')} à {t.get('releve_a')}.",
                ):
                    emis += 1
        # 2. travaux affectant une des deux gares de l'abonné
        for ev in _evenements_pour_couple(evenements, ab["depart"], ab["arrivee"]):
            if _notifier(
                con, envoi, ab["email"], ev["titre"], "travaux",
                f"[Ligne 44] {ev['titre']}",
                f"{ev['titre']}\nPériode : {ev['periode']}\n"
                f"Gares : {', '.join(ev['gares'])}\n"
                f"{ev.get('substitution') or ''}\nSource : {ev['source']}.",
            ):
                emis += 1
    con.commit()
    return emis

# ===========================================================================
# MODULE : collecteur.py
# ===========================================================================
"""Point d'entrée du collecteur (M1+M3+M5) : boucle de veille ligne 44, SANS CLÉ.

Usage :
    python3 collecteur.py --once    # un seul passage
    python3 collecteur.py           # boucle continue (intervalle 180 s)

Sources par défaut (aucune inscription) :
  - Temps réel : Train Nomade (trainnomade.fr/api)
  - Théorique  : GTFS « Horaires SNCF » (--gtfs horaires-sncf.zip)
  - Travaux    : SIRI SX Lite (travaux.py), relevé toutes les 6 h
  - Alertes    : vérification des abonnements à chaque passage (alertes.py)
  - Optionnel  : SNCF_TOKEN pour les départs en gare via api.sncf.com
"""

import argparse
import os
import time



def surveiller(trajet_depart: str, trajet_arrivee: str, releves: list[dict]) -> list[dict]:
    """Filtre les relevés temps réel sur le couple de gares « mon trajet »."""
    return [r for r in releves if dessert_couple(trajet_depart, trajet_arrivee, r.get("arrets", []))]


def passage(collecteur: Collecteur, con, gtfs: dict | None = None,
            connecteur_travaux: ConnecteurTravaux | None = None,
            envoi_email=None) -> dict:
    """Un passage de veille : temps réel + travaux + alertes. Renvoie un bilan."""
    bilan = {}
    # temps réel : un seul appel (Train Nomade ou API SNCF), filtré sur la ligne
    releves, source = collecteur.prochains_departs("ligne-44")
    for r in releves:
        for gare in r.get("arrets", GARES_LIGNE_44):
            enregistrer_releve(con, r, gare)
    bilan["temps_reel"] = f"{len(releves)} circulations ({source})"
    print(f"temps réel : {bilan['temps_reel']}")

    # théorique : circulations du couple par défaut (exemple Bordeaux -> Agen)
    if gtfs:
        theo = gtfs_mod.circulations_pour_couple(gtfs, "Bordeaux Saint-Jean", "Agen")
        bilan["theorique"] = f"{len(theo)} circulations Bordeaux -> Agen"
        print(f"théorique GTFS : {bilan['theorique']}")

    # travaux : flux SIRI SX Lite, filtré ligne 44, historisé
    evenements_ligne = evenements(con)
    if connecteur_travaux is not None:
        try:
            evts, non_reconnus = connecteur_travaux.evenements_ligne_44()
            for ev in evts:
                enregistrer_evenement(con, ev)
            evenements_ligne = evenements(con)
            bilan["travaux"] = (
                f"{len(evts)} événements ligne 44"
                + (f" ({non_reconnus} hors ligne ignorées)" if non_reconnus else "")
            )
            print(f"travaux : {bilan['travaux']}")
            if non_reconnus > 50:
                print("[alerte schéma] beaucoup de situations non reconnues, vérifier le flux SIRI")
        except Exception as e:
            bilan["travaux"] = f"flux indisponible ({e})"
            print(f"travaux : {bilan['travaux']}")

    # alertes : vérifie les abonnements sur les données fraîches du passage
    nb_abonnes = len(abonnements_actifs(con))
    if nb_abonnes:
        emis = verifier_abonnes(con, releves, evenements_ligne, envoi_email)
        bilan["alertes"] = f"{emis} alerte(s) émise(s) pour {nb_abonnes} abonné(s)"
        print(f"alertes : {bilan['alertes']}")
    con.commit()
    return bilan


def main_collecte():
    p = argparse.ArgumentParser()
    p.add_argument("--once", action="store_true", help="un seul passage puis sortie")
    p.add_argument("--intervalle", type=int, default=180, help="secondes entre passages")
    p.add_argument("--travaux-intervalle", type=int, default=6 * 3600, help="secondes entre relevés travaux")
    p.add_argument("--db", default="veille44.db")
    p.add_argument("--gtfs", default=None, help="chemin du zip GTFS (horaires théoriques)")
    args = p.parse_args()

    gtfs = gtfs_mod.charger_gtfs(args.gtfs) if args.gtfs else None
    collecteur = Collecteur(os.environ.get("SNCF_TOKEN"), GARES_LIGNE_44)
    connecteur_travaux = ConnecteurTravaux()
    envoi_email = EnvoiEmail()
    con = ouvrir(args.db)

    dernier_travaux = 0.0
    # fenêtre de circulation 05h-23h (cf. cahier des charges §8)
    while True:
        en_fenetre = 5 <= time.localtime().tm_hour < 23
        travaux_du = time.time() - dernier_travaux >= args.travaux_intervalle
        if en_fenetre or travaux_du:
            passage(
                collecteur,
                con,
                gtfs,
                connecteur_travaux if travaux_du else None,
                envoi_email,
            )
            if travaux_du:
                dernier_travaux = time.time()
        else:
            print("hors fenêtre de circulation (05h-23h), pause")
        if args.once:
            break
        time.sleep(args.intervalle)



# ===========================================================================
# MODULE : api.py
# ===========================================================================
"""Mini API HTTP (stdlib http.server) pour brancher le prototype.

Endpoints :
  GET /api/ligne44/en-direct?depart=...&arrivee=...&sens=aller|retour
  GET /api/ligne44/travaux
  GET /api/ligne44/regularite
  GET /api/ligne44/gares
  POST /api/ligne44/abonnements  (JSON: email, depart, arrivee, seuil)

Réponses JSON, CORS ouvert (l'appel se fait depuis le domaine du front).
Le collecteur (collecteur.py) écrit la base ; l'API ne fait que lire
(plus la création d'abonnements).
Usage : python3 api.py --db veille44.db [--gtfs horaires-sncf.zip]
"""

import argparse
import json
import os
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer


CACHE_EN_DIRECT_TTL = 60  # le temps réel change toutes les 2 min côté source


class Etat:
    """État partagé : base, collecteur temps réel, GTFS optionnel."""

    def __init__(self, chemin_db: str, gtfs_zip: str | None):
        self.con = db.ouvrir(chemin_db)
        self.collecteur = Collecteur(os.environ.get("SNCF_TOKEN"), GARES_LIGNE_44)
        self.gtfs = gtfs_mod.charger_gtfs(gtfs_zip) if gtfs_zip else None
        self._cache = {}
        self._cache_t = {}

    def en_direct(self, depart: str, arrivee: str, sens: str) -> dict:
        cle = f"{depart}|{arrivee}|{sens}"
        if time.time() - self._cache_t.get(cle, 0) < CACHE_EN_DIRECT_TTL:
            return self._cache[cle]
        from_ = arrivee if sens == "retour" else depart
        to = depart if sens == "retour" else arrivee
        try:
            releves, source = self.collecteur.prochains_departs("ligne-44")
        except Exception:
            releves, source = [], "indisponible"
        trains = [
            r for r in releves
            if dessert_couple(from_, to, r.get("arrets", []))
        ]
        reponse = {
            "depart": from_,
            "arrivee": to,
            "trains": [
                {
                    "numero": t.get("train"),
                    "retard_min": t.get("retard_min"),
                    "supprime": t.get("supprime", False),
                    "source": source,
                    "releve_a": t.get("releve_a", time.strftime("%H:%M")),
                }
                for t in trains
            ],
        }
        # enrichissement théorique GTFS (heures planifiées du couple)
        if self.gtfs:
            reponse["theorique"] = gtfs_mod.circulations_pour_couple(self.gtfs, from_, to)[:20]
        self._cache[cle] = reponse
        self._cache_t[cle] = time.time()
        return reponse

    def travaux(self) -> list[dict]:
        return db.evenements(self.con)

    def regularite(self) -> dict:
        return db.ponctualite(self.con)

    def abonner(self, email: str, depart: str, arrivee: str, seuil: int) -> bool:
        return db.ajouter_abonnement(self.con, email, depart, arrivee, seuil)


class Handler(BaseHTTPRequestHandler):
    etat: Etat = None  # injecté par main()

    def _json(self, code: int, payload):
        corps = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Content-Length", str(len(corps)))
        self.end_headers()
        self.wfile.write(corps)

    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        params = {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}
        try:
            if url.path == "/api/ligne44/gares":
                return self._json(200, {"gares": GARES_LIGNE_44})
            if url.path == "/api/ligne44/en-direct":
                reponse = self.etat.en_direct(
                    params.get("depart", "Bordeaux Saint-Jean"),
                    params.get("arrivee", "Agen"),
                    params.get("sens", "aller"),
                )
                return self._json(200, reponse)
            if url.path == "/api/ligne44/travaux":
                return self._json(200, {"evenements": self.etat.travaux()})
            if url.path == "/api/ligne44/regularite":
                return self._json(200, self.etat.regularite())
            return self._json(404, {"erreur": "endpoint inconnu"})
        except Exception as e:  # tolérant : l'API publique ne doit pas tomber
            return self._json(500, {"erreur": str(e)})

    def do_POST(self):
        url = urllib.parse.urlparse(self.path)
        try:
            if url.path == "/api/ligne44/abonnements":
                corps = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                ok = self.etat.abonner(
                    corps.get("email", ""),
                    corps.get("depart", ""),
                    corps.get("arrivee", ""),
                    int(corps.get("seuil", 5)),
                )
                return self._json(200, {"ok": ok})
            return self._json(404, {"erreur": "endpoint inconnu"})
        except Exception as e:
            return self._json(500, {"erreur": str(e)})

    def log_message(self, *a):  # logs discrets
        pass


def main_api():
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=8787)
    p.add_argument("--db", default="veille44.db")
    p.add_argument("--gtfs", default=None)
    args = p.parse_args()
    Handler.etat = Etat(args.db, args.gtfs)
    serveur = HTTPServer(("127.0.0.1", args.port), Handler)
    print(f"API veille ligne 44 sur http://127.0.0.1:{args.port}")
    serveur.serve_forever()



# ---------------------------------------------------------------------------
# Alias de modules : les tests référencent les symboles comme dans les
# fichiers séparés (c., g., db., gtfs_mod., alertes., api., travaux.)
# ---------------------------------------------------------------------------
import sys as _sys
_mod = _sys.modules[__name__]
c = g = gtfs_mod = db = alertes = api = connecteur = gares = travaux = collecteur = _mod


# ===========================================================================
# MODULE : test_connecteur.py
# ===========================================================================
"""Tests hors ligne : ligne 44, filtre trajet, GTFS, travaux SIRI, cache/quota,
repli, base, API, alertes.  python3 test_connecteur.py  — aucun jeton requis.

Réseau simulé (le bac à sable n'a pas accès à internet).
"""

import io
import json
import threading
import unittest
import urllib.error
import urllib.request
import zipfile
from unittest.mock import patch



def faux_get(url, token=None, timeout=15):
    if "trainnomade" in url:
        # livrable sncf.json réel : trains par numéro, arrêts par code UIC,
        # retard r en secondes, an=1 si supprimé (doc trainnomade.fr/api)
        return {
            "collecte_le": "2026-12-20T16:08:37+01:00",
            "trains": {
                "8667201": {"p": "regionalRail", "r": 360, "ar": [
                    {"s": "87581009", "d": 25200},
                    {"s": "87581801", "d": 25380},
                    {"s": "87582700", "d": 25800},
                    {"s": "87582775", "a": 26100, "d": 26160},
                    {"s": "87586545", "a": 27600, "d": 27660},
                    {"s": "87586008", "a": 28800},
                ]},
                "8667202": {"p": "regionalRail", "an": 1, "ar": [
                    {"s": "87586545", "d": 30000},
                    {"s": "87586651", "a": 30600},
                    {"s": "87586693", "a": 30900},
                    {"s": "87586008", "a": 31300},
                ]},
                "8667203": {"p": "regionalRail", "ar": [
                    {"s": "87113001", "d": 45960},
                    {"s": "87581009", "a": 52800},
                ]},
                "8711": {"p": "highSpeedRail", "r": 1500, "ar": [
                    {"s": "87113001", "d": 45960, "rd": 1200},
                    {"s": "87212027", "a": 52800, "ra": 1500},
                ]},
            }
        }
    if "departures" in url:
        return {
            "departures": [
                {
                    "display_informations": {"headsign": "8667201"},
                    "route": {"direction": "Agen (Lot-et-Garonne)"},
                    "stop_date_time": {
                        "base_departure_date_time": "20261214T072400",
                        "departure_date_time": "20261214T073100",
                        "departure_status": "delayed",
                    },
                    "stop_point": {"name": "Voie 13"},
                },
                {
                    "display_informations": {"headsign": "8667202"},
                    "route": {"direction": "Langon (Gironde)"},
                    "stop_date_time": {
                        "base_departure_date_time": "20261214T083400",
                        "departure_date_time": "20261214T083400",
                        "departure_status": "on_time",
                    },
                    "stop_point": {"name": "Voie 12"},
                },
            ]
        }
    raise AssertionError(f"url inattendue: {url}")


def gtfs_zip_demo() -> bytes:
    """Mini GTFS de démonstration en mémoire (ligne 44 + bruit)."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("stops.txt", "stop_id,stop_name,parent_station\n"
                                 "S_BX,Bordeaux Saint-Jean,\n"
                                 "S_BE,Beautiran,\n"
                                 "S_LG,Langon,\n"
                                 "S_MM,Marmande,\n"
                                 "S_AG,Agen,\n"
                                 "S_PA,Paris Montparnasse,\n")
        zf.writestr("routes.txt", "route_id,route_short_name\n44,44\n")
        zf.writestr("trips.txt", "route_id,service_id,trip_id\n44,S1,T1\n44,S1,T2\n44,S1,T3\n")
        zf.writestr("stop_times.txt",
                    "trip_id,stop_id,stop_sequence,departure_time,arrival_time\n"
                    "T1,S_BX,1,07:24:00,07:24:00\n"
                    "T1,S_BE,2,07:40:00,07:40:00\n"
                    "T1,S_LG,3,08:00:00,08:00:00\n"
                    "T1,S_MM,4,08:40:00,08:40:00\n"
                    "T1,S_AG,5,09:20:00,09:20:00\n"
                    "T2,S_MM,1,06:30:00,06:30:00\n"
                    "T2,S_AG,2,07:10:00,07:10:00\n"
                    "T3,S_PA,1,09:00:00,09:00:00\n"
                    "T3,S_BX,2,12:00:00,12:00:00\n")
    return buf.getvalue()


SIRI_SX_DEMO = """<?xml version="1.0" encoding="UTF-8"?>
<Siri xmlns="http://www.siri.org.uk/siri" version="2.0">
  <ServiceDelivery>
    <SituationExchangeDelivery>
      <Situations>
        <PtSituationElement>
          <Summary>Interruption des circulations entre Bordeaux Saint-Jean et Langon</Summary>
          <Description>Autocars de substitution, capacité limitée.</Description>
          <ValidityPeriod><StartTime>2027-01-16T15:00:00+01:00</StartTime>
                          <EndTime>2027-01-17T13:00:00+01:00</EndTime></ValidityPeriod>
          <Affects><StopPoints><AffectedStopPoint>
            <StopPointRef>stop_point:OCE:SP:87581009</StopPointRef>
            <StopPointName>Bordeaux Saint-Jean</StopPointName>
          </AffectedStopPoint></StopPoints></Affects>
        </PtSituationElement>
        <PtSituationElement>
          <Summary>Travaux d'adaptation des quais à Marmande</Summary>
          <Description>Travaux de nuit, pas d'impact en journée.</Description>
          <ValidityPeriod><StartTime>2026-12-01T00:00:00+01:00</StartTime>
                          <EndTime>2027-01-15T23:59:00+01:00</EndTime></ValidityPeriod>
          <Affects><StopPoints><AffectedStopPoint>
            <StopPointName>Marmande</StopPointName>
          </AffectedStopPoint></StopPoints></Affects>
        </PtSituationElement>
        <PtSituationElement>
          <Summary>Perturbation sur la ligne Paris - Lille</Summary>
          <Description>Signalisation défaillante.</Description>
          <Affects><StopPoints><AffectedStopPoint>
            <StopPointName>Paris Montparnasse</StopPointName>
          </AffectedStopPoint></StopPoints></Affects>
        </PtSituationElement>
      </Situations>
    </SituationExchangeDelivery>
  </ServiceDelivery>
</Siri>
"""


class TestGares(unittest.TestCase):
    def test_ordre_ligne(self):
        self.assertEqual(len(g.GARES_LIGNE_44), 25)
        self.assertEqual(g.index_gare("Bordeaux Saint-Jean"), 0)
        self.assertEqual(g.index_gare("Agen"), 24)

    def test_normalisation(self):
        self.assertEqual(g.index_gare("bordeaux"), 0)
        self.assertEqual(g.index_gare("Beautiran"), 5)
        self.assertEqual(g.index_gare("Port-Ste-Marie"), 23)
        self.assertEqual(g.index_gare("Agen (Lot-et-Garonne)"), 24)

    def test_couple(self):
        arrets = ["Bordeaux Saint-Jean", "Bègles", "Beautiran", "Langon", "Marmande", "Agen"]
        self.assertTrue(g.dessert_couple("Beautiran", "Agen", arrets))
        self.assertFalse(g.dessert_couple("Agen", "Beautiran", arrets))
        self.assertFalse(g.dessert_couple("La Réole", "Agen", arrets))
        self.assertFalse(g.dessert_couple("Langon", "Langon", arrets))


class TestGTFS(unittest.TestCase):
    def test_chargement_et_couple(self):
        chemin = "/tmp/gtfs_demo.zip"
        with open(chemin, "wb") as f:
            f.write(gtfs_zip_demo())
        gtfs = gtfs_mod.charger_gtfs(chemin)
        self.assertEqual(len(gtfs["circulations"]), 2)  # T3 exclu (1 seule gare ligne)
        aller = gtfs_mod.circulations_pour_couple(gtfs, "Beautiran", "Agen")
        self.assertEqual([t["trip_id"] for t in aller], ["T1"])
        self.assertEqual(aller[0]["heure_depart"], "07:40")
        self.assertEqual(aller[0]["heure_arrivee"], "09:20")
        retour = gtfs_mod.circulations_pour_couple(gtfs, "Agen", "Beautiran")
        self.assertEqual(retour, [])


class TestTravauxSIRI(unittest.TestCase):
    def test_parse_et_filtre_ligne(self):
        evenements, non_reconnus = parse_siri_sx(SIRI_SX_DEMO)
        self.assertEqual(len(evenements), 2)   # Paris-Lille hors ligne
        self.assertEqual(non_reconnus, 1)
        self.assertEqual(evenements[0]["titre"],
                         "Interruption des circulations entre Bordeaux Saint-Jean et Langon")
        self.assertEqual(evenements[0]["gravite"], "rouge")
        self.assertIn("sam. 16 janv.", evenements[0]["periode"])
        self.assertEqual(evenements[0]["gares"], ["Bordeaux Saint-Jean"])
        self.assertEqual(evenements[1]["gravite"], "orange")  # travaux -> orange

    def test_langue_francaise_et_filtre_wagen(self):
        """Le flux SIRI est multilingue : on doit afficher la variante FR.

        Piège réel (20/12/2026) : « Wagen » (voiture en allemand) contenait
        « agen » et faisait passer des messages hors ligne pour des messages
        de la ligne 44, affichés en allemand.
        """
        xml = """<Siri xmlns="http://www.siri.org.uk/siri"><SituationExchangeDelivery>
<Situations><PtSituationElement>
<Summary xml:lang="DE">Wagen nicht am Bahnsteig am Bahnhof Courville</Summary>
<Summary xml:lang="FR">Voiture non à quai en gare de Courville</Summary>
<StartTime>2026-12-19T00:00:00Z</StartTime><EndTime>2026-12-24T00:00:00Z</EndTime>
<Affects><StopPoints><StopPoint><Name>Langon</Name></StopPoint></StopPoints></Affects>
</PtSituationElement></Situations></SituationExchangeDelivery></Siri>"""
        evenements, non_reconnus = parse_siri_sx(xml)
        self.assertEqual(non_reconnus, 0)
        self.assertEqual(len(evenements), 1)
        self.assertEqual(evenements[0]["titre"], "Voiture non à quai en gare de Courville")
        # la même situation sur une gare hors ligne ne doit rien produire
        xml_hors_ligne = xml.replace("<Name>Langon</Name>", "<Name>Courville-sur-Eure</Name>")
        evts2, non2 = parse_siri_sx(xml_hors_ligne)
        self.assertEqual((evts2, non2), ([], 1))

    def test_greve_ligne_sans_gare_citee(self):
        """Annonce de grève : « ligne Bordeaux-Agen » sans nommer de gare doit passer,
        une grève sur une autre ligne doit être écartée."""
        xml = """<Siri xmlns="http://www.siri.org.uk/siri"><SituationExchangeDelivery>
<Situations><PtSituationElement>
<Summary xml:lang="FR">En raison d'un mouvement social, la circulation des trains sur la ligne Bordeaux-Agen est fortement perturbée le 22/12/2026.</Summary>
<StartTime>2026-12-22T00:00:00Z</StartTime><EndTime>2026-12-22T23:59:00Z</EndTime>
<Affects><StopPoints><StopPoint><Name>Toulouse Matabiau</Name></StopPoint></StopPoints></Affects>
</PtSituationElement></Situations></SituationExchangeDelivery></Siri>"""
        evts, non = parse_siri_sx(xml)
        self.assertEqual((len(evts), non), (1, 0))
        self.assertIn("mouvement social", evts[0]["titre"])
        self.assertEqual(evts[0]["gravite"], "orange")
        evts2, non2 = parse_siri_sx(xml.replace("Bordeaux-Agen", "Lyon-Grenoble"))
        self.assertEqual((evts2, non2), ([], 1))


class TestTrainNomade(unittest.TestCase):
    @patch.object(c, "_get", faux_get)
    def test_sans_cle(self):
        conn = c.ConnecteurTrainNomade()
        releves = conn.trains_du_jour(g.GARES_LIGNE_44)
        self.assertEqual({r["train"] for r in releves}, {"8667201", "8667202", "8667203"})
        self.assertEqual(releves[0]["source"], "Train Nomade")

    @patch.object(c, "_get", faux_get)
    def test_cache(self):
        conn = c.ConnecteurTrainNomade()
        conn.trains_du_jour(g.GARES_LIGNE_44)
        with patch.object(c, "_get", self.fail):
            conn.trains_du_jour(g.GARES_LIGNE_44)


class TestCollecteur(unittest.TestCase):
    @patch.object(c, "_get", faux_get)
    def test_sans_token_nomade_primaire(self):
        col = c.Collecteur(None, g.GARES_LIGNE_44)
        releves, source = col.prochains_departs("x")
        self.assertEqual(source, "Train Nomade")
        self.assertEqual(len(releves), 3)

    @patch.object(c, "_get", faux_get)
    def test_avec_token_sncf_primaire(self):
        col = c.Collecteur("fake", g.GARES_LIGNE_44)
        releves, source = col.prochains_departs("stop_area:OCE:SA:87581009")
        self.assertEqual(source, "API SNCF")
        self.assertEqual(releves[0]["destination"], "Agen")
        self.assertEqual(releves[0]["retard_min"], 7)
        self.assertEqual(releves[0]["statut"], "delayed")

    @patch.object(c, "_get", faux_get)
    def test_quota_epuise_bascule(self):
        col = c.Collecteur("fake", g.GARES_LIGNE_44)
        col.sncf.quota.limite = 0
        _, source = col.prochains_departs("stop_area:OCE:SA:87581009")
        self.assertEqual(source, "Train Nomade")

    def test_quota(self):
        conn = c.ConnecteurSNCF("fake-token")
        conn.quota.limite = 2
        conn.quota.consommer()
        conn.quota.consommer()
        with self.assertRaises(c.QuotaError):
            conn.quota.consommer()

    def test_surveiller_mon_trajet(self):
        releves = [
            {"train": "8667201", "arrets": ["Bordeaux Saint-Jean", "Bègles", "Beautiran", "Langon", "Marmande", "Agen"]},
            {"train": "8667202", "arrets": ["Marmande", "Tonneins", "Aiguillon", "Agen"]},
        ]
        aller = surveiller("Beautiran", "Agen", releves)
        self.assertEqual([r["train"] for r in aller], ["8667201"])
        retour = surveiller("Agen", "Beautiran", releves)
        self.assertEqual(retour, [])


class TestBase(unittest.TestCase):
    def setUp(self):
        self.con = db.ouvrir(":memory:")

    def test_releve_et_stats(self):
        r = {"train": "8667201", "heure_theorique": "07:24", "retard_min": 6,
             "statut": "retarde", "source": "Train Nomade", "releve_a": "07:10"}
        db.enregistrer_releve(self.con, r, "Bordeaux Saint-Jean", jour="2026-12-14")
        db.enregistrer_releve(self.con, {**r, "train": "8667202", "retard_min": 0,
                                         "statut": "à l'heure"}, "Langon", jour="2026-12-14")
        db.enregistrer_releve(self.con, {**r, "train": "8667203", "statut": "supprime"},
                              "Agen", jour="2026-12-14")
        stats = db.ponctualite(self.con)
        self.assertEqual(stats["total"], 3)
        self.assertEqual(stats["ponctualite_pct"], 33.3)
        self.assertEqual(stats["suppressions"], 1)

    def test_evenements_travaux(self):
        ev = {"titre": "Interruption Bordeaux - Langon",
              "periode": "sam. 16 janv. → dim. 17 janv. 2027",
              "gares": ["Bordeaux Saint-Jean", "Langon"],
              "substitution": "Autocars", "source": "SIRI SX Lite SNCF (open data)",
              "gravite": "rouge"}
        db.enregistrer_evenement(self.con, ev)
        db.enregistrer_evenement(self.con, ev)  # doublon -> ignoré
        liste = db.evenements(self.con)
        self.assertEqual(len(liste), 1)
        self.assertEqual(liste[0]["gravite"], "rouge")
        self.assertEqual(liste[0]["gares"], ["Bordeaux Saint-Jean", "Langon"])

    def test_abonnements(self):
        db.ajouter_abonnement(self.con, "moi@mail.fr", "Langon", "Bordeaux Saint-Jean", 5)
        db.ajouter_abonnement(self.con, "moi@mail.fr", "Langon", "Bordeaux Saint-Jean", 10)
        actifs = db.abonnements_actifs(self.con)
        self.assertEqual(len(actifs), 1)  # même couple -> remplacé
        self.assertEqual(actifs[0]["seuil"], 10)
        self.assertEqual(actifs[0]["depart"], "Langon")


class TestAlertes(unittest.TestCase):
    def setUp(self):
        self.con = db.ouvrir(":memory:")
        db.ajouter_abonnement(self.con, "moi@mail.fr", "Beautiran", "Agen", 5)

    def releves(self):
        return [
            {"train": "8667201", "retard_min": 6, "supprime": False,
             "arrets": ["Bordeaux Saint-Jean", "Bègles", "Beautiran", "Langon", "Marmande", "Agen"],
             "source": "Train Nomade", "releve_a": "07:10"},
            {"train": "8667202", "retard_min": 0, "supprime": True,
             "arrets": ["Agen", "Aiguillon", "Tonneins", "Marmande", "Langon", "Beautiran",
                        "Bordeaux Saint-Jean"],
             "source": "Train Nomade", "releve_a": "07:10"},
        ]

    def test_alerte_retard_et_suppression(self):
        emis = alertes.verifier_abonnes(self.con, self.releves())
        # 8667201 : retard 6 > seuil 5 sur l'aller ; 8667202 : suppression sur le retour
        self.assertEqual(emis, 2)

    def test_anti_spam(self):
        alertes.verifier_abonnes(self.con, self.releves())
        emis = alertes.verifier_abonnes(self.con, self.releves())  # 2e passage
        self.assertEqual(emis, 0)  # déjà notifié aujourd'hui

    def test_travaux_notifies(self):
        travaux = [{"titre": "Interruption Bordeaux - Langon",
                    "periode": "sam. 16 janv. → dim. 17 janv. 2027",
                    "gares": ["Beautiran", "Langon"],
                    "substitution": "Autocars", "source": "SIRI", "gravite": "rouge"}]
        emis = alertes.verifier_abonnes(self.con, self.releves(), travaux)
        self.assertEqual(emis, 3)  # retard + suppression + travaux (gare du couple)

    def test_envoi_smtp_simule(self):
        envoi = alertes.EnvoiEmail()
        self.assertFalse(envoi.configure)  # pas de SMTP en test -> mode journal
        with patch.object(alertes.EnvoiEmail, "envoyer", return_value=True) as m:
            emis = alertes.verifier_abonnes(self.con, self.releves(), envoi=envoi)
            self.assertEqual(emis, 2)
            self.assertEqual(m.call_count, 2)
            sujet = m.call_args_list[0][0][1]
            self.assertIn("retardé", sujet)


class TestAPI(unittest.TestCase):
    def setUp(self):
        self.etat = api.Etat(":memory:", None)
        db.enregistrer_evenement(self.etat.con,
                                 {"titre": "Travaux Marmande", "periode": "décembre 2026",
                                  "gares": ["Marmande"], "substitution": "Aucune",
                                  "source": "SIRI", "gravite": "orange"})

    @patch.object(c, "_get", faux_get)
    def test_en_direct_sans_cle(self):
        rep = self.etat.en_direct("Beautiran", "Agen", "aller")
        self.assertEqual([t["numero"] for t in rep["trains"]], ["8667201"])
        self.assertEqual(rep["trains"][0]["retard_min"], 6)
        self.assertEqual(rep["trains"][0]["source"], "Train Nomade")

    @patch.object(c, "_get", faux_get)
    def test_en_direct_retour(self):
        rep = self.etat.en_direct("Beautiran", "Agen", "retour")
        self.assertEqual(rep["depart"], "Agen")
        self.assertEqual(rep["arrivee"], "Beautiran")
        self.assertEqual(rep["trains"], [])  # aucun train Agen->Beautiran dans les relevés

    def test_travaux_et_regularite(self):
        evs = self.etat.travaux()
        self.assertEqual([e["titre"] for e in evs], ["Travaux Marmande"])
        self.assertIn("total", self.etat.regularite())

    @patch.object(c, "_get", faux_get)
    def test_serveur_http_endpoints(self):
        import http.server
        self.etat.collecteur = c.Collecteur(None, g.GARES_LIGNE_44)
        api.Handler.etat = self.etat
        serveur = http.server.HTTPServer(("127.0.0.1", 0), api.Handler)
        port = serveur.server_address[1]
        threading.Thread(target=serveur.serve_forever, daemon=True).start()
        try:
            base = f"http://127.0.0.1:{port}"
            rep = json.loads(urllib.request.urlopen(
                base + "/api/ligne44/en-direct?depart=Beautiran&arrivee=Agen").read())
            self.assertEqual([t["numero"] for t in rep["trains"]], ["8667201"])
            rep = json.loads(urllib.request.urlopen(base + "/api/ligne44/gares").read())
            self.assertEqual(len(rep["gares"]), 25)
            rep = json.loads(urllib.request.urlopen(base + "/api/ligne44/travaux").read())
            self.assertEqual(len(rep["evenements"]), 1)
            # POST abonnement
            req = urllib.request.Request(
                base + "/api/ligne44/abonnements",
                data=json.dumps({"email": "x@mail.fr", "depart": "Langon",
                                 "arrivee": "Bordeaux Saint-Jean", "seuil": 5}).encode(),
                headers={"Content-Type": "application/json"})
            rep = json.loads(urllib.request.urlopen(req).read())
            self.assertTrue(rep["ok"])
            try:
                urllib.request.urlopen(base + "/api/inconnu")
                self.fail("404 attendu")
            except urllib.error.HTTPError as e:
                self.assertEqual(e.code, 404)
        finally:
            serveur.shutdown()



# ---------------------------------------------------------------------------
# CLI tout-en-un
# ---------------------------------------------------------------------------

def _servir_web(port: int, partage: bool = False):
    import http.server
    import functools
    import os
    import socket
    dossier = os.path.dirname(os.path.abspath(__file__)) or "."
    handler = functools.partial(
        http.server.SimpleHTTPRequestHandler, directory=dossier
    )
    hote = "0.0.0.0" if partage else "127.0.0.1"
    serveur = http.server.HTTPServer((hote, port), handler)
    print(f"Sur cet ordinateur : http://127.0.0.1:{port}")
    if partage:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
            print(f"Sur ton téléphone (même Wi-Fi) : http://{ip}:{port}")
        except OSError:
            print(f"Wi-Fi non détecté : ouvre http://<adresse-ip-ordinateur>:{port}")
    print("(Ctrl+C pour arrêter)")
    serveur.serve_forever()


def cmd_tests():
    import unittest
    unittest.main(module=None, argv=["veille44", "-v"], exit=True)


def cmd_web(args):
    _servir_web(args.port_web, args.partage)


def cmd_complet(args):
    import threading
    import os
    gtfs = charger_gtfs(args.gtfs) if args.gtfs else None
    con = ouvrir(args.db)

    # API du collecteur sur son port
    Handler.etat = Etat(args.db, args.gtfs)
    serveur_api = HTTPServer(("127.0.0.1", args.port_api), Handler)
    print(f"API : http://127.0.0.1:{args.port_api}")

    def boucle_api():
        serveur_api.serve_forever()

    def boucle_collecte():
        col = Collecteur(os.environ.get("SNCF_TOKEN"), GARES_LIGNE_44)
        ct = ConnecteurTravaux()
        envoi = EnvoiEmail()
        dernier_travaux = 0.0
        while True:
            en_fenetre = 5 <= time.localtime().tm_hour < 23
            travaux_du = time.time() - dernier_travaux >= args.travaux_intervalle
            if en_fenetre or travaux_du:
                try:
                    passage(col, con, gtfs, ct if travaux_du else None, envoi)
                except Exception as e:  # panne réseau ou source : la boucle survit
                    print(f"[veil] passage en échec ({e}), nouvelle tentative au prochain tour")
                if travaux_du:
                    dernier_travaux = time.time()
            time.sleep(args.intervalle)

    threading.Thread(target=boucle_api, daemon=True).start()
    threading.Thread(target=boucle_collecte, daemon=True).start()
    _servir_web(args.port_web)


def main():
    import argparse
    p = argparse.ArgumentParser(
        description="Veille Ligne 44 — version locale tout-en-un (sans clé)"
    )
    p.add_argument("action", choices=["tests", "web", "complet"], nargs="?",
                   default="web")
    p.add_argument("--port-web", type=int, default=8080)
    p.add_argument("--partage", action="store_true", help="accessible depuis le téléphone (même Wi-Fi)")
    p.add_argument("--port-api", type=int, default=8787)
    p.add_argument("--db", default="veille44.db")
    p.add_argument("--gtfs", default=None, help="chemin du zip GTFS")
    p.add_argument("--intervalle", type=int, default=180)
    p.add_argument("--travaux-intervalle", type=int, default=6 * 3600)
    args = p.parse_args()
    if args.action == "tests":
        cmd_tests()
    elif args.action == "complet":
        cmd_complet(args)
    else:
        cmd_web(args)


if __name__ == "__main__":
    main()
