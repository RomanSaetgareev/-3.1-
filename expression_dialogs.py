"""Формы конструктора CASE, COALESCE и NULLIF."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from query_builder import CaseBranch, ComputedColumn, Condition
from ui_utils import require_identifier

CASE_OPERATORS = ("=", "<>", ">", "<", ">=", "<=", "IS NULL", "IS NOT NULL")


def _buttons(dialog: QDialog, apply_text: str) -> QHBoxLayout:
    layout = QHBoxLayout()
    layout.addStretch()
    cancel = QPushButton("Отмена")
    apply_button = QPushButton(apply_text)
    apply_button.setDefault(True)
    cancel.clicked.connect(dialog.reject)
    apply_button.clicked.connect(dialog._apply)
    layout.addWidget(cancel)
    layout.addWidget(apply_button)
    return layout


class CaseDialog(QDialog):
    """CASE WHEN … THEN … ELSE … END как вычисляемый столбец."""

    def __init__(self, columns: list[str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.columns = columns
        self.computed: ComputedColumn | None = None
        self.branch_rows: list[dict] = []

        self.setWindowTitle("Конструктор CASE")
        self.setModal(True)
        self.setMinimumWidth(760)

        layout = QVBoxLayout(self)
        intro = QLabel(
            "Задайте вычисляемый столбец: WHEN условие THEN значение, "
            "при необходимости добавьте ELSE."
        )
        intro.setWordWrap(True)
        intro.setStyleSheet("color: #555;")
        layout.addWidget(intro)

        form = QFormLayout()
        self.alias = QLineEdit()
        self.alias.setPlaceholderText("Например, risk_level")
        self.else_value = QLineEdit()
        self.else_value.setPlaceholderText("Например, unknown")
        form.addRow("Псевдоним столбца", self.alias)
        form.addRow("ELSE (иначе)", self.else_value)
        layout.addLayout(form)

        group = QGroupBox("Ветки WHEN … THEN …")
        self.branches_layout = QVBoxLayout(group)
        add_button = QPushButton("+ WHEN")
        add_button.clicked.connect(self._add_branch)
        self.branches_layout.addWidget(add_button)
        layout.addWidget(group)

        layout.addLayout(_buttons(self, "Добавить CASE"))
        self._add_branch()

    def _add_branch(self) -> None:
        widget = QWidget()
        row = QHBoxLayout(widget)
        row.setContentsMargins(0, 0, 0, 0)
        column = QComboBox()
        column.addItems(self.columns)
        operator = QComboBox()
        operator.addItems(CASE_OPERATORS)
        value = QLineEdit()
        value.setPlaceholderText("значение условия")
        then_value = QLineEdit()
        then_value.setPlaceholderText("THEN (результат)")
        remove = QPushButton("×")
        remove.setFixedWidth(28)
        row.addWidget(QLabel("WHEN"))
        row.addWidget(column, 2)
        row.addWidget(operator, 1)
        row.addWidget(value, 2)
        row.addWidget(QLabel("THEN"))
        row.addWidget(then_value, 2)
        row.addWidget(remove)
        operator.currentTextChanged.connect(
            lambda text, edit=value: edit.setEnabled(
                text not in ("IS NULL", "IS NOT NULL")
            )
        )
        remove.clicked.connect(
            lambda _checked=False, w=widget: self._remove_branch(w)
        )
        self.branches_layout.insertWidget(self.branches_layout.count() - 1, widget)
        self.branch_rows.append(
            {
                "widget": widget,
                "column": column,
                "operator": operator,
                "value": value,
                "then": then_value,
            }
        )

    def _remove_branch(self, widget: QWidget) -> None:
        if len(self.branch_rows) <= 1:
            QMessageBox.warning(
                self, "Нужна ветка", "В CASE должна остаться хотя бы одна ветка WHEN."
            )
            return
        self.branches_layout.removeWidget(widget)
        widget.deleteLater()
        self.branch_rows[:] = [
            row for row in self.branch_rows if row["widget"] is not widget
        ]

    def _apply(self) -> None:
        try:
            alias = require_identifier(self.alias.text(), "псевдоним столбца")
            branches = []
            for row in self.branch_rows:
                column = row["column"].currentText()
                operator = row["operator"].currentText()
                if not column:
                    raise ValueError("Выберите столбец для WHEN.")
                if operator in ("IS NULL", "IS NOT NULL"):
                    value = None
                else:
                    value = row["value"].text()
                    if value == "":
                        raise ValueError("Введите значение условия WHEN.")
                then_value = row["then"].text()
                if then_value == "":
                    raise ValueError("Введите значение THEN.")
                branches.append(
                    CaseBranch(Condition(column, operator, value), then_value)
                )
            else_value = self.else_value.text()
            if else_value == "":
                raise ValueError("Введите значение ELSE.")
            self.computed = ComputedColumn(
                kind="CASE",
                alias=alias,
                branches=tuple(branches),
                else_value=else_value,
            )
        except ValueError as exc:
            QMessageBox.warning(self, "Проверьте CASE", str(exc))
            return
        self.accept()


class CoalesceDialog(QDialog):
    """COALESCE(столбец, значение_вместо_NULL)."""

    def __init__(self, columns: list[str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.computed: ComputedColumn | None = None
        self.setWindowTitle("COALESCE — подстановка вместо NULL")
        self.setModal(True)
        self.setMinimumWidth(520)

        layout = QVBoxLayout(self)
        group = QGroupBox("COALESCE(столбец, значение)")
        form = QFormLayout(group)
        self.alias = QLineEdit()
        self.alias.setPlaceholderText("Например, notes_filled")
        self.column = QComboBox()
        self.column.addItems(columns)
        self.value = QLineEdit()
        self.value.setPlaceholderText("Например, нет данных")
        form.addRow("Псевдоним", self.alias)
        form.addRow("Столбец", self.column)
        form.addRow("Значение вместо NULL", self.value)
        layout.addWidget(group)
        hint = QLabel(
            "COALESCE возвращает первый не-NULL аргумент. "
            "Тип значения должен быть совместим с типом столбца."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #777;")
        layout.addWidget(hint)
        layout.addLayout(_buttons(self, "Добавить COALESCE"))

    def _apply(self) -> None:
        try:
            alias = require_identifier(self.alias.text(), "псевдоним столбца")
            column = self.column.currentText()
            if not column:
                raise ValueError("Выберите столбец.")
            self.computed = ComputedColumn(
                kind="COALESCE",
                alias=alias,
                column=column,
                value=self.value.text(),
            )
        except ValueError as exc:
            QMessageBox.warning(self, "Проверьте COALESCE", str(exc))
            return
        self.accept()


class NullIfDialog(QDialog):
    """NULLIF(столбец, значение) — замена совпадающего значения на NULL."""

    def __init__(self, columns: list[str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.computed: ComputedColumn | None = None
        self.setWindowTitle("NULLIF — замена значения на NULL")
        self.setModal(True)
        self.setMinimumWidth(520)

        layout = QVBoxLayout(self)
        group = QGroupBox("NULLIF(столбец, значение)")
        form = QFormLayout(group)
        self.alias = QLineEdit()
        self.alias.setPlaceholderText("Например, notes_null")
        self.column = QComboBox()
        self.column.addItems(columns)
        self.value = QLineEdit()
        self.value.setPlaceholderText("Значение, которое станет NULL")
        form.addRow("Псевдоним", self.alias)
        form.addRow("Столбец", self.column)
        form.addRow("Сравниваемое значение", self.value)
        layout.addWidget(group)
        hint = QLabel(
            "NULLIF возвращает NULL, если значения совпадают, иначе — значение столбца."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #777;")
        layout.addWidget(hint)
        layout.addLayout(_buttons(self, "Добавить NULLIF"))

    def _apply(self) -> None:
        try:
            alias = require_identifier(self.alias.text(), "псевдоним столбца")
            column = self.column.currentText()
            if not column:
                raise ValueError("Выберите столбец.")
            self.computed = ComputedColumn(
                kind="NULLIF",
                alias=alias,
                column=column,
                value=self.value.text(),
            )
        except ValueError as exc:
            QMessageBox.warning(self, "Проверьте NULLIF", str(exc))
            return
        self.accept()
