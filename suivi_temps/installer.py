"""Démarrage automatique à l'ouverture de session et raccourcis du menu Démarrer (sans droits admin).

Version source :
  python -m suivi_temps.installer                 installe et démarre le suivi
  python -m suivi_temps.installer --desinstaller  retire les raccourcis et arrête le suivi (les relevés restent)
Version exe : double-cliquer SuiviTemps.exe suffit ; il se copie dans
%LOCALAPPDATA%\\Programs\\SuiviTemps et crée ses raccourcis. « Désinstaller » est dans le menu Démarrer.
"""
from __future__ import annotations

import argparse
import ctypes
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import psutil
import win32com.client

from .commun import EXE, FICHIER_REGLES, RACINE

PROGRAMMES = Path(os.environ['APPDATA']) / r'Microsoft\Windows\Start Menu\Programs'
DEMARRAGE = PROGRAMMES / 'Startup'
MENU = PROGRAMMES / 'Suivi du temps'
LNK_DEMARRAGE = DEMARRAGE / 'Suivi du temps.lnk'
DOSSIER_EXE = Path(os.environ['LOCALAPPDATA']) / 'Programs' / 'SuiviTemps'
EXE_INSTALLE = DOSSIER_EXE / 'SuiviTemps.exe'
DETACHE = subprocess.DETACHED_PROCESS | subprocess.CREATE_NO_WINDOW


def message(texte: str, titre: str = 'Suivi du temps') -> None:
    if EXE and not os.environ.get('SUIVI_TEMPS_RACINE'):   # pas de console : boîte de dialogue (sauf instance de test)
        ctypes.windll.user32.MessageBoxW(None, texte, titre, 0x40)
    else:
        print(texte)


def lanceur(module: str, arguments: str = '') -> tuple[str, str]:
    """(programme, arguments) pour lancer un module, en version exe ou source."""
    if EXE:
        return str(EXE_INSTALLE), f'{module} {arguments}'.strip()
    return str(Path(sys.executable).with_name('pythonw.exe')), f'-m suivi_temps.{module} {arguments}'.strip()


def lancer(module: str, arguments: str = '') -> None:
    prog, args = lanceur(module, arguments)
    subprocess.Popen(f'"{prog}" {args}', cwd=str(RACINE if not EXE else DOSSIER_EXE), creationflags=DETACHE, close_fds=True)


def est_exe_installe() -> bool:
    return EXE and os.path.normcase(os.path.abspath(sys.executable)) == os.path.normcase(str(EXE_INSTALLE))


def arreter_suivi() -> list[int]:
    """Arrête l'enregistreur et l'icône : les SuiviTemps.exe en version exe ; la version Python ou
    l'ancienne version PowerShell en version source (l'un ne touche jamais à l'autre)."""
    moi = {os.getpid(), os.getppid()}   # l'exe « un fichier » tourne en deux processus : parent et enfant
    marques = ('suivi_temps.icone', 'suivi_temps.enregistreur', 'Suivi-Activite.ps1', 'Suivi-Direct.ps1')
    arretes = []
    for p in psutil.process_iter(['pid', 'name', 'cmdline']):
        try:
            ligne = ' '.join(p.info['cmdline'] or [])
            vise = (p.info['name'] or '').lower() == 'suivitemps.exe' if EXE else any(m in ligne for m in marques)
            if p.pid not in moi and vise:
                p.kill()
                arretes.append(p.pid)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    if arretes:
        time.sleep(1.5)
    return arretes


def raccourci(chemin: Path, cible: str, arguments: str = '', description: str = '') -> None:
    l = win32com.client.Dispatch('WScript.Shell').CreateShortcut(str(chemin))
    l.TargetPath = cible
    l.Arguments = arguments
    l.WorkingDirectory = str(DOSSIER_EXE if EXE else RACINE)
    l.Description = description
    if EXE:
        l.IconLocation = f'{EXE_INSTALLE},0'
    l.Save()


def installer() -> None:
    arretes = arreter_suivi()
    if EXE and not est_exe_installe():   # copie de l'exe téléchargé dans le profil (nouvelle version comprise)
        DOSSIER_EXE.mkdir(parents=True, exist_ok=True)
        for essai in range(10):
            try:
                shutil.copyfile(sys.executable, EXE_INSTALLE)
                break
            except PermissionError:   # ancienne version encore en train de s'arrêter
                time.sleep(1)
        else:
            message(f"Impossible de remplacer {EXE_INSTALLE} : il est encore utilisé. Réessaie dans un instant.")
            return
    if not EXE:
        for ancien in ('lancer-suivi.vbs', 'lancer-direct.vbs'):   # lanceurs de la version PowerShell
            (RACINE / ancien).unlink(missing_ok=True)
    shutil.rmtree(MENU, ignore_errors=True)
    MENU.mkdir(parents=True)
    DEMARRAGE.mkdir(parents=True, exist_ok=True)
    raccourci(LNK_DEMARRAGE, *lanceur('icone'), "Icône du suivi du temps (lance aussi l'enregistreur)")
    for nom, periode in (('Rapport du jour', 'Aujourdhui'), ("Rapport d'hier", 'Hier'),
                         ('Rapport de la semaine', 'Semaine'), ('Rapport de la semaine précédente', 'SemainePrecedente'),
                         ('Rapport du mois', 'Mois')):
        raccourci(MENU / f'{nom}.lnk', *lanceur('rapport', f'--periode {periode}'), nom)
    # Bloc-notes : Excel réenregistrerait le fichier dans un autre encodage
    raccourci(MENU / 'Règles de classement.lnk', r'C:\Windows\System32\notepad.exe', f'"{FICHIER_REGLES}"',
              'Associer fenêtres et projets')
    raccourci(MENU / 'Suivi en temps réel.lnk', *lanceur('icone', '--afficher'),
              "Icône près de l'horloge : temps du jour, projet en cours, discussions")
    raccourci(MENU / 'Dossier des relevés.lnk', str(RACINE), '', 'Relevés et rapports')
    if EXE:
        raccourci(MENU / 'Désinstaller le suivi du temps.lnk', *lanceur('desinstaller'), 'Arrête le suivi et retire les raccourcis')
    lancer('icone', '--afficher' if EXE else '')
    message("Suivi du temps est installé.\n\n"
            "Son icône est près de l'horloge (clic gauche : temps du jour, clic droit : menu). "
            "Il redémarre tout seul à chaque ouverture de session.\n\n"
            "Rapports et règles : menu Démarrer > Suivi du temps."
            + (f'\n({len(arretes)} ancien(s) processus arrêté(s).)' if arretes and not EXE else ''))


def desinstaller() -> None:
    arreter_suivi()
    LNK_DEMARRAGE.unlink(missing_ok=True)
    shutil.rmtree(MENU, ignore_errors=True)
    if EXE:   # l'exe ne peut pas s'effacer lui-même pendant qu'il tourne : cmd le fait juste après
        subprocess.Popen(f'cmd /c ping -n 4 127.0.0.1 >nul & rmdir /s /q "{DOSSIER_EXE}"',
                         cwd=os.environ.get('TEMP', 'C:\\'), creationflags=DETACHE, close_fds=True)   # pas depuis le dossier à effacer
    message(f'Suivi arrêté et raccourcis retirés.\nLes relevés restent dans {RACINE}.')


def main(argv: list[str] | None = None) -> None:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument('--desinstaller', action='store_true')
    desinstaller() if a.parse_args(argv).desinstaller else installer()


if __name__ == '__main__':
    main()
