"""Мастер соединений JOIN."""

from __future__ import annotations

import psycopg2
from PySide6.QtCore import Qt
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
    QSpinBox,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from db import Database, SchemaMissingError, format_db_error, logger
from query_builder import FILTER_OPERATORS, ORDER_DIRECTIONS, build_join
from ui_utils import fill_table, format_value, show_error

JOIN_TYPE_ITEMS = (
    ("INNER JOIN", "INNER"),
    ("LEFT JOIN", "LEFT"),
    ("RIGHT JOIN", "RIGHT"),
    ("FULL JOIN", "FULL"),
)


class JoinDialog(QDialog):
    """Выбор двух таблиц, полей связи и типа JOIN, вывод результата."""

    def __init__(self, db: Database, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.db = db
        self.meta = db.schema_metadata()
        self.tables = sorted(self.meta.keys())
        if not self.tables:
            raise SchemaMissingError(
                "В схеме cyberlab3 нет таблиц. "
                "Сначала нажмите «Создать схему и таблицы»."
            )
        self.all_rows: list[tuple] = []
        self.result_columns: list[str] = []

        self.setWindowTitle("Мастер соединений (JOIN)")
        self.setModal(True)
        self.resize(1100, 700)
        self.setMinimumSize(900, 600)

        layout = QVBoxLayout(self)
        intro = QLabel(
            "Выберите таблицы, столбцы для связи и тип соединения. "
            "Дополнительно можно задать WHERE, ORDER BY и лимит строк."
        )
        intro.setWordWrap(True)
        intro.setStyleSheet("color: #555;")
        layout.addWidget(intro)

        join_group = QGroupBox("Параметры соединения")
        join_layout = QVBoxLayout(join_group)

        tables_row = QHBoxLayout()
        self.left_table = QComboBox()
        self.left_table.addItems(self.tables)
        self.right_table = QComboBox()
        self.right_table.addItems(self.tables)
        self.join_type = QComboBox()
        for label, value in JOIN_TYPE_ITEMS:
            self.join_type.addItem(label, value)
        tables_row.addWidget(QLabel("Левая таблица:"))
        tables_row.addWidget(self.left_table)
        tables_row.addSpacing(10)
        tables_row.addWidget(QLabel("Тип:"))
        tables_row.addWidget(self.join_type)
        tables_row.addSpacing(10)
        tables_row.addWidget(QLabel("Правая таблица:"))
        tables_row.addWidget(self.right_table)
        join_layout.addLayout(tables_row)

        columns_row = QHBoxLayout()
        self.left_column = QComboBox()
        self.right_column = QComboBox()
        columns_row.addWidget(QLabel("Столбец слева:"))
        columns_row.addWidget(self.left_column)
        columns_row.addSpacing(16)
        columns_row.addWidget(QLabel("Столбец справа:"))
        columns_row.addWidget(self.right_column)
        columns_row.addStretch()
        join_layout.addLayout(columns_row)

        filter_row = QHBoxLayout()
        self.where_column = QComboBox()
        self.where_operator = QComboBox()
        self.where_operator.addItems(FILTER_OPERATORS)
        self.where_value = QLineEdit()
        self.where_value.setPlaceholderText("значение")
        filter_row.addWidget(QLabel("WHERE:"))
        filter_row.addWidget(self.where_column, 2)
        filter_row.addWidget(self.where_operator, 1)
        filter_row.addWidget(self.where_value, 2)
        filter_row.addSpacing(16)
        filter_row.addWidget(QLabel("ORDER BY:"))
        self.order_column = QComboBox()
        self.order_direction = QComboBox()
        self.order_direction.addItems(ORDER_DIRECTIONS)
        filter_row.addWidget(self.order_column, 2)
        filter_row.addWidget(self.order_direction, 1)
        filter_row.addSpacing(16)
        filter_row.addWidget(QLabel("Лимит:"))
        self.limit_spin = QSpinBox()
        self.limit_spin.setRange(1, 100_000)
        self.limit_spin.setValue(200)
        self.limit_spin.setGroupSeparatorShown(True)
        filter_row.addWidget(self.limit_spin)
        join_layout.addLayout(filter_row)

        actions_row = QHBoxLayout()
        actions_row.addStretch()
        run_button = QPushButton("Выполнить JOIN")
        run_button.setDefault(True)
        run_button.clicked.connect(self._execute)
        actions_row.addWidget(run_button)
        join_layout.addLayout(actions_row)
        layout.addWidget(join_group)

        results_group = QGroupBox("Результат")
        results_layout = QVBoxLayout(results_group)
        quick_row = QHBoxLayout()
        quick_row.addWidget(QLabel("Быстрый фильтр по результату:"))
        self.quick_filter = QLineEdit()
        self.quick_filter.setPlaceholderText(
            "Строка должна содержать… (фильтр по всем столбцам)"
        )
        quick_row.addWidget(self.quick_filter, 1)
        results_layout.addLayout(quick_row)
        self.result_table = QTableWidget(0, 0)
        self.result_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.result_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.result_table.setAlternatingRowColors(True)
        self.result_table.verticalHeader().setVisible(False)
        results_layout.addWidget(self.result_table)
        self.status_label = QLabel("Выполните JOIN, чтобы увидеть результат.")
        self.status_label.setStyleSheet("color: #555;")
        results_layout.addWidget(self.status_label)
        layout.addWidget(results_group, 1)

        buttons = QHBoxLayout()
        buttons.addStretch()
        close_button = QPushButton("Закрыть")
        close_button.clicked.connect(self.accept)
        buttons.addWidget(close_button)
        layout.addLayout(buttons)

        self.left_table.currentTextChanged.connect(
            lambda _text: self._on_tables_changed()
        )
        self.right_table.currentTextChanged.connect(
            lambda _text: self._on_tables_changed()
        )
        self.where_operator.currentTextChanged.connect(
            lambda text: self.where_value.setEnabled(
                text not in ("IS NULL", "IS NOT NULL")
            )
        )
        self.quick_filter.textChanged.connect(self._apply_quick_filter)

        self._on_tables_changed()
        if "experiments" in self.tables:
            self.left_table.setCurrentText("experiments")
        if "models" in self.tables:
            self.right_table.setCurrentText("models")
        self._on_tables_changed()
        self._select_column(self.left_column, "model_id")
        self._select_column(self.right_column, "model_id")

    @staticmethod
    def _select_column(combo: QComboBox, preferred: str) -> None:
        index = combo.findText(preferred)
        if index >= 0:
            combo.setCurrentIndex(index)

    def _on_tables_changed(self) -> None:
        left_columns = [
            column.name for column in self.meta.get(self.left_table.currentText(), [])
        ]
        right_columns = [
            column.name for column in self.meta.get(self.right_table.currentText(), [])
        ]
        self._fill_combo(self.left_column, left_columns)
        self._fill_combo(self.right_column, right_columns)

        left_table = self.left_table.currentText()
        right_table = self.right_table.currentText()
        combined = [
            ("t1", left_table, column) for column in left_columns
        ] + [("t2", right_table, column) for column in right_columns]

        self.where_column.clear()
        self.where_column.addItem("— без фильтра —", None)
        for side, table, column in combined:
            label = f"{side}.{table}.{column}"
            self.where_column.addItem(label, (side, table, column))

        self.order_column.clear()
        self.order_column.addItem("— без сортировки —", None)
        for side, table, column in combined:
            label = f"{side}.{table}.{column}"
            self.order_column.addItem(label, (side, table, column))

    @staticmethod
    def _fill_combo(combo: QComboBox, columns: list[str]) -> None:
        current = combo.currentText()
        combo.blockSignals(True)
        combo.clear()
        combo.addItems(columns)
        if current:
            index = combo.findText(current)
            if index >= 0:
                combo.setCurrentIndex(index)
        combo.blockSignals(False)

    def _execute(self) -> None:
        left_table = self.left_table.currentText()
        right_table = self.right_table.currentText()
        left_column = self.left_column.currentText()
        right_column = self.right_column.currentText()
        if not all((left_table, right_table, left_column, right_column)):
            QMessageBox.warning(
                self, "Проверьте параметры", "Выберите таблицы и столбцы для связи."
            )
            return

        where_data = self.where_column.currentData()
        where = None
        if where_data is not None:
            side, _table, column = where_data
            operator = self.where_operator.currentText()
            if operator in ("IS NULL", "IS NOT NULL"):
                value = None
            else:
                value = self.where_value.text()
            where = (side, column, operator, value)

        order_data = self.order_column.currentData()
        order_by = None
        if order_data is not None:
            side, _table, column = order_data
            order_by = (side, column, self.order_direction.currentText())

        left_columns = [
            column.name for column in self.meta.get(left_table, [])
        ]
        right_columns = [
            column.name for column in self.meta.get(right_table, [])
        ]
        try:
            query, params = build_join(
                table1=left_table,
                table2=right_table,
                columns1=left_columns,
                columns2=right_columns,
                join_type=self.join_type.currentData(),
                left_column=left_column,
                right_column=right_column,
                where=where,
                order_by=order_by,
                limit=self.limit_spin.value(),
            )
            columns, rows = self.db.fetch(query, params, description="мастер JOIN")
        except ValueError as exc:
            QMessageBox.warning(self, "Проверьте параметры", str(exc))
            return
        except psycopg2.Error as exc:
            QMessageBox.critical(self, "Ошибка БД", format_db_error(exc))
            return
        except Exception as exc:  # noqa: BLE001
            logger.exception("Неожиданная ошибка JOIN")
            show_error(self, exc)
            return

        self.result_columns = columns
        self.all_rows = rows
        self.quick_filter.blockSignals(True)
        self.quick_filter.clear()
        self.quick_filter.blockSignals(False)
        self._show_rows(rows)
        self.status_label.setText(
            f"Строк: {len(rows)}; {left_table}.{left_column} = "
            f"{right_table}.{right_column} "
            f"({self.join_type.currentText()})"
        )

    def _apply_quick_filter(self) -> None:
        needle = self.quick_filter.text().strip().lower()
        if not needle:
            self._show_rows(self.all_rows)
            self.status_label.setText(f"Строк: {len(self.all_rows)}")
            return
        filtered = [
            row
            for row in self.all_rows
            if any(needle in format_value(value).lower() for value in row)
        ]
        self._show_rows(filtered)
        self.status_label.setText(
            f"Показано: {len(filtered)} из {len(self.all_rows)}"
        )

    def _show_rows(self, rows: list[tuple]) -> None:
        fill_table(self.result_table, self.result_columns, rows)
