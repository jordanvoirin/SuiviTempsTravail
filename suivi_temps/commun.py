"""Classement partagé par l'enregistreur, l'icône et le rapport.

Fichiers (dans donnees/, mêmes formats que la version PowerShell, l'historique est repris tel quel) :
  AAAA-MM-JJ.csv          relevé toutes les 10 s : Horodatage;Duree_s;Processus;Titre;Inactif_s;Verrouille
  manuel.csv              discussions, réunions, pauses saisies à la main : Debut;Fin;Tache;Nature;Note
  en-cours.json           discussion démarrée, pas encore terminée
  projets.csv             périodes « je travaille sur » terminées : Debut;Fin;Projet
  projet-en-cours.json    période « je travaille sur » en cours
"""
from __future__ import annotations

import csv
import io
import json
import os
import shutil
import sys
import zlib
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

try:  # Le module "regex" accepte la syntaxe .NET des règles existantes (look-behind variable, (?<nom>…))
    import regex as re_regles
except ImportError:  # pragma: no cover
    import re as re_regles

EXE = bool(getattr(sys, 'frozen', False))   # version SuiviTemps.exe (PyInstaller)


def _racine() -> Path:
    if os.environ.get('SUIVI_TEMPS_RACINE'):
        return Path(os.environ['SUIVI_TEMPS_RACINE'])
    if EXE:   # exe partagé : données dans le profil de chaque utilisateur
        return Path(os.environ['APPDATA']) / 'SuiviTemps'
    return Path(__file__).resolve().parent.parent   # version source : à côté du code


RACINE = _racine()
# Verrous d'instance unique ; une instance de test (SUIVI_TEMPS_RACINE) a les siens
_SUFFIXE = ('-' + str(zlib.crc32(str(RACINE).lower().encode()))) if os.environ.get('SUIVI_TEMPS_RACINE') else ''
VERROU_ENREGISTREUR = 'Local\\SuiviTemps-Activite' + _SUFFIXE
VERROU_ICONE = 'Local\\SuiviTemps-Direct' + _SUFFIXE
SIGNAL_AFFICHER = 'Local\\SuiviTemps-Direct-Afficher' + _SUFFIXE
REGLES_DEFAUT = Path(__file__).resolve().parent / 'regles-defaut.csv'
DONNEES = RACINE / 'donnees'
RAPPORTS = RACINE / 'rapports'
FICHIER_REGLES = RACINE / 'regles.csv'
FICHIER_MANUEL = DONNEES / 'manuel.csv'
FICHIER_EN_COURS = DONNEES / 'en-cours.json'
FICHIER_PROJETS = DONNEES / 'projets.csv'
FICHIER_PROJET_EN_COURS = DONNEES / 'projet-en-cours.json'

FORMAT_DATE = '%Y-%m-%dT%H:%M:%S'
SEUIL_INACTIF = 900  # s sans clavier ni souris au-delà desquelles on est « absent »

# En réunion ou devant une vidéo on ne touche pas le clavier : pas de coupure pour inactivité
PROCESSUS_PASSIFS = {'ms-teams', 'teams', 'zoom', 'vlc', 'video.ui'}

# Catégories d'outils qui ne sont pas des projets
TACHES_OUTILS = {'Non classé', 'Mails', 'Navigateur web', 'Claude', 'PDF',
                 'Explorateur de fichiers', 'Réunions / Teams'}

# Pauses et toilettes : comptées dans le temps de travail, mais sur une ligne à part
NATURES_PAUSE = {'Pause', 'Toilettes'}
CATEGORIE_PAUSE = 'Pauses'
# Absences personnelles : effacent le relevé de la période sans compter de temps
NATURES_HORS_TRAVAIL = {'Personnel'}

SANS_PROJET = 'Sans projet identifié'


