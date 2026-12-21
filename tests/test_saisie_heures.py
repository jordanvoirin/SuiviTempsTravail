"""Saisie des heures au clavier (pavé numérique compris) : clic ou Tab, puis on tape par-dessus."""
import os
import sys
from datetime import date, datetime
from pathlib import Path

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
pytest.importorskip('PyQt5')
from PyQt5 import QtCore, QtGui, QtWidgets
from PyQt5.QtCore import Qt
from PyQt5.QtTest import QTest


@pytest.fixture
def ic(tmp_path, monkeypatch):
    monkeypatch.setenv('SUIVI_TEMPS_RACINE', str(tmp_path))
    import suivi_temps.icone as icone
    icone.app_test = icone.creer_application()
    return icone


def taper(champ, texte, pave=True):
    touches = {'.': Qt.Key_Period, ',': Qt.Key_Comma, ':': Qt.Key_Colon, 'h': Qt.Key_H}
    for ch in texte:
        k = touches.get(ch) or getattr(Qt, 'Key_' + ch)
        for t in (QtCore.QEvent.KeyPress, QtCore.QEvent.KeyRelease):
            QtWidgets.QApplication.sendEvent(champ, QtGui.QKeyEvent(t, k, Qt.KeypadModifier if pave else Qt.NoModifier, ch))


def cliquer(champ, position):
    fenetre = champ.window()
    fenetre.show()
    fenetre.activateWindow()
    QTest.qWaitForWindowActive(fenetre)
    le = champ.lineEdit()
    le.setCursorPosition(position)
    QTest.mouseClick(le, Qt.LeftButton, Qt.NoModifier, le.cursorRect().center())
    QTest.qWait(10)


@pytest.mark.parametrize('pave', [True, False])
@pytest.mark.parametrize('position', [0, 1])
@pytest.mark.parametrize('texte, attendu', [('0930', '09:30'), ('1415', '14:15'), ('930', '09:30'), ('9.30', '09:30'),
                                            ('9,30', '09:30'), ('14.15', '14:15'), ('14:15', '14:15'), ('8h05', '08:05'),
                                            ('0005', '00:05'), ('2359', '23:59')])
def test_clic_puis_heure_complete(ic, pave, position, texte, attendu):
    t = ic.champ_heure(datetime(2026, 12, 16, 16, 47))
    cliquer(t, position)
    taper(t, texte, pave)
    assert t.time().toString('HH:mm') == attendu


@pytest.mark.parametrize('position', [4, 5])
def test_clic_sur_les_minutes(ic, position):
    t = ic.champ_heure(datetime(2026, 12, 16, 16, 47))
    cliquer(t, position)
    taper(t, '05')
    assert t.time().toString('HH:mm') == '16:05'


def test_tab_puis_heure(ic):
    t = ic.champ_heure(datetime(2026, 12, 16, 16, 47))
    t.focusInEvent(QtGui.QFocusEvent(QtCore.QEvent.FocusIn, Qt.TabFocusReason))
    taper(t, '0930')
    assert t.time().toString('HH:mm') == '09:30'


@pytest.mark.parametrize('texte, attendu', [('0130', (1, 30)), ('1.30', (1, 30)), ('0045', (0, 45)), ('0.45', (0, 45))])
def test_duree_decale_la_fin(ic, texte, attendu):
    d = ic.DialogueSaisie('apres', datetime(2026, 12, 15, 9, 0), datetime(2026, 12, 15, 9, 20), [], QtGui.QIcon(), 'A')
    cliquer(d.duree, 0)
    taper(d.duree, texte)
    assert (d.duree.time().hour(), d.duree.time().minute()) == attendu
    debut, fin = d.bornes()
    assert (fin - debut).total_seconds() == attendu[0] * 3600 + attendu[1] * 60


def test_date(ic):
    for position, texte, attendu in ((0, '03', date(2026, 12, 3)), (6, '03', date(2026, 12, 3)), (9, '11', date(2026, 11, 15))):
        d = ic.champ_date(date(2026, 12, 15))
        cliquer(d, position)
        taper(d, texte)
        assert ic.date_de(d) == attendu, (position, d.text())


def test_dialogue_rapport(ic):
    from datetime import timedelta
    d = ic.DialogueRapport(QtGui.QIcon())
    d.du.setDate(QtCore.QDate(2026, 12, 14))
    assert ic.date_de(d.au) == date(2026, 12, 14)              # « jusqu'au » suit le jour choisi
    d.choisir(ic.date_de(d.du), ic.date_de(d.au))
    assert d.bornes == (date(2026, 12, 14), date(2026, 12, 14))
    d = ic.DialogueRapport(QtGui.QIcon())
    d.findChildren(QtWidgets.QPushButton)[1].click()           # « Hier »
    hier = date.today() - timedelta(days=1)
    assert d.bornes == (hier, hier)
