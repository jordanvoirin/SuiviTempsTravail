"""Classement partagé par l'enregistreur, l'icône et le rapport.

Fichiers (dans donnees/, mêmes formats que la version PowerShell, l'historique est repris tel quel) :
  AAAA-MM-JJ.csv          relevé toutes les 10 s : Horodatage;Duree_s;Processus;Titre;Inactif_s;Verrouille
  manuel.csv              discussions, réunions, pauses saisies à la main : Debut;Fin;Tache;Nature;Note
  en-cours.json           discussion démarrée, pas encore terminée
  projets.csv             périodes « je travaille sur » terminées : Debut;Fin;Projet
  projet-en-cours.json    période « je travaille sur » en cours
  corrections.csv         plages réattribuées après coup à un autre projet : Debut;Fin;Projet
  pause-en-cours.json     suivi mis en pause (à la reprise, devient une saisie « Hors suivi » de manuel.csv)
Les relevés et projets.csv ne sont jamais réécrits ; manuel.csv et corrections.csv peuvent l'être
(modification ou suppression d'une ligne), au même format.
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
from datetime import date, datetime, time, timedelta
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
FICHIER_CORRECTIONS = DONNEES / 'corrections.csv'
FICHIER_PAUSE = DONNEES / 'pause-en-cours.json'
ENTETE_MANUEL = ['Debut', 'Fin', 'Tache', 'Nature', 'Note']
ENTETE_PERIODES = ['Debut', 'Fin', 'Projet']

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
# Absences personnelles et suivi en pause : effacent le relevé de la période sans compter de temps
HORS_SUIVI = 'Hors suivi'
NATURES_HORS_TRAVAIL = {'Personnel', HORS_SUIVI}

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


def _lire_lignes(chemin: Path) -> tuple[list[str], list[list[str]]]:
    """En-tête et lignes brutes d'un CSV « ; » (pour le réécrire sans rien perdre)."""
    try:
        texte = chemin.read_text(encoding='utf-8-sig')
    except FileNotFoundError:
        return [], []
    lignes = list(csv.reader(io.StringIO(texte, newline=''), delimiter=';'))
    return (lignes[0], lignes[1:]) if lignes else ([], [])


def _reecrire_csv(chemin: Path, entete: list[str], lignes: list[list[str]]) -> None:
    """Réécrit un CSV au même format qu'ajouter_ligne_csv (BOM, « ; », CRLF), via un fichier
    temporaire : un plantage en cours d'écriture ne peut pas corrompre le fichier."""
    tmp = chemin.with_name(chemin.name + '.tmp')
    with open(tmp, 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f, delimiter=';', lineterminator='\r\n')
        w.writerow(entete)
        w.writerows(lignes)
    for essai in range(10):   # le fichier peut être ouvert un instant par un autre processus
        try:
            os.replace(tmp, chemin)
            return
        except PermissionError:
            if essai == 9:
                raise
            import time as horloge
            horloge.sleep(0.1)


def _nettoyer(v) -> str:
    return '' if v is None else str(v).replace('\r', ' ').replace('\n', ' ')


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
    ajouter_ligne_csv(FICHIER_MANUEL, ENTETE_MANUEL, [ecrire_date(debut), ecrire_date(fin), tache, nature, note])


def lire_saisies_fichier() -> list[tuple[int, Saisie]]:
    """Saisies terminées de manuel.csv avec leur position (pour les modifier), valeurs telles qu'enregistrées."""
    entete, lignes = _lire_lignes(FICHIER_MANUEL)
    liste = []
    for i, l in enumerate(lignes):
        m = dict(zip(entete, l))
        try:
            liste.append((i, Saisie(lire_date(m['Debut']), lire_date(m['Fin']), m.get('Tache') or '',
                                    m.get('Nature') or '', m.get('Note') or '')))
        except (KeyError, ValueError, TypeError, AttributeError):
            continue   # ligne illisible : gardée telle quelle dans le fichier
    return liste


def modifier_saisie(index: int, debut: datetime, fin: datetime, tache: str, nature: str, note: str = '') -> bool:
    """Remplace la saisie n° index (position donnée par lire_saisies_fichier)."""
    entete, lignes = _lire_lignes(FICHIER_MANUEL)
    if fin <= debut or not 0 <= index < len(lignes):
        return False
    lignes[index] = [_nettoyer(v) for v in (ecrire_date(debut), ecrire_date(fin), tache, nature, note)]
    _reecrire_csv(FICHIER_MANUEL, entete or ENTETE_MANUEL, lignes)
    return True


def supprimer_saisie(index: int) -> bool:
    entete, lignes = _lire_lignes(FICHIER_MANUEL)
    if not 0 <= index < len(lignes):
        return False
    del lignes[index]
    _reecrire_csv(FICHIER_MANUEL, entete, lignes)
    return True


