"""Модальное окно демонстрации строковых функций PostgreSQL."""

from __future__ import annotations

import psycopg2
from PySide6.QtWidgets import (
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
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from db import Database, format_db_error, logger
from query_builder import build_string_operations
from ui_utils import format_value, show_error


class StringFunctionsDialog(QDialog):
    """Показывает результаты UPPER/LOWER/TRIM/SUBSTRING/LPAD/RPAD/CONCAT/||."""

    OPERATIONS = (
        "UPPER(s)",
        "LOWER(s)",
        "TRIM(s)",
        "SUBSTRING(s FROM start FOR length)",
        "LPAD(s, length, fill)",
        "RPAD(s, length, fill)",
        "CONCAT(s, second)",
        "s || second",
    )

    def __init__(self, db: Database, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.db = db
        self.setWindowTitle("Строковые функции")
        self.setModal(True)
        self.resize(820, 520)
        self.setMinimumSize(700, 440)

        layout = QVBoxLayout(self)
        intro = QLabel(
            "Все операции выполняются PostgreSQL над введённой строкой. "
            "Результаты можно сравнить в таблице."
        )
        intro.setWordWrap(True)
        intro.setStyleSheet("color: #555;")
        layout.addWidget(intro)

        params_group = QGroupBox("Параметры")
        form = QFormLayout(params_group)
        self.source_edit = QLineEdit("  PostgreSQL Lab  ")
        self.second_edit = QLineEdit(" — 2026")
        self.start_spin = QSpinBox()
        self.start_spin.setRange(1, 1000)
        self.start_spin.setValue(3)
        self.length_spin = QSpinBox()
        self.length_spin.setRange(1, 1000)
        self.length_spin.setValue(4)
        self.pad_spin = QSpinBox()
        self.pad_spin.setRange(1, 1000)
        self.pad_spin.setValue(20)
        self.fill_edit = QLineEdit("*")
        self.fill_edit.setMaxLength(10)
        form.addRow("Исходная строка", self.source_edit)
        form.addRow("Вторая строка (CONCAT / ||)", self.second_edit)
        form.addRow("SUBSTRING: начало", self.start_spin)
        form.addRow("SUBSTRING: длина", self.length_spin)
        form.addRow("LPAD/RPAD: длина", self.pad_spin)
        form.addRow("LPAD/RPAD: символ заполнения", self.fill_edit)
        layout.addWidget(params_group)

        run_layout = QHBoxLayout()
        run_layout.addStretch()
        run_button = QPushButton("Показать все операции")
        run_button.setDefault(True)
        run_button.clicked.connect(self._run)
        run_layout.addWidget(run_button)
        layout.addLayout(run_layout)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(
            ("Операция", "SQL-выражение", "Результат")
        )
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self.table)

        buttons = QHBoxLayout()
        self.status_label = QLabel("")
        self.status_label.setStyleSheet("color: #555;")
        buttons.addWidget(self.status_label)
        buttons.addStretch()
        close_button = QPushButton("Закрыть")
        close_button.clicked.connect(self.accept)
        buttons.addWidget(close_button)
        layout.addLayout(buttons)

        self._run()

    def _run(self) -> None:
        query, params = build_string_operations(
            source=self.source_edit.text(),
            start=self.start_spin.value(),
            length=self.length_spin.value(),
            pad_length=self.pad_spin.value(),
            fill=self.fill_edit.text(),
            second=self.second_edit.text(),
        )
        try:
            _, rows = self.db.fetch(
                query, params, description="строковые функции PostgreSQL"
            )
        except psycopg2.Error as exc:
            logger.error("Ошибка строковых функций: %s", format_db_error(exc))
            QMessageBox.critical(self, "Ошибка БД", format_db_error(exc))
            return
        except Exception as exc:  # noqa: BLE001
            logger.exception("Неожиданная ошибка строковых функций")
            show_error(self, exc)
            return

        row = rows[0] if rows else ()
        start = self.start_spin.value()
        length = self.length_spin.value()
        pad = self.pad_spin.value()
        fill = self.fill_edit.text()
        second = self.second_edit.text()
        operations = (
            ("UPPER", "UPPER(s)"),
            ("LOWER", "LOWER(s)"),
            ("TRIM", "TRIM(s)"),
            ("SUBSTRING", f"SUBSTRING(s FROM {start} FOR {length})"),
            ("LPAD", f"LPAD(s, {pad}, '{fill}')"),
            ("RPAD", f"RPAD(s, {pad}, '{fill}')"),
            ("CONCAT", f"CONCAT(s, '{second}')"),
            ("||", f"s || '{second}'"),
        )
        self.table.setRowCount(len(operations))
        for index, (label, sql_text) in enumerate(operations):
            self.table.setItem(index, 0, QTableWidgetItem(label))
            self.table.setItem(index, 1, QTableWidgetItem(sql_text))
            result_value = row[index + 1] if len(row) > index + 1 else None
            result_item = QTableWidgetItem(format_value(result_value))
            result_item.setToolTip(format_value(result_value))
            self.table.setItem(index, 2, result_item)
        self.table.resizeColumnsToContents()
        self.table.resizeRowsToContents()
        self.table.horizontalHeader().setStretchLastSection(True)
        self.status_label.setText(
            f"Исходная строка: {self.source_edit.text()!r}; строк в результате: {len(rows)}"
        )
