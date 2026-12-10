"""Point d'entrée unique (SuiviTemps.exe ou python -m suivi_temps) :

  SuiviTemps.exe                      icône (installe au premier lancement de l'exe)
  SuiviTemps.exe --afficher           icône + fenêtre du jour
  SuiviTemps.exe enregistreur         relevé de la fenêtre active (lancé par l'icône)
  SuiviTemps.exe rapport --periode Semaine
  SuiviTemps.exe installer | desinstaller
"""
import sys
import traceback


def lancer() -> None:
    args = sys.argv[1:]
    commande = args[0] if args and not args[0].startswith('-') else 'icone'
    reste = args[1:] if args and not args[0].startswith('-') else args
    if commande == 'enregistreur':
        from .enregistreur import main as m
    elif commande == 'rapport':
        from .rapport import main as m
    elif commande in ('installer', 'desinstaller'):
        from .installer import main as m
        reste = ['--desinstaller'] if commande == 'desinstaller' else []
    else:
        from .icone import main as m
    m(reste)


def main() -> None:
    try:
        lancer()
    except SystemExit:
        raise
    except Exception:
        # Sans console (exe) : l'erreur est écrite dans le journal et montrée à l'utilisateur
        texte = traceback.format_exc()
        try:
            from .commun import DONNEES
            DONNEES.mkdir(parents=True, exist_ok=True)
            with open(DONNEES / 'erreurs.log', 'a', encoding='utf-8') as f:
                f.write(texte + '\n')
            ou = f'\n\nDétail enregistré dans {DONNEES / "erreurs.log"}'
        except Exception:
            ou = ''
        import ctypes
        import os
        if not os.environ.get('SUIVI_TEMPS_RACINE'):
            ctypes.windll.user32.MessageBoxW(None, f'Suivi du temps a rencontré une erreur :\n\n{texte.strip().splitlines()[-1]}{ou}',
                                             'Suivi du temps', 0x10)
        sys.exit(1)


if __name__ == '__main__':
    main()
