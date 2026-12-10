"""Page > Watermark: text (size, color, angle) or an image (size), opacity and target pages, with a live preview
of the current page.
The dialog knows nothing about documents: preview(spec) -> QImage draws the page, parse(text) -> page list."""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QImage, QPixmap
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox,
                               QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLayout, QLineEdit,
                               QPushButton, QRadioButton, QSlider, QSpinBox, QVBoxLayout, QWidget)

from core.i18n import tr

PREVIEW = 260          # preview box height (px)
ALL, CURRENT, SELECTED, RANGE = range(4)
TEXT, IMAGE = 0, 1


def _swatch(rgb) -> QIcon:
    pm = QPixmap(16, 16)
    pm.fill(QColor.fromRgbF(*rgb))
    return QIcon(pm)


class WatermarkDialog(QDialog):
    def __init__(self, parent: QWidget | None, colors: dict, init: dict, current: int, selected: list[int],
                 preview: Callable[[dict], QImage | None], parse: Callable[[str], list[int]]):
        super().__init__(parent)
        self.setWindowTitle(tr("wm.title"))
        self._preview, self._parse = preview, parse
        self._current, self._selected = current, list(selected)
        row = QHBoxLayout(self)
        # fixed at its natural size (it follows text/image rows): stretching only added empty space
        row.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)
        left = QVBoxLayout()
        row.addLayout(left, 1)
        form = self.form = QFormLayout()
        left.addLayout(form)

        kind_row = QHBoxLayout()
        self.kind = QButtonGroup(self)
        for i, key in ((TEXT, "wm.kind_text"), (IMAGE, "wm.kind_image")):
            b = QRadioButton(tr(key), self)
            self.kind.addButton(b, i)
            kind_row.addWidget(b)
        kind_row.addStretch(1)
        form.addRow(tr("wm.kind"), kind_row)

        self.text = QLineEdit(init.get("text") or tr("wm.default_text"), self)
        self.text.setMinimumWidth(300)                  # sets the width of the (fixed-size) dialog
        form.addRow(tr("wm.text"), self.text)

        image_row = QHBoxLayout()
        self.image = QLineEdit(str(init.get("image") or ""), self)
        self.image.setReadOnly(True)
        browse = QPushButton(tr("wm.browse"), self)
        browse.clicked.connect(self._on_browse)
        image_row.addWidget(self.image, 1)
        image_row.addWidget(browse)
        form.addRow(tr("wm.image"), image_row)

        scale_row = QHBoxLayout()
        self.scale = QSlider(Qt.Orientation.Horizontal, self)
        self.scale.setRange(10, 100)
        self.scale_box = QSpinBox(self)
        self.scale_box.setRange(10, 100)
        self.scale_box.setSuffix("%")
        self.scale.valueChanged.connect(self.scale_box.setValue)
        self.scale_box.valueChanged.connect(self.scale.setValue)
        self.scale.setValue(round(float(init.get("scale") or 0.5) * 100))
        scale_row.addWidget(self.scale, 1)
        scale_row.addWidget(self.scale_box)
        form.addRow(tr("wm.size"), scale_row)
        self._image_rows = (image_row, scale_row)

        size_row = QHBoxLayout()
        self.auto = QCheckBox(tr("wm.auto"), self)
        self.size = QSpinBox(self)
        self.size.setRange(8, 300)
        self.size.setValue(int(init.get("size") or 72))
        self.auto.setChecked(not init.get("size"))
        self.size.setEnabled(not self.auto.isChecked())
        self.auto.toggled.connect(lambda on: self.size.setEnabled(not on))
        size_row.addWidget(self.auto)
        size_row.addWidget(self.size, 1)
        form.addRow(tr("wm.size"), size_row)
        self._text_rows = [self.text, size_row]

        self.color = QComboBox(self)
        for key, rgb in colors.items():
            self.color.addItem(_swatch(rgb), tr(f"color.{key}"), tuple(rgb))
        rgb = tuple(init.get("color") or next(iter(colors.values())))
        k = self.color.findData(rgb)
        if k < 0:
            self.color.addItem(_swatch(rgb), tr("wm.custom"), rgb)
            k = self.color.count() - 1
        self.color.setCurrentIndex(k)
        self._last_color = k
        self.color.addItem(tr("wm.other_color"), None)
        self.color.activated.connect(self._on_color)
        form.addRow(tr("wm.color"), self.color)

        op_row = QHBoxLayout()
        self.opacity = QSlider(Qt.Orientation.Horizontal, self)
        self.opacity.setRange(10, 100)
        self.opacity_box = QSpinBox(self)
        self.opacity_box.setRange(10, 100)
        self.opacity_box.setSuffix("%")
        self.opacity.valueChanged.connect(self.opacity_box.setValue)
        self.opacity_box.valueChanged.connect(self.opacity.setValue)
        self.opacity.setValue(round(float(init.get("opacity") or 0.3) * 100))
        op_row.addWidget(self.opacity, 1)
        op_row.addWidget(self.opacity_box)
        form.addRow(tr("wm.opacity"), op_row)

        self.angle = QComboBox(self)
        self.angle.addItem(tr("wm.diagonal"), 45)
        self.angle.addItem(tr("wm.horizontal"), 0)
        self.angle.setCurrentIndex(0 if init.get("angle", 45) else 1)
        form.addRow(tr("wm.angle"), self.angle)
        self._text_rows += [self.color, self.angle]
        self.kind.button(IMAGE if init.get("kind") == "image" else TEXT).setChecked(True)
        self.kind.idToggled.connect(lambda _i, on: on and self._show_kind())
        self._show_kind()

        group = QGroupBox(tr("wm.pages"), self)
        g = QVBoxLayout(group)
        self.target = QButtonGroup(self)
        labels = (tr("wm.all"), tr("wm.current", n=current + 1), tr("wm.selected", n=len(selected)))
        for i, label in enumerate(labels):
            b = QRadioButton(label, group)
            self.target.addButton(b, i)
            g.addWidget(b)
        self.target.button(SELECTED).setVisible(len(selected) > 1)
        range_row = QHBoxLayout()
        b = QRadioButton(tr("wm.range"), group)
        self.target.addButton(b, RANGE)
        self.range = QLineEdit(group)
        self.range.setPlaceholderText(tr("wm.range_hint"))
        self.range.textEdited.connect(lambda _: self.target.button(RANGE).setChecked(True))
        range_row.addWidget(b)
        range_row.addWidget(self.range, 1)
        g.addLayout(range_row)
        self.target.button(SELECTED if len(selected) > 1 else ALL).setChecked(True)
        left.addWidget(group)

        self.error = QLabel(self)
        self.error.setStyleSheet("color: #c42b1c;")
        self.error.setWordWrap(True)
        self.error.hide()
        left.addWidget(self.error)
        left.addStretch(1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        left.addWidget(buttons)

        right = QVBoxLayout()
        right.addWidget(QLabel(tr("wm.preview"), self))
        self.view = QLabel(self)
        self.view.setFixedSize(PREVIEW, PREVIEW)
        self.view.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.view.setStyleSheet("background: #e6e6e6; border: 1px solid #c8c8c8;")
        right.addWidget(self.view)
        right.addStretch(1)
        row.addLayout(right)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(150)
        self._timer.timeout.connect(self.update_preview)
        for sig in (self.text.textChanged, self.auto.toggled, self.size.valueChanged, self.opacity.valueChanged,
                    self.angle.currentIndexChanged, self.color.currentIndexChanged, self.image.textChanged,
                    self.scale.valueChanged, self.kind.idClicked):
            sig.connect(self._timer.start)
        for sig in (self.text.textChanged, self.range.textChanged, self.target.idClicked, self.image.textChanged,
                    self.kind.idClicked):
            sig.connect(self.error.hide)
        self.update_preview()

    def is_image(self) -> bool:
        return self.kind.checkedId() == IMAGE

    def _show_kind(self) -> None:
        image = self.is_image()
        for row in self._text_rows:
            self.form.setRowVisible(row, not image)
        for row in self._image_rows:
            self.form.setRowVisible(row, image)

    def ask_image_path(self) -> str:
        """Image file to use ("" if cancelled). Replaced in tests."""
        path, _ = QFileDialog.getOpenFileName(self, tr("wm.image").rstrip(":： "), self.image.text(),
                                              tr("filter.wm_image"))
        return path

    def _on_browse(self) -> None:
        path = self.ask_image_path()
        if path:
            self.image.setText(path)
            self.kind.button(IMAGE).setChecked(True)

    def _on_color(self, k: int) -> None:
        if self.color.itemData(k) is not None:
            self._last_color = k
            return
        old = self.color.itemData(self._last_color)
        c = QColorDialog.getColor(QColor.fromRgbF(*old), self, tr("wm.other_color"))
        if not c.isValid():
            self.color.setCurrentIndex(self._last_color)
            return
        rgb = (round(c.redF(), 3), round(c.greenF(), 3), round(c.blueF(), 3))
        self.set_color(rgb)

    def set_color(self, rgb) -> None:
        """Choose rgb, adding a "custom" entry before "Other color..." when it is not in the list."""
        rgb = tuple(rgb)
        k = self.color.findData(rgb)
        if k < 0:
            k = self.color.count() - 1
            self.color.insertItem(k, _swatch(rgb), tr("wm.custom"), rgb)
        self.color.setCurrentIndex(k)
        self._last_color = k

    def spec(self) -> dict:
        """The watermark settings: kind ("text" / "image"), text, size (0 = auto), color, angle, image (path),
        scale (0.1..1 of the page), opacity (0.1..1). All are returned, so the other kind's are remembered too."""
        return {"kind": "image" if self.is_image() else "text", "text": self.text.text(),
                "size": 0 if self.auto.isChecked() else self.size.value(),
                "color": self.color.itemData(self._last_color), "angle": self.angle.currentData(),
                "image": self.image.text(), "scale": self.scale.value() / 100,
                "opacity": self.opacity.value() / 100}

    def pages(self) -> list[int]:
        """Target pages (0-based); ValueError (translated) for a bad range."""
        t = self.target.checkedId()
        if t == CURRENT:
            return [self._current]
        if t == SELECTED:
            return list(self._selected)
        if t == RANGE:
            return self._parse(self.range.text())
        return self._parse("1-")

    def update_preview(self) -> None:
        img = self._preview(self.spec()) if not self.problem(pages=False) else None
        if img is None or img.isNull():
            self.view.clear()
            return
        pm = QPixmap.fromImage(img).scaled(PREVIEW - 8, PREVIEW - 8, Qt.AspectRatioMode.KeepAspectRatio,
                                           Qt.TransformationMode.SmoothTransformation)
        self.view.setPixmap(pm)

    def problem(self, pages: bool = True) -> str:
        if self.is_image():
            if not self.image.text():
                return tr("wm.no_image")
        elif not self.text.text().strip():
            return tr("wm.empty")
        if not pages:
            return ""
        try:
            self.pages()
        except ValueError as e:
            return str(e)
        return ""

    def accept(self) -> None:
        msg = self.problem()
        if msg:
            self.error.setText(msg)
            self.error.show()
            return
        super().accept()
