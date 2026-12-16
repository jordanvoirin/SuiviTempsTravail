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


# ---------- Corrections (issue 1, volet 1) ----------
def _journee_mandat_a(c):
    """Relevé 13:00-17:00 toutes les 10 min, projet déclaré « Mandat A » toute la journée."""
    j = date(2026, 12, 9)
    lignes = [(f'2026-12-09T{h:02d}:{m:02d}:00', 600, 'EXCEL', 'calcul', 0, 0)
              for h in range(13, 17) for m in range(0, 60, 10)]
    releve(c, j, lignes)
    c.ajouter_ligne_csv(c.FICHIER_PROJETS, ['Debut', 'Fin', 'Projet'], ['2026-12-09T08:00:00', '2026-12-09T18:00:00', 'Mandat A'])
    return j


def test_correction_appliquee_et_supprimee(c):
    j = _journee_mandat_a(c)
    avant_releve = c.fichier_jour(j).read_bytes()
    avant_projets = c.FICHIER_PROJETS.read_bytes()
    assert c.totaux(c.lire_echantillons(j, j, c.Classement())).par_projet == {'Mandat A': 24 * 600}
    assert c.ajouter_correction(datetime(2026, 12, 9, 13, 30), datetime(2026, 12, 9, 17), 'Mandat B')
    assert not c.ajouter_correction(datetime(2026, 12, 9, 15), datetime(2026, 12, 9, 14), 'X')   # fin avant début
    assert not c.ajouter_correction(datetime(2026, 12, 9, 13), datetime(2026, 12, 9, 14), ' ')
    t = c.totaux(c.lire_echantillons(j, j, c.Classement()))
    # 13:00 à 13:30 inclus (4 échantillons) restent sur A, 13:40 à 16:50 vont à B
    assert t.par_projet == {'Mandat A': 4 * 600, 'Mandat B': 20 * 600}
    assert c.fichier_jour(j).read_bytes() == avant_releve and c.FICHIER_PROJETS.read_bytes() == avant_projets
    assert not c.FICHIER_PROJET_EN_COURS.exists()
    (i, p), = c.lire_corrections()
    assert p.projet == 'Mandat B'
    assert c.supprimer_correction(i)
    assert c.totaux(c.lire_echantillons(j, j, c.Classement())).par_projet == {'Mandat A': 24 * 600}
    assert c.FICHIER_CORRECTIONS.read_bytes().startswith(b'\xef\xbb\xbfDebut;Fin;Projet\r\n')


def test_correction_priorites_et_chevauchement(c):
    j = _journee_mandat_a(c)
    c.ajouter_correction(datetime(2026, 12, 9, 13), datetime(2026, 12, 9, 17), 'Mandat B')
    c.ajouter_correction(datetime(2026, 12, 9, 14), datetime(2026, 12, 9, 15), 'Mandat C')   # plus récente : gagne
    c.ajouter_saisie(datetime(2026, 12, 9, 16), datetime(2026, 12, 9, 16, 30), 'Mandat D', 'Discussion')
    t = c.totaux(c.lire_echantillons(j, j, c.Classement()))
    # A : l'échantillon de 13:00 (fin de 12:50-13:00, avant la correction) ;
    # B : 13:10-14:00 (6) + 15:10-16:00 (6) + 16:40-16:50 (2) ; C : 14:10-15:00 (6) ; D : la discussion
    assert t.par_projet == {'Mandat A': 600, 'Mandat B': 14 * 600, 'Mandat C': 6 * 600, 'Mandat D': 1800}
    assert 'Mandat C' in c.projets_proposes(c.Classement())[:3]


def test_plages_du_jour(c):
    j = _journee_mandat_a(c)
    c.ajouter_correction(datetime(2026, 12, 9, 14), datetime(2026, 12, 9, 15), 'Mandat C')
    c.ajouter_saisie(datetime(2026, 12, 9, 16), datetime(2026, 12, 9, 16, 30), 'Mandat D', 'Discussion')
    p = [(x.debut.strftime('%H:%M'), x.fin.strftime('%H:%M'), x.projet, x.duree, x.manuel)
         for x in c.plages_du_jour(j, c.Classement())]
    assert p == [('12:50', '14:00', 'Mandat A', 4200, False),
                 ('14:00', '15:00', 'Mandat C', 3600, False),
                 ('15:00', '16:00', 'Mandat A', 3600, False),
                 ('16:00', '16:30', 'Mandat D', 1800, True),
                 ('16:30', '16:50', 'Mandat A', 1200, False)]


