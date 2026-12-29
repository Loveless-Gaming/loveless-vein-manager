# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
"""The Loveless Gaming look, built from the user's choices (look.py). Colours are module names (theme.BONE ...) that apply_theme
swaps, so painting code always reads the current ones. BONE is the text colour and NIGHT the background in every theme."""
import os, sys

from PySide6.QtGui import QColor, QFont, QIcon, QPalette

from .look import DEFAULT

PALETTES = {
    'night': dict(NIGHT='#0E0F13', SLATE='#16181F', BAND='#1B1E27', LINE='#2B2E3A', RAISED='#2B2E3A', HOVER='#3A3E4C', EDGE='#777A89',
                  BONE='#E9E7E2', ASH='#A9ABB8', DIM='#82859A', EMBER='#FF5B3A', EMBER2='#FF7657', INK='#180703', AMBER='#FFB347', PICK='#3A231E',
                  GOOD='#6FCF7C', WARN='#FFB347', BAD='#FF7A6B', INFO='#7FB4E8'),
    'day': dict(NIGHT='#F3F0EA', SLATE='#FFFFFF', BAND='#E7E2D8', LINE='#CBC5B8', RAISED='#E4DFD4', HOVER='#D6D0C2', EDGE='#77746B',
                BONE='#1B1C22', ASH='#4D4F5C', DIM='#6B6D78', EMBER='#B93415', EMBER2='#9C2A0F', INK='#FFFFFF', AMBER='#8A4B00', PICK='#FADFD6',
                GOOD='#1C6429', WARN='#7F4600', BAD='#A8201A', INFO='#1C5488'),
    'contrast': dict(NIGHT='#000000', SLATE='#000000', BAND='#1E1E1E', LINE='#8C8C8C', RAISED='#1E1E1E', HOVER='#3C3C3C', EDGE='#FFFFFF',
                     BONE='#FFFFFF', ASH='#E6E6E6', DIM='#B4B4B4', EMBER='#FFD400', EMBER2='#FFE45C', INK='#000000', AMBER='#00E5FF', PICK='#333300',
                     GOOD='#7CFF8A', WARN='#FFD400', BAD='#FFB3AB', INFO='#8CCBFF')}
# blue, yellow and vermilion stay apart for the common kinds of colour blindness
SAFE = {'night': dict(GOOD='#6DB9FF', WARN='#F0E442', BAD='#FF9455', INFO='#B9BCC9'),
        'day': dict(GOOD='#00508C', WARN='#6B5200', BAD='#A33B00', INFO='#4D4F5C'),
        'contrast': dict(GOOD='#7CC7FF', WARN='#FFF04D', BAD='#FFB27A', INFO='#E6E6E6')}
globals().update(PALETTES['night'])                           # NIGHT, SLATE, ... until a theme is applied
SCALE, ROOMY, ART, NAME = 1.0, False, True, 'night'