def derniere_saisie() -> Saisie | None:
    """Dernière saisie enregistrée (la plus récemment ajoutée à manuel.csv)."""
    liste = lire_saisies_fichier()
    return liste[-1][1] if liste else None


def retirer_derniere_saisie() -> Saisie | None:
    """Annule la dernière saisie (mauvais clic) : retire la dernière ligne de manuel.csv."""
    liste = lire_saisies_fichier()
    if not liste:
        return None
    i, s = liste[-1]
    supprimer_saisie(i)
    return s


def lire_saisies() -> list[Saisie]:
    """Saisies terminées + discussion et pause du suivi en cours (arrêtées à maintenant).
    Pause et toilettes → « Pauses »."""
    liste = []
    for _, s in lire_saisies_fichier():
        if s.nature in NATURES_PAUSE:
            s.tache = CATEGORIE_PAUSE
        liste.append(s)
    c = lire_en_cours()
    if c:
        liste.append(c)
    p = lire_pause_en_cours()
    if p:
        maintenant = datetime.now().replace(microsecond=0)
        liste.append(Saisie(p, min(maintenant, fin_du_jour(p)), HORS_SUIVI, HORS_SUIVI, en_cours=True))
    return liste


# ---------- Pause du suivi (rien n'est compté) ----------
def fin_du_jour(d: datetime) -> datetime:
    return datetime.combine(d.date(), time(23, 59, 59))


def lire_pause_en_cours() -> datetime | None:
    j = _lire_json(FICHIER_PAUSE)
    try:
        return lire_date(j['Debut']) if j else None
    except (KeyError, ValueError, TypeError):
        return None


def mettre_en_pause(quand: datetime | None = None) -> Saisie | None:
    """Met le suivi en pause. Une discussion en cours est terminée à l'heure de la pause : elle est renvoyée."""
    if lire_pause_en_cours():
        return None
    quand = quand or datetime.now().replace(microsecond=0)
    enc = lire_en_cours()
    if enc:
        ajouter_saisie(enc.debut, quand, enc.tache, enc.nature, enc.note)
        effacer_en_cours()
    _ecrire_json(FICHIER_PAUSE, {'Debut': ecrire_date(quand)})
    return enc


def reprendre_suivi(quand: datetime | None = None) -> tuple[datetime, datetime] | None:
    """Reprend le suivi : la pause devient une saisie « Hors suivi » (modifiable après coup)."""
    debut = lire_pause_en_cours()
    if not debut:
        return None
    fin = quand or datetime.now().replace(microsecond=0)
    ajouter_saisie(debut, fin, HORS_SUIVI, HORS_SUIVI)
    FICHIER_PAUSE.unlink(missing_ok=True)
    return debut, fin


NOTE_TRANCHE_SUPPRIMEE = 'Tranche supprimée'


def supprimer_tranche(debut: datetime, fin: datetime) -> bool:
    """Le temps sur l'ordinateur dans la tranche n'est plus compté : saisie « Hors suivi »
    (visible et supprimable dans les saisies pour rétablir le temps)."""
    if fin <= debut:
        return False
    ajouter_saisie(debut, fin, HORS_SUIVI, HORS_SUIVI, NOTE_TRANCHE_SUPPRIMEE)
    return True


def clore_pause_veille(maintenant: datetime | None = None) -> tuple[datetime, datetime] | None:
    """Une pause ne déborde pas sur le jour suivant : close à 23:59:59 du jour où elle a commencé."""
    debut = lire_pause_en_cours()
    maintenant = maintenant or datetime.now()
    if debut and debut.date() < maintenant.date():
        return reprendre_suivi(fin_du_jour(debut))
    return None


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


# ---------- Corrections : plage réattribuée après coup à un autre projet ----------
def ajouter_correction(debut: datetime, fin: datetime, projet: str) -> bool:
    projet = (projet or '').strip()
    if fin <= debut or not projet:
        return False
    ajouter_ligne_csv(FICHIER_CORRECTIONS, ENTETE_PERIODES, [ecrire_date(debut), ecrire_date(fin), projet])
    return True


def lire_corrections() -> list[tuple[int, Periode]]:
    """Corrections avec leur position dans le fichier (dans l'ordre d'ajout)."""
    entete, lignes = _lire_lignes(FICHIER_CORRECTIONS)
    liste = []
    for i, l in enumerate(lignes):
        p = dict(zip(entete, l))
        try:
            if p['Projet']:
                liste.append((i, Periode(lire_date(p['Debut']), lire_date(p['Fin']), p['Projet'])))
        except (KeyError, ValueError, TypeError, AttributeError):
            continue
    return liste


def supprimer_correction(index: int) -> bool:
    entete, lignes = _lire_lignes(FICHIER_CORRECTIONS)
    if not 0 <= index < len(lignes):
        return False
    del lignes[index]
    _reecrire_csv(FICHIER_CORRECTIONS, entete, lignes)
    return True