# ---------- Saisies modifiables (volet 2) ----------
def test_modifier_supprimer_saisie(c):
    c.ajouter_saisie(datetime(2026, 12, 9, 9), datetime(2026, 12, 9, 9, 10), '112110', 'Discussion', 'a')
    c.ajouter_saisie(datetime(2026, 12, 9, 10), datetime(2026, 12, 9, 10, 15), 'X', 'Réunion', 'note; avec "guillemets"')
    c.ajouter_saisie(datetime(2026, 12, 9, 11), datetime(2026, 12, 9, 11, 5), 'Mandat 112110', 'Discussion')
    reference = c.FICHIER_MANUEL.read_bytes()
    assert reference.startswith(b'\xef\xbb\xbfDebut;Fin;Tache;Nature;Note\r\n')
    # Réécrire sans rien changer donne exactement le même fichier (guillemets, BOM, CRLF)
    (i, s) = c.lire_saisies_fichier()[1]
    assert c.modifier_saisie(i, s.debut, s.fin, s.tache, s.nature, s.note)
    assert c.FICHIER_MANUEL.read_bytes() == reference
    # Renommer « 112110 » en « Mandat 112110 » fusionne les deux dans les totaux
    i0, s0 = c.lire_saisies_fichier()[0]
    assert c.modifier_saisie(i0, s0.debut, s0.fin + timedelta(minutes=5), 'Mandat 112110', s0.nature, s0.note)
    j = date(2026, 12, 9)
    assert c.totaux(c.lire_echantillons(j, j, c.Classement())).par_projet == {'Mandat 112110': 900 + 300, 'X': 900}
    assert not c.modifier_saisie(i0, s0.fin, s0.debut, 'Y', 'Discussion')   # fin avant début : refusé
    # Supprimer celle du milieu
    assert c.supprimer_saisie(1)
    assert [(s.tache, s.note) for _, s in c.lire_saisies_fichier()] == [('Mandat 112110', 'a'), ('Mandat 112110', '')]
    assert not c.supprimer_saisie(5)
    assert c.FICHIER_MANUEL.read_bytes().endswith(b'\r\n')


def test_ligne_illisible_conservee(c):
    c.ajouter_saisie(datetime(2026, 12, 9, 9), datetime(2026, 12, 9, 9, 10), 'A', 'Discussion')
    with open(c.FICHIER_MANUEL, 'a', encoding='utf-8', newline='') as f:
        f.write('pas une date;x;B;Discussion;\r\n')
    c.ajouter_saisie(datetime(2026, 12, 9, 10), datetime(2026, 12, 9, 10, 10), 'C', 'Discussion')
    assert [i for i, _ in c.lire_saisies_fichier()] == [0, 2]
    c.retirer_derniere_saisie()
    assert 'pas une date' in c.FICHIER_MANUEL.read_text(encoding='utf-8-sig')
    assert [s.tache for s in c.lire_saisies()] == ['A']


# ---------- Pause du suivi (volet 3) ----------
def test_pause_masque_releve(c):
    j = date.today()
    maintenant = datetime.now().replace(microsecond=0)
    debut = maintenant - timedelta(minutes=30)
    if debut.date() != j:
        pytest.skip('juste après minuit')
    lignes = [(c.ecrire_date(debut + timedelta(minutes=m)), 60, 'EXCEL', 'Calcul_120455.xlsx', 0, 0) for m in range(1, 30)]
    releve(c, j, lignes)
    c.enregistrer_en_cours(debut, 'Mandat D', 'Discussion')
    assert c.mettre_en_pause(debut + timedelta(minutes=10)).tache == 'Mandat D'   # discussion terminée à la pause
    assert c.lire_en_cours() is None and c.lire_pause_en_cours() == debut + timedelta(minutes=10)
    assert c.mettre_en_pause() is None   # déjà en pause
    t = c.totaux(c.lire_echantillons(j, j, c.Classement()))
    assert t.par_projet == {'Mandat D': 600}                  # pause en cours : le relevé est masqué
    assert c.reprendre_suivi(debut + timedelta(minutes=20)) == (debut + timedelta(minutes=10), debut + timedelta(minutes=20))
    assert c.lire_pause_en_cours() is None and c.reprendre_suivi() is None
    t = c.totaux(c.lire_echantillons(j, j, c.Classement()))
    assert t.par_projet == {'Mandat D': 600, 'Mandat 120455': 9 * 60}   # 20 à 29 min après le début
    assert t.pauses == 0 and c.HORS_SUIVI not in t.par_projet and c.SANS_PROJET not in t.par_projet
    (_, s), = [x for x in c.lire_saisies_fichier() if x[1].nature == c.HORS_SUIVI]
    assert s.tache == c.HORS_SUIVI
    assert c.HORS_SUIVI not in c.projets_proposes(c.Classement())


def test_pause_close_a_minuit(c):
    c._ecrire_json(c.FICHIER_PAUSE, {'Debut': '2026-12-09T17:00:00'})
    assert c.clore_pause_veille(datetime(2026, 12, 9, 23)) is None   # même jour : rien
    assert c.clore_pause_veille(datetime(2026, 12, 10, 8)) == (datetime(2026, 12, 9, 17), datetime(2026, 12, 9, 23, 59, 59))
    assert c.lire_pause_en_cours() is None
    (_, s), = c.lire_saisies_fichier()
    assert (s.nature, s.fin) == (c.HORS_SUIVI, datetime(2026, 12, 9, 23, 59, 59))


