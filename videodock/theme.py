"""Shared desktop colors and lightweight, code-native UI assets."""

import os
from pathlib import Path

from PySide6.QtGui import QColor, QFontDatabase, QPalette

ASSETS = Path(__file__).with_name("assets").as_posix()

STYLE = """
QWidget { color: #e6e8f2; font-family: 'Segoe UI'; font-size: 13px; }
QMainWindow, QDialog, QWidget#workspace { background: #101117; }
QWidget#workspace > QWidget { background: #101117; }
QLabel, QCheckBox, QRadioButton { background: transparent; }
QFrame#sidebar { background: #17181f; border-right: 1px solid #292b36; }
QLabel#brand { font-size: 21px; font-weight: 700; color: #f6f6fe; letter-spacing: -0.6px; }
QLabel#navSection { color: #9298af; font-size: 11px; font-weight: 600; letter-spacing: 1.2px; padding: 0 12px; }
QLabel#pageTitle { font-size: 25px; font-weight: 700; letter-spacing: -0.6px; color: #fafaff; }
QLabel#section, QLabel#modelTitle { font-size: 16px; font-weight: 600; color: #f1f2fb; }
QLabel#muted, QLabel#subtitle, QLabel#modelStatus { color: #a3a9bc; }
QLabel#modelStatus[ready="true"] { color: #6ee2bc; }
QLabel#summary { font-size: 13px; color: #c4c8db; }
QLabel#notice { color: #a7aec2; font-size: 12px; }
QLabel#metric { color: #9198ae; font-size: 12px; }
QLabel#selectionCount { color: #b4adff; font-size: 12px; font-weight: 600; }
QLabel#keycap { background: #272933; border: 1px solid #363948; border-radius: 5px; padding: 3px 8px; }
QLabel#thumbnail { border-radius: 6px; background: #2a2942; color: #bdb6eb; font-weight: 600; }
QFrame#monitors { border-top: 1px solid #282a35; }
QFrame#panel, QFrame#card, QFrame#sourceCard { background: #1a1c25; border: 1px solid #2d303e; border-radius: 12px; }
QFrame#divider { background: #303340; border: none; }
QFrame#options { background: #20222d; }
QPushButton { background: #292c38; border: 1px solid #393d4d; color: #e1e4f1; border-radius: 7px;
  padding: 7px 11px; font-weight: 500; }
QPushButton:hover { background: #34374a; border-color: #535a74; color: #ffffff; }
QPushButton:pressed { background: #20222d; }
QPushButton#subtle, QPushButton#iconButton, QPushButton#navAction {
  background: transparent; color: #b2b9cc; border: 1px solid transparent; }
QPushButton#subtle { padding: 5px 8px; }
QPushButton#precision { padding: 4px 9px; font-size: 12px; }
QPushButton#iconButton { padding: 2px; }
QPushButton#navAction { text-align: left; padding: 4px 11px; font-size: 14px; font-weight: 500; border-radius: 8px; }
QPushButton#navAction[compact="true"] { text-align: center; padding: 0; }
QPushButton#subtle:hover, QPushButton#iconButton:hover, QPushButton#navAction:hover {
  background: #282b37; color: #f8f9ff; }
QPushButton:checked:enabled, QPushButton#navAction:checked, QPushButton#playlistComparison:checked:enabled,
QPushButton#subtle:checked { background: #302d4d; color: #c4bcff; border-color: #433e6a; }
QPushButton#navAction:checked { border-color: transparent; font-weight: 600; }
QPushButton#primary { background: #aa9fff; color: #191636; font-weight: 600; border-color: #aa9fff; }
QPushButton#primary:hover { background: #beb5ff; border-color: #d2ccff; }
QPushButton#primary:pressed { background: #9689ef; }
QPushButton#secondary { color: #c6c0ff; background: #302e4b; border-color: #46416c; font-weight: 600; }
QPushButton#secondary:hover { background: #423d67; border-color: #756bb6; }
QPushButton#danger { color: #ffadb4; }
QPushButton:focus, QPushButton#navAction:focus, QPushButton#subtle:focus, QPushButton#iconButton:focus,
QPushButton#secondary:focus { border: 1px solid #a399fb; }
QPushButton#primary:focus { border: 1px solid #eeeaff; }
QPushButton:disabled, QPushButton#primary:disabled, QPushButton#secondary:disabled, QPushButton#danger:disabled {
  color: #8189a0; background: #21242e; border-color: #303341; }
QPushButton#subtle:disabled, QPushButton#iconButton:disabled { color: #70778d; background: transparent; }
QPushButton::menu-indicator { image: none; width: 0; }
QLineEdit, QPlainTextEdit, QTextEdit, QComboBox, QSpinBox, QDoubleSpinBox, QDateTimeEdit {
  background: #12141c; border: 1px solid #393d4e; border-radius: 7px; padding: 6px 9px;
  selection-background-color: #504a84; selection-color: #ffffff; }
QPlainTextEdit#links { font-size: 14px; padding: 6px 9px; border-radius: 8px; }
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QComboBox:focus, QSpinBox:focus,
QDoubleSpinBox:focus, QDateTimeEdit:focus { border-color: #a69afa; }
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QDateTimeEdit:disabled {
  color: #747d95; background: #191b23; border-color: #2d303c; }
QComboBox { padding-right: 27px; }
QComboBox::drop-down, QDateEdit::drop-down { border: 0; width: 26px; }
QComboBox::down-arrow, QDateEdit::down-arrow { image: url(@ASSETS@/chevron-down.svg); width: 12px; height: 12px; }
QComboBox QAbstractItemView { background: #222532; border: 1px solid #434758;
  selection-background-color: #3c385f; selection-color: #ffffff; outline: 0; }
QComboBox QAbstractItemView::item { min-height: 27px; }
QComboBox QAbstractItemView::item:disabled { color: #828ba0; }
QSpinBox::up-button, QDoubleSpinBox::up-button { subcontrol-origin: border; subcontrol-position: top right;
  width: 23px; border: 0; }
QSpinBox::down-button, QDoubleSpinBox::down-button { subcontrol-origin: border; subcontrol-position: bottom right;
  width: 23px; border: 0; }
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow { image: url(@ASSETS@/chevron-up.svg); width: 10px; height: 10px; }
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow { image: url(@ASSETS@/chevron-down.svg); width: 10px; height: 10px; }
QTableView { background: #171922; alternate-background-color: #1a1c26;
  border: 1px solid #2e3240; border-radius: 8px; gridline-color: #2b2f3d;
  selection-background-color: #363556; selection-color: #ffffff; outline: 0; }
QTableView::item { padding: 0 6px; border: 0; border-bottom: 1px solid #242734; }
QTableView::item:selected { background: #363556; color: #ffffff; }
QTableView::item:hover:!selected { background: #242735; }
QHeaderView { background: #20232e; }
QHeaderView::section { background: #222530; border: 0; border-bottom: 1px solid #313544;
  padding: 6px 5px; color: #b8bed2; font-size: 12px; font-weight: 600; }
QHeaderView::section:hover { background: #2e3241; color: #eeeff9; }
QProgressBar { border: 0; border-radius: 4px; background: #2e3243; text-align: center;
  min-height: 16px; color: #ffffff; margin: 5px; }
QProgressBar::chunk { background: #655da8; border-radius: 4px; }
QTabWidget::pane { border: 0; }
QTabBar::tab { padding: 8px 13px; margin: 0 6px 7px 0; background: transparent;
  color: #9fa8bf; border: 0; border-bottom: 2px solid transparent; font-weight: 500; }
QTabBar::tab:hover { color: #e4e5fa; background: #242632; }
QTabBar::tab:selected { color: #beb5ff; border-bottom-color: #a69aff; font-weight: 600; }
QTabBar::tear { width: 0; }
QCheckBox { spacing: 8px; background: transparent; }
QCheckBox::indicator, QListWidget::indicator, QTableView::indicator {
  width: 15px; height: 15px; border: 1px solid #62687e; border-radius: 4px; background: #13151e; }
QCheckBox::indicator:checked, QListWidget::indicator:checked, QTableView::indicator:checked {
  background: #aa9fff; border-color: #aa9fff; image: url(@ASSETS@/check.svg); }
QCheckBox::indicator:focus { border-color: #d4ceff; }
QCheckBox:disabled { color: #788096; }
QCheckBox::indicator:disabled { border-color: #3d4353; background: #212431; }
QScrollArea { border: 0; background: transparent; }
QScrollArea > QWidget > QWidget { background: transparent; }
QSplitter::handle:vertical { image: url(@ASSETS@/grip.svg); }
QSplitter::handle:vertical:hover { background: #35334e; border-radius: 4px; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle { background: #42475c; border-radius: 4px; min-height: 26px; min-width: 26px; }
QScrollBar::handle:hover { background: #656d87; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QListWidget { background: #14161f; border: 1px solid #373b4c; border-radius: 7px; padding: 4px; }
QListWidget::item { padding: 5px; }
QListWidget::item:selected { background: #383659; color: #ffffff; }
QWidget#emptyState { background: transparent; }
QLabel#emptyTitle { color: #e0e3f2; font-size: 15px; font-weight: 600; }
QLabel#emptyDetail { color: #9ea6bf; font-size: 13px; }
QMenu { background: #20222d; border: 1px solid #383c4d; padding: 5px; }
QMenu::item { padding: 7px 20px 7px 24px; border-radius: 5px; }
QMenu::item:selected { background: #3a3758; }
QMenu::item:disabled { color: #80869a; }
QMenu::separator { height: 1px; margin: 4px 8px; background: #383c4d; }
QToolTip { background: #2b2d3c; color: #f3f4ff; border: 1px solid #50556b; padding: 6px; }
""".replace("@ASSETS@", ASSETS)


