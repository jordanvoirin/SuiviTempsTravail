"""Enregistre toutes les 10 s la fenêtre au premier plan et l'inactivité clavier/souris.

Une ligne par échantillon dans donnees/AAAA-MM-JJ.csv. Rien ne quitte le poste.
Lancement : pythonw -m suivi_temps.enregistreur
"""
from __future__ import annotations

import argparse
import time
from datetime import datetime

from . import commun, win32

ENTETE = ['Horodatage', 'Duree_s', 'Processus', 'Titre', 'Inactif_s', 'Verrouille']


def echantillon(intervalle: int, precedent: float) -> tuple[list, float]:
    maintenant = time.time()
    ecoule = int(round(maintenant - precedent))
    if ecoule > 3 * intervalle or ecoule <= 0:  # après une mise en veille : un seul intervalle
        ecoule = intervalle
    hwnd, _, processus, titre = win32.fenetre_active()
    verrouille = 1 if (not hwnd or processus in ('LockApp', 'LogonUI')) else 0
    ligne = [datetime.fromtimestamp(maintenant).strftime(commun.FORMAT_DATE), ecoule, processus, titre,
             win32.secondes_inactif(), verrouille]
    return ligne, maintenant


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--intervalle', type=int, default=10, help='secondes entre deux échantillons')
    args = p.parse_args(argv)

    verrou = win32.InstanceUnique(commun.VERROU_ENREGISTREUR)
    if verrou.deja_lancee:
        return
    commun.DONNEES.mkdir(parents=True, exist_ok=True)
    precedent = time.time()
    while True:
        time.sleep(args.intervalle)
        try:
            ligne, precedent = echantillon(args.intervalle, precedent)
            commun.ajouter_ligne_csv(commun.fichier_jour(datetime.now().date()), ENTETE, ligne)
        except Exception:
            pass  # on ne s'arrête jamais pour une erreur ponctuelle (fichier ouvert dans Excel…)


if __name__ == '__main__':
    main()
