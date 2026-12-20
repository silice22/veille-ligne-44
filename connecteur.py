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

from __future__ import annotations

import base64
import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field

SNCF_API_BASE = "https://api.sncf.com/v1/coverage/sncf"
TRAINNOMADE_API = "https://trainnomade.fr/api/v1/trains"  # GET, sans clé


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
        for t in hit.get("trains", hit if isinstance(hit, list) else []):
            arrets = [a.get("gare", "") for a in t.get("arrets", [])]
            if any(g in gares_ligne for g in arrets):
                releves.append(
                    {
                        "train": t.get("numero", t.get("train", "?")),
                        "arrets": arrets,
                        "retard_min": t.get("retard"),
                        "supprime": t.get("supprime", False),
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