def get_projet(tache: str | None) -> str:
    """Le projet d'une tâche : les outils et le non classé sont regroupés sous « Sans projet identifié »."""
    if not tache or tache in TACHES_OUTILS or '(non classé)' in tache.lower():
        return SANS_PROJET
    return tache


def rang_categorie(projet: str) -> int:
    """Ordre d'affichage : projets (0), pauses (1), sans projet (2)."""
    if projet == SANS_PROJET:
        return 2
    if projet == CATEGORIE_PAUSE:
        return 1
    return 0


def trier_projets(durees: dict[str, float]) -> list[tuple[str, float]]:
    return sorted(durees.items(), key=lambda kv: (rang_categorie(kv[0]), -kv[1], kv[0]))


def format_duree(secondes: float) -> str:
    m = int(round(secondes / 60))
    return f'{m // 60}:{m % 60:02d}'


def lire_date(texte: str) -> datetime:
    return datetime.strptime(texte.strip(), FORMAT_DATE)


def ecrire_date(d: datetime) -> str:
    return d.strftime(FORMAT_DATE)


def lire_csv(chemin: Path, champs: list[str] | None = None) -> list[dict]:
    """Lit un CSV « ; » en UTF-8 (BOM ou non) ; renvoie [] si absent. Un fichier en cours
    d'écriture peut se terminer par une ligne incomplète : elle est ignorée plus loin."""
    try:
        texte = chemin.read_text(encoding='utf-8-sig')
    except FileNotFoundError:
        return []
    return list(csv.DictReader(io.StringIO(texte, newline=''), fieldnames=champs, delimiter=';'))


def ajouter_ligne_csv(chemin: Path, entete: list[str], valeurs: list) -> None:
    chemin.parent.mkdir(parents=True, exist_ok=True)
    nouveau = not chemin.exists()
    with open(chemin, 'a', encoding='utf-8-sig' if nouveau else 'utf-8', newline='') as f:
        w = csv.writer(f, delimiter=';', lineterminator='\r\n')
        if nouveau:
            w.writerow(entete)
        w.writerow(['' if v is None else str(v).replace('\r', ' ').replace('\n', ' ') for v in valeurs])


def _lire_json(chemin: Path) -> dict | None:
    try:
        return json.loads(chemin.read_text(encoding='utf-8-sig'))
    except (FileNotFoundError, ValueError):
        return None


def _ecrire_json(chemin: Path, contenu: dict) -> None:
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text(json.dumps(contenu, ensure_ascii=False, indent=4), encoding='utf-8-sig')


# ---------- Règles ----------
@dataclass
class Regle:
    tache: str
    motif: object
    champ: str = 'Tout'
    du: date = date.min
    au: date = date.max


