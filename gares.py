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