def apply_palette(application):
    """Keep popup menus and Qt dialogs readable alongside the styled window."""
    # Qt's offscreen Windows plugin has no system font discovery. Give all
    # offscreen launchers the same text metrics as the native desktop.
    if os.name == "nt" and application.platformName() == "offscreen" and not QFontDatabase.families():
        fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
        for name in ("segoeui.ttf", "segoeuib.ttf", "seguisb.ttf", "seguisym.ttf", "msjh.ttc", "msjhbd.ttc"):
            if (fonts / name).is_file():
                QFontDatabase.addApplicationFont(str(fonts / name))
    palette = QPalette()
    for role, color in {
        QPalette.ColorRole.Window: "#101117",
        QPalette.ColorRole.WindowText: "#e6e8f2",
        QPalette.ColorRole.Base: "#14161f",
        QPalette.ColorRole.AlternateBase: "#1a1c26",
        QPalette.ColorRole.Text: "#e6e8f2",
        QPalette.ColorRole.Button: "#292c38",
        QPalette.ColorRole.ButtonText: "#e6e8f2",
        QPalette.ColorRole.Highlight: "#403b66",
        QPalette.ColorRole.HighlightedText: "#ffffff",
        QPalette.ColorRole.PlaceholderText: "#929bb4",
        QPalette.ColorRole.ToolTipBase: "#2b2d3c",
        QPalette.ColorRole.ToolTipText: "#f3f4ff",
    }.items():
        palette.setColor(role, QColor(color))
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.WindowText, QPalette.ColorRole.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor("#8189a0"))
    if application.palette() != palette:
        application.setPalette(palette)


def status_color(status: str) -> QColor:
    if status in {"completed", "complete", "installed"}:
        return QColor("#8ce6c6")
    if status == "failed":
        return QColor("#ffaaaa")
    if status in {"partial", "waiting_model", "cancelled"}:
        return QColor("#eac389")
    if status in {"downloading", "captioning", "translating"}:
        return QColor("#9ecbff")
    return QColor("#afc0d5")
