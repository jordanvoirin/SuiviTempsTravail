"""Tests du classement. Chaque test travaille dans un dossier temporaire (SUIVI_TEMPS_RACINE)."""
import importlib
import os
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

REGLES = """# commentaire
Tache;Motif;Champ;Du;Au
Admin;^FileMaker Pro$;Processus;;
ABR Belfaux;Belfaux;Titre;;
Mandat $1;(?<!\\d|\\d[.'])(1\\d{5})(?!\\d|[.']\\d);Titre;;
Mandat 124206;^EaseWall$;Processus;2026-12-01;2026-12-31
Mails;^(olk|OUTLOOK)$;Processus;;
"""

ENTETE = 'Horodatage;Duree_s;Processus;Titre;Inactif_s;Verrouille\r\n'


@pytest.fixture
def c(tmp_path, monkeypatch):
    monkeypatch.setenv('SUIVI_TEMPS_RACINE', str(tmp_path))
    import suivi_temps.commun as commun
    commun = importlib.reload(commun)
    (tmp_path / 'regles.csv').write_text(REGLES, encoding='utf-8-sig')
    (tmp_path / 'donnees').mkdir()
    return commun


def releve(c, jour, lignes):
    texte = ENTETE + ''.join(f'{h};{d};"{p}";"{t}";{i};{v}\r\n' for h, d, p, t, i, v in lignes)
    c.fichier_jour(jour).write_text(texte, encoding='utf-8-sig')


def test_regles(c):
    cl = c.Classement()
    cl.actualiser()
    j = date(2026, 12, 9)
    assert cl.tache('EXCEL', 'Calcul_120455.xlsx - Excel', j) == 'Mandat 120455'
    assert cl.tache('EXCEL', 'Version 1.123456', j) == 'Non classé'      # numéro de version, pas un mandat
    assert cl.tache('EXCEL', 'Plan 1234567', j) == 'Non classé'          # 7 chiffres
    assert cl.tache('FileMaker Pro', 'Mandat 120455', j) == 'Admin'      # première règle gagne
    assert cl.tache('EaseWall', '', j) == 'Mandat 124206'
    assert cl.tache('EaseWall', '', date(2027, 1, 5)) == 'Non classé'    # hors période Du/Au
    assert cl.tache('olk', 'Boîte de réception', j) == 'Mails'
    assert cl.tache('explorer', 'BELFAUX', j) == 'ABR Belfaux'           # insensible à la casse


def test_projet_et_ordre(c):
    assert c.get_projet('Mails') == c.SANS_PROJET
    assert c.get_projet('QGIS (non classé)') == c.SANS_PROJET
    assert c.get_projet('Mandat 120455') == 'Mandat 120455'
    ordre = [p for p, _ in c.trier_projets({c.SANS_PROJET: 900, c.CATEGORIE_PAUSE: 50, 'A': 10, 'B': 20})]
    assert ordre == ['B', 'A', c.CATEGORIE_PAUSE, c.SANS_PROJET]
    assert c.format_duree(3540) == '0:59' and c.format_duree(3600 * 2 + 1800) == '2:30'


def test_priorites(c):
    j = date(2026, 12, 9)
    releve(c, j, [
        ('2026-12-09T09:00:10', 10, 'EXCEL', 'Calcul_120455.xlsx', 0, 0),
        ('2026-12-09T09:00:20', 10, 'EXCEL', 'Calcul_120455.xlsx', 0, 0),
        ('2026-12-09T09:00:30', 10, 'EXCEL', 'Calcul_120455.xlsx', 1000, 0),   # absent
        ('2026-12-09T09:00:40', 10, 'ms-teams', 'Réunion', 1000, 0),           # passif : compte quand même
        ('2026-12-09T09:00:50', 10, 'LockApp', '', 0, 1),                      # verrouillé
        ('2026-12-09T10:00:10', 10, 'olk', 'Mail', 0, 0),                      # couvert par la discussion
        ('2026-12-09T11:00:10', 10, 'olk', 'Mail', 0, 0),                      # couvert par le projet déclaré
    ])
    c.ajouter_saisie(datetime(2026, 12, 9, 10), datetime(2026, 12, 9, 10, 15), 'ABR Belfaux', 'Discussion', 'note; avec "guillemets"')
    c.ajouter_saisie(datetime(2026, 12, 9, 10, 20), datetime(2026, 12, 9, 10, 25), 'x', 'Toilettes')
    c.ajouter_saisie(datetime(2026, 12, 9, 10, 30), datetime(2026, 12, 9, 10, 40), 'Personnel', 'Personnel')
    c.ajouter_ligne_csv(c.FICHIER_PROJETS, ['Debut', 'Fin', 'Projet'], ['2026-12-09T11:00:00', '2026-12-09T12:00:00', 'Mandat 999999'])
    ech = c.lire_echantillons(j, j, c.Classement())
    t = c.totaux(ech)
    assert t.par_projet == {'Mandat 120455': 20, c.SANS_PROJET: 10, 'ABR Belfaux': 900,
                            c.CATEGORIE_PAUSE: 300, 'Mandat 999999': 10}
    assert t.hors_pc == 900 and t.pauses == 300
    assert [s.note for s in c.lire_saisies() if s.tache == 'ABR Belfaux'] == ['note; avec "guillemets"']


