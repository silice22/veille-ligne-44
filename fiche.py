"""Fiche horaires « TER Nouvelle-Aquitaine » de la ligne 44 (PDF officiel SNCF).

Pendant les périodes perturbées (grève, travaux), la SNCF publie chaque soir,
dès 17h, la liste des circulations ADAPTÉES du lendemain :

  https://ter-fiches-horaires.sncf.fr/publish/Affiche_TERNA_L 44_Bordeaux_Agen.pdf

L'adresse est stable : la SNCF met simplement le contenu à jour.
Le PDF contient, par sens (Agen → Bordeaux puis Bordeaux → Agen) :
  - la date des circulations (« Circulations du LUNDI 21 DECEMBRE ») ;
  - la date de mise à jour ;
  - les circulations : numéro, type (D44/F44 = train, L44 CAR = autocar),
    et l'horaire de passage à chaque gare desservie (« - » si non desservie).

Ce module télécharge le PDF, en extrait le texte (pypdf, installé par le
workflow) et le transforme en données structurées pour la page web.
Testable hors ligne : le parser travaille sur du texte déjà extrait.
"""

from __future__ import annotations

import json
import os
import re
import urllib.request
from datetime import date

import gares

FICHE_URL_DEFAUT = (
    "https://ter-fiches-horaires.sncf.fr/publish/"
    "Affiche_TERNA_L%2044_Bordeaux_Agen.pdf"
)

MOIS_FR = {
    "janvier": 1, "février": 2, "fevrier": 2, "mars": 3, "avril": 4, "mai": 5,
    "juin": 6, "juillet": 7, "août": 8, "aout": 8, "septembre": 9,
    "octobre": 10, "novembre": 11, "décembre": 12, "decembre": 12,
}

# noms de gares utilisés dans la fiche SNCF -> noms canoniques du projet
RENOMMAGE = {
    "bordeaux-st-jean": "Bordeaux Saint-Jean",
    "port-ste-marie": "Port-Sainte-Marie",
}


def telecharger(url: str = FICHE_URL_DEFAUT, timeout: int = 60) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "veille-ligne-44/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def extraire_texte(data: bytes) -> str:
    """Texte du PDF via pypdf (installé sur le runner, absent en local de test)."""
    try:
        from pypdf import PdfReader
    except ImportError as e:
        raise RuntimeError("pypdf indisponible : installer avec « pip install pypdf »") from e
    import io
    lecteur = PdfReader(io.BytesIO(data))
    return "\n".join(page.extract_text() or "" for page in lecteur.pages)


def nom_canonique(nom: str) -> str:
    """Nom de gare de la fiche -> nom canonique, ou le nom d'origine."""
    cle = (nom or "").strip().lower()
    if cle in RENOMMAGE:
        return RENOMMAGE[cle]
    canon = gares.GARES_LIGNE_44[gares.index_gare(nom)] \
        if gares.index_gare(nom) >= 0 else None
    return canon or nom.strip()


def _date_circulations(texte: str) -> str | None:
    """« Circulations du LUNDI 21 DECEMBRE » -> « 2026-12-21 » (année courante ±1)."""
    m = re.search(r"Circulations du\s+(\w+)\s+(\d{1,2})\s+(\w+)", texte)
    if not m:
        return None
    mois = MOIS_FR.get(m.group(3).lower())
    if not mois:
        return None
    jour = int(m.group(2))
    aujourdhui = date.today()
    annee = aujourdhui.year if (mois, jour) >= (aujourdhui.month, aujourdhui.day) \
        else aujourdhui.year + 1
    return f"{annee:04d}-{mois:02d}-{jour:02d}"


def _mise_a_jour(texte: str) -> str | None:
    """« Mise à jour le 19/12/2026 », tolérant aux découpages de lignes du PDF."""
    m = re.search(r"Mise\s+à\s*jour\s*le\s*(\d{2}/\d{2}/\d{4})", texte,
                  re.IGNORECASE)
    if not m:
        return None
    j, m_, a = m.group(1).split("/")
    return f"{a}-{m_}-{j}"


_HEURE = re.compile(r"^\d{1,2}:\d{2}$")
_NUMERO = re.compile(r"^\d{4,6}$")


