"""Общие вспомогательные функции интерфейса."""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal

import psycopg2
from PySide6.QtWidgets import QHeaderView, QMessageBox, QTableWidget, QTableWidgetItem, QWidget

from db import SchemaMissingError, format_db_error


def format_value(value) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, datetime):
        return value.strftime("%d.%m.%Y %H:%M")
    if isinstance(value, date):
        return value.strftime("%d.%m.%Y")
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, (list, tuple)):
        return "{" + ", ".join(format_value(item) for item in value) + "}"
    return str(value)


def fill_table(
    table: QTableWidget, columns: list[str], rows: list[tuple]
) -> None:
    table.setSortingEnabled(False)
    table.clear()
    table.setColumnCount(len(columns))
    table.setHorizontalHeaderLabels(columns)
    table.setRowCount(len(rows))
    for row_index, row in enumerate(rows):
        for column_index, value in enumerate(row):
            item = QTableWidgetItem(format_value(value))
            item.setToolTip(format_value(value))
            table.setItem(row_index, column_index, item)
    header = table.horizontalHeader()
    header.setSectionResizeMode(QHeaderView.ResizeToContents)
    header.setStretchLastSection(True)
    table.setSortingEnabled(True)


def show_error(parent: QWidget, exc: BaseException) -> None:
    if isinstance(exc, SchemaMissingError):
        QMessageBox.warning(parent, "Схема не создана", str(exc))
    elif isinstance(exc, psycopg2.Error):
        QMessageBox.critical(parent, "Ошибка БД", format_db_error(exc))
    else:
        QMessageBox.critical(parent, "Ошибка", str(exc))


def require_identifier(value: str, label: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError(f"Укажите {label}.")
    if len(value) > 63:
        raise ValueError(f"{label} не должно быть длиннее 63 символов.")
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", value):
        raise ValueError(
            f"{label} может содержать только латинские буквы, цифры и «_» "
            "и не может начинаться с цифры."
        )
    return value
