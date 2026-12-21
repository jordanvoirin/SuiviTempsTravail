"""Icône près de l'horloge : temps du jour en direct, projet en cours, discussions et absences.

  - Survol : total du jour et projet en cours.
  - Clic gauche : fenêtre « Aujourd'hui » (temps par projet, choix du projet en cours).
  - Clic droit : je travaille sur ▸, discussions, rapports, règles.
  - Retour après 5 min sans clavier ni souris : « De retour ? » (discussion, réunion, téléphone,
    pause, toilettes, personnel).
  - Corriger la journée : réattribuer une plage à un autre projet, modifier ou supprimer une saisie.
  - Mettre le suivi en pause : rien n'est compté jusqu'à la reprise (icône grise).
Lancement : pythonw -m suivi_temps.icone [--afficher]
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import traceback
from datetime import date, datetime, timedelta
from pathlib import Path

from PyQt5 import QtCore, QtGui, QtWidgets
from PyQt5.QtCore import Qt

from . import commun as c
from . import rapport, win32

SEUIL_QUESTION = 300     # absence (s) à partir de laquelle on demande ce que c'était
ABSENCE_MAX = 4 * 3600   # au-delà (nuit, veille), on ne demande rien
JOURNAL = c.DONNEES / 'erreurs-direct.log'

# ---------- Charte Triform ----------
# #85BD3F (vert du site) est réservé aux filets : en aplat sur un bouton il paraît fluo
VERT, VERT_FONCE, VERT_SOMBRE, BLEU, BLEU_FONCE = '#85BD3F', '#6F9E35', '#4F7126', '#0E4582', '#0A315D'
GRIS, FOND, TEXTE, TEXTE_2, ORANGE = '#95999B', '#F6F6F6', '#121212', '#5F6366', '#F47230'

STYLE = f"""
QWidget {{ color: {TEXTE}; }}
QDialog, QWidget#fenetre {{ background: white; }}
QLabel#bandeau {{ background: {BLEU}; color: white; font-size: 11pt; font-weight: bold; padding: 0 14px; }}
QFrame#filet {{ background: {VERT}; border: none; }}
QWidget#barre, QWidget#pied {{ background: {FOND}; }}
QLabel#titre {{ color: {BLEU}; font-weight: bold; font-size: 10pt; }}
QLabel#libelle {{ color: {TEXTE_2}; }}
QLabel#discret {{ color: {GRIS}; }}
QLabel#total {{ color: {TEXTE_2}; padding: 4px 12px; }}
QPushButton {{ padding: 6px 12px; border-radius: 3px; }}
QPushButton[role="principal"] {{ background: {VERT_FONCE}; color: white; border: none; font-weight: bold; }}
QPushButton[role="principal"]:hover {{ background: {VERT_SOMBRE}; }}
QPushButton[role="secondaire"] {{ background: white; color: {BLEU}; border: 1px solid {GRIS}; }}
QPushButton[role="secondaire"]:hover {{ background: #EEF3E6; }}
QTreeWidget {{ border: none; background: white; }}
QTreeWidget::item {{ padding: 3px 4px; }}
QTreeWidget::item:selected {{ background: #EEF3E6; color: {TEXTE}; }}
QHeaderView::section {{ background: #FBFBFB; color: {GRIS}; border: none; border-bottom: 1px solid #E4E4E4;
                        padding: 5px 8px; font-weight: bold; }}
QMenu::item:checked {{ font-weight: bold; }}
"""


def journaliser(texte: str) -> None:
    try:
        c.DONNEES.mkdir(parents=True, exist_ok=True)
        with open(JOURNAL, 'a', encoding='utf-8') as f:
            f.write(f'{datetime.now():%Y-%m-%dT%H:%M:%S} {texte}\n')
    except OSError:
        pass


def nouvelle_icone(couleur: str) -> QtGui.QIcon:
    pm = QtGui.QPixmap(64, 64)
    pm.fill(Qt.transparent)
    p = QtGui.QPainter(pm)
    p.setRenderHint(QtGui.QPainter.Antialiasing)
    p.setBrush(QtGui.QColor(couleur))
    p.setPen(Qt.NoPen)
    p.drawEllipse(2, 2, 60, 60)
    stylo = QtGui.QPen(Qt.white, 7, Qt.SolidLine, Qt.RoundCap)
    p.setPen(stylo)
    p.drawLine(32, 32, 32, 14)
    p.drawLine(32, 32, 46, 38)
    p.end()
    return QtGui.QIcon(pm)


def icone_pause() -> QtGui.QIcon:
    """Icône grise avec le symbole pause : le suivi ne compte rien."""
    pm = QtGui.QPixmap(64, 64)
    pm.fill(Qt.transparent)
    p = QtGui.QPainter(pm)
    p.setRenderHint(QtGui.QPainter.Antialiasing)
    p.setBrush(QtGui.QColor(GRIS))
    p.setPen(Qt.NoPen)
    p.drawEllipse(2, 2, 60, 60)
    p.setBrush(Qt.white)
    p.drawRoundedRect(20, 17, 9, 30, 2, 2)
    p.drawRoundedRect(35, 17, 9, 30, 2, 2)
    p.end()
    return QtGui.QIcon(pm)


def bouton(texte: str, principal: bool = True, infobulle: str = '') -> QtWidgets.QPushButton:
    b = QtWidgets.QPushButton(texte)
    b.setProperty('role', 'principal' if principal else 'secondaire')
    b.setCursor(Qt.PointingHandCursor)
    b.setAutoDefault(False)
    if infobulle:
        b.setToolTip(infobulle)
    return b


def label(texte: str, nom: str = '') -> QtWidgets.QLabel:
    l = QtWidgets.QLabel(texte)
    if nom:
        l.setObjectName(nom)
    return l


def bandeau(texte: str, hauteur: int = 52) -> tuple[QtWidgets.QLabel, QtWidgets.QFrame]:
    """Bandeau bleu + filet vert, comme le site Triform."""
    b = label(texte, 'bandeau')
    b.setFixedHeight(hauteur)
    f = QtWidgets.QFrame()
    f.setObjectName('filet')
    f.setFixedHeight(4)
    return b, f


def liste_projets(projets: list[str], texte: str = '') -> QtWidgets.QComboBox:
    """Liste modifiable : choisir un projet ou taper un nouveau nom (recherche dans le nom)."""
    cb = QtWidgets.QComboBox()
    cb.setEditable(True)
    cb.setInsertPolicy(QtWidgets.QComboBox.NoInsert)
    cb.setMaxVisibleItems(15)
    cb.addItems(projets)
    cb.completer().setFilterMode(Qt.MatchContains)
    cb.completer().setCompletionMode(QtWidgets.QCompleter.PopupCompletion)
    cb.setCurrentText(texte)
    return cb


class _SelectionAuto:
    """Un clic ou Tab sélectionne la partie visée (heures, minutes, jour…) : on tape par-dessus directement.
    Sans cela Qt refuse les chiffres quand la partie est déjà pleine. 0930, 930 ou 9.30 donnent 09:30."""

    def _preparer(self):
        self.lineEdit().installEventFilter(self)

    def _selectionner(self, depuis_la_droite: int):
        """Sélectionne une partie numérique : 0 = la dernière (minutes ou année). On compte depuis la droite
        car la date commence par le jour abrégé (« mar. »), qui ne se tape pas."""
        n = 2 if self.displayedSections() & self.HourSection else 3
        self.setCurrentSectionIndex(self.sectionCount() - 1 - min(depuis_la_droite, n - 1))
        self.setSelectedSection(self.currentSection())

    def _selectionner_au_curseur(self):
        apres = self.lineEdit().text()[self.lineEdit().cursorPosition():]
        self._selectionner(sum(apres.count(x) for x in '.: '))

    def eventFilter(self, objet, e):
        if objet is self.lineEdit() and e.type() == QtCore.QEvent.MouseButtonRelease and e.button() == Qt.LeftButton:
            QtCore.QTimer.singleShot(0, self._selectionner_au_curseur)   # après le placement du curseur par Qt
        return super().eventFilter(objet, e)

    def focusInEvent(self, e):
        super().focusInEvent(e)
        if e.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason, Qt.OtherFocusReason):
            self._selectionner(99)   # la première

    def keyPressEvent(self, e):
        if e.text() and e.text() in '.,:hH' and self.currentSection() == self.HourSection:
            self.setSelectedSection(self.MinuteSection)   # séparateur : passer aux minutes
            return
        super().keyPressEvent(e)


class ChampHeure(_SelectionAuto, QtWidgets.QTimeEdit):
    def __init__(self, valeur: QtCore.QTime):
        super().__init__(valeur)
        self.setDisplayFormat('HH:mm')
        self._preparer()


class ChampDate(_SelectionAuto, QtWidgets.QDateEdit):
    def __init__(self, valeur: QtCore.QDate):
        super().__init__(valeur)
        self._preparer()


def champ_heure(valeur: datetime) -> QtWidgets.QTimeEdit:
    t = ChampHeure(QtCore.QTime(valeur.hour, valeur.minute))
    t.setMinimumWidth(78)
    return t


def avec_heure(jour: datetime | date, t: QtWidgets.QTimeEdit) -> datetime:
    q = t.time()
    j = jour.date() if isinstance(jour, datetime) else jour
    return datetime.combine(j, datetime.min.time()).replace(hour=q.hour(), minute=q.minute())


def champ_date(valeur: date) -> QtWidgets.QDateEdit:
    """Choix d'un jour (calendrier), pas dans le futur."""
    d = ChampDate(QtCore.QDate(valeur.year, valeur.month, valeur.day))
    d.setCalendarPopup(True)
    d.setDisplayFormat('ddd dd.MM.yyyy')
    d.setMaximumDate(QtCore.QDate.currentDate())
    return d


def date_de(champ: QtWidgets.QDateEdit) -> date:
    q = champ.date()
    return date(q.year(), q.month(), q.day())


def arbre(colonnes: list[str], etirer: int = 0) -> QtWidgets.QTreeWidget:
    a = QtWidgets.QTreeWidget()
    a.setHeaderLabels(colonnes)
    a.setRootIsDecorated(False)
    a.setUniformRowHeights(True)
    en_tete = a.header()
    en_tete.setStretchLastSection(False)
    for i in range(len(colonnes)):
        en_tete.setSectionResizeMode(i, QtWidgets.QHeaderView.Stretch if i == etirer
                                     else QtWidgets.QHeaderView.ResizeToContents)
    return a


def tache_pour(nature: str, projet: str) -> str:
    """La tâche enregistrée selon la nature : pauses → « Pauses », personnel / hors suivi → la nature."""
    if nature in c.NATURES_PAUSE:
        return c.CATEGORIE_PAUSE
    if nature in c.NATURES_HORS_TRAVAIL:
        return nature
    return projet.strip()


# ---------- Dialogues ----------
class DialogueBase(QtWidgets.QDialog):
    def __init__(self, titre: str, icone: QtGui.QIcon):
        super().__init__(None, Qt.WindowStaysOnTopHint | Qt.WindowTitleHint | Qt.WindowCloseButtonHint)
        self.setWindowTitle(titre)
        self.setWindowIcon(icone)

    def showEvent(self, e):
        super().showEvent(e)
        self.activateWindow()
        self.raise_()


class DialogueSaisie(DialogueBase):
    """Démarrer, terminer, saisir après coup ou modifier une discussion / réunion / téléphone
    (en mode « modifier », aussi les pauses, le personnel et le suivi en pause)."""
    NATURES = ['Discussion', 'Réunion', 'Téléphone', 'Autre hors ordinateur']
    NATURES_TOUTES = NATURES + ['Pause', 'Toilettes', 'Personnel', c.HORS_SUIVI]

    def __init__(self, mode: str, debut: datetime, fin: datetime, projets: list[str], icone: QtGui.QIcon,
                 tache: str = '', nature: str = 'Discussion', note: str = '', message: str = ''):
        titres = {'demarrer': 'Démarrer une discussion / réunion', 'apres': 'Saisir une discussion passée',
                  'terminer': 'Terminer la discussion', 'modifier': 'Modifier la saisie'}
        super().__init__(titres[mode], icone)
        self.mode, self.debut, self.fin = mode, debut, fin
        # Jours entre début et fin (discussion qui passe minuit) : la fin suit la date choisie
        self.decalage = max(0, (fin.date() - debut.date()).days)
        self.setMinimumWidth(460)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        if message:
            m = label(message, 'titre')
            m.setWordWrap(True)
            lay.addWidget(m)
        g = QtWidgets.QFormLayout()
        g.setHorizontalSpacing(12)
        natures = self.NATURES_TOUTES if mode == 'modifier' else self.NATURES
        if mode == 'modifier' and tache in (c.CATEGORIE_PAUSE, c.HORS_SUIVI, 'Personnel'):
            tache = ''
        self.cb = liste_projets(projets, tache)
        self.nature = QtWidgets.QComboBox()
        self.nature.addItems(natures)
        self.nature.setCurrentText(nature if nature in natures else 'Discussion')
        self.note = QtWidgets.QLineEdit(note)
        self.jour = champ_date(debut.date())
        self.t_debut, self.t_fin = champ_heure(debut), champ_heure(fin)
        self.duree = ChampHeure(QtCore.QTime(0, 0))
        self.duree.setToolTip('Durée : la modifier déplace l’heure de fin')
        heures = QtWidgets.QHBoxLayout()
        heures.addWidget(self.t_debut)
        if mode == 'demarrer':
            heures.addWidget(label("tu peux avancer l'heure si ça a commencé plus tôt", 'discret'))
        else:
            heures.addWidget(label('à', 'libelle'))
            heures.addWidget(self.t_fin)
            self.lib_lendemain = label('(lendemain)', 'discret')
            heures.addWidget(self.lib_lendemain)
            heures.addSpacing(10)
            heures.addWidget(label('Durée', 'libelle'))
            heures.addWidget(self.duree)
        heures.addStretch()
        for texte, w in (('Projet', self.cb), ('Nature', self.nature), ('Note (facultatif)', self.note)):
            g.addRow(label(texte, 'libelle'), w)
        if mode in ('apres', 'modifier'):
            g.addRow(label('Le', 'libelle'), self.jour)
        elif mode == 'terminer' and self.decalage:
            g.addRow(label('Commencée le', 'libelle'), label(f'{debut:%d.%m à %H:%M}'))
        g.addRow(label('De', 'libelle'), heures)
        lay.addLayout(g)
        if mode != 'demarrer':
            self.t_debut.timeChanged.connect(self._heures_changees)
            self.t_fin.timeChanged.connect(self._heures_changees)
            self.duree.timeChanged.connect(self._duree_changee)
            self._heures_changees()
        self.nature.currentTextChanged.connect(self._nature_changee)
        self._nature_changee(self.nature.currentText())
        lay.addSpacing(6)
        boutons = QtWidgets.QHBoxLayout()
        self.annulee = False
        if mode == 'terminer':
            jeter = bouton('Annuler la discussion', False, 'Ne rien compter : comme si elle n''avait pas été démarrée')
            jeter.clicked.connect(self.annuler_discussion)
            boutons.addWidget(jeter)
        boutons.addStretch()
        self.ok = bouton({'demarrer': 'Démarrer', 'terminer': 'Terminer'}.get(mode, 'Enregistrer'))
        annuler = bouton('Fermer' if mode == 'terminer' else 'Annuler', False)
        self.ok.setDefault(True)
        self.ok.clicked.connect(self.valider)
        annuler.clicked.connect(self.reject)
        boutons.addWidget(self.ok)
        boutons.addWidget(annuler)
        lay.addLayout(boutons)
        self.cb.setFocus()

    def annuler_discussion(self):
        if QtWidgets.QMessageBox.question(self, 'Suivi du temps', 'Annuler cette discussion ? Elle ne sera pas comptée.') == QtWidgets.QMessageBox.Yes:
            self.annulee = True
            self.reject()

    # --- heures ---
    def _jour_debut(self) -> date:
        return date_de(self.jour) if self.mode in ('apres', 'modifier') else self.debut.date()

    def bornes(self) -> tuple[datetime, datetime]:
        d = avec_heure(self._jour_debut(), self.t_debut)
        return d, avec_heure(self._jour_debut() + timedelta(days=self.decalage), self.t_fin)

    def _heures_changees(self, *_):
        d, f = self.bornes()
        self.lib_lendemain.setVisible(self.decalage > 0)
        secondes = max(0, int((f - d).total_seconds()))
        self.duree.blockSignals(True)
        self.duree.setTime(QtCore.QTime(min(secondes // 3600, 23), (secondes // 60) % 60))
        self.duree.blockSignals(False)

    def _duree_changee(self, q: QtCore.QTime):
        d, _ = self.bornes()
        f = d + timedelta(hours=q.hour(), minutes=q.minute())
        self.decalage = (f.date() - d.date()).days
        self.t_fin.blockSignals(True)
        self.t_fin.setTime(QtCore.QTime(f.hour, f.minute))
        self.t_fin.blockSignals(False)
        self.lib_lendemain.setVisible(self.decalage > 0)

    def _nature_changee(self, nature: str):
        sans_projet = nature in c.NATURES_PAUSE | c.NATURES_HORS_TRAVAIL
        self.cb.setEnabled(not sans_projet)

    def valider(self):
        nature = self.nature.currentText()
        if nature not in c.NATURES_PAUSE | c.NATURES_HORS_TRAVAIL and not self.cb.currentText().strip():
            QtWidgets.QMessageBox.information(self, 'Suivi du temps', 'Indique le projet.')
            return
        if self.mode != 'demarrer':
            d, f = self.bornes()
            if f <= d:
                QtWidgets.QMessageBox.information(self, 'Suivi du temps', "L'heure de fin doit être après l'heure de début.")
                return
            if f > datetime.now() + timedelta(minutes=1):
                QtWidgets.QMessageBox.information(self, 'Suivi du temps', "L'heure de fin est dans le futur.")
                return
        self.accept()

    def resultat(self) -> dict:
        d, f = self.bornes()
        nature = self.nature.currentText()
        return {'tache': tache_pour(nature, self.cb.currentText()), 'nature': nature,
                'note': self.note.text().strip(), 'debut': d, 'fin': f}


class DialogueAbsence(DialogueBase):
    """« De retour ? » : un clic pour dire ce qu'était l'absence."""
    TRAVAIL = [('Discussion avec un collègue', 'Discussion'), ('Réunion', 'Réunion'), ('Téléphone', 'Téléphone')]
    AUTRES = [('Pause', 'Pause'), ('Toilettes', 'Toilettes'), ('Personnel', 'Personnel')]

    def __init__(self, debut: datetime, fin: datetime, projets: list[str], projet_defaut: str, icone: QtGui.QIcon):
        super().__init__('De retour ?', icone)
        self.debut, self.fin, self.choix = debut, fin, None
        self.setFixedWidth(500)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 14)
        lay.setSpacing(0)
        b, f = bandeau(f'Absent de {debut:%H:%M} à {fin:%H:%M} ({c.format_duree((fin - debut).total_seconds())})', 56)
        lay.addWidget(b)
        lay.addWidget(f)
        corps = QtWidgets.QVBoxLayout()
        corps.setContentsMargins(16, 12, 16, 0)
        corps.setSpacing(8)
        lay.addLayout(corps)

        corps.addWidget(label('Travail', 'titre'))
        ligne = QtWidgets.QHBoxLayout()
        ligne.addWidget(label('Projet', 'libelle'))
        self.cb = liste_projets(projets, projet_defaut)
        ligne.addWidget(self.cb, 1)
        corps.addLayout(ligne)
        corps.addLayout(self._boutons(self.TRAVAIL, True))
        corps.addSpacing(6)
        corps.addWidget(label('Pause (comptée à part)  ·  Personnel (non compté)', 'titre'))
        corps.addLayout(self._boutons(self.AUTRES, False))

        sep = QtWidgets.QFrame()
        sep.setFixedHeight(1)
        sep.setStyleSheet('background:#E4E4E4')
        corps.addSpacing(6)
        corps.addWidget(sep)
        bas = QtWidgets.QHBoxLayout()
        self.t_debut, self.t_fin = champ_heure(debut), champ_heure(fin)
        for w in (label('De', 'libelle'), self.t_debut, label('à', 'libelle'), self.t_fin):
            bas.addWidget(w)
        bas.addStretch()
        ignorer = bouton('Ignorer', False, 'Laisser tel quel : le temps reste attribué à la fenêtre qui était ouverte')
        ignorer.clicked.connect(self.reject)
        bas.addWidget(ignorer)
        corps.addLayout(bas)

    def _boutons(self, liste, principal) -> QtWidgets.QHBoxLayout:
        h = QtWidgets.QHBoxLayout()
        for texte, nature in liste:
            b = bouton(texte, principal)
            b.setMinimumHeight(40)
            b.setObjectName(nature)
            b.clicked.connect(lambda _=False, n=nature: self.choisir(n))
            h.addWidget(b, 3 if nature == 'Discussion' else 2)
        return h

    def choisir(self, nature: str) -> None:
        compte_projet = nature not in c.NATURES_PAUSE | c.NATURES_HORS_TRAVAIL
        if compte_projet and not self.cb.currentText().strip():
            QtWidgets.QMessageBox.information(self, 'Suivi du temps', 'Choisis le projet dont il était question.')
            self.cb.setFocus()
            return
        self.choix = nature
        self.accept()

    def resultat(self) -> dict | None:
        d, f = avec_heure(self.debut, self.t_debut), avec_heure(self.fin, self.t_fin)
        if not self.choix or f <= d:
            return None
        if self.choix in c.NATURES_PAUSE:
            tache = c.CATEGORIE_PAUSE
        elif self.choix in c.NATURES_HORS_TRAVAIL:
            tache = self.choix
        else:
            tache = self.cb.currentText().strip()
        return {'debut': d, 'fin': f, 'tache': tache, 'nature': self.choix}


class DialogueRapport(DialogueBase):
    """Choisir le jour (ou la période) du rapport."""

    def __init__(self, icone: QtGui.QIcon):
        super().__init__('Rapport', icone)
        self.setMinimumWidth(420)
        self.bornes: tuple[date, date] | None = None
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.addWidget(label('Rapport de quel jour ?', 'titre'))
        rapides = QtWidgets.QHBoxLayout()
        for texte, periode in (("Aujourd'hui", 'Aujourdhui'), ('Hier', 'Hier'), ('Cette semaine', 'Semaine'),
                               ('Semaine passée', 'SemainePrecedente'), ('Ce mois', 'Mois')):
            b = bouton(texte, False)
            b.clicked.connect(lambda _=False, p=periode: self.choisir(*rapport.bornes(p)))
            rapides.addWidget(b)
        lay.addLayout(rapides)
        lay.addSpacing(6)
        g = QtWidgets.QFormLayout()
        g.setHorizontalSpacing(12)
        hier = date.today() - timedelta(days=1)
        self.du, self.au = champ_date(hier), champ_date(hier)
        self._du_avant = self.du.date()
        self.du.dateChanged.connect(self._du_change)
        g.addRow(label('Jour', 'libelle'), self.du)
        g.addRow(label("Jusqu'au (facultatif)", 'libelle'), self.au)
        lay.addLayout(g)
        h = QtWidgets.QHBoxLayout()
        h.addStretch()
        ok, an = bouton('Ouvrir le rapport'), bouton('Annuler', False)
        ok.setDefault(True)
        ok.clicked.connect(lambda: self.choisir(date_de(self.du), date_de(self.au)))
        an.clicked.connect(self.reject)
        h.addWidget(ok)
        h.addWidget(an)
        lay.addLayout(h)
        self.du.setFocus()

    def _du_change(self, q: QtCore.QDate):
        """« Jusqu'au » suit le jour choisi, sauf s'il a été changé à la main pour une période."""
        if self.au.date() == self._du_avant or self.au.date() < q:
            self.au.setDate(q)
        self._du_avant = q

    def choisir(self, debut: date, fin: date):
        if fin < debut:
            QtWidgets.QMessageBox.information(self, 'Suivi du temps', 'Le dernier jour doit être après le premier.')
            return
        self.bornes = (debut, fin)
        self.accept()


class DialogueChoixProjet(DialogueBase):
    def __init__(self, projets: list[str], actuel: str, icone: QtGui.QIcon):
        super().__init__('Je travaille sur…', icone)
        self.setMinimumWidth(420)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.addWidget(label('Projet (choisir ou taper un nouveau nom) :', 'titre'))
        self.cb = liste_projets(projets, actuel)
        self.cb.lineEdit().selectAll()
        lay.addWidget(self.cb)
        h = QtWidgets.QHBoxLayout()
        h.addStretch()
        ok, an = bouton('Commencer'), bouton('Annuler', False)
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        an.clicked.connect(self.reject)
        h.addWidget(ok)
        h.addWidget(an)
        lay.addLayout(h)


class DialogueReattribuer(DialogueBase):
    """Réattribuer une plage horaire à un projet (mode « plage »), supprimer une tranche (mode « supprimer »)
    ou changer de projet à partir d'une heure passée (mode « depuis », aujourd'hui)."""
    TITRES = {'plage': 'Réattribuer une plage', 'supprimer': 'Supprimer une tranche',
              'depuis': 'Changer de projet depuis…'}
    TEXTES = {'plage': "Le temps sur l'ordinateur entre ces heures ira à ce projet. Les discussions et pauses "
                       "saisies ne changent pas.",
              'supprimer': "Le temps sur l'ordinateur entre ces heures ne sera plus compté. Les discussions et pauses "
                           "saisies ne changent pas. Pour rétablir le temps : supprimer la tranche dans l'onglet "
                           "« Discussions et pauses ».",
              'depuis': "Tout le temps sur l'ordinateur depuis cette heure ira à ce projet, qui devient le projet "
                        "en cours (pour un changement de projet oublié)."}

    def __init__(self, mode: str, jour: date, debut: datetime, fin: datetime, projets: list[str],
                 projet: str, icone: QtGui.QIcon):
        super().__init__(self.TITRES[mode], icone)
        self.mode, self.jour_choisi = mode, jour
        self.setMinimumWidth(440)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        texte = self.TEXTES[mode]
        m = label(texte, 'libelle')
        m.setWordWrap(True)
        lay.addWidget(m)
        g = QtWidgets.QFormLayout()
        g.setHorizontalSpacing(12)
        self.cb = liste_projets(projets, projet)
        self.cb.lineEdit().selectAll()
        self.t_debut, self.t_fin = champ_heure(debut), champ_heure(fin)
        heures = QtWidgets.QHBoxLayout()
        heures.addWidget(self.t_debut)
        if mode == 'depuis':
            heures.addWidget(label("jusqu'à maintenant", 'discret'))
        else:
            heures.addWidget(label('à', 'libelle'))
            heures.addWidget(self.t_fin)
            heures.addWidget(label(f'le {jour:%d.%m.%Y}', 'discret'))
        heures.addStretch()
        if mode != 'supprimer':
            g.addRow(label('Projet', 'libelle'), self.cb)
        else:
            self.cb.hide()
        g.addRow(label('Depuis' if mode == 'depuis' else 'De', 'libelle'), heures)
        lay.addLayout(g)
        h = QtWidgets.QHBoxLayout()
        h.addStretch()
        ok = bouton({'plage': 'Réattribuer', 'supprimer': 'Supprimer la tranche', 'depuis': 'Changer'}[mode])
        an = bouton('Annuler', False)
        ok.setDefault(True)
        ok.clicked.connect(self.valider)
        an.clicked.connect(self.reject)
        h.addWidget(ok)
        h.addWidget(an)
        lay.addLayout(h)
        (self.t_debut if mode == 'supprimer' else self.cb).setFocus()

    def resultat(self) -> dict:
        maintenant = datetime.now().replace(microsecond=0)
        d = avec_heure(self.jour_choisi, self.t_debut)
        f = maintenant if self.mode == 'depuis' else avec_heure(self.jour_choisi, self.t_fin)
        if self.mode != 'depuis' and self.t_fin.time() == QtCore.QTime(23, 59):
            f = c.fin_du_jour(f)
        return {'projet': self.cb.currentText().strip(), 'debut': d, 'fin': min(f, maintenant)}

    def valider(self):
        r = self.resultat()
        if self.mode != 'supprimer' and not r['projet']:
            QtWidgets.QMessageBox.information(self, 'Suivi du temps', 'Indique le projet.')
        elif r['fin'] <= r['debut']:
            QtWidgets.QMessageBox.information(self, 'Suivi du temps', "L'heure de début doit être avant l'heure de fin"
                                              + (' (et pas dans le futur).' if self.mode == 'depuis' else '.'))
        else:
            self.accept()


class DialogueCorrections(DialogueBase):
    """Corriger une journée : réattribuer des plages, modifier les saisies, revoir les corrections."""

    def __init__(self, app: 'Suivi', jour: date | None = None):
        super().__init__('Corriger la journée', app.icone_auto)
        self.app = app
        self.resize(640, 560)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 12)
        lay.setSpacing(0)
        b, f = bandeau('Corriger la journée', 44)
        lay.addWidget(b)
        lay.addWidget(f)

        barre = QtWidgets.QWidget()
        barre.setObjectName('barre')
        hb = QtWidgets.QHBoxLayout(barre)
        hb.setContentsMargins(12, 8, 12, 8)
        hb.addWidget(label('Jour', 'titre'))
        self.jour = champ_date(jour or date.today())
        hb.addWidget(self.jour)
        self.total = label('', 'libelle')
        hb.addSpacing(12)
        hb.addWidget(self.total, 1)
        lay.addWidget(barre)

        self.onglets = QtWidgets.QTabWidget()
        self.onglets.setDocumentMode(True)
        lay.addWidget(self.onglets, 1)

        # Déroulé
        self.plages = arbre(['De', 'À', 'Projet', 'Actif'], 2)
        self.plages.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
        reattribuer = bouton('Réattribuer…', True, 'Mettre la plage choisie (ou plusieurs) sur un autre projet')
        suppr_tranche = bouton('Supprimer la tranche…', False, 'Ne plus compter le temps de cette plage (ou de plusieurs)')
        self.onglets.addTab(self._page(self.plages, 'Sélectionne une ou plusieurs plages, puis « Réattribuer… » '
                                       'ou « Supprimer la tranche… ».', [reattribuer, suppr_tranche]), 'Déroulé')
        # Saisies
        self.saisies = arbre(['De', 'À', 'Nature', 'Projet', 'Note'], 3)
        modifier, supprimer, ajouter = (bouton('Modifier…'), bouton('Supprimer', False),
                                        bouton('Ajouter…', False, 'Saisir une discussion passée ce jour-là'))
        self.onglets.addTab(self._page(self.saisies, 'Discussions, réunions, pauses et suivi en pause saisis ce jour-là.',
                                       [modifier, supprimer, ajouter]), 'Discussions et pauses')
        # Corrections
        self.corrections = arbre(['De', 'À', 'Projet'], 2)
        suppr_corr = bouton('Supprimer la correction', False, 'Rétablit le classement d’origine sur cette plage')
        self.onglets.addTab(self._page(self.corrections, 'Plages réattribuées (la plus récente l’emporte si elles se recouvrent).',
                                       [suppr_corr]), 'Corrections')
        # Totaux
        self.totaux = arbre(['Projet', 'Durée', 'Part'], 0)
        self.totaux.setSelectionMode(QtWidgets.QAbstractItemView.NoSelection)
        self.onglets.addTab(self._page(self.totaux, '', []), 'Totaux')

        bas = QtWidgets.QHBoxLayout()
        bas.setContentsMargins(12, 10, 12, 0)
        bas.addStretch()
        fermer = bouton('Fermer', False)
        fermer.clicked.connect(self.accept)
        bas.addWidget(fermer)
        lay.addLayout(bas)

        self.jour.dateChanged.connect(lambda _: self.recharger())
        reattribuer.clicked.connect(self.reattribuer)
        suppr_tranche.clicked.connect(self.supprimer_tranche)
        self.plages.itemDoubleClicked.connect(lambda *_: self.reattribuer())
        modifier.clicked.connect(self.modifier_saisie)
        self.saisies.itemDoubleClicked.connect(lambda *_: self.modifier_saisie())
        supprimer.clicked.connect(self.supprimer_saisie)
        ajouter.clicked.connect(self.ajouter_saisie)
        suppr_corr.clicked.connect(self.supprimer_correction)
        self.recharger()

    @staticmethod
    def _page(liste: QtWidgets.QTreeWidget, aide: str, boutons: list) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(w)
        v.setContentsMargins(12, 8, 12, 0)
        if aide:
            a = label(aide, 'discret')
            a.setWordWrap(True)
            v.addWidget(a)
        v.addWidget(liste, 1)
        if boutons:
            h = QtWidgets.QHBoxLayout()
            for b in boutons:
                h.addWidget(b)
            h.addStretch()
            v.addLayout(h)
        return w

    # --- données ---
    def jour_choisi(self) -> date:
        return date_de(self.jour)

    @staticmethod
    def _du_jour(debut: datetime, fin: datetime, jour: date) -> bool:
        return debut.date() <= jour <= fin.date()

    @staticmethod
    def _heure(d: datetime, jour: date) -> str:
        return f'{d:%H:%M}' if d.date() == jour else f'{d:%d.%m %H:%M}'

    def recharger(self):
        jour = self.jour_choisi()
        cl = self.app.classement
        t = c.totaux(c.lire_echantillons(jour, jour, cl))
        txt = f'Total actif : {c.format_duree(t.total)}'
        if t.hors_pc:
            txt += f' · dont {c.format_duree(t.hors_pc)} discussions / réunions'
        self.total.setText(txt)

        discret = QtGui.QBrush(QtGui.QColor(TEXTE_2))
        self.plages.clear()
        for p in c.plages_du_jour(jour, cl):
            nom = f'{p.projet}  ({p.nature.lower()})' if p.manuel else p.projet
            it = QtWidgets.QTreeWidgetItem([f'{p.debut:%H:%M}', f'{p.fin:%H:%M}', nom, c.format_duree(p.duree)])
            it.setData(0, Qt.UserRole, p)
            it.setTextAlignment(3, Qt.AlignRight | Qt.AlignVCenter)
            if p.manuel:
                for i in range(4):
                    it.setForeground(i, discret)
                it.setToolTip(2, 'Saisie à la main : à modifier dans l’onglet « Discussions et pauses »')
            self.plages.addTopLevelItem(it)

        self.saisies.clear()
        for i, s in c.lire_saisies_fichier():
            if not self._du_jour(s.debut, s.fin, jour):
                continue
            projet = '' if s.tache in (s.nature, c.CATEGORIE_PAUSE) else s.tache
            it = QtWidgets.QTreeWidgetItem([self._heure(s.debut, jour), self._heure(s.fin, jour), s.nature, projet, s.note])
            it.setData(0, Qt.UserRole, (i, s))
            self.saisies.addTopLevelItem(it)
        self.saisies.sortItems(0, Qt.AscendingOrder)

        self.corrections.clear()
        for i, p in c.lire_corrections():
            if self._du_jour(p.debut, p.fin, jour):
                it = QtWidgets.QTreeWidgetItem([self._heure(p.debut, jour), self._heure(p.fin, jour), p.projet])
                it.setData(0, Qt.UserRole, (i, p))
                self.corrections.addTopLevelItem(it)

        self.totaux.clear()
        for p, s in c.trier_projets(t.par_projet):
            it = QtWidgets.QTreeWidgetItem([p, c.format_duree(s), f'{round(100 * s / t.total)} %' if t.total else ''])
            for k in (1, 2):
                it.setTextAlignment(k, Qt.AlignRight | Qt.AlignVCenter)
            self.totaux.addTopLevelItem(it)
        self.onglets.setTabText(2, f'Corrections ({self.corrections.topLevelItemCount()})')

    def _modifie(self):
        self.app.apres_modification()
        self.recharger()

    def _info(self, texte: str):
        QtWidgets.QMessageBox.information(self, 'Suivi du temps', texte)

    # --- actions ---
    def _dialogue_plages(self, mode: str) -> dict | None:
        """Ouvre le dialogue de réattribution ou de suppression, prérempli avec les plages sélectionnées."""
        jour = self.jour_choisi()
        choisies = [it.data(0, Qt.UserRole) for it in self.plages.selectedItems()]
        if any(p.manuel for p in choisies):
            self._info('Les discussions et pauses saisies à la main se modifient dans l’onglet « Discussions et pauses ».')
            self.onglets.setCurrentIndex(1)
            return None
        projet = ''
        if choisies:
            debut, fin = min(p.debut for p in choisies), max(p.fin for p in choisies)
            if len({p.projet for p in choisies}) == 1 and choisies[0].projet != c.SANS_PROJET:
                projet = choisies[0].projet
        else:
            maintenant = datetime.now().replace(second=0, microsecond=0)
            fin = maintenant if jour == maintenant.date() else datetime.combine(jour, datetime.min.time()).replace(hour=12)
            debut = fin - timedelta(hours=1)
        d = DialogueReattribuer(mode, jour, debut, fin, self.app.projets(), projet, self.app.icone_projet)
        return d.resultat() if d.exec_() == QtWidgets.QDialog.Accepted else None

    def reattribuer(self):
        r = self._dialogue_plages('plage')
        if r:
            c.ajouter_correction(r['debut'], r['fin'], r['projet'])
            self._modifie()

    def supprimer_tranche(self):
        r = self._dialogue_plages('supprimer')
        if r:
            c.supprimer_tranche(r['debut'], r['fin'])
            self._modifie()

    def _saisie_choisie(self):
        it = self.saisies.currentItem()
        if not it or not it.isSelected():
            self._info('Choisis d’abord une saisie dans la liste.')
            return None
        return it.data(0, Qt.UserRole)

    def modifier_saisie(self):
        choix = self._saisie_choisie()
        if not choix:
            return
        i, s = choix
        d = DialogueSaisie('modifier', s.debut, s.fin, self.app.projets(), self.app.icone_discussion,
                           s.tache, s.nature, s.note)
        if d.exec_() == QtWidgets.QDialog.Accepted:
            r = d.resultat()
            # Le fichier a pu changer entre-temps : on vérifie que la ligne est toujours la même
            if dict(c.lire_saisies_fichier()).get(i) != s:
                self._info('Les saisies ont changé entre-temps : recommence.')
            else:
                c.modifier_saisie(i, r['debut'], r['fin'], r['tache'], r['nature'], r['note'])
            self._modifie()

    def supprimer_saisie(self):
        choix = self._saisie_choisie()
        if not choix:
            return
        i, s = choix
        quoi = s.nature if s.tache in (s.nature, c.CATEGORIE_PAUSE) else f'{s.nature} : {s.tache}'
        q = (f'Supprimer cette saisie ?\n\n{quoi}\nle {s.debut:%d.%m} de {s.debut:%H:%M} à {s.fin:%H:%M}\n\n'
             'Le temps reviendra au relevé automatique.')
        if QtWidgets.QMessageBox.question(self, 'Suivi du temps', q) != QtWidgets.QMessageBox.Yes:
            return
        if dict(c.lire_saisies_fichier()).get(i) == s:
            c.supprimer_saisie(i)
        self._modifie()

    def ajouter_saisie(self):
        jour = self.jour_choisi()
        maintenant = datetime.now().replace(second=0, microsecond=0)
        fin = maintenant if jour == maintenant.date() else datetime.combine(jour, datetime.min.time()).replace(hour=10, minute=15)
        d = DialogueSaisie('apres', fin - timedelta(minutes=15), fin, self.app.projets(), self.app.icone_discussion,
                           tache=self.app.projet_par_defaut())
        if d.exec_() == QtWidgets.QDialog.Accepted:
            r = d.resultat()
            c.ajouter_saisie(r['debut'], r['fin'], r['tache'], r['nature'], r['note'])
            self._modifie()

    def supprimer_correction(self):
        it = self.corrections.currentItem()
        if not it or not it.isSelected():
            self._info('Choisis d’abord une correction dans la liste.')
            return
        i, p = it.data(0, Qt.UserRole)
        q = f'Supprimer la correction « {p.projet} » de {p.debut:%H:%M} à {p.fin:%H:%M} ?'
        if QtWidgets.QMessageBox.question(self, 'Suivi du temps', q) != QtWidgets.QMessageBox.Yes:
            return
        if dict(c.lire_corrections()).get(i) == p:
            c.supprimer_correction(i)
        self._modifie()


# ---------- Fenêtre « Aujourd'hui » ----------
class FenetreJour(QtWidgets.QWidget):
    def __init__(self, app: 'Suivi'):
        super().__init__(None, Qt.Tool | Qt.WindowStaysOnTopHint)
        self.app = app
        self.setObjectName('fenetre')
        self.setWindowTitle("Suivi du temps – aujourd'hui")
        self.setWindowIcon(app.icone_auto)
        self.resize(480, 540)
        self.setMinimumSize(360, 320)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.en_cours, filet = bandeau('')
        lay.addWidget(self.en_cours)
        lay.addWidget(filet)

        barre = QtWidgets.QWidget()
        barre.setObjectName('barre')
        hb = QtWidgets.QHBoxLayout(barre)
        hb.setContentsMargins(10, 8, 10, 8)
        hb.addWidget(label('Je travaille sur :', 'titre'))
        self.cb = liste_projets([])
        hb.addWidget(self.cb, 1)
        changer = bouton('Changer', True, "Tout le temps sur l'ordinateur ira à ce projet jusqu'au prochain changement")
        depuis = bouton('Depuis…', False, 'Changement oublié : passer à ce projet à partir d’une heure passée')
        auto = bouton('Auto', False, 'Aucun projet choisi : classement automatique selon les fenêtres')
        hb.addWidget(changer)
        hb.addWidget(depuis)
        hb.addWidget(auto)
        lay.addWidget(barre)

        self.total = label('', 'total')
        lay.addWidget(self.total)
        self.liste = QtWidgets.QTreeWidget()
        self.liste.setHeaderLabels(['Projet', 'Durée', 'Part'])
        self.liste.setRootIsDecorated(False)
        self.liste.setFocusPolicy(Qt.NoFocus)
        self.liste.setSelectionMode(QtWidgets.QAbstractItemView.NoSelection)
        en_tete = self.liste.header()
        en_tete.setStretchLastSection(False)
        en_tete.setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        for i in (1, 2):
            en_tete.setSectionResizeMode(i, QtWidgets.QHeaderView.ResizeToContents)
            self.liste.headerItem().setTextAlignment(i, Qt.AlignRight | Qt.AlignVCenter)
        lay.addWidget(self.liste, 1)

        pied = QtWidgets.QWidget()
        pied.setObjectName('pied')
        gp = QtWidgets.QGridLayout(pied)
        gp.setContentsMargins(10, 8, 10, 8)
        self.discussion = bouton('Discussion / réunion…')
        apres, rap = bouton('Saisie après coup…', False), bouton('Rapport…', False, 'Rapport d’aujourd’hui, d’hier ou d’un autre jour')
        corriger = bouton('Corriger…', False, 'Réattribuer des plages, modifier les discussions, jours passés compris')
        self.pause = bouton('Mettre en pause', False, 'Ne plus compter le temps jusqu’à la reprise')
        for i, b in enumerate((self.discussion, apres, corriger)):
            gp.addWidget(b, 0, i)
        gp.addWidget(self.pause, 1, 0)
        gp.addWidget(rap, 1, 2)
        lay.addWidget(pied)

        depuis.clicked.connect(lambda: app.changer_depuis(self.cb.currentText()))
        corriger.clicked.connect(app.corriger_journee)
        self.pause.clicked.connect(app.basculer_pause)
        changer.clicked.connect(lambda: self.cb.currentText().strip() and app.changer_projet(self.cb.currentText()))
        auto.clicked.connect(lambda: app.changer_projet(''))
        self.cb.activated[str].connect(app.changer_projet)   # choix dans la liste
        self.cb.lineEdit().returnPressed.connect(lambda: app.changer_projet(self.cb.currentText()))
        self.discussion.clicked.connect(lambda: app.terminer_discussion() if c.lire_en_cours() else app.demarrer_discussion())
        apres.clicked.connect(app.discussion_passee)
        rap.clicked.connect(app.choisir_rapport)

    def remplir_projets(self):
        actuel = self.app.projet_par_defaut()
        self.cb.blockSignals(True)
        self.cb.clear()
        self.cb.addItems(self.app.projets())
        self.cb.setCurrentText(actuel)
        self.cb.blockSignals(False)

    def afficher(self):
        self.remplir_projets()
        zone = QtWidgets.QApplication.primaryScreen().availableGeometry()
        self.move(zone.right() - self.width() - 12, zone.bottom() - self.height() - 40)
        self.show()
        self.raise_()
        self.activateWindow()
        self.app.actualiser(totaux=True)

    def mettre_a_jour(self, en_cours: str, t: c.Totaux, courant: set[str], discussion: bool, pause: bool = False):
        self.en_cours.setText(en_cours)
        self.discussion.setText('Terminer la discussion' if discussion else 'Discussion / réunion…')
        self.pause.setText('Reprendre le suivi' if pause else 'Mettre en pause')
        self.pause.setProperty('role', 'principal' if pause else 'secondaire')
        self.pause.style().unpolish(self.pause)
        self.pause.style().polish(self.pause)
        txt = f'Total actif : {c.format_duree(t.total)}'
        if t.hors_pc:
            txt += f' · dont {c.format_duree(t.hors_pc)} discussions / réunions'
        self.total.setText(txt)
        self.liste.clear()
        gras = QtGui.QFont(self.liste.font())
        gras.setBold(True)
        for p, s in c.trier_projets(t.par_projet):
            it = QtWidgets.QTreeWidgetItem([p, c.format_duree(s), f'{round(100 * s / t.total)} %' if t.total else ''])
            for i in (1, 2):
                it.setTextAlignment(i, Qt.AlignRight | Qt.AlignVCenter)
            if p in courant:
                for i in range(3):
                    it.setFont(i, gras)
            self.liste.addTopLevelItem(it)

    def closeEvent(self, e):
        e.ignore()
        self.hide()


# ---------- Application ----------
class Suivi(QtCore.QObject):
    def __init__(self, avec_icone: bool = True):
        super().__init__()
        self.classement = c.Classement()
        self.totaux = c.Totaux({}, 0, 0, 0)
        self.tache_courante = ''
        self.absent_depuis: datetime | None = None
        self.dialogue = False
        self.dernier_rappel = datetime.now()
        self.rappel_projet: date | None = None
        self.tick = 0
        self._projets: list[str] | None = None
        self._projets_date = datetime.min

        self.icone_auto, self.icone_projet, self.icone_discussion = (nouvelle_icone(BLEU), nouvelle_icone(VERT_FONCE),
                                                                     nouvelle_icone(ORANGE))
        self.icone_pause = icone_pause()
        self.rappel_pause: datetime | None = None
        self.fenetre = FenetreJour(self)
        self.tray = QtWidgets.QSystemTrayIcon(self.icone_auto)
        self.menu = QtWidgets.QMenu()
        m = self.menu
        a = m.addAction("Aujourd'hui…", self.fenetre.afficher)
        f = a.font()
        f.setBold(True)
        a.setFont(f)
        self.sous_menu = m.addMenu('Je travaille sur…')
        self.action_pause = m.addAction('Mettre le suivi en pause', self.basculer_pause)
        m.addSeparator()
        m.addAction('Démarrer une discussion / réunion…', self.demarrer_discussion)
        self.action_terminer = m.addAction('Terminer la discussion…', self.terminer_discussion)
        self.action_annuler = m.addAction('Annuler la discussion en cours…', self.annuler_discussion)
        m.addAction('Saisir une discussion passée…', self.discussion_passee)
        m.addAction('Annuler la dernière saisie…', self.annuler_derniere_saisie)
        m.addAction('Corriger la journée…', self.corriger_journee)
        m.addSeparator()
        m.addAction('Rapport du jour', lambda: self.ouvrir_rapport('Aujourdhui'))
        m.addAction('Rapport de la semaine', lambda: self.ouvrir_rapport('Semaine'))
        m.addAction('Rapport d’un autre jour…', self.choisir_rapport)
        m.addAction('Règles de classement', lambda: subprocess.Popen(['notepad.exe', str(c.FICHIER_REGLES)]))
        m.addSeparator()
        m.addAction("Fermer l'icône", self.quitter)
        m.aboutToShow.connect(self.preparer_menu)
        self.tray.setContextMenu(m)
        self.tray.activated.connect(self.clic_icone)
        if avec_icone:
            self.tray.show()

        self.minuteur = QtCore.QTimer(self, interval=5000, timeout=self.battement)

    # --- données ---
    def projets(self) -> list[str]:
        if self._projets is None or datetime.now() - self._projets_date > timedelta(minutes=30):
            self._projets = c.projets_proposes(self.classement)
            self._projets_date = datetime.now()
        return self._projets

    @staticmethod
    def projet_par_defaut() -> str:
        p = c.lire_projet_en_cours()
        return p.projet if p else ''

    def tache_active(self) -> str:
        p = c.lire_projet_en_cours()
        if p:
            return p.projet
        hwnd, pid, proc, titre = win32.fenetre_active()
        if not hwnd or pid == os.getpid():   # écran verrouillé ou nos propres fenêtres
            return self.tache_courante
        return c.get_projet(self.classement.tache(proc, titre, date.today()))

    def actualiser(self, totaux: bool = True):
        try:
            if totaux:
                auj = date.today()
                self.totaux = c.totaux(c.lire_echantillons(auj, auj, self.classement))
            self.afficher_etat()
        except Exception:
            journaliser(traceback.format_exc())

    def afficher_etat(self):
        maintenant = datetime.now()
        d = c.lire_en_cours()
        pause = c.lire_pause_en_cours()
        if pause:
            self.tray.setIcon(self.icone_pause)
            en_cours = f'Suivi en pause depuis {pause:%H:%M}'
            if maintenant - pause >= timedelta(hours=2) and (
                    self.rappel_pause is None or maintenant - self.rappel_pause >= timedelta(hours=1)):
                self.tray.showMessage('Suivi toujours en pause ?', f"{en_cours}.\nClic droit > Reprendre le suivi.",
                                      QtWidgets.QSystemTrayIcon.Information, 15000)
                self.rappel_pause = maintenant
        elif d:
            self.tray.setIcon(self.icone_discussion)
            en_cours = f'{d.nature} : {d.tache} depuis {d.debut:%H:%M} ({c.format_duree((maintenant - d.debut).total_seconds())})'
            if maintenant - d.debut >= timedelta(hours=1) and maintenant - self.dernier_rappel >= timedelta(hours=1):
                self.tray.showMessage('Discussion toujours en cours ?', f"{en_cours}\nClic droit sur l'icône pour la terminer.",
                                      QtWidgets.QSystemTrayIcon.Information, 15000)
                self.dernier_rappel = maintenant
        else:
            p = c.lire_projet_en_cours()
            self.tache_courante = self.tache_active()
            if p:
                self.tray.setIcon(self.icone_projet)
                en_cours = f'Projet : {p.projet} depuis {p.debut:%H:%M}'
                if p.debut.date() < maintenant.date() and self.rappel_projet != maintenant.date():
                    self.tray.showMessage('Toujours sur ce projet ?',
                                          f"Projet en cours depuis le {p.debut:%d.%m à %H:%M} : {p.projet}\n"
                                          "Clic droit sur l'icône > Je travaille sur, pour changer.",
                                          QtWidgets.QSystemTrayIcon.Information, 15000)
                    self.rappel_projet = maintenant.date()
            else:
                self.tray.setIcon(self.icone_auto)
                en_cours = f'Auto : {self.tache_courante}'
        infobulle = (f"{en_cours} · aujourd'hui {c.format_duree(self.totaux.total)}" if pause
                     else f"Aujourd'hui {c.format_duree(self.totaux.total)} · {en_cours}")
        self.tray.setToolTip(infobulle[:127])
        if self.fenetre.isVisible():
            courant = set() if pause else {self.tache_courante} | ({d.tache} if d else set())
            self.fenetre.mettre_a_jour(en_cours, self.totaux, courant, bool(d), bool(pause))

    def verifier_pause_veille(self):
        """Une pause oubliée la veille est close à minuit et le suivi reprend."""
        r = c.clore_pause_veille()
        if r:
            self.absent_depuis = None
            self.rappel_pause = None
            self.tray.showMessage('Suivi du temps', f'Le suivi a repris : la pause du {r[0]:%d.%m} a été close à minuit.',
                                  QtWidgets.QSystemTrayIcon.Information, 10000)
            self.actualiser()

    def battement(self):
        if self.dialogue:
            return
        try:
            self.tick += 1
            self.verifier_pause_veille()
            self.tester_absence()
            self.actualiser(totaux=self.tick % 6 == 0)   # totaux toutes les 30 s
        except Exception:
            journaliser(traceback.format_exc())

    # --- actions ---
    def modal(self, dialogue: QtWidgets.QDialog) -> bool:
        self.dialogue = True
        try:
            return dialogue.exec_() == QtWidgets.QDialog.Accepted
        finally:
            self.dialogue = False

    def apres_modification(self):
        """Après une correction ou une saisie modifiée : listes et totaux à jour."""
        self._projets = None
        self.fenetre.remplir_projets()
        self.actualiser()

    def proposer_reprise(self) -> None:
        """Pendant la pause rien n'est compté : on propose de reprendre avant de choisir un projet ou une discussion."""
        pause = c.lire_pause_en_cours()
        if not pause:
            return
        q = f'Le suivi est en pause depuis {pause:%H:%M} : rien n’est compté.\n\nReprendre le suivi maintenant ?'
        ancien, self.dialogue = self.dialogue, True
        try:
            oui = QtWidgets.QMessageBox.question(None, 'Suivi du temps', q) == QtWidgets.QMessageBox.Yes
        finally:
            self.dialogue = ancien
        if oui:
            self.reprendre()

    def reprendre(self):
        c.reprendre_suivi()
        self.absent_depuis = None
        self.rappel_pause = None
        self.actualiser()

    def basculer_pause(self):
        if self.dialogue:
            return
        if c.lire_pause_en_cours():
            self.reprendre()
            self.tray.showMessage('Suivi du temps', 'Le suivi a repris.', QtWidgets.QSystemTrayIcon.NoIcon, 3000)
            return
        enc = c.lire_en_cours()
        q = 'Mettre le suivi en pause ?\n\nRien ne sera compté (ni projet, ni pauses) jusqu’à « Reprendre le suivi ».'
        if enc:
            q += f'\n\nLa discussion « {enc.tache} » en cours sera terminée maintenant.'
        self.dialogue = True
        try:
            ok = QtWidgets.QMessageBox.question(None, 'Suivi du temps', q) == QtWidgets.QMessageBox.Yes
        finally:
            self.dialogue = False
        if ok:
            c.mettre_en_pause()
            self.absent_depuis = None
            self.rappel_pause = None
            self.actualiser()

    def corriger_journee(self):
        if self.dialogue:
            return
        self.modal(DialogueCorrections(self))
        self.apres_modification()

    def changer_depuis(self, projet: str = ''):
        """Changement de projet oublié : le temps depuis l'heure choisie va au projet, qui devient le projet en cours."""
        if self.dialogue:
            return
        self.proposer_reprise()
        maintenant = datetime.now().replace(second=0, microsecond=0)
        debut = max(maintenant - timedelta(hours=1), datetime.combine(maintenant.date(), datetime.min.time()))
        d = DialogueReattribuer('depuis', maintenant.date(), debut, maintenant, self.projets(),
                                (projet or '').strip() or self.projet_par_defaut(), self.icone_projet)
        if not self.modal(d):
            return
        r = d.resultat()
        c.ajouter_correction(r['debut'], r['fin'], r['projet'])
        c.changer_projet(r['projet'])   # sans effet si c'est déjà le projet en cours
        self.rappel_projet = date.today()
        self.apres_modification()
        self.tray.showMessage('Suivi du temps', f"Depuis {r['debut']:%H:%M}, le temps va à « {r['projet']} ».",
                              QtWidgets.QSystemTrayIcon.NoIcon, 4000)

    def changer_projet(self, projet: str):
        projet = (projet or '').strip()
        if projet == self.projet_par_defaut():
            return
        if projet:
            self.proposer_reprise()
        c.changer_projet(projet)
        self._projets = None   # le nouveau projet remonte en tête de liste
        self.rappel_projet = date.today()
        self.fenetre.remplir_projets()
        self.actualiser()
        self.tray.showMessage('Suivi du temps',
                              f"Tout le temps sur l'ordinateur va maintenant à « {projet} »." if projet
                              else 'Retour au classement automatique (selon les fenêtres).',
                              QtWidgets.QSystemTrayIcon.NoIcon, 4000)

    def choisir_projet(self):
        if self.dialogue:
            return
        d = DialogueChoixProjet(self.projets(), self.projet_par_defaut(), self.icone_projet)
        if self.modal(d) and d.cb.currentText().strip():
            self.changer_projet(d.cb.currentText())

    def demarrer_discussion(self):
        if self.dialogue:
            return
        self.proposer_reprise()
        enc = c.lire_en_cours()
        maintenant = datetime.now().replace(second=0, microsecond=0)
        d = DialogueSaisie('demarrer', maintenant, maintenant, self.projets(), self.icone_discussion,
                           tache=self.projet_par_defaut(),
                           message=f'La discussion « {enc.tache} » en cours sera terminée.' if enc else '')
        if not self.modal(d):
            return
        r = d.resultat()
        debut = min(r['debut'], datetime.now().replace(microsecond=0))
        if enc:
            c.ajouter_saisie(enc.debut, debut, enc.tache, enc.nature, enc.note)
        c.enregistrer_en_cours(debut, r['tache'], r['nature'], r['note'])
        self.dernier_rappel = datetime.now()
        self.actualiser()

    def terminer_discussion(self):
        if self.dialogue:
            return
        enc = c.lire_en_cours()
        if not enc:
            return
        d = DialogueSaisie('terminer', enc.debut, datetime.now(), self.projets(), self.icone_discussion,
                           enc.tache, enc.nature, enc.note)
        if not self.modal(d):
            if d.annulee:
                c.effacer_en_cours()
                self.actualiser()
            return
        r = d.resultat()
        c.ajouter_saisie(r['debut'], r['fin'], r['tache'], r['nature'], r['note'])
        c.effacer_en_cours()
        self.actualiser()

    def annuler_discussion(self):
        enc = c.lire_en_cours()
        if not enc or self.dialogue:
            return
        q = f'Annuler la discussion « {enc.tache} » démarrée à {enc.debut:%H:%M} ?\nElle ne sera pas comptée.'
        self.dialogue = True
        try:
            ok = QtWidgets.QMessageBox.question(None, 'Suivi du temps', q) == QtWidgets.QMessageBox.Yes
        finally:
            self.dialogue = False
        if ok:
            c.effacer_en_cours()
            self.actualiser()

    def annuler_derniere_saisie(self):
        s = c.derniere_saisie()
        if self.dialogue:
            return
        self.dialogue = True
        try:
            if not s:
                QtWidgets.QMessageBox.information(None, 'Suivi du temps', 'Aucune saisie à annuler.')
                return
            quoi = s.tache if s.nature in ('Discussion', 'Réunion', 'Téléphone', 'Autre hors ordinateur') else s.nature
            q = (f'Annuler la dernière saisie ?\n\n{s.nature} : {quoi}\nle {s.debut:%d.%m} de {s.debut:%H:%M} à {s.fin:%H:%M} '
                 f'({c.format_duree((s.fin - s.debut).total_seconds())})\n\nLe temps reviendra au relevé automatique.')
            ok = QtWidgets.QMessageBox.question(None, 'Suivi du temps', q) == QtWidgets.QMessageBox.Yes
        finally:
            self.dialogue = False
        if ok:
            c.retirer_derniere_saisie()
            self.actualiser()

    def discussion_passee(self):
        if self.dialogue:
            return
        maintenant = datetime.now().replace(second=0, microsecond=0)
        d = DialogueSaisie('apres', maintenant - timedelta(minutes=15), maintenant, self.projets(),
                           self.icone_discussion, tache=self.projet_par_defaut())
        if self.modal(d):
            r = d.resultat()
            c.ajouter_saisie(r['debut'], r['fin'], r['tache'], r['nature'], r['note'])
            self.actualiser()

    def tester_absence(self):
        if c.lire_pause_en_cours():   # suivi en pause : on ne demande rien
            self.absent_depuis = None
            return
        inactif = win32.secondes_inactif()
        if inactif >= SEUIL_QUESTION:
            if not self.absent_depuis:
                self.absent_depuis = datetime.now() - timedelta(seconds=inactif)
            return
        if not self.absent_depuis or inactif > 30:
            return
        debut, fin = self.absent_depuis, datetime.now() - timedelta(seconds=inactif)
        self.absent_depuis = None
        if (fin - debut).total_seconds() > ABSENCE_MAX or debut.date() != fin.date():
            return   # nuit, veille
        if c.lire_en_cours():
            return   # déjà compté comme discussion
        self.demander_absence(debut, fin)

    def demander_absence(self, debut: datetime, fin: datetime) -> dict | None:
        d = DialogueAbsence(debut, fin, self.projets(), self.projet_par_defaut(), self.icone_auto)
        if not self.modal(d):
            return None
        r = d.resultat()
        if r:
            c.ajouter_saisie(r['debut'], r['fin'], r['tache'], r['nature'])
            self.actualiser()
        return r

    def ouvrir_rapport(self, periode: str):
        self.ouvrir_rapport_dates(*rapport.bornes(periode))

    def ouvrir_rapport_dates(self, debut: date, fin: date):
        try:
            os.startfile(rapport.generer(debut, fin))
        except Exception:
            journaliser(traceback.format_exc())

    def choisir_rapport(self):
        if self.dialogue:
            return
        d = DialogueRapport(self.icone_auto)
        if self.modal(d) and d.bornes:
            self.ouvrir_rapport_dates(*d.bornes)

    def preparer_menu(self):
        try:
            enc = c.lire_en_cours()
            self.action_terminer.setVisible(bool(enc))
            self.action_annuler.setVisible(bool(enc))
            if enc:
                self.action_terminer.setText(f'Terminer : {enc.tache}…')
            pause = c.lire_pause_en_cours()
            self.action_pause.setText(f'Reprendre le suivi (en pause depuis {pause:%H:%M})' if pause
                                      else 'Mettre le suivi en pause')
            actuel = self.projet_par_defaut()
            self.sous_menu.setTitle(f'Je travaille sur : {actuel}' if actuel else 'Je travaille sur…')
            sm = self.sous_menu
            sm.clear()
            for p in self.projets()[:12]:
                a = sm.addAction(p, lambda p=p: self.changer_projet(p))
                a.setCheckable(True)
                a.setChecked(p == actuel)
            sm.addSeparator()
            sm.addAction('Autre projet…', self.choisir_projet)
            sm.addAction('Changer depuis… (changement oublié)', self.changer_depuis)
            a = sm.addAction('Aucun : classement automatique', lambda: self.changer_projet(''))
            a.setCheckable(True)
            a.setChecked(not actuel)
        except Exception:
            journaliser(traceback.format_exc())

    def clic_icone(self, raison):
        if raison == QtWidgets.QSystemTrayIcon.Trigger:
            if self.fenetre.isVisible():
                self.fenetre.hide()
            else:
                self.fenetre.afficher()

    def quitter(self):
        self.minuteur.stop()
        self.tray.hide()
        QtWidgets.QApplication.quit()


def creer_application() -> QtWidgets.QApplication:
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    famille = 'Montserrat' if 'Montserrat' in QtGui.QFontDatabase().families() else 'Segoe UI'
    app.setFont(QtGui.QFont(famille, 9))
    app.setStyle('Fusion')
    palette = app.palette()
    palette.setColor(QtGui.QPalette.Highlight, QtGui.QColor(VERT_FONCE))   # sélection et focus en vert Triform
    app.setPalette(palette)
    app.setStyleSheet(STYLE)
    return app


def lancer_enregistreur() -> None:
    """Démarre l'enregistreur s'il ne tourne pas (il s'arrête seul s'il tourne déjà)."""
    if c.EXE:
        commande = [sys.executable, 'enregistreur']
    else:
        pythonw = Path(sys.executable).with_name('pythonw.exe')
        commande = [str(pythonw if pythonw.exists() else sys.executable), '-m', 'suivi_temps.enregistreur']
    subprocess.Popen(commande, cwd=str(Path(sys.executable).parent if c.EXE else c.RACINE),
                     creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NO_WINDOW, close_fds=True)


def rendre_icone_visible() -> None:
    """Windows range l'icône d'un nouveau programme dans le menu caché : on la met près de l'horloge,
    sauf si l'utilisateur a déjà fait un choix."""
    import winreg
    moi = os.path.normcase(os.path.abspath(sys.executable))
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r'Control Panel\NotifyIconSettings') as racine:
            for i in range(winreg.QueryInfoKey(racine)[0]):
                nom = winreg.EnumKey(racine, i)
                with winreg.OpenKey(racine, nom, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as k:
                    try:
                        chemin = winreg.QueryValueEx(k, 'ExecutablePath')[0]
                    except OSError:
                        continue
                    if os.path.normcase(chemin) != moi:
                        continue
                    try:
                        winreg.QueryValueEx(k, 'IsPromoted')
                    except OSError:
                        winreg.SetValueEx(k, 'IsPromoted', 0, winreg.REG_DWORD, 1)
    except OSError:
        pass


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--afficher', action='store_true', help="ouvre la fenêtre « Aujourd'hui » au démarrage")
    args = p.parse_args(argv)
    if c.EXE:
        from . import installer
        if not installer.est_exe_installe():   # exe téléchargé : il s'installe dans le profil puis se relance
            installer.installer()
            return

    verrou = win32.InstanceUnique(c.VERROU_ICONE)
    signal = win32.Signal(c.SIGNAL_AFFICHER)
    if verrou.deja_lancee:   # l'icône tourne déjà : on lui demande d'afficher sa fenêtre
        signal.envoyer()
        return
    sys.excepthook = lambda *e: journaliser(''.join(traceback.format_exception(*e)))
    lancer_enregistreur()
    app = creer_application()
    suivi = Suivi()
    suivi.verifier_pause_veille()
    suivi.actualiser()
    suivi.minuteur.start()
    QtCore.QTimer.singleShot(8000, rendre_icone_visible)
    ecoute = QtCore.QTimer(interval=400)
    ecoute.timeout.connect(lambda: signal.recu() and not suivi.dialogue and suivi.fenetre.afficher())
    ecoute.start()
    if args.afficher:
        suivi.fenetre.afficher()
    sys.exit(app.exec_())


if __name__ == '__main__':
    main()