def test_saisie_coupee_a_minuit(c):
    c.ajouter_saisie(datetime(2026, 12, 9, 23, 50), datetime(2026, 12, 10, 0, 10), 'P', 'Discussion')
    ech = c.lire_echantillons(date(2026, 12, 9), date(2026, 12, 10), c.Classement())
    assert [(e.jour, e.duree) for e in ech] == [(date(2026, 12, 9), 599), (date(2026, 12, 10), 600)]


def test_changer_projet(c):
    debut = datetime.now().replace(microsecond=0) - timedelta(minutes=30)
    c.changer_projet('A', debut)
    c.changer_projet('A', debut + timedelta(minutes=5))   # même projet : rien ne change
    c.changer_projet('B', debut + timedelta(minutes=10))
    assert c.lire_projet_en_cours().projet == 'B'
    c.changer_projet('', debut + timedelta(minutes=20))
    assert c.lire_projet_en_cours() is None
    assert [(p.projet, int((p.fin - p.debut).total_seconds())) for p in c.lire_periodes_projet()] == [('A', 600), ('B', 600)]


def test_discussion_en_cours(c):
    c.enregistrer_en_cours(datetime.now().replace(microsecond=0) - timedelta(minutes=5), 'ABR Belfaux', 'Réunion')
    s = c.lire_en_cours()
    assert s.tache == 'ABR Belfaux' and s.en_cours
    c.effacer_en_cours()
    assert c.lire_en_cours() is None


def test_annuler_derniere_saisie(c):
    c.ajouter_saisie(datetime(2026, 12, 9, 10), datetime(2026, 12, 9, 10, 15), 'A', 'Discussion')
    c.ajouter_saisie(datetime(2026, 12, 9, 11), datetime(2026, 12, 9, 11, 5), 'B', 'Toilettes', 'note; "x"')
    assert c.retirer_derniere_saisie().nature == 'Toilettes'
    assert [s.tache for s in c.lire_saisies()] == ['A']
    assert c.retirer_derniere_saisie().tache == 'A'
    assert c.retirer_derniere_saisie() is None and c.lire_saisies() == []


def test_ligne_incomplete_ignoree(c):
    j = date(2026, 12, 9)
    releve(c, j, [('2026-12-09T09:00:10', 10, 'EXCEL', 'a', 0, 0)])
    with open(c.fichier_jour(j), 'a', encoding='utf-8') as f:
        f.write('2026-12-09T09:00:20;10;"EXC')   # l'enregistreur est en train d'écrire
    assert len(c.lire_echantillons(j, j, c.Classement())) == 1


def test_projets_proposes(c):
    j = date.today()
    releve(c, j, [(f'{j}T09:00:10', 10, 'EXCEL', 'Calcul_120455.xlsx', 0, 0),
                  (f'{j}T09:00:20', 10, 'olk', 'Mail', 0, 0)])
    c.ajouter_saisie(datetime.now() - timedelta(minutes=9), datetime.now() - timedelta(minutes=5), 'x', 'Pause')
    p = c.projets_proposes(c.Classement())
    assert p[0] == 'Mandat 120455' and 'Mails' not in p and 'Pauses' not in p and 'Admin' in p
