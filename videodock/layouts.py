"""Persistent table presentation and collapsible download panels."""

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QMenu, QPushButton, QVBoxLayout

from .i18n import tr
from .icons import decorate


class MemoryPreferences:
    closed = False

    def __init__(self):
        self.values = {}

    def preference(self, key, default=None):
        return self.values.get(key, default)

    def set_preference(self, key, value):
        self.values[key] = value


def panel_store(widget):
    while widget is not None:
        if hasattr(widget, "store"):
            return widget.store
        widget = widget.parent()
    return MemoryPreferences()


class ColumnResizeFilter(QObject):
    """Resize one logical column without letting Qt sort/move the header."""

    def __init__(self, header, layout):
        super().__init__(header)
        self.layout = layout
        self.drag_column = None

    def divider(self, x):
        header = self.parent()
        rtl = header.layoutDirection() == Qt.LayoutDirection.RightToLeft
        candidates = []
        visible = self.layout.visible_columns()
        for column in range(header.count()):
            if header.isSectionHidden(column) or column == visible[-1]:
                continue
            edge = header.sectionViewportPosition(column) + (0 if rtl else header.sectionSize(column))
            if 0 <= edge <= header.viewport().width() and abs(x - edge) <= 6:
                candidates.append((abs(x - edge), column))
        return min(candidates)[1] if candidates else None

    def resize(self, x):
        header = self.parent()
        direction = -1 if header.layoutDirection() == Qt.LayoutDirection.RightToLeft else 1
        width = self.start_width + round((x - self.start_x) * direction)
        self.layout.resize_pair(self.drag_column, width, self.start_widths)

    def finish(self):
        self.drag_column = None
        self.parent().viewport().unsetCursor()
        self.layout.save()

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind in (QEvent.Type.Resize, QEvent.Type.Show) and watched is self.layout.table.viewport():
            # A manual layout has no native stretch section to follow a new viewport.
            # Restore its proportions before the first paint, including after a restart.
            if self.layout.manual_columns and not self.layout.applying and self.drag_column is None:
                self.layout.reflow()
            else:
                self.layout.reflow_timer.start()
            return False
        if kind in (QEvent.Type.Hide, QEvent.Type.UngrabMouse):
            self.drag_column = None
            return False
        if kind not in (QEvent.Type.MouseButtonDblClick, QEvent.Type.MouseButtonPress,
                        QEvent.Type.MouseMove, QEvent.Type.MouseButtonRelease):
            return False
        header = self.parent()
        columns = self.layout.visible_columns()
        fixed_edge_event = (kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick)
                            and event.button() == Qt.MouseButton.LeftButton
                            or kind == QEvent.Type.MouseMove and event.buttons() == Qt.MouseButton.NoButton)
        if self.drag_column is None and columns and fixed_edge_event:
            last = columns[-1]
            edge = header.sectionViewportPosition(last)
            if header.layoutDirection() != Qt.LayoutDirection.RightToLeft:
                edge += header.sectionSize(last)
            if abs(event.position().x() - edge) <= 6:
                # Qt's native header would otherwise resize the outside edge.
                header.viewport().setCursor(Qt.CursorShape.ArrowCursor)
                return True
        if kind == QEvent.Type.MouseButtonDblClick and event.button() == Qt.MouseButton.LeftButton:
            column = self.divider(event.position().x())
            if column is not None:
                self.drag_column = None
                self.layout.fit_column(column)
                return True
        if kind == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            column = self.divider(event.position().x())
            if column is not None:
                self.start_x, self.start_width = event.position().x(), header.sectionSize(column)
                self.layout.begin_resize()
                self.start_widths = [header.sectionSize(c) for c in range(header.count())]
                self.drag_column = column
                header.viewport().setCursor(Qt.CursorShape.SplitHCursor)
                return True
        if kind == QEvent.Type.MouseMove:
            if self.drag_column is not None:
                self.resize(event.position().x())
                return True
            if event.buttons() == Qt.MouseButton.NoButton and self.divider(event.position().x()) is not None:
                header.viewport().setCursor(Qt.CursorShape.SplitHCursor)
                return True
            header.viewport().unsetCursor()
        if kind == QEvent.Type.MouseButtonRelease and self.drag_column is not None:
            self.resize(event.position().x())
            self.finish()
            return True
        return False


