"""Original outline icons, rasterized on demand by Qt at two display scales."""

from functools import lru_cache

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

INK = "#191636"
LILAC = "#b2aaff"
MUTED = "#a5acbf"

_PATHS = {
    "downloads": "M12 3v12m-5-5 5 5 5-5M4 15v4q0 2 2 2h12q2 0 2-2v-4",
    "queue": "M4 5h16M4 11h9M4 17h6m5-5 6 4-6 4z",
    "library": "M4 4v16M8 4v16m4-16v16m3-15 5 14",
    "history": "M3 12a9 9 0 1 1 2.6 6.4M3 5v7h6m3-5v5l3.5 2",
    "sliders": "M3 7h5m5 0h8M3 17h9m5 0h4M13 7a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0M17 17a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0",
    "models": "m12 2 9 5v10l-9 5-9-5V7zM3 7l9 5 9-5m-9 5v10M7.5 4.5l9 5",
    "settings": "m9.5 4 .7-2h3.6l.7 2 2.2 1.2 2.2-.3 1.9 3.2-1.5 1.8v3.9l1.5 1.9-1.9 3.2-2.2-.3-2.2 1.3-.7 2.1h-3.6l-.7-2.1-2.2-1.3-2.2.3-1.9-3.2 1.5-1.9V9.9L3.2 8.1l1.9-3.2 2.2.3z M15.3 12a3.3 3.3 0 1 1-6.6 0 3.3 3.3 0 1 1 6.6 0",
    "keyboard": "M4 5h16q2 0 2 2v10q0 2-2 2H4q-2 0-2-2V7q0-2 2-2z M6 9h.1M10 9h.1M14 9h.1M18 9h.1M6 12h.1M10 12h.1M14 12h.1M18 12h.1M8 15h8",
    "folder": "M2 7q0-2 2-2h5l2 2h9q2 0 2 2v9q0 2-2 2H4q-2 0-2-2z M2 10h20",
    "open": "M13 4h7v7m0-7L10 14m0-9H6q-2 0-2 2v11q0 2 2 2h11q2 0 2-2v-4",
    "cloud": "M7 18a5 5 0 0 1-1.3-9.8A6.5 6.5 0 0 1 18 9a4.5 4.5 0 0 1 0 9z",
    "captions": "M4 5h16q2 0 2 2v10q0 2-2 2H4q-2 0-2-2V7q0-2 2-2z M10 10a2.5 2.5 0 1 0 0 4m8-4a2.5 2.5 0 1 0 0 4",
    "translate": "M3 6h12M9 3v3m4 0c-1 5-4 9-10 11M6 10q1 3 6 6m0 5 5-12 5 12m-8-4h6",
    "film": "M4 4h16q1 0 1 1v14q0 1-1 1H4q-1 0-1-1V5q0-1 1-1z M7 4v16M17 4v16M3 9h4m-4 6h4m10-6h4m-4 6h4",
    "style": "M5 8V5h14v3M12 5v14m-3 0h6",
    "link": "M10 13a5 5 0 0 0 7.3.1l3-3a5 5 0 0 0-7.1-7.1l-2 2M14 11a5 5 0 0 0-7.3-.1l-3 3a5 5 0 0 0 7.1 7.1l2-2",
    "paste": "M8 5H6q-2 0-2 2v12q0 2 2 2h12q2 0 2-2V7q0-2-2-2h-2M9 3h6q1 0 1 1v3H8V4q0-1 1-1zM8 12h8m-8 4h5",
    "file": "M6 2h8l5 5v14H5V2zM14 2v6h5M9 12h6m-6 4h4",
    "saved": "M6 4q0-1 1-1h10q1 0 1 1v17l-6-4-6 4z",
    "filter": "M3 5h18M6 12h12M9 19h6",
    "search": "M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0m-2 5 6 6",
    "more": "M4 12h.3M12 12h.3M20 12h.3",
    "play": "M6 4v16l14-8Z",
    "pause": "M7 5v14m10-14v14",
    "stop": "M5 5h14v14H5Z",
    "add": "M4 12h16M12 4v16",
    "right": "M4 12h16m-6-6 6 6-6 6",
    "up": "m6 15 6-6 6 6",
    "down": "m6 9 6 6 6-6",
    "close": "m6 6 12 12M6 18 18 6",
    "info": "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 11v5m0-9v.25",
    "pulse": "M2 12h5l3-8 4 16 3-8h5",
    "clock": "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 7v5l3.5 2",
    "edit": "M4 16 16 4q1.5-1.5 3 0l1 1q1.5 1.5 0 3L8 20l-5 1zm10-10 4 4",
    "check": "m4 12 5 5L20 6",
    "retry": "M4 10a8.5 8.5 0 1 1 .6 6M4 4v6h6",
    "panel": "M4 4h16q1 0 1 1v14q0 1-1 1H4q-1 0-1-1V5q0-1 1-1z M9 4v16",
    "range": "M7 4H4v16h3M17 4h3v16h-3M8 12h8",
    "list": "M4 6h.5M9 6h11M4 12h.5M9 12h11M4 18h.5M9 18h11",
    "inbox": "M3 12l4-8h10l4 8v7q0 1-1 1H4q-1 0-1-1zM3 12h5l2 3h4l2-3h5",
}


@lru_cache(maxsize=160)
def icon(name, color=MUTED, size=18):
    path = _PATHS[name]
    stroke = 3.5 if name in {"more", "pause"} else 1.8
    fill = color if name in {"play", "stop"} else "none"
    # Load QtSvg explicitly so the image and icon plugins can also resolve
    # Qt6Svg.dll when Windows starts pythonw without a Qt directory on PATH.
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
           f'<path fill="{fill}" stroke="{color}" stroke-width="{stroke}" stroke-linecap="round" '
           f'stroke-linejoin="round" d="{path}"/></svg>')
    renderer = QSvgRenderer(svg.encode())
    result = QIcon()
    for scale in (1, 2):
        pixels = size * scale
        pixmap = QPixmap(pixels, pixels)
        pixmap.fill(Qt.GlobalColor.transparent)
        with QPainter(pixmap) as painter:
            renderer.render(painter)
        pixmap.setDevicePixelRatio(scale)
        result.addPixmap(pixmap)
    return result


def decorate(button, name, color=MUTED, size=16):
    button.setIcon(icon(name, color, size))
    button.setIconSize(QSize(size, size))
    return button