class Classement:
    """Règles de regles.csv, relues automatiquement quand le fichier change."""

    def __init__(self, fichier: Path = FICHIER_REGLES):
        self.fichier = fichier
        self.regles: list[Regle] = []
        self.date_fichier: float | None = None
        self.erreurs: list[str] = []
        self._cache: dict[tuple, str] = {}

    def actualiser(self) -> bool:
        """Relit les règles si le fichier a changé. Renvoie True s'il a été relu."""
        if not self.fichier.exists() and REGLES_DEFAUT.exists():   # premier lancement : règles de base
            self.fichier.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(REGLES_DEFAUT, self.fichier)
        try:
            date_fichier = self.fichier.stat().st_mtime
        except FileNotFoundError:
            date_fichier = None
        if date_fichier == self.date_fichier and self.date_fichier is not None:
            return False
        self.regles, self.erreurs, self._cache = [], [], {}
        self.date_fichier = date_fichier
        if date_fichier is None:
            return True
        lignes = [l for l in self.fichier.read_text(encoding='utf-8-sig').splitlines()
                  if l.strip() and not l.lstrip().startswith('#')]
        for r in csv.DictReader(lignes, delimiter=';'):
            try:
                self.regles.append(Regle(
                    tache=(r.get('Tache') or '').strip(),
                    motif=re_regles.compile(r['Motif'], re_regles.IGNORECASE),
                    champ=(r.get('Champ') or 'Tout').strip() or 'Tout',
                    du=datetime.strptime(r['Du'].strip(), '%Y-%m-%d').date() if (r.get('Du') or '').strip() else date.min,
                    au=datetime.strptime(r['Au'].strip(), '%Y-%m-%d').date() if (r.get('Au') or '').strip() else date.max,
                ))
            except Exception as e:  # motif ou date invalide : la règle est ignorée
                self.erreurs.append(f"{r.get('Tache')} ; {r.get('Motif')} : {e}")
        return True

    def tache(self, processus: str, titre: str, jour: date) -> str:
        cle = (jour, processus, titre)
        if cle in self._cache:
            return self._cache[cle]
        resultat = 'Non classé'
        for r in self.regles:
            if not (r.du <= jour <= r.au):
                continue
            texte = titre if r.champ == 'Titre' else processus if r.champ == 'Processus' else f'{processus} {titre}'
            m = r.motif.search(texte or '')
            if m:
                resultat = r.tache
                for g in range(len(m.groups()), 0, -1):  # $12 avant $1
                    resultat = resultat.replace(f'${g}', m.group(g) or '')
                break
        self._cache[cle] = resultat
        return resultat


# ---------- Saisies manuelles (discussions, réunions, téléphone, pauses) ----------
@dataclass
class Saisie:
    debut: datetime
    fin: datetime
    tache: str
    nature: str = ''
    note: str = ''
    en_cours: bool = False


def lire_en_cours() -> Saisie | None:
    j = _lire_json(FICHIER_EN_COURS)
    if not j:
        return None
    try:
        return Saisie(lire_date(j['Debut']), datetime.now(), j.get('Tache') or '', j.get('Nature') or '',
                      j.get('Note') or '', en_cours=True)
    except (KeyError, ValueError):
        return None


def enregistrer_en_cours(debut: datetime, tache: str, nature: str, note: str = '') -> None:
    _ecrire_json(FICHIER_EN_COURS, {'Debut': ecrire_date(debut), 'Tache': tache, 'Nature': nature, 'Note': note})


def effacer_en_cours() -> None:
    FICHIER_EN_COURS.unlink(missing_ok=True)


def ajouter_saisie(debut: datetime, fin: datetime, tache: str, nature: str, note: str = '') -> None:
    if fin <= debut:
        return
    ajouter_ligne_csv(FICHIER_MANUEL, ['Debut', 'Fin', 'Tache', 'Nature', 'Note'],
                      [ecrire_date(debut), ecrire_date(fin), tache, nature, note])


def derniere_saisie() -> Saisie | None:
    """Dernière saisie enregistrée (la plus récemment ajoutée à manuel.csv)."""
    for m in reversed(lire_csv(FICHIER_MANUEL)):
        try:
            return Saisie(lire_date(m['Debut']), lire_date(m['Fin']), m.get('Tache') or '', m.get('Nature') or '', m.get('Note') or '')
        except (KeyError, ValueError, TypeError, AttributeError):
            continue
    return None


def retirer_derniere_saisie() -> Saisie | None:
    """Annule la dernière saisie (mauvais clic) : retire la dernière ligne de manuel.csv."""
    s = derniere_saisie()
    if not s:
        return None
    lignes = FICHIER_MANUEL.read_text(encoding='utf-8-sig').splitlines(keepends=True)
    debut = ecrire_date(s.debut)
    for i in range(len(lignes) - 1, 0, -1):
        if lignes[i].lstrip('"').startswith(debut):
            del lignes[i]
            break
    FICHIER_MANUEL.write_text(''.join(lignes), encoding='utf-8-sig', newline='')
    return s


