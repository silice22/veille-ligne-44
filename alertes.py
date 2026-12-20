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

from __future__ import annotations

import os
import smtplib
import sqlite3
from email.mime.text import MIMEText

import db
from gares import dessert_couple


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
    from gares import index_gare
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