# ---------- Supprimer une tranche (issue 3) ----------
def test_supprimer_tranche(c):
    j = _journee_mandat_a(c)
    avant = c.fichier_jour(j).read_bytes()
    c.ajouter_saisie(datetime(2026, 12, 9, 14, 20), datetime(2026, 12, 9, 14, 30), 'Mandat D', 'Discussion')
    assert not c.supprimer_tranche(datetime(2026, 12, 9, 15), datetime(2026, 12, 9, 14))
    assert c.supprimer_tranche(datetime(2026, 12, 9, 14), datetime(2026, 12, 9, 15))
    t = c.totaux(c.lire_echantillons(j, j, c.Classement()))
    # 14:10 à 15:00 retirés (6 échantillons), la discussion dans la tranche reste comptée
    assert t.par_projet == {'Mandat A': 18 * 600, 'Mandat D': 600}
    assert c.fichier_jour(j).read_bytes() == avant
    (i, s), = [x for x in c.lire_saisies_fichier() if x[1].nature == c.HORS_SUIVI]
    assert s.note == c.NOTE_TRANCHE_SUPPRIMEE
    c.supprimer_saisie(i)
    assert c.totaux(c.lire_echantillons(j, j, c.Classement())).par_projet == {'Mandat A': 23 * 600, 'Mandat D': 600}


# ---------- Pauses réparties sur les activités ----------
def _deux_jours_avec_pauses(c):
    j1, j2 = datetime(2026, 12, 9), datetime(2026, 12, 10)
    def saisie(j, h, minutes, projet, nature='Discussion'):
        c.ajouter_saisie(j.replace(hour=h), j.replace(hour=h) + timedelta(minutes=minutes), projet, nature)
    saisie(j1, 8, 45, 'A')
    saisie(j1, 9, 15, 'B')
    saisie(j1, 10, 15, c.CATEGORIE_PAUSE, 'Pause')
    saisie(j1, 11, 5, c.CATEGORIE_PAUSE, 'Toilettes')
    saisie(j1, 13, 30, 'Personnel', 'Personnel')   # non compté, ne reçoit rien
    saisie(j2, 8, 50, 'B')
    saisie(j2, 9, 10, c.CATEGORIE_PAUSE, 'Pause')
    return j1.date(), j2.date()


def test_repartir_pauses(c):
    j1, j2 = _deux_jours_avec_pauses(c)
    ech = c.lire_echantillons(j1, j2, c.Classement())
    # Jour 1 : 20 min sur A (3/4) et B (1/4) ; jour 2 : 10 min, tout sur B
    assert c.repartir_pauses(ech) == {j1: {'A': 900, 'B': 300}, j2: {'B': 600}}
    assert c.repartir_pauses([]) == {}
    seules = [e for e in ech if e.jour == j2 and e.projet == c.CATEGORIE_PAUSE]
    assert c.repartir_pauses(seules) == {j2: {c.CATEGORIE_PAUSE: 600}}


def test_rapport_pauses_reparties(c):
    import csv
    import suivi_temps.rapport as rapport
    rapport = importlib.reload(rapport)
    j1, j2 = _deux_jours_avec_pauses(c)
    html = rapport.generer(j1, j2).read_text(encoding='utf-8-sig')
    assert 'Pauses réparties sur les activités' in html and 'Par jour, pauses comprises' in html
    with open(c.RAPPORTS / f'recap_{j1}_{j2}.csv', encoding='utf-8-sig', newline='') as f:
        lignes = [tuple(r.values()) for r in csv.DictReader(f, delimiter=';')]
    assert sorted(lignes) == sorted([
        (str(j1), 'A', '0,75', '1,00', '1,0'), (str(j1), 'B', '0,25', '0,33', '0,3'), (str(j1), 'Pauses', '0,33', '0,00', '0,0'),
        (str(j2), 'B', '0,83', '1,00', '1,0'), (str(j2), 'Pauses', '0,17', '0,00', '0,0')])
    assert 'Heures à saisir' in html


def test_heures_dixiemes(c):
    assert c.heures_dixiemes({'A': 5.4 * 3600}) == {'A': 5.4}
    # 3 × 1.25 h = 3.75 h : arrondis séparément 1.3 + 1.3 + 1.3 = 3.9 ; ici la somme reste 3.8
    h = c.heures_dixiemes({'A': 4500, 'B': 4500, 'C': 4500})
    assert h == {'A': 1.3, 'B': 1.3, 'C': 1.2} and round(sum(h.values()), 1) == 3.8
    assert c.heures_dixiemes({}) == {}