def lire_saisies() -> list[Saisie]:
    """Saisies terminées + celle en cours (arrêtée à maintenant). Pause et toilettes → « Pauses »."""
    liste = []
    for m in lire_csv(FICHIER_MANUEL):
        try:
            nature = m.get('Nature') or ''
            tache = CATEGORIE_PAUSE if nature in NATURES_PAUSE else (m.get('Tache') or '')
            liste.append(Saisie(lire_date(m['Debut']), lire_date(m['Fin']), tache, nature, m.get('Note') or ''))
        except (KeyError, ValueError, TypeError, AttributeError):
            continue
    c = lire_en_cours()
    if c:
        liste.append(c)
    return liste


# ---------- Projet choisi à la main (« je travaille maintenant sur… ») ----------
@dataclass
class Periode:
    debut: datetime
    fin: datetime
    projet: str


def lire_projet_en_cours() -> Periode | None:
    j = _lire_json(FICHIER_PROJET_EN_COURS)
    if not j or not j.get('Projet'):
        return None
    try:
        return Periode(lire_date(j['Debut']), datetime.now() + timedelta(minutes=1), j['Projet'])
    except (KeyError, ValueError):
        return None


def changer_projet(projet: str, quand: datetime | None = None) -> None:
    """Change de projet maintenant ; un nom vide revient au classement automatique."""
    projet = (projet or '').strip()
    quand = quand or datetime.now().replace(microsecond=0)
    c = lire_projet_en_cours()
    if c and c.projet == projet:
        return
    if c and quand > c.debut:
        ajouter_ligne_csv(FICHIER_PROJETS, ['Debut', 'Fin', 'Projet'], [ecrire_date(c.debut), ecrire_date(quand), c.projet])
    if projet:
        _ecrire_json(FICHIER_PROJET_EN_COURS, {'Debut': ecrire_date(quand), 'Projet': projet})
    else:
        FICHIER_PROJET_EN_COURS.unlink(missing_ok=True)


def lire_periodes_projet() -> list[Periode]:
    liste = []
    for p in lire_csv(FICHIER_PROJETS):
        try:
            liste.append(Periode(lire_date(p['Debut']), lire_date(p['Fin']), p['Projet']))
        except (KeyError, ValueError, TypeError, AttributeError):
            continue
    c = lire_projet_en_cours()
    if c:
        liste.append(c)
    return liste


def projet_declare(instant: datetime, periodes: list[Periode]) -> str | None:
    for p in periodes:
        if p.debut < instant <= p.fin:
            return p.projet
    return None


# ---------- Lecture des relevés ----------
@dataclass
class Echantillon:
    instant: datetime
    duree: int
    processus: str
    titre: str
    tache: str           # catégorie d'origine (Mails, Mandat 124206, Non classé…) ou projet déclaré
    manuel: bool = False
    nature: str = ''
    projet: str = field(init=False)

    def __post_init__(self):
        self.projet = get_projet(self.tache)

    @property
    def jour(self) -> date:
        return self.instant.date()


def est_actif(ligne: dict, seuil_inactif: int = SEUIL_INACTIF) -> bool:
    passif = (ligne.get('Processus') or '').lower() in PROCESSUS_PASSIFS
    return ligne.get('Verrouille') == '0' and (passif or int(ligne.get('Inactif_s') or 0) < seuil_inactif)


def fichier_jour(jour: date) -> Path:
    return DONNEES / f'{jour:%Y-%m-%d}.csv'


