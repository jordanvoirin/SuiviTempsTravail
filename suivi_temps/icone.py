"""Icône près de l'horloge : temps du jour en direct, projet en cours, discussions et absences.

  - Survol : total du jour et projet en cours.
  - Clic gauche : fenêtre « Aujourd'hui » (temps par projet, choix du projet en cours).
  - Clic droit : je travaille sur ▸, discussions, rapports, règles.
  - Retour après 5 min sans clavier ni souris : « De retour ? » (discussion, réunion, téléphone,
    pause, toilettes, personnel).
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


def champ_heure(valeur: datetime) -> QtWidgets.QTimeEdit:
    t = QtWidgets.QTimeEdit(QtCore.QTime(valeur.hour, valeur.minute))
    t.setDisplayFormat('HH:mm')
    t.setMinimumWidth(78)
    return t


def avec_heure(jour: datetime, t: QtWidgets.QTimeEdit) -> datetime:
    q = t.time()
    return datetime.combine(jour.date(), datetime.min.time()).replace(hour=q.hour(), minute=q.minute())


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
    """Démarrer, terminer ou saisir après coup une discussion / réunion / téléphone."""
    NATURES = ['Discussion', 'Réunion', 'Téléphone', 'Autre hors ordinateur']

    def __init__(self, mode: str, debut: datetime, fin: datetime, projets: list[str], icone: QtGui.QIcon,
                 tache: str = '', nature: str = 'Discussion', note: str = '', message: str = ''):
        titres = {'demarrer': 'Démarrer une discussion / réunion', 'apres': 'Saisir une discussion passée',
                  'terminer': 'Terminer la discussion'}
        super().__init__(titres[mode], icone)
        self.mode, self.debut, self.fin = mode, debut, fin
        self.setMinimumWidth(440)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        if message:
            m = label(message, 'titre')
            m.setWordWrap(True)
            lay.addWidget(m)
        g = QtWidgets.QFormLayout()
        g.setHorizontalSpacing(12)
        self.cb = liste_projets(projets, tache)
        self.nature = QtWidgets.QComboBox()
        self.nature.addItems(self.NATURES)
        self.nature.setCurrentText(nature if nature in self.NATURES else 'Discussion')
        self.note = QtWidgets.QLineEdit(note)
        self.t_debut, self.t_fin = champ_heure(debut), champ_heure(fin)
        heures = QtWidgets.QHBoxLayout()
        heures.addWidget(self.t_debut)
        if mode == 'demarrer':
            heures.addWidget(label("tu peux avancer l'heure si ça a commencé plus tôt", 'discret'))
        else:
            heures.addWidget(label('à', 'libelle'))
            heures.addWidget(self.t_fin)
        heures.addStretch()
        for texte, w in (('Projet', self.cb), ('Nature', self.nature), ('Note (facultatif)', self.note)):
            g.addRow(label(texte, 'libelle'), w)
        g.addRow(label('De', 'libelle'), heures)
        lay.addLayout(g)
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

    def valider(self):
        if not self.cb.currentText().strip():
            QtWidgets.QMessageBox.information(self, 'Suivi du temps', 'Indique le projet.')
            return
        if self.mode != 'demarrer' and self.t_fin.time() <= self.t_debut.time():
            QtWidgets.QMessageBox.information(self, 'Suivi du temps', "L'heure de fin doit être après l'heure de début.")
            return
        self.accept()

    def resultat(self) -> dict:
        return {'tache': self.cb.currentText().strip(), 'nature': self.nature.currentText(),
                'note': self.note.text().strip(), 'debut': avec_heure(self.debut, self.t_debut),
                'fin': avec_heure(self.fin, self.t_fin)}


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


# ---------- Fenêtre « Aujourd'hui » ----------
class FenetreJour(QtWidgets.QWidget):
    def __init__(self, app: 'Suivi'):
        super().__init__(None, Qt.Tool | Qt.WindowStaysOnTopHint)
        self.app = app
        self.setObjectName('fenetre')
        self.setWindowTitle("Suivi du temps – aujourd'hui")
        self.setWindowIcon(app.icone_auto)
        self.resize(440, 520)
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
        auto = bouton('Auto', False, 'Aucun projet choisi : classement automatique selon les fenêtres')
        hb.addWidget(changer)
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
        hp = QtWidgets.QHBoxLayout(pied)
        hp.setContentsMargins(10, 8, 10, 8)
        self.discussion = bouton('Discussion / réunion…')
        apres, rap = bouton('Saisie après coup…', False), bouton('Rapport', False)
        for b in (self.discussion, apres, rap):
            hp.addWidget(b)
        hp.addStretch()
        lay.addWidget(pied)

        changer.clicked.connect(lambda: self.cb.currentText().strip() and app.changer_projet(self.cb.currentText()))
        auto.clicked.connect(lambda: app.changer_projet(''))
        self.cb.activated[str].connect(app.changer_projet)   # choix dans la liste
        self.cb.lineEdit().returnPressed.connect(lambda: app.changer_projet(self.cb.currentText()))
        self.discussion.clicked.connect(lambda: app.terminer_discussion() if c.lire_en_cours() else app.demarrer_discussion())
        apres.clicked.connect(app.discussion_passee)
        rap.clicked.connect(lambda: app.ouvrir_rapport('Aujourdhui'))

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

    def mettre_a_jour(self, en_cours: str, t: c.Totaux, courant: set[str], discussion: bool):
        self.en_cours.setText(en_cours)
        self.discussion.setText('Terminer la discussion' if discussion else 'Discussion / réunion…')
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
        self.fenetre = FenetreJour(self)
        self.tray = QtWidgets.QSystemTrayIcon(self.icone_auto)
        self.menu = QtWidgets.QMenu()
        m = self.menu
        a = m.addAction("Aujourd'hui…", self.fenetre.afficher)
        f = a.font()
        f.setBold(True)
        a.setFont(f)
        self.sous_menu = m.addMenu('Je travaille sur…')
        m.addSeparator()
        m.addAction('Démarrer une discussion / réunion…', self.demarrer_discussion)
        self.action_terminer = m.addAction('Terminer la discussion…', self.terminer_discussion)
        self.action_annuler = m.addAction('Annuler la discussion en cours…', self.annuler_discussion)
        m.addAction('Saisir une discussion passée…', self.discussion_passee)
        m.addAction('Annuler la dernière saisie…', self.annuler_derniere_saisie)
        m.addSeparator()
        m.addAction('Rapport du jour', lambda: self.ouvrir_rapport('Aujourdhui'))
        m.addAction('Rapport de la semaine', lambda: self.ouvrir_rapport('Semaine'))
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
        if d:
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
        self.tray.setToolTip(f"Aujourd'hui {c.format_duree(self.totaux.total)} · {en_cours}"[:127])
        if self.fenetre.isVisible():
            courant = {self.tache_courante} | ({d.tache} if d else set())
            self.fenetre.mettre_a_jour(en_cours, self.totaux, courant, bool(d))

    def battement(self):
        if self.dialogue:
            return
        try:
            self.tick += 1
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

    def changer_projet(self, projet: str):
        projet = (projet or '').strip()
        if projet == self.projet_par_defaut():
            return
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
        try:
            os.startfile(rapport.generer(*rapport.bornes(periode)))
        except Exception:
            journaliser(traceback.format_exc())

    def preparer_menu(self):
        try:
            enc = c.lire_en_cours()
            self.action_terminer.setVisible(bool(enc))
            self.action_annuler.setVisible(bool(enc))
            if enc:
                self.action_terminer.setText(f'Terminer : {enc.tache}…')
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