class CollapsiblePane(QFrame):
    def __init__(self, title, content, store, key, parent=None):
        super().__init__(parent)
        self.store, self.key, self.content = store, key, content
        self.setObjectName("panel")
        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.header = row
        heading = QLabel(tr(title))
        self.heading = heading
        heading.setObjectName("section")
        row.addWidget(heading, 1)
        self.toggle = QPushButton()
        self.toggle.setObjectName("subtle")
        self.toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggle.setCheckable(True)
        self.toggle.setAccessibleName(tr(title + " minimized"))
        row.addWidget(self.toggle)
        layout.addLayout(row)
        layout.addWidget(content, 1)
        self.set_compact(False)
        self.toggle.toggled.connect(self.set_collapsed)
        self.toggle.setChecked(bool(store.preference(key, False)))
        self.set_collapsed(self.toggle.isChecked())

    def set_compact(self, compact):
        self.layout().setContentsMargins(15, 5 if compact else 10, 15, 7 if compact else 13)
        self.layout().setSpacing(4 if compact else 8)
        if self.toggle.isChecked():
            self.setMaximumHeight(self.sizeHint().height())

    def set_collapsed(self, collapsed):
        self.content.setVisible(not collapsed)
        self.toggle.setText(tr("Restore" if collapsed else "Minimize"))
        decorate(self.toggle, "down" if collapsed else "up", size=15)
        self.setMaximumHeight(self.sizeHint().height() if collapsed else 16777215)
        if bool(self.store.preference(self.key, False)) != bool(collapsed):
            self.store.set_preference(self.key, bool(collapsed))