CSS = '''
QWidget { background: %(NIGHT)s; color: %(BONE)s; }
QLabel, QCheckBox, QRadioButton, QWidget#clear, QScrollArea#clear { background: transparent; }
QLabel#title { font-size: %(big)s; font-weight: bold; }
QLabel#name { font-size: %(name)s; font-weight: bold; }
QLabel#sub { color: %(ASH)s; }
QLabel#head { color: %(ASH)s; font-weight: bold; }
QLabel#chip { background: %(SLATE)s; border: 1px solid %(LINE)s; border-radius: 6px; padding: %(p4)s %(p10)s; }
QLabel#key { background: %(RAISED)s; border: 1px solid %(EDGE)s; border-radius: 4px; padding: %(p2)s %(p6)s; }
QFrame#panel, QFrame#bar, QScrollArea#panel { background: %(SLATE)s; border: 1px solid %(LINE)s; border-radius: 6px; }
QWidget#side, QWidget#top { background: %(SLATE)s; }
QMenu, QToolTip { background: %(SLATE)s; color: %(BONE)s; border: 1px solid %(EDGE)s; padding: %(p4)s; }
QMenu::item { padding: %(p6)s %(p18)s; }
QMenu::item:selected { background: %(PICK)s; color: %(BONE)s; }
QTabWidget::pane { border: 1px solid %(LINE)s; top: -1px; }
QTabBar::tab { background: %(NIGHT)s; color: %(ASH)s; padding: %(p6)s %(p14)s; border: 2px solid transparent; }
QTabBar::tab:hover { color: %(BONE)s; }
QTabBar::tab:selected { color: %(BONE)s; border-bottom: 3px solid %(EMBER)s; }
QTabBar::tab:focus { border: 2px solid %(AMBER)s; }
QTableView, QTreeView, QListView, QPlainTextEdit, QLineEdit, QComboBox, QSpinBox {
  background: %(SLATE)s; border: 2px solid %(LINE)s; border-radius: 6px; selection-background-color: %(PICK)s; selection-color: %(BONE)s; }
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
QPushButton, QToolButton { background: %(RAISED)s; border: 1px solid %(EDGE)s; border-radius: 6px; padding: %(p6)s %(p14)s; margin: 1px; }
QPushButton:hover, QToolButton:hover { background: %(HOVER)s; }
QPushButton:disabled, QToolButton:disabled { color: %(DIM)s; background: %(SLATE)s; border: 1px solid %(LINE)s; }
QPushButton#primary { background: %(EMBER)s; color: %(INK)s; border: 1px solid %(EMBER)s; font-weight: bold; }
QPushButton#primary:hover { background: %(EMBER2)s; }
QPushButton#primary:focus { border: 2px solid %(BONE)s; margin: 0; }
QPushButton#primary:disabled { background: %(RAISED)s; color: %(DIM)s; border: 1px solid %(LINE)s; }
QPushButton#play { background: %(EMBER)s; color: %(INK)s; border: 1px solid %(EMBER)s; font-weight: bold; font-size: %(name)s; padding: %(p6)s %(p24)s; }
QPushButton#play:hover { background: %(EMBER2)s; }
QPushButton#play:focus { border: 2px solid %(BONE)s; margin: 0; }
QPushButton#play:disabled { background: %(RAISED)s; color: %(DIM)s; border: 1px solid %(LINE)s; }
QToolButton::menu-indicator { image: none; width: 0; }
QPushButton#nav { background: transparent; border: 2px solid transparent; border-left: 4px solid transparent; border-radius: 6px; text-align: left;
  padding: %(p8)s %(p10)s; color: %(ASH)s; margin: 0; }
QPushButton#nav:hover { background: %(BAND)s; color: %(BONE)s; }
QPushButton#nav:checked { background: %(PICK)s; color: %(BONE)s; border-left: 4px solid %(EMBER)s; font-weight: bold; }
QPushButton#nav:focus { border: 2px solid %(AMBER)s; }
QCheckBox { spacing: %(p8)s; padding: %(p2)s; border: 2px solid transparent; border-radius: 4px; }
QCheckBox:focus, QRadioButton:focus { border: 2px solid %(AMBER)s; }
QCheckBox::indicator { width: %(box)s; height: %(box)s; border: 2px solid %(EDGE)s; border-radius: 4px; background: %(NIGHT)s; }
QCheckBox::indicator:hover { border: 2px solid %(AMBER)s; }
QCheckBox::indicator:checked { background: %(EMBER)s; border: 2px solid %(EMBER)s; image: url("%(check)s"); }
QScrollBar:vertical { background: %(NIGHT)s; width: %(p14)s; margin: 0; }
QScrollBar:horizontal { background: %(NIGHT)s; height: %(p14)s; margin: 0; }
QScrollArea#menu, QScrollArea#menu > QWidget { background: %(SLATE)s; }
QScrollArea#menu QScrollBar:vertical { background: %(SLATE)s; width: %(p8)s; }
QScrollBar::handle { background: %(EDGE)s; border-radius: 5px; min-height: 28px; min-width: 28px; margin: 2px; }
QScrollBar::handle:hover { background: %(ASH)s; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QSplitter::handle { background: %(NIGHT)s; }
QStatusBar { color: %(ASH)s; }
QProgressBar { background: %(NIGHT)s; border: 1px solid %(EDGE)s; border-radius: 4px; min-height: %(p8)s; max-height: %(p8)s; }
QProgressBar::chunk { background: %(EMBER)s; border-radius: 3px; }
QProgressBar[calm="true"]::chunk { background: %(EDGE)s; }
QFrame#card { background: %(SLATE)s; border: 1px solid %(LINE)s; border-radius: 8px; }
QFrame#card:hover { border: 1px solid %(EDGE)s; }
QFrame#notice { background: %(BAND)s; border: 1px solid %(EDGE)s; border-left: 5px solid %(INFO)s; border-radius: 6px; }
QFrame#notice[tone="good"] { border-left: 5px solid %(GOOD)s; }
QFrame#notice[tone="warn"] { border-left: 5px solid %(WARN)s; }
QFrame#notice[tone="bad"] { border-left: 5px solid %(BAD)s; }
QPushButton#flat { background: transparent; border: 1px solid transparent; color: %(ASH)s; padding: %(p4)s %(p8)s; }
QPushButton#flat:hover { background: %(HOVER)s; color: %(BONE)s; }
QPushButton#flat:focus { border: 2px solid %(AMBER)s; }
QPushButton#tile { background: %(SLATE)s; border: 1px solid %(LINE)s; border-radius: 8px; text-align: left; padding: %(p14)s; font-size: %(name)s; }
QPushButton#tile:hover { background: %(BAND)s; border: 1px solid %(EDGE)s; }
QPushButton#tile:focus { border: 2px solid %(AMBER)s; }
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


def colours(look):
    c = dict(PALETTES[look['theme']])
    if look['safe_colours']:
        c.update(SAFE[look['theme']])
    return c


def apply_theme(app, look=None):
    global SCALE, ROOMY, ART, NAME
    look = dict(DEFAULT, **(look or {}))
    c = colours(look)
    globals().update(c)
    SCALE, ROOMY, NAME = look['size'] / 100, look['roomy'], look['theme']
    ART = look['art'] and NAME != 'contrast'
    app.setStyle('Fusion')
    f = QFont('Verdana' if look['clear_font'] else 'Segoe UI')
    f.setPointSizeF((9.5 if look['clear_font'] else 10) * SCALE)
    f.setWeight(QFont.Weight.DemiBold if look['bold'] else QFont.Weight.Normal)
    app.setFont(f)
    p = QPalette()
    R = QPalette.ColorRole
    for role, k in ((R.Window, 'NIGHT'), (R.Base, 'SLATE'), (R.AlternateBase, 'NIGHT'), (R.Button, 'SLATE'), (R.ToolTipBase, 'SLATE'),
                    (R.WindowText, 'BONE'), (R.Text, 'BONE'), (R.ButtonText, 'BONE'), (R.ToolTipText, 'BONE'), (R.PlaceholderText, 'ASH'),
                    (R.Highlight, 'PICK'), (R.HighlightedText, 'BONE'), (R.Link, 'AMBER')):
        p.setColor(role, QColor(c[k]))
    p.setColor(QPalette.ColorGroup.Disabled, R.Text, QColor(c['DIM']))
    app.setPalette(p)
    sizes = {'p%d' % n: '%dpx' % px(n) for n in (2, 4, 6, 8, 10, 14, 18, 24)}
    check = 'check-light.png' if c['INK'] == '#FFFFFF' else 'check.png'
    app.setStyleSheet(CSS % dict(c, **sizes, box='%dpx' % px(16), big='%.1fpt' % (17 * SCALE), name='%.1fpt' % (13 * SCALE),
                                 check=resource('assets', check).replace('\\', '/'),
                                 arrow=resource('assets', 'arrow-dark.png' if c['NIGHT'] > '#8' else 'arrow.png').replace('\\', '/')))
    ico = resource('assets', 'icon.ico')
    if os.path.isfile(ico):
        app.setWindowIcon(QIcon(ico))