def projet_corrige(instant: datetime, corrections: list[Periode]) -> str | None:
    """La correction la plus récente (dernière du fichier) qui couvre l'instant."""
    for p in reversed(corrections):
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

    Priorités : une saisie manuelle (discussion, pause, personnel, suivi en pause) remplace le relevé
    automatique pendant sa durée ; puis une correction (corrections.csv, la plus récente gagne) ;
    puis le projet déclaré dans l'icône ; sinon les règles de regles.csv."""
    classement.actualiser()
    manuels = [m for m in lire_saisies() if m.fin.date() >= debut and m.debut.date() <= fin]
    periodes = [p for p in lire_periodes_projet() if p.fin.date() >= debut and p.debut.date() <= fin]
    corrections = [p for _, p in lire_corrections() if p.fin.date() >= debut and p.debut.date() <= fin]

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
            tache = ((projet_corrige(t, corrections) if corrections else None)
                     or (projet_declare(t, periodes) if periodes else None)
                     or classement.tache(processus, titre, jour))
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
class Plage:
    debut: datetime
    fin: datetime
    projet: str
    duree: float          # temps actif dans la plage (s)
    manuel: bool = False
    nature: str = ''


def plages_du_jour(jour: date, classement: Classement, seuil_inactif: int = SEUIL_INACTIF) -> list[Plage]:
    """Déroulé de la journée : échantillons consécutifs du même projet regroupés en plages
    (une interruption de plus de seuil_inactif coupe la plage). Une saisie manuelle = une plage."""
    plages: list[Plage] = []
    courante: Plage | None = None
    for e in lire_echantillons(jour, jour, classement, seuil_inactif):
        debut = e.instant - timedelta(seconds=e.duree)
        if e.manuel:
            plages.append(Plage(debut, e.instant, e.projet, e.duree, True, e.nature))
            courante = None
            continue
        if courante and courante.projet == e.projet and (debut - courante.fin).total_seconds() < seuil_inactif:
            courante.fin = e.instant
            courante.duree += e.duree
        else:
            courante = Plage(debut, e.instant, e.projet, e.duree)
            plages.append(courante)
    plages.sort(key=lambda p: p.debut)
    return plages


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


def repartir_pauses(echantillons: list[Echantillon]) -> dict[date, dict[str, float]]:
    """Pauses et toilettes de chaque jour réparties sur les activités du même jour, au prorata de leur durée.

    Renvoie {jour: {projet: part de pause en s}}. Le temps sans projet identifié reçoit aussi sa part.
    Un jour qui n'a que des pauses n'a rien sur quoi les répartir : elles restent sous « Pauses »."""
    durees: dict[date, dict[str, float]] = {}
    for e in echantillons:
        d = durees.setdefault(e.jour, {})
        d[e.projet] = d.get(e.projet, 0) + e.duree
    parts: dict[date, dict[str, float]] = {}
    for jour, d in durees.items():
        pause = d.pop(CATEGORIE_PAUSE, 0)
        base = sum(d.values())
        if pause and base:
            parts[jour] = {p: pause * s / base for p, s in d.items()}
        elif pause:
            parts[jour] = {CATEGORIE_PAUSE: pause}
        else:
            parts[jour] = {}
    return parts


def heures_dixiemes(durees: dict[str, float]) -> dict[str, float]:
    """Durées (s) en heures arrondies au dixième (5.4), de sorte que leur somme soit le total arrondi :
    les dixièmes restants vont aux activités les plus proches du dixième supérieur."""
    dixiemes = {p: s / 360 for p, s in durees.items()}
    resultat = {p: int(x) for p, x in dixiemes.items()}
    reste = int(sum(dixiemes.values()) + 0.5) - sum(resultat.values())
    for p in sorted(dixiemes, key=lambda p: (resultat[p] - dixiemes[p], p))[:reste]:
        resultat[p] += 1
    return {p: n / 10 for p, n in resultat.items()}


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
    exclus = NATURES_PAUSE | NATURES_HORS_TRAVAIL | {CATEGORIE_PAUSE}
    choisis = ([(p.debut, p.projet) for p in lire_periodes_projet()] + [(s.debut, s.tache) for s in lire_saisies()]
               + [(p.debut, p.projet) for _, p in lire_corrections()])
    recents = []
    for _, p in sorted(choisis, key=lambda x: x[0], reverse=True):
        if p not in recents and p not in exclus:
            recents.append(p)
        if len(recents) >= 8:
            break
    autres = [t for t, _ in sorted(poids.items(), key=lambda kv: -kv[1])]
    liste = []
    for p in recents + autres + ['Admin', 'Interne / divers']:
        if p and get_projet(p) != SANS_PROJET and p not in exclus and p not in liste:
            liste.append(p)
    return liste
