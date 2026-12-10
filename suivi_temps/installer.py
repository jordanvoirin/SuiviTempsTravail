"""Démarrage automatique à l'ouverture de session et raccourcis du menu Démarrer (sans droits admin).

  python -m suivi_temps.installer                 installe et démarre le suivi
  python -m suivi_temps.installer --desinstaller  retire les raccourcis et arrête le suivi (les relevés restent)
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

import psutil
import win32com.client

from .commun import FICHIER_REGLES, RACINE

PYTHONW = Path(sys.executable).with_name('pythonw.exe')
DEMARRAGE = Path(os.environ['APPDATA']) / r'Microsoft\Windows\Start Menu\Programs\Startup'
MENU = Path(os.environ['APPDATA']) / r'Microsoft\Windows\Start Menu\Programs\Suivi du temps'
LNK_DEMARRAGE = DEMARRAGE / 'Suivi du temps.lnk'


def arreter_suivi() -> list[int]:
    """Arrête l'enregistreur et l'icône (version Python ou ancienne version PowerShell)."""
    arretes = []
    marques = ('suivi_temps.icone', 'suivi_temps.enregistreur', 'Suivi-Activite.ps1', 'Suivi-Direct.ps1')
    for p in psutil.process_iter(['pid', 'name', 'cmdline']):
        try:
            ligne = ' '.join(p.info['cmdline'] or [])
            if p.pid != os.getpid() and any(m in ligne for m in marques):
                p.kill()
                arretes.append(p.pid)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return arretes


def raccourci(chemin: Path, cible: str, arguments: str = '', description: str = '') -> None:
    l = win32com.client.Dispatch('WScript.Shell').CreateShortcut(str(chemin))
    l.TargetPath = cible
    l.Arguments = arguments
    l.WorkingDirectory = str(RACINE)
    l.Description = description
    l.Save()


def installer() -> None:
    for ancien in ('lancer-suivi.vbs', 'lancer-direct.vbs'):   # lanceurs de la version PowerShell
        (RACINE / ancien).unlink(missing_ok=True)
    shutil.rmtree(MENU, ignore_errors=True)
    MENU.mkdir(parents=True)
    py = str(PYTHONW)
    raccourci(LNK_DEMARRAGE, py, '-m suivi_temps.icone', 'Icône du suivi du temps (lance aussi l\'enregistreur)')
    for nom, periode in (('Rapport du jour', 'Aujourdhui'), ("Rapport d'hier", 'Hier'),
                         ('Rapport de la semaine', 'Semaine'), ('Rapport de la semaine précédente', 'SemainePrecedente'),
                         ('Rapport du mois', 'Mois')):
        raccourci(MENU / f'{nom}.lnk', py, f'-m suivi_temps.rapport --periode {periode}', nom)
    # Bloc-notes : Excel réenregistrerait le fichier dans un autre encodage
    raccourci(MENU / 'Règles de classement.lnk', r'C:\Windows\System32\notepad.exe', f'"{FICHIER_REGLES}"',
              'Associer fenêtres et projets')
    raccourci(MENU / 'Suivi en temps réel.lnk', py, '-m suivi_temps.icone --afficher',
              "Icône près de l'horloge : temps du jour, projet en cours, discussions")
    raccourci(MENU / 'Dossier du suivi.lnk', str(RACINE), '', 'Relevés et rapports')
    arretes = arreter_suivi()
    subprocess.Popen([py, '-m', 'suivi_temps.icone'], cwd=str(RACINE),
                     creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NO_WINDOW, close_fds=True)
    print(f'Installé ({len(arretes)} ancien(s) processus arrêté(s)). Le suivi tourne et redémarrera à chaque ouverture de session.')
    print('Rapports : menu Démarrer > Suivi du temps.')


def desinstaller() -> None:
    arreter_suivi()
    LNK_DEMARRAGE.unlink(missing_ok=True)
    shutil.rmtree(MENU, ignore_errors=True)
    print('Suivi arrêté et raccourcis retirés. Les relevés restent dans donnees\\.')


def main() -> None:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument('--desinstaller', action='store_true')
    desinstaller() if a.parse_args().desinstaller else installer()


if __name__ == '__main__':
    main()
