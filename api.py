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

import db
import gtfs as gtfs_mod
from connecteur import Collecteur
from gares import GARES_LIGNE_44, dessert_couple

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


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=8787)
    p.add_argument("--db", default="veille44.db")
    p.add_argument("--gtfs", default=None)
    args = p.parse_args()
    Handler.etat = Etat(args.db, args.gtfs)
    serveur = HTTPServer(("127.0.0.1", args.port), Handler)
    print(f"API veille ligne 44 sur http://127.0.0.1:{args.port}")
    serveur.serve_forever()


if __name__ == "__main__":
    main()