class TableLayout:
    """Column visibility, visual order, widths and density; logical indexes stay stable."""

    def __init__(self, table, store, key, *, required=(0,), compact=False, normal_height=39):
        self.table, self.store, self.key = table, store, key
        self.expanded_widths = {}
        self.manual_columns = set()
        self.minimum_width = 40
        table.table_layout = self
        self.compact = compact
        self.normal_height = normal_height
        self.applying = False
        header = table.horizontalHeader()
        self.default_stretch_last = header.stretchLastSection()
        self.default_modes = []
        self.default_widths = []
        for col in range(table.columnCount()):
            mode = header.sectionResizeMode(col)
            self.default_modes.append(mode if mode == header.ResizeMode.Stretch else header.ResizeMode.Interactive)
            title = table.horizontalHeaderItem(col).text()
            width = max(70, table.fontMetrics().horizontalAdvance(title) + 32)
            if title in {"#", "✓"}:
                width = 40
            if col == 3 and table.columnCount() == 8:
                width = 110
            if col == 5 and table.columnCount() == 8:
                width = max(width, 96)
            if col == 4 and table.columnCount() == 6:
                width = 150
            if col == 5 and table.columnCount() == 6:
                width = max(width, 140)
            if mode in {header.ResizeMode.Fixed, header.ResizeMode.Interactive}:
                width = max(width, table.columnWidth(col))
            self.default_widths.append(width)
            if mode != header.ResizeMode.Stretch:
                header.setSectionResizeMode(col, header.ResizeMode.Interactive)
                table.setColumnWidth(col, width)
        header.setSectionsMovable(True)
        self.save_timer = QTimer(header)
        self.save_timer.setSingleShot(True)
        self.save_timer.setInterval(180)
        self.save_timer.timeout.connect(self.save)
        self.reflow_timer = QTimer(header)
        self.reflow_timer.setSingleShot(True)
        self.reflow_timer.setInterval(0)
        self.reflow_timer.timeout.connect(self.reflow)
        self.resize_filter = ColumnResizeFilter(header, self)
        header.viewport().installEventFilter(self.resize_filter)
        table.viewport().installEventFilter(self.resize_filter)
        table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        table.setHorizontalScrollMode(table.ScrollMode.ScrollPerPixel)
        header.setMinimumSectionSize(self.minimum_width)
        header.setResizeContentsPrecision(100)
        header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        header.customContextMenuRequested.connect(self.menu)
        self.apply(store.preference("table_layout_" + key, {}))
        header.sectionMoved.connect(self.moved)
        header.sectionResized.connect(self.resized)
        header.sectionHandleDoubleClicked.connect(self.fit_column)

    def apply(self, config):
        self.applying = True
        if not isinstance(config, dict):
            config = {}
        table, header = self.table, self.table.horizontalHeader()
        count = table.columnCount()
        manual = config.get("manual", list(range(count)) if config.get("widths") else [])
        self.manual_columns = {column for column in manual if type(column) is int and 0 <= column < count}
        header.setStretchLastSection(self.default_stretch_last and not self.manual_columns)
        for column, mode in enumerate(self.default_modes):
            header.setSectionResizeMode(column, header.ResizeMode.Interactive if column in self.manual_columns else mode)
        order = config.get("order", [])
        if isinstance(order, list) and sorted(order) == list(range(count)):
            for visual, logical in enumerate(order):
                header.moveSection(header.visualIndex(logical), visual)
        hidden = config.get("hidden", [])
        if len(hidden) >= count:
            hidden = [col for col in hidden if col != 0]
        for col in range(count):
            table.setColumnHidden(col, col in hidden)
        for col, width in enumerate(config.get("widths", self.default_widths)[:count]):
            if isinstance(width, int) and 0 <= width <= 3000:
                width = max(self.minimum_width, width)
                table.setColumnWidth(col, width)
                self.expanded_widths[col] = width
        self.compact = bool(config.get("compact", self.compact))
        table.verticalHeader().setDefaultSectionSize(27 if self.compact else self.normal_height)
        self.applying = False
        self.reflow()

    def visible_columns(self):
        header = self.table.horizontalHeader()
        return [header.logicalIndex(i) for i in range(header.count())
                if not header.isSectionHidden(header.logicalIndex(i))]

    @staticmethod
    def bounded_widths(widths, available, minimum):
        """Fit preferred widths exactly, reserving a minimum for every column."""
        result = [0] * len(widths)
        pending = list(range(len(widths)))
        while pending:
            total = sum(max(1, widths[i]) for i in pending)
            small = [i for i in pending if available * max(1, widths[i]) / total < minimum]
            if not small:
                for i in pending[:-1]:
                    result[i] = int(available * max(1, widths[i]) / total)
                result[pending[-1]] = available - sum(result[i] for i in pending[:-1])
                break
            for i in small:
                result[i] = minimum
                available -= minimum
                pending.remove(i)
        return result

    def reflow(self):
        if self.applying:
            return
        self.reflow_timer.stop()
        columns = self.visible_columns()
        available = self.table.viewport().width()
        if not columns or available < len(columns):
            return
        header = self.table.horizontalHeader()
        minimum = min(self.minimum_width, available // len(columns))
        preferred = [self.expanded_widths.get(c, self.default_widths[c]) for c in columns]
        if not self.manual_columns:
            stretch = [i for i, c in enumerate(columns) if self.default_modes[c] == header.ResizeMode.Stretch
                       or self.default_stretch_last and c == columns[-1]]
            if stretch:
                free = available - sum(w for i, w in enumerate(preferred) if i not in stretch)
                for i in stretch:
                    preferred[i] = max(minimum, free // len(stretch))
        widths = self.bounded_widths(preferred, available, minimum)
        self.applying = True
        try:
            header.setMinimumSectionSize(minimum)
            header.setStretchLastSection(False)
            for c, width in zip(columns, widths, strict=True):
                header.setSectionResizeMode(c, header.ResizeMode.Interactive)
                header.resizeSection(c, width)
            if not self.manual_columns:
                for c in columns:
                    header.setSectionResizeMode(c, self.default_modes[c])
        finally:
            self.applying = False
        self.table.horizontalScrollBar().setRange(0, 0)
        self.table.horizontalScrollBar().setValue(0)

    def moved(self, *_):
        self.reflow()
        self.save()

    def resize_pair(self, column, width, widths):
        columns = self.visible_columns()
        index = columns.index(column)
        if len(columns) < 2:
            return
        peer = columns[index + 1] if index + 1 < len(columns) else columns[index - 1]
        total = widths[column] + widths[peer]
        minimum = self.table.horizontalHeader().minimumSectionSize()
        width = max(minimum, min(total - minimum, width))
        self.applying = True
        try:
            for c in columns:
                value = width if c == column else total - width if c == peer else widths[c]
                self.table.horizontalHeader().resizeSection(c, value)
                self.expanded_widths[c] = value
        finally:
            self.applying = False

    def save(self, *_):
        if self.store.closed or self.applying:
            return
        self.save_timer.stop()
        header, table = self.table.horizontalHeader(), self.table
        self.store.set_preference("table_layout_" + self.key, {
            "order": [header.logicalIndex(i) for i in range(table.columnCount())],
            "hidden": [i for i in range(table.columnCount()) if table.isColumnHidden(i)],
            "widths": [self.expanded_widths.get(i, self.default_widths[i])
                       for i in range(table.columnCount())],
            "compact": self.compact,
            "manual": sorted(self.manual_columns),
        })

    def automatic(self, column):
        header = self.table.horizontalHeader()
        last = next((header.logicalIndex(i) for i in range(header.count() - 1, -1, -1)
                     if not header.isSectionHidden(header.logicalIndex(i))), None)
        return (header.sectionResizeMode(column) == header.ResizeMode.Stretch
                or header.stretchLastSection() and column == last)

    def begin_resize(self):
        """Freeze current geometry before a manual drag, including stretched peers."""
        header = self.table.horizontalHeader()
        widths = [self.expanded_widths.get(i, self.default_widths[i]) if header.isSectionHidden(i) else header.sectionSize(i)
                  for i in range(header.count())]
        self.applying = True
        header.setStretchLastSection(False)
        for column, width in enumerate(widths):
            header.setSectionResizeMode(column, header.ResizeMode.Interactive)
            header.resizeSection(column, max(self.minimum_width, width))
        self.manual_columns = set(range(header.count()))
        self.expanded_widths.update(enumerate(widths))
        self.applying = False

    def fit_column(self, column):
        if column < 0 or self.table.isColumnHidden(column):
            return
        self.begin_resize()
        widths = [self.table.columnWidth(c) for c in range(self.table.columnCount())]
        self.applying = True
        self.table.resizeColumnToContents(column)
        header = self.table.horizontalHeader()
        fitted = header.sectionSize(column)
        self.applying = False
        self.resize_pair(column, fitted, widths)
        self.save()

    def fit_columns(self):
        self.begin_resize()
        self.applying = True
        for column in range(self.table.columnCount()):
            if not self.table.isColumnHidden(column):
                self.table.resizeColumnToContents(column)
                self.expanded_widths[column] = min(3000, self.table.columnWidth(column))
        self.applying = False
        self.reflow()
        self.save()

    def set_visible(self, column, visible):
        if not visible and sum(not self.table.isColumnHidden(i) for i in range(self.table.columnCount())) <= 1:
            return
        if not visible:
            width = self.table.columnWidth(column)
            if width >= self.minimum_width:
                self.expanded_widths.setdefault(column, width)
        self.applying = True
        self.table.setColumnHidden(column, not visible)
        if visible:
            self.table.setColumnWidth(column, self.expanded_widths.get(column, self.default_widths[column]))
        self.applying = False
        self.reflow()
        self.save()

    def collapse(self, column):
        self.set_visible(column, False)

    def resized(self, column, old, new):
        if self.applying or self.table.isColumnHidden(column) or new < self.minimum_width:
            return
        if not self.automatic(column):
            self.expanded_widths[column] = new
            self.manual_columns.add(column)
            # Qt can emit this while restyling/resizing its header internally.
            # Reconcile on the next event turn rather than re-entering that work.
            self.reflow_timer.start()
            self.save_timer.start()

    def restore_columns(self):
        for col in range(self.table.columnCount()):
            self.set_visible(col, True)

    def set_compact(self, compact):
        self.compact = compact
        self.table.verticalHeader().setDefaultSectionSize(27 if compact else self.normal_height)
        self.save()

    def reset(self):
        self.apply({"order": list(range(self.table.columnCount())), "widths": self.default_widths, "compact": False, "manual": []})
        self.save()

    def menu(self, position):
        menu = QMenu(self.table)
        for col in range(self.table.columnCount()):
            action = menu.addAction(tr(self.table.horizontalHeaderItem(col).text()))
            action.setCheckable(True)
            action.setChecked(not self.table.isColumnHidden(col))
            action.setEnabled(self.table.isColumnHidden(col) or sum(not self.table.isColumnHidden(i) for i in range(self.table.columnCount())) > 1)
            action.toggled.connect(lambda visible, col=col: self.set_visible(col, visible))
        menu.addSeparator()
        column = self.table.horizontalHeader().logicalIndexAt(position)
        if column >= 0:
            menu.addAction(tr("Fit this column"), lambda: self.fit_column(column))
            menu.addAction(tr("Collapse this column"), lambda: self.collapse(column))
        menu.addAction(tr("Fit visible columns"), self.fit_columns)
        menu.addAction(tr("Restore collapsed columns"), self.restore_columns)
        action = menu.addAction(tr("Compact rows"))
        action.setCheckable(True)
        action.setChecked(self.compact)
        action.toggled.connect(self.set_compact)
        menu.addAction(tr("Reset columns"), self.reset)
        menu.exec(self.table.horizontalHeader().mapToGlobal(position))
        menu.deleteLater()
