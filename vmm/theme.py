# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
"""The Loveless Gaming look, built from the user's choices (look.py). Colours are module names (theme.BONE ...) that apply_theme
swaps, so painting code always reads the current ones. BONE is the text colour and NIGHT the background in every theme."""
import os, sys

from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QPalette

from .look import DEFAULT

# The colours of lovelessgaming.com ("war table"): teal windows, paper text, gold for what is current or switched on, red for the one main button.
# The red is only ever a surface with INK on it: as a line or a sign it would be too dark on the teal.
# FRAME is a window's double line; HI and LO, REDHI and REDLO are the light and dark edges of the teal and the red buttons.
PALETTES = {
    'night': dict(NIGHT='#0C1B21', SLATE='#17313B', BAND='#21444F', LINE='#2F5F5E', FRAME='#5F8F8D', RAISED='#2F5F5E', HOVER='#376C6A', EDGE='#7FB3AC',
                  BONE='#F2F0D8', ASH='#BCD0C6', DIM='#8FA8A2', EMBER='#C23A1C', EMBER2='#CC4122', INK='#FFFFFF', AMBER='#FFD84D', PICK='#275059',
                  HI='#7FB3AC', LO='#1C3D3F', REDHI='#FF8F6A', REDLO='#86230D', GOOD='#9BE27C', WARN='#FFC15E', BAD='#FFA283', INFO='#8FD0E8'),
    'day': dict(NIGHT='#E4E3CB', SLATE='#F7F5E4', BAND='#DCE3D3', LINE='#A9BFB4', FRAME='#5F8F8D', RAISED='#CBDDD5', HOVER='#B7D0C7', EDGE='#4C7775',
                BONE='#0C1B21', ASH='#2C474C', DIM='#5A7072', EMBER='#A92F14', EMBER2='#8A2510', INK='#FFFFFF', AMBER='#7A4E00', PICK='#F3E2A6',
                HI='#6F9A96', LO='#2F5F5E', REDHI='#C75A3E', REDLO='#5E1808', GOOD='#1C5522', WARN='#6B4100', BAD='#96200F', INFO='#144C75'),
    'contrast': dict(NIGHT='#000000', SLATE='#06141A', BAND='#0C222B', LINE='#A9D3CD', FRAME='#A9D3CD', RAISED='#0C222B', HOVER='#1F4450', EDGE='#FFFFFF',
                     BONE='#FFFFFF', ASH='#E6F0EA', DIM='#B4C4BE', EMBER='#FFE88A', EMBER2='#FFF1B8', INK='#000000', AMBER='#FFE88A', PICK='#143039',
                     HI='#FFFFFF', LO='#FFFFFF', REDHI='#FFFFFF', REDLO='#FFFFFF', GOOD='#9BFF8A', WARN='#FFD84D', BAD='#FFB9A6', INFO='#A5DBFF')}
# blue, yellow and vermilion stay apart for the common kinds of colour blindness
SAFE = {'night': dict(GOOD='#8CCBFF', WARN='#F0E442', BAD='#FFAA73', INFO='#CFDAD6'),
        'day': dict(GOOD='#00508C', WARN='#5F4900', BAD='#963600', INFO='#2C474C'),
        'contrast': dict(GOOD='#8CCFFF', WARN='#FFF04D', BAD='#FFB98A', INFO='#E6F0EA')}
globals().update(PALETTES['night'])                           # NIGHT, SLATE, ... until a theme is applied
SCALE, ROOMY, ART, NAME = 1.0, False, True, 'night'
HEAD, BODY, WIDE = 'Jersey 15', 'Atkinson Hyperlegible', 'Verdana'      # headings, reading, and the user's wider letters
PLAIN = False                                               # headings in the wide letters too
_fonts = []

