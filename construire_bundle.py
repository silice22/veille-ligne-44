"""Génère veille44.py : version locale tout-en-un du projet.

Fusionne les modules en un seul fichier exécutable :
  gares, gtfs, connecteur, travaux, db, alertes, collecteur, api, tests
et ajoute une ligne de commande unique :
  python3 veille44.py tests     -> 23 tests
  python3 veille44.py web       -> sert l'application sur localhost:8080
  python3 veille44.py complet    -> web + collecteur + API + alertes
"""

import re

MODULES = ["gares", "gtfs", "connecteur", "travaux", "db", "alertes",
           "collecteur", "api", "test_connecteur"]

# lignes d'import INTERNE à retirer (les symboles deviennent globaux)
IMPORTS_INTERNES = [
    "from gares import", "from connecteur import", "from travaux import",
    "from collecteur import", "from db import", "from alertes import",
    "import db", "import alertes", "import api",
    "import gtfs as gtfs_mod", "import connecteur as c", "import gares as g",
    "import gtfs as", "import travaux as",
]


def nettoie(nom_fichier: str, contenu: str) -> str:
    lignes = []
    for ligne in contenu.splitlines():
        if ligne.strip().startswith("from __future__"):
            continue  # déjà en tête du bundle
        if any(ligne.strip().startswith(p) for p in IMPORTS_INTERNES):
            continue  # import interne : symbole global dans le bundle
        lignes.append(ligne)
    texte = "\n".join(lignes)
    if nom_fichier == "api.py":
        texte = texte.replace("def main():", "def main_api():")
    if nom_fichier == "collecteur.py":
        texte = texte.replace("def main():", "def main_collecte():")
    # retire les blocs if __name__ == "__main__" (remplacés par la CLI)
    texte = re.sub(r'\nif __name__ == "__main__":\n(?:    .*\n|\n)+', "\n", texte)
    return texte


ENTETE = '''"""Veille Ligne 44 — version locale TOUT-EN-UN (fichier unique).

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

'''

CLI = '''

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
'''


def construire():
    morceaux = [ENTETE, "from __future__ import annotations\n"]
    for nom in MODULES[:-1]:  # tout sauf les tests
        with open(f"{nom}.py", encoding="utf-8") as f:
            contenu = f.read()
        morceaux.append(f"\n\n# {'=' * 75}\n# MODULE : {nom}.py\n# {'=' * 75}\n")
        morceaux.append(nettoie(f"{nom}.py", contenu))
    # alias AVANT les tests : les décorateurs les évaluent au chargement
    morceaux.append('''

# ---------------------------------------------------------------------------
# Alias de modules : les tests référencent les symboles comme dans les
# fichiers séparés (c., g., db., gtfs_mod., alertes., api., travaux.)
# ---------------------------------------------------------------------------
import sys as _sys
_mod = _sys.modules[__name__]
c = g = gtfs_mod = db = alertes = api = connecteur = gares = travaux = collecteur = _mod
''')
    nom_tests = MODULES[-1]
    with open(f"{nom_tests}.py", encoding="utf-8") as f:
        morceaux.append(f"\n\n# {'=' * 75}\n# MODULE : {nom_tests}.py\n# {'=' * 75}\n")
        morceaux.append(nettoie(f"{nom_tests}.py", f.read()))
    morceaux.append(CLI)
    texte = "".join(morceaux)
    # retire les blocs if __name__ sauf le tout dernier (la CLI du bundle)
    occurrences = list(re.finditer(r'\nif __name__ == "__main__":\n(?:    .*\n?)+', texte))
    for m in reversed(occurrences[:-1]):
        texte = texte[:m.start()] + "\n" + texte[m.end():]
    with open("veille44.py", "w", encoding="utf-8") as f:
        f.write(texte)
    print("veille44.py généré :", len(texte), "caractères")


if __name__ == "__main__":
    construire()
