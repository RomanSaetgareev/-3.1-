"""Конструктор вложенного SELECT для фильтров ANY / ALL / EXISTS."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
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

from db import Database
from query_builder import (
    FILTER_OPERATORS,
    SUBQUERY_COMPARATORS,
    Condition,
    SubqueryFilter,
)

KIND_ITEMS = (
    ("EXISTS — есть хотя бы одна строка", "EXISTS"),
    ("NOT EXISTS — нет ни одной строки", "NOT EXISTS"),
    ("ANY — сравнение с любым значением", "ANY"),
    ("ALL — сравнение со всеми значениями", "ALL"),
)


class SubqueryDialog(QDialog):
    """Форма для коррелированного или обычного вложенного SELECT."""

    def __init__(
        self,
        db: Database,
        outer_table: str,
        outer_columns: list[str],
        metadata: dict,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.outer_table = outer_table
        self.outer_columns = outer_columns
        self.metadata = metadata
        self.filter: SubqueryFilter | None = None

        self.setWindowTitle("Фильтр на основе подзапроса")
        self.setModal(True)
        self.setMinimumWidth(620)

        layout = QVBoxLayout(self)
        intro = QLabel(
            f"Внешняя таблица: {outer_table}. Вложенный SELECT будет добавлен "
            "в WHERE основного запроса."
        )
        intro.setWordWrap(True)
        intro.setStyleSheet("color: #555;")
        layout.addWidget(intro)

        type_group = QGroupBox("Тип условия")
        type_form = QFormLayout(type_group)
        self.kind = QComboBox()
        for label, value in KIND_ITEMS:
            self.kind.addItem(label, value)
        type_form.addRow("Условие", self.kind)
        layout.addWidget(type_group)

        sub_group = QGroupBox("Вложенный SELECT")
        sub_form = QFormLayout(sub_group)
        self.sub_table = QComboBox()
        self.sub_table.addItems(sorted(metadata.keys()))
        self.sub_column = QComboBox()
        self.outer_column = QComboBox()
        self.outer_column.addItems(outer_columns)
        self.comparator = QComboBox()
        self.comparator.addItems(SUBQUERY_COMPARATORS)
        sub_form.addRow("Таблица подзапроса", self.sub_table)
        sub_form.addRow("Столбец подзапроса", self.sub_column)
        sub_form.addRow("Внешний столбец", self.outer_column)
        sub_form.addRow("Оператор сравнения", self.comparator)
        layout.addWidget(sub_group)

        correlation_group = QGroupBox("Коррелированный подзапрос (необязательно)")
        correlation_layout = QVBoxLayout(correlation_group)
        self.correlate_enabled = QCheckBox("Связать подзапрос с внешней таблицей")
        correlation_layout.addWidget(self.correlate_enabled)
        correlation_form = QHBoxLayout()
        self.correlate_inner = QComboBox()
        self.correlate_outer = QComboBox()
        self.correlate_outer.addItems(outer_columns)
        correlation_form.addWidget(QLabel("Внутренний столбец:"))
        correlation_form.addWidget(self.correlate_inner, 1)
        correlation_form.addWidget(QLabel("="))
        correlation_form.addWidget(QLabel("внешний столбец:"))
        correlation_form.addWidget(self.correlate_outer, 1)
        correlation_layout.addLayout(correlation_form)
        layout.addWidget(correlation_group)

        inner_group = QGroupBox("WHERE внутри подзапроса (необязательно)")
        inner_layout = QVBoxLayout(inner_group)
        self.inner_enabled = QCheckBox("Добавить условие")
        inner_layout.addWidget(self.inner_enabled)
        inner_form = QHBoxLayout()
        self.inner_column = QComboBox()
        self.inner_operator = QComboBox()
        self.inner_operator.addItems(FILTER_OPERATORS)
        self.inner_value = QLineEdit()
        self.inner_value.setPlaceholderText("значение")
        inner_form.addWidget(self.inner_column, 2)
        inner_form.addWidget(self.inner_operator, 1)
        inner_form.addWidget(self.inner_value, 2)
        inner_layout.addLayout(inner_form)
        layout.addWidget(inner_group)

        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = QPushButton("Отмена")
        apply_button = QPushButton("Применить подзапрос")
        apply_button.setDefault(True)
        apply_button.clicked.connect(self._apply)
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        buttons.addWidget(apply_button)
        layout.addLayout(buttons)

        self.sub_table.currentTextChanged.connect(self._load_sub_columns)
        self.kind.currentIndexChanged.connect(self._update_kind)
        self.correlate_enabled.toggled.connect(self._update_correlation)
        self.inner_enabled.toggled.connect(self._update_inner)
        self.inner_operator.currentTextChanged.connect(
            lambda text: self.inner_value.setEnabled(
                self.inner_enabled.isChecked()
                and text not in ("IS NULL", "IS NOT NULL")
            )
        )

        preferred = next(
            (table for table in sorted(self.metadata) if table != outer_table),
            outer_table,
        )
        self.sub_table.setCurrentText(preferred)
        self._load_sub_columns(preferred)
        self._update_kind()
        self._update_correlation(False)
        self._update_inner(False)

    def _load_sub_columns(self, table: str) -> None:
        columns = [column.name for column in self.metadata.get(table, [])]
        for combo in (self.sub_column, self.correlate_inner, self.inner_column):
            current = combo.currentText()
            combo.clear()
            combo.addItems(columns)
            if current in columns:
                combo.setCurrentText(current)

    def _update_kind(self) -> None:
        kind = self.kind.currentData()
        needs_column = kind in ("ANY", "ALL")
        for widget in (self.sub_column, self.outer_column, self.comparator):
            widget.setEnabled(needs_column)

    def _update_correlation(self, enabled: bool) -> None:
        self.correlate_inner.setEnabled(enabled)
        self.correlate_outer.setEnabled(enabled)

    def _update_inner(self, enabled: bool) -> None:
        self.inner_column.setEnabled(enabled)
        self.inner_operator.setEnabled(enabled)
        self.inner_value.setEnabled(
            enabled
            and self.inner_operator.currentText() not in ("IS NULL", "IS NOT NULL")
        )

    def _apply(self) -> None:
        kind = self.kind.currentData()
        sub_table = self.sub_table.currentText()
        sub_column = self.sub_column.currentText() if kind in ("ANY", "ALL") else None
        outer_column = self.outer_column.currentText() if kind in ("ANY", "ALL") else None
        if kind in ("ANY", "ALL") and (not sub_column or not outer_column):
            QMessageBox.warning(
                self,
                "Проверьте подзапрос",
                "Для ANY/ALL выберите внешний и внутренний столбцы.",
            )
            return

        correlate_inner = None
        correlate_outer = None
        if self.correlate_enabled.isChecked():
            correlate_inner = self.correlate_inner.currentText()
            correlate_outer = self.correlate_outer.currentText()
            if not correlate_inner or not correlate_outer:
                QMessageBox.warning(
                    self,
                    "Проверьте связь",
                    "Для коррелированного подзапроса выберите оба столбца.",
                )
                return

        inner_condition = None
        if self.inner_enabled.isChecked():
            column = self.inner_column.currentText()
            operator = self.inner_operator.currentText()
            if not column:
                QMessageBox.warning(
                    self, "Проверьте WHERE", "Выберите столбец подзапроса."
                )
                return
            value = None
            if operator not in ("IS NULL", "IS NOT NULL"):
                value = self.inner_value.text()
                if value == "":
                    QMessageBox.warning(
                        self, "Проверьте WHERE", "Введите значение условия."
                    )
                    return
            inner_condition = Condition(column, operator, value)

        self.filter = SubqueryFilter(
            kind=kind,
            sub_table=sub_table,
            sub_column=sub_column,
            outer_column=outer_column,
            comparator=self.comparator.currentText(),
            correlate_inner=correlate_inner,
            correlate_outer=correlate_outer,
            inner_condition=inner_condition,
        )
        self.accept()

    def summary(self) -> str:
        if self.filter is None:
            return "не задан"
        parts = [self.filter.kind]
        if self.filter.outer_column and self.filter.sub_column:
            parts.append(
                f"{self.filter.outer_column} {self.filter.comparator} "
                f"{self.filter.sub_column}"
            )
        parts.append(f"из {self.filter.sub_table}")
        if self.filter.correlate_inner:
            parts.append(
                f"связь {self.filter.correlate_inner}="
                f"{self.filter.correlate_outer}"
            )
        if self.filter.inner_condition:
            parts.append(f"WHERE {self.filter.inner_condition.column}")
        return " · ".join(parts)