CSS = '''
QWidget { background: %(NIGHT)s; color: %(BONE)s; }
QLabel, QCheckBox, QRadioButton, QWidget#clear, QScrollArea#clear { background: transparent; }
QLabel#title { font: %(hw)s %(big)s "%(hf)s"; }
QLabel#name { font: %(hw)s %(name)s "%(hf)s"; }
QLabel#sub { color: %(ASH)s; }
QLabel#head { color: %(ASH)s; font-weight: bold; }
QLabel#chip { background: %(NIGHT)s; border: 2px solid %(FRAME)s; padding: %(p4)s %(p10)s; }
QLabel#key { background: %(RAISED)s; border: 1px solid %(EDGE)s; padding: %(p2)s %(p6)s; }
QFrame#panel, QFrame#bar, QScrollArea#panel { background: %(SLATE)s; border: 5px double %(FRAME)s; }
QWidget#side { background: %(SLATE)s; }
QWidget#top { background: %(SLATE)s; border-bottom: 2px solid %(FRAME)s; }
QMenu, QToolTip { background: %(SLATE)s; color: %(BONE)s; border: 1px solid %(EDGE)s; padding: %(p4)s; }
QMenu::item { padding: %(p6)s %(p18)s; }
QMenu::item:selected { background: %(PICK)s; color: %(BONE)s; }
QTabWidget::pane { border: 1px solid %(LINE)s; top: -1px; }
QTabBar::tab { background: %(NIGHT)s; color: %(ASH)s; padding: %(p6)s %(p14)s; border: 2px solid transparent; }
QTabBar::tab:hover { color: %(BONE)s; }
QTabBar::tab:selected { color: %(BONE)s; border-bottom: 3px solid %(AMBER)s; }
QTabBar::tab:focus { border: 2px solid %(AMBER)s; }
QTableView, QTreeView, QListView, QPlainTextEdit, QLineEdit, QComboBox, QSpinBox {
  background: %(SLATE)s; border: 2px solid %(LINE)s; selection-background-color: %(PICK)s; selection-color: %(BONE)s; }
QLineEdit, QComboBox, QSpinBox { border: 1px solid %(EDGE)s; margin: 1px; }
QTableView::item { padding: %(p4)s %(p6)s; border-bottom: 1px solid %(LINE)s; }
QLineEdit, QComboBox, QSpinBox { padding: %(p6)s %(p8)s; }
QLineEdit { placeholder-text-color: %(ASH)s; }
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QPushButton:focus, QToolButton:focus, QListView:focus, QTableView:focus,
QTreeView:focus, QPlainTextEdit:focus { border: 2px solid %(AMBER)s; margin: 0; }
QComboBox::drop-down { border: 0; background: transparent; width: %(p24)s; }
QComboBox::down-arrow { image: url("%(arrow)s"); width: %(p10)s; height: %(p10)s; }
QComboBox QAbstractItemView { background: %(SLATE)s; }
QListView::item { padding: %(p4)s; }
QTreeView::item { padding: %(p4)s; }
QTreeView::item:selected, QTableView::item:selected, QListView::item:selected { background: %(PICK)s; color: %(BONE)s; }
QHeaderView::section { background: %(NIGHT)s; color: %(ASH)s; border: 0; border-bottom: 1px solid %(LINE)s; padding: %(p6)s; }
QTableCornerButton::section { background: %(NIGHT)s; }
QPushButton, QToolButton { background: %(RAISED)s; border: 2px solid %(LO)s; border-top-color: %(HI)s; border-left-color: %(HI)s; padding: %(p6)s %(p10)s; margin: 0; }
QPushButton:pressed, QToolButton:pressed { border: 2px solid %(HI)s; border-top-color: %(LO)s; border-left-color: %(LO)s; }
QPushButton:hover, QToolButton:hover { background: %(HOVER)s; }
QPushButton:disabled, QToolButton:disabled { color: %(DIM)s; background: %(SLATE)s; border: 2px solid %(LINE)s; }
QPushButton#primary, QPushButton#play { background: %(EMBER)s; color: %(INK)s; border: 2px solid %(REDLO)s; border-top-color: %(REDHI)s; border-left-color: %(REDHI)s; font-weight: bold; }
QPushButton#primary:pressed, QPushButton#play:pressed { border: 2px solid %(REDHI)s; border-top-color: %(REDLO)s; border-left-color: %(REDLO)s; }
QPushButton#primary:hover { background: %(EMBER2)s; }
QPushButton#primary:focus { border: 2px solid %(BONE)s; margin: 0; }
QPushButton#primary:disabled { background: %(SLATE)s; color: %(DIM)s; border: 2px solid %(LINE)s; }
QPushButton#play { font: %(hw)s %(name)s "%(hf)s"; padding: %(p6)s %(p18)s; }
QPushButton#play:hover { background: %(EMBER2)s; }
QPushButton#play:focus { border: 2px solid %(BONE)s; margin: 0; }
QPushButton#play:disabled { background: %(SLATE)s; color: %(DIM)s; border: 2px solid %(LINE)s; }
QToolButton::menu-indicator { image: none; width: 0; }
QPushButton#nav { background: transparent; border: 2px solid transparent; border-left: 5px solid transparent; text-align: left;
  padding: %(p8)s %(p10)s; color: %(ASH)s; margin: 0; }
QPushButton#nav:hover { background: %(BAND)s; color: %(BONE)s; }
QPushButton#nav:checked { background: %(PICK)s; color: %(BONE)s; border-left: 5px solid %(AMBER)s; font-weight: bold; }
QPushButton#nav:focus { border: 2px solid %(AMBER)s; }
QCheckBox { spacing: %(p8)s; padding: %(p2)s; border: 2px solid transparent; }
QCheckBox:focus, QRadioButton:focus { border: 2px solid %(AMBER)s; }
QCheckBox::indicator, QAbstractItemView::indicator { width: %(box)s; height: %(box)s; border: 2px solid %(EDGE)s; background: %(NIGHT)s; }
QCheckBox::indicator:hover, QAbstractItemView::indicator:hover { border: 2px solid %(AMBER)s; }
QCheckBox::indicator:checked, QAbstractItemView::indicator:checked { background: %(AMBER)s; border: 2px solid %(AMBER)s; image: url("%(check)s"); }
QScrollBar:vertical { background: %(NIGHT)s; width: %(p14)s; margin: 0; }
QScrollBar:horizontal { background: %(NIGHT)s; height: %(p14)s; margin: 0; }
QScrollArea#menu, QScrollArea#menu > QWidget { background: %(SLATE)s; }
QScrollArea#menu QScrollBar:vertical { background: %(SLATE)s; width: %(p8)s; }
QScrollBar::handle { background: %(EDGE)s; min-height: 28px; min-width: 28px; margin: 2px; }
QScrollBar::handle:hover { background: %(ASH)s; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QSplitter::handle { background: %(NIGHT)s; }
QStatusBar { color: %(ASH)s; }
QProgressBar { background: %(NIGHT)s; border: 1px solid %(EDGE)s; min-height: %(p8)s; max-height: %(p8)s; }
QProgressBar::chunk { background: %(AMBER)s; }
QProgressBar[calm="true"]::chunk { background: %(EDGE)s; }
QLabel#shot { background: %(BAND)s; }
QFrame#card { background: %(SLATE)s; border: 2px solid %(LINE)s; }
QFrame#card:hover { border: 2px solid %(EDGE)s; }
QFrame#notice { background: %(BAND)s; border: 1px solid %(EDGE)s; border-left: 5px solid %(INFO)s; }
QFrame#notice[tone="good"] { border-left: 5px solid %(GOOD)s; }
QFrame#notice[tone="warn"] { border-left: 5px solid %(WARN)s; }
QFrame#notice[tone="bad"] { border-left: 5px solid %(BAD)s; }
QPushButton#flat { background: transparent; border: 2px solid transparent; color: %(ASH)s; padding: %(p4)s %(p8)s; }
QPushButton#flat:hover { background: %(HOVER)s; color: %(BONE)s; }
QPushButton#flat:focus { border: 2px solid %(AMBER)s; }
QPushButton#tile { background: %(SLATE)s; border: 5px double %(FRAME)s; text-align: left; padding: %(p10)s; font: %(hw)s %(name)s "%(hf)s"; }
QPushButton#tile:hover { background: %(BAND)s; border: 5px double %(EDGE)s; }
QPushButton#tile:focus { border: 5px double %(AMBER)s; }
'''


