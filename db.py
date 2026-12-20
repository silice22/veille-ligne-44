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