def lire_echantillons(debut: date, fin: date, classement: Classement,
                      seuil_inactif: int = SEUIL_INACTIF) -> list[Echantillon]:
    """Échantillons actifs de la période, du plus ancien au plus récent.

    Priorités : une saisie manuelle remplace le relevé automatique pendant sa durée ;
    un projet déclaré dans l'icône remplace les règles ; sinon les règles de regles.csv."""
    classement.actualiser()
    manuels = [m for m in lire_saisies() if m.fin.date() >= debut and m.debut.date() <= fin]
    periodes = [p for p in lire_periodes_projet() if p.fin.date() >= debut and p.debut.date() <= fin]

    resultat: list[Echantillon] = []
    jour = debut
    while jour <= fin:
        du_jour = [m for m in manuels if m.debut.date() <= jour <= m.fin.date()]
        for e in lire_csv(fichier_jour(jour)):
            try:
                if not est_actif(e, seuil_inactif):
                    continue
                t = lire_date(e['Horodatage'])
                duree = int(e['Duree_s'])
            except (KeyError, ValueError, TypeError, AttributeError):
                continue  # ligne incomplète (fichier en cours d'écriture)
            if any(m.debut < t <= m.fin for m in du_jour):
                continue
            processus, titre = e.get('Processus') or '', e.get('Titre') or ''
            tache = (projet_declare(t, periodes) if periodes else None) or classement.tache(processus, titre, jour)
            resultat.append(Echantillon(t, duree, processus, titre, tache))
        jour += timedelta(days=1)

    # Les saisies manuelles, coupées à minuit si besoin
    for m in manuels:
        if m.nature in NATURES_HORS_TRAVAIL:
            continue
        d = m.debut
        while d < m.fin:
            minuit = datetime.combine(d.date() + timedelta(days=1), datetime.min.time())
            f = m.fin if m.fin < minuit else minuit - timedelta(seconds=1)
            if debut <= d.date() <= fin:
                nature = m.nature or 'Hors ordinateur'
                resultat.append(Echantillon(f, int((f - d).total_seconds()), '(saisie manuelle)',
                                            ' : '.join(x for x in (nature, m.note) if x), m.tache,
                                            manuel=True, nature=nature))
            d = minuit
    resultat.sort(key=lambda e: e.instant)
    return resultat


@dataclass
class Totaux:
    par_projet: dict[str, float]
    total: float
    hors_pc: float      # discussions, réunions, téléphone
    pauses: float


def totaux(echantillons: list[Echantillon]) -> Totaux:
    par_projet: dict[str, float] = {}
    hors_pc = pauses = 0.0
    for e in echantillons:
        par_projet[e.projet] = par_projet.get(e.projet, 0) + e.duree
        if e.projet == CATEGORIE_PAUSE:
            pauses += e.duree
        elif e.manuel:
            hors_pc += e.duree
    return Totaux(par_projet, sum(par_projet.values()), hors_pc, pauses)


def projets_proposes(classement: Classement, jours: int = 14) -> list[str]:
    """Projets proposés dans les listes : choisis récemment d'abord, puis les plus fréquents des 14 derniers jours."""
    classement.actualiser()
    poids: dict[str, int] = {}
    aujourd_hui = date.today()
    for i in range(jours):
        jour = aujourd_hui - timedelta(days=i)
        compte: dict[tuple, int] = {}
        for e in lire_csv(fichier_jour(jour)):
            cle = (e.get('Processus') or '', e.get('Titre') or '')
            compte[cle] = compte.get(cle, 0) + 1
        for (p, t), n in compte.items():
            tache = classement.tache(p, t, jour)
            poids[tache] = poids.get(tache, 0) + n
    choisis = [(p.debut, p.projet) for p in lire_periodes_projet()] + [(s.debut, s.tache) for s in lire_saisies()]
    recents = []
    for _, p in sorted(choisis, key=lambda x: x[0], reverse=True):
        if p not in recents:
            recents.append(p)
        if len(recents) >= 8:
            break
    autres = [t for t, _ in sorted(poids.items(), key=lambda kv: -kv[1])]
    exclus = NATURES_PAUSE | NATURES_HORS_TRAVAIL | {CATEGORIE_PAUSE}
    liste = []
    for p in recents + autres + ['Admin', 'Interne / divers']:
        if p and get_projet(p) != SANS_PROJET and p not in exclus and p not in liste:
            liste.append(p)
    return liste