def resource(*rel):
    return os.path.join(getattr(sys, '_MEIPASS', os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), *rel)


def px(n):
    """A length that grows with the text size."""
    return max(1, round(n * SCALE * (1.2 if ROOMY and n > 2 else 1)))


def mono():
    """The font for file lists and logs, at the user's text size."""
    f = QFont('Consolas')
    f.setPointSizeF(10 * SCALE)
    return f


def head(points):
    """The font of titles: the site's pixel letters, which have one weight, or the wide letters in bold."""
    f = QFont(WIDE if PLAIN else HEAD)
    f.setPointSizeF(points * SCALE * (1 if PLAIN else 1.3))
    f.setBold(PLAIN)
    return f


def load_fonts():
    """The fonts that travel with the program (SIL Open Font License, texts beside them), once per run."""
    if not _fonts:
        for n in ('Jersey15-Regular', 'AtkinsonHyperlegible-Regular', 'AtkinsonHyperlegible-Bold'):
            _fonts.append(QFontDatabase.addApplicationFont(resource('assets', 'fonts', n + '.ttf')))


def colours(look):
    c = dict(PALETTES[look['theme']])
    if look['safe_colours']:
        c.update(SAFE[look['theme']])
    return c


def apply_theme(app, look=None):
    global SCALE, ROOMY, ART, NAME, PLAIN
    look = dict(DEFAULT, **(look or {}))
    c = colours(look)
    globals().update(c)
    SCALE, ROOMY, NAME = look['size'] / 100, look['roomy'], look['theme']
    ART = look['art'] and NAME != 'contrast'
    PLAIN = look['clear_font']
    app.setStyle('Fusion')
    load_fonts()
    f = QFont([WIDE if PLAIN else BODY, 'Segoe UI'])
    f.setPointSizeF((9.5 if PLAIN else 10.5) * SCALE)
    f.setWeight(QFont.Weight.DemiBold if look['bold'] else QFont.Weight.Normal)
    app.setFont(f)
    for kind in ('QAbstractItemView', 'QHeaderView', 'QStatusBar', 'QMenu', 'QToolButton', 'QTipLabel', 'QMessageBox'):
        app.setFont(f, kind)                                  # Windows has its own fonts for these
    p = QPalette()
    R = QPalette.ColorRole
    for role, k in ((R.Window, 'NIGHT'), (R.Base, 'SLATE'), (R.AlternateBase, 'NIGHT'), (R.Button, 'SLATE'), (R.ToolTipBase, 'SLATE'),
                    (R.WindowText, 'BONE'), (R.Text, 'BONE'), (R.ButtonText, 'BONE'), (R.ToolTipText, 'BONE'), (R.PlaceholderText, 'ASH'),
                    (R.Highlight, 'PICK'), (R.HighlightedText, 'BONE'), (R.Link, 'AMBER')):
        p.setColor(role, QColor(c[k]))
    p.setColor(QPalette.ColorGroup.Disabled, R.Text, QColor(c['DIM']))
    app.setPalette(p)
    sizes = {'p%d' % n: '%dpx' % px(n) for n in (2, 4, 6, 8, 10, 14, 18, 24)}
    check = 'check-light.png' if c['NIGHT'] > '#8' else 'check.png'      # it sits on the gold
    app.setStyleSheet(CSS % dict(c, **sizes, box='%dpx' % px(16), big='%.1fpt' % head(17).pointSizeF(), name='%.1fpt' % head(13).pointSizeF(), hf=head(1).family(),
                                 hw='bold' if PLAIN else 'normal',
                                 check=resource('assets', check).replace('\\', '/'),
                                 arrow=resource('assets', 'arrow-dark.png' if c['NIGHT'] > '#8' else 'arrow.png').replace('\\', '/')))
    ico = resource('assets', 'icon.ico')
    if os.path.isfile(ico):
        app.setWindowIcon(QIcon(ico))