def parser_fiche(texte: str) -> dict | None:
    """Texte du PDF -> données structurées ; None si la fiche est illisible."""
    if "Circulations du" not in texte:
        return None
    resultat = {
        "circulations_le": _date_circulations(texte),
        "mise_a_jour": _mise_a_jour(texte),
        "sens": [],
    }
    lignes = [l.strip() for l in texte.splitlines()]
    i = 0
    while i < len(lignes):
        if lignes[i] != "Provenance":
            i += 1
            continue
        # 1. liste des gares du tableau, jusqu'à « Destination »
        gares_tableau, i = [], i + 1
        while i < len(lignes) and lignes[i] != "Destination":
            gares_tableau.append(lignes[i])
            i += 1
        if i >= len(lignes) or not gares_tableau:
            continue
        i += 1  # sauter « Destination »
        # 2. circulations : numéro, type (1 ou 2 lignes), provenance (gare
        #    connue), horaires, destination. Le lecteur PDF du runner peut
        #    découper « L44 CAR » sur deux lignes : on accumule donc tout ce
        #    qui n'est pas une gare jusqu'à trouver la provenance.
        circulations = []
        while i < len(lignes):
            if lignes[i] == "Provenance" or lignes[i].startswith("INFO TRAFIC"):
                break
            if not _NUMERO.match(lignes[i]):
                i += 1
                continue
            numero = lignes[i]
            morceaux_type, i = [], i + 1
            provenance = ""
            while i < len(lignes) and len(morceaux_type) <= 3:
                if gares.index_gare(lignes[i]) >= 0:
                    provenance = lignes[i]
                    i += 1
                    break
                if _HEURE.match(lignes[i]):
                    break  # pas de provenance lisible : ligne cassée
                morceaux_type.append(lignes[i])
                i += 1
            type_txt = " ".join(morceaux_type) + " " + provenance
            horaires = []
            while i < len(lignes) and (_HEURE.match(lignes[i]) or lignes[i] == "-"):
                horaires.append(None if lignes[i] == "-" else lignes[i])
                i += 1
            destination = lignes[i] if i < len(lignes) else ""
            i += 1
            arrets = [
                [nom_canonique(g), h]
                for g, h in zip(gares_tableau, horaires)
                if h is not None
            ]
            circulations.append({
                "numero": numero,
                "type": "car" if "CAR" in type_txt.upper() else "train",
                "arrets": arrets,
            })
        resultat["sens"].append({
            "provenance": nom_canonique(gares_tableau[0]),
            "destination": nom_canonique(gares_tableau[-1]),
            "circulations": circulations,
        })
    if not resultat["sens"]:
        return None
    return resultat


def candidats_urls() -> list[str]:
    """Adresses possibles de la fiche du jour (la SNCF numérote : _v2, _v3...)."""
    base = "https://ter-fiches-horaires.sncf.fr/publish/Affiche_TERNA_L"
    noms = [f"{base}%2044_Bordeaux_Agen.pdf",      # avec espace (observé)
            f"{base}44_Bordeaux_Agen.pdf"]          # sans espace (observé)
    for v in range(2, 10):
        noms += [f"{base}%2044_Bordeaux_Agen_v{v}.pdf",
                 f"{base}44_Bordeaux_Agen_v{v}.pdf"]
    return noms


def pour_demain(demain: str) -> dict | None:
    """Cherche la fiche qui concerne exactement demain.

    Essaie chaque adresse candidate (la fiche change de nom selon le jour et
    les remises à jour : _v2, _v3...) et retient la première dont la date
    « Circulations du ... » correspond bien à demain.
    """
    urls = [os.environ.get("FICHE_URL")] if os.environ.get("FICHE_URL") \
        else candidats_urls()
    for url in urls:
        if not url:
            continue
        try:
            parsed = parser_fiche(extraire_texte(telecharger(url)))
        except Exception:
            continue
        if parsed and parsed.get("circulations_le") == demain:
            parsed["url"] = url
            return parsed
    return None


if __name__ == "__main__":  # test rapide : python3 fiche.py
    print(json.dumps(pour_demain(date.today().isoformat()), ensure_ascii=False, indent=1))
