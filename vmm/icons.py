# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
"""Our own line icons, drawn in the current theme colours (24 x 24, stroke only)."""
from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import QGuiApplication, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

SHAPES = {
    'mods': '<path d="M4 8l8-4 8 4v8l-8 4-8-4z"/><path d="M4 8l8 4 8-4M12 12v8"/>',                      # a crate
    'discover': '<circle cx="12" cy="12" r="9"/><path d="M15.5 8.5l-2 5-5 2 2-5z"/>',                      # a compass
    'home': '<path d="M12 3c1 4 5 6 5 10.500a5 5 0 0 1-10 0c0-2 1-3 2-4 .3 1.500 1 2 1.500 2C11 9 10.500 6 12 3z"/><path d="M5 21h14"/>',   # a campfire
    'downloads': '<path d="M12 4v11M7.5 10.5L12 15l4.5-4.5M5 20h14"/>',
    'updates': '<path d="M20 11a8 8 0 0 0-14.500-3.500L4 9M4 4.500V9h4.500M4 13a8 8 0 0 0 14.500 3.500L20 15M20 19.500V15h-4.500"/>',
    'bell': '<path d="M6 16.500V11a6 6 0 0 1 12 0v5.500l1.500 1.500h-15z"/><path d="M10 20.500a2 2 0 0 0 4 0"/>',
    'health': '<rect x="4" y="7" width="16" height="13" rx="2"/><path d="M9 7V4h6v3M12 10.5v6M9 13.5h6"/>',    # a first aid case
    'saves': '<path d="M4 11l8-7 8 7v9H4z"/><path d="M10 20v-6h4v6"/>',                                    # the safehouse
    'history': '<path d="M4 12a8 8 0 1 0 2.5-5.8L4 8.5"/><path d="M4 4v4.5h4.5M12 8v4.5l3 2"/>',
    'tune': '<path d="M5 7h8M17 7h2M5 12h2M11 12h8M5 17h6M15 17h4"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="12" r="2"/><circle cx="13" cy="17" r="2"/>',
    'options': '<path d="M2.5 12S6 5.5 12 5.5 21.500 12 21.500 12 18 18.500 12 18.500 2.500 12 2.500 12z"/><circle cx="12" cy="12" r="2.800"/>',   # an eye
    'advanced': '<path d="M14.500 6.500a4 4 0 0 1 5-1l-2.700 2.700 2 2L21.500 7.500a4 4 0 0 1-5.500 4.700L8.500 19.700a2 2 0 0 1-3-3L13 9.200a4 4 0 0 1 1.500-2.700z"/>',
    'play': '<path d="M7 4.500v15l12-7.500z" fill="{c}"/>',
}


def pixmap(name, colour, size):
    dpr = max((s.devicePixelRatio() for s in QGuiApplication.screens()), default=1)
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{c}" stroke-width="1.8" stroke-linecap="round" '
           'stroke-linejoin="round">%s</svg>' % SHAPES[name]).replace('{c}', colour)
    pm = QPixmap(QSize(round(size * dpr), round(size * dpr)))
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    QSvgRenderer(QByteArray(svg.encode())).render(p, QRectF(0, 0, pm.width(), pm.height()))
    p.end()
    pm.setDevicePixelRatio(dpr)
    return pm


def icon(name, colour, size):
    return QIcon(pixmap(name, colour, size))
