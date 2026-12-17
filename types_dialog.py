"""Модуль пользовательских типов: ENUM, составные типы и создание таблиц."""

from __future__ import annotations

import psycopg2
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from db import COLUMN_TYPES, Database, SchemaMissingError, format_db_error, logger
from ui_utils import require_identifier


class TypesDialog(QDialog):
    """Создание, просмотр, переименование и удаление пользовательских типов."""

    def __init__(self, db: Database, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.db = db
        self.types = []
        self.composite_rows: list[dict] = []
        self.table_rows: list[dict] = []
        if not db.schema_exists():
            raise SchemaMissingError(
                "Схема cyberlab3 ещё не создана. "
                "Сначала нажмите «Создать схему и таблицы»."
            )

        self.setWindowTitle("Пользовательские типы данных")
        self.setModal(True)
        self.resize(900, 680)
        self.setMinimumSize(780, 580)

        layout = QVBoxLayout(self)
        intro = QLabel(
            "ENUM и составные типы создаются в схеме cyberlab3. "
            "Созданные типы можно сразу выбрать при создании таблицы."
        )
        intro.setWordWrap(True)
        intro.setStyleSheet("color: #555;")
        layout.addWidget(intro)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_existing_tab(), "Существующие типы")
        self.tabs.addTab(self._build_enum_tab(), "Создать ENUM")
        self.tabs.addTab(self._build_composite_tab(), "Составной тип")
        self.tabs.addTab(self._build_table_tab(), "Создать таблицу")
        layout.addWidget(self.tabs)

        buttons = QHBoxLayout()
        buttons.addStretch()
        close_button = QPushButton("Закрыть")
        close_button.clicked.connect(self.accept)
        buttons.addWidget(close_button)
        layout.addLayout(buttons)

        self._add_composite_row()
        self._add_table_row()
        self._refresh_types()

    # ------------------------------------------------------------- вкладки
    def _build_existing_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        self.types_table = QTableWidget(0, 3)
        self.types_table.setHorizontalHeaderLabels(("Имя", "Вид", "Состав"))
        self.types_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.types_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.types_table.setAlternatingRowColors(True)
        self.types_table.verticalHeader().setVisible(False)
        self.types_table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self.types_table)

        row = QHBoxLayout()
        refresh_button = QPushButton("Обновить")
        add_value_button = QPushButton("Добавить значение ENUM")
        rename_button = QPushButton("Переименовать")
        drop_button = QPushButton("Удалить тип")
        refresh_button.clicked.connect(self._refresh_types)
        add_value_button.clicked.connect(self._add_enum_value)
        rename_button.clicked.connect(self._rename_type)
        drop_button.clicked.connect(self._drop_type)
        row.addWidget(refresh_button)
        row.addWidget(add_value_button)
        row.addWidget(rename_button)
        row.addWidget(drop_button)
        row.addStretch()
        layout.addLayout(row)
        hint = QLabel(
            "Удалить можно только тип, который не используется таблицами. "
            "При попытке удалить используемый тип СУБД вернёт ошибку."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #777;")
        layout.addWidget(hint)
        return tab

    def _build_enum_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        group = QGroupBox("Новый ENUM")
        form = QFormLayout(group)
        self.enum_name = QLineEdit()
        self.enum_name.setPlaceholderText("Например, threat_level")
        self.enum_values = QLineEdit()
        self.enum_values.setPlaceholderText("LOW, MEDIUM, HIGH, CRITICAL")
        create_button = QPushButton("Создать ENUM")
        create_button.clicked.connect(self._create_enum)
        form.addRow("Имя типа", self.enum_name)
        form.addRow("Значения (через запятую)", self.enum_values)
        form.addRow(create_button)
        layout.addWidget(group)
        hint = QLabel(
            "ENUM можно использовать как тип столбца при создании таблицы "
            "на вкладке «Создать таблицу» или через ALTER TABLE."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #777;")
        layout.addWidget(hint)
        layout.addStretch()
        return tab

    def _build_composite_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        form_group = QGroupBox("Новый составной тип")
        form = QFormLayout(form_group)
        self.composite_name = QLineEdit()
        self.composite_name.setPlaceholderText("Например, attack_location")
        form.addRow("Имя типа", self.composite_name)
        layout.addWidget(form_group)

        fields_group = QGroupBox("Поля составного типа")
        fields_layout = QVBoxLayout(fields_group)
        self.composite_fields_layout = QVBoxLayout()
        fields_layout.addLayout(self.composite_fields_layout)
        add_button = QPushButton("+ поле")
        add_button.clicked.connect(self._add_composite_row)
        fields_layout.addWidget(add_button)
        layout.addWidget(fields_group)

        create_button = QPushButton("Создать составной тип")
        create_button.clicked.connect(self._create_composite)
        layout.addWidget(create_button)
        hint = QLabel(
            "Например: ip TEXT, country TEXT, confidence NUMERIC(5,2). "
            "Составной тип можно выбрать как тип столбца новой таблицы."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #777;")
        layout.addWidget(hint)
        layout.addStretch()
        return tab

    def _build_table_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        form_group = QGroupBox("Новая таблица")
        form = QFormLayout(form_group)
        self.table_name = QLineEdit()
        self.table_name.setPlaceholderText("Например, attack_locations")
        form.addRow("Имя таблицы", self.table_name)
        layout.addWidget(form_group)

        columns_group = QGroupBox("Столбцы (можно выбрать пользовательский тип)")
        columns_layout = QVBoxLayout(columns_group)
        self.table_columns_layout = QVBoxLayout()
        columns_layout.addLayout(self.table_columns_layout)
        add_button = QPushButton("+ столбец")
        add_button.clicked.connect(self._add_table_row)
        columns_layout.addWidget(add_button)
        layout.addWidget(columns_group)

        create_button = QPushButton("Создать таблицу")
        create_button.clicked.connect(self._create_table)
        layout.addWidget(create_button)
        hint = QLabel(
            "Таблица создаётся в схеме cyberlab3 и сразу становится доступна "
            "в конструкторе SELECT, JOIN и ALTER TABLE."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #777;")
        layout.addWidget(hint)
        layout.addStretch()
        return tab

    # ------------------------------------------------------------- типы
    def _refresh_types(self) -> None:
        try:
            self.types = self.db.list_user_types()
        except psycopg2.Error as exc:
            QMessageBox.critical(self, "Ошибка БД", format_db_error(exc))
            return
        self.types_table.setRowCount(len(self.types))
        for row, item in enumerate(self.types):
            self.types_table.setItem(row, 0, QTableWidgetItem(item.name))
            self.types_table.setItem(row, 1, QTableWidgetItem(item.kind))
            self.types_table.setItem(row, 2, QTableWidgetItem(item.definition))
        self.types_table.resizeColumnsToContents()
        self.types_table.horizontalHeader().setStretchLastSection(True)
        for row in self.composite_rows:
            self._fill_type_combo(row["type"])
        for row in self.table_rows:
            self._fill_type_combo(row["type"])

    def _type_options(self) -> list[tuple[str, str]]:
        options = [(label, value) for label, value in COLUMN_TYPES]
        for item in self.types:
            options.append((f"{item.kind} {item.name}", f"custom:{item.name}"))
        return options

    def _fill_type_combo(self, combo: QComboBox) -> None:
        current = combo.currentData()
        combo.blockSignals(True)
        combo.clear()
        for label, value in self._type_options():
            combo.addItem(label, value)
        if current is not None:
            index = combo.findData(current)
            if index >= 0:
                combo.setCurrentIndex(index)
        combo.blockSignals(False)

    def _new_type_combo(self) -> QComboBox:
        combo = QComboBox()
        self._fill_type_combo(combo)
        return combo

    # ------------------------------------------------- строки конструкторов
    def _add_composite_row(self) -> None:
        widget = QWidget()
        layout = QHBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        name = QLineEdit()
        name.setPlaceholderText("имя поля")
        type_combo = self._new_type_combo()
        remove = QPushButton("×")
        remove.setFixedWidth(28)
        layout.addWidget(name, 2)
        layout.addWidget(type_combo, 3)
        layout.addWidget(remove)
        remove.clicked.connect(
            lambda _checked=False, w=widget: self._remove_row(
                self.composite_fields_layout, self.composite_rows, w
            )
        )
        self.composite_fields_layout.addWidget(widget)
        self.composite_rows.append(
            {"widget": widget, "name": name, "type": type_combo}
        )

    def _add_table_row(self) -> None:
        widget = QWidget()
        layout = QHBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        name = QLineEdit()
        name.setPlaceholderText("имя столбца")
        type_combo = self._new_type_combo()
        not_null = QCheckBox("NOT NULL")
        primary = QCheckBox("PK")
        remove = QPushButton("×")
        remove.setFixedWidth(28)
        layout.addWidget(name, 2)
        layout.addWidget(type_combo, 3)
        layout.addWidget(not_null)
        layout.addWidget(primary)
        layout.addWidget(remove)
        remove.clicked.connect(
            lambda _checked=False, w=widget: self._remove_row(
                self.table_columns_layout, self.table_rows, w
            )
        )
        primary.toggled.connect(
            lambda checked, cb=primary: self._only_one_primary(cb) if checked else None
        )
        self.table_columns_layout.addWidget(widget)
        self.table_rows.append(
            {
                "widget": widget,
                "name": name,
                "type": type_combo,
                "not_null": not_null,
                "primary": primary,
            }
        )

    @staticmethod
    def _remove_row(layout, rows: list[dict], widget: QWidget) -> None:
        layout.removeWidget(widget)
        widget.deleteLater()
        rows[:] = [row for row in rows if row["widget"] is not widget]

    def _only_one_primary(self, selected: QCheckBox) -> None:
        for row in self.table_rows:
            if row["primary"] is not selected:
                row["primary"].blockSignals(True)
                row["primary"].setChecked(False)
                row["primary"].blockSignals(False)

    # ------------------------------------------------------------- действия
    def _create_enum(self) -> None:
        try:
            name = require_identifier(self.enum_name.text(), "имя типа")
            values = [
                value.strip()
                for value in self.enum_values.text().split(",")
                if value.strip()
            ]
            if not values:
                raise ValueError("Введите хотя бы одно значение ENUM.")
            self.db.create_enum(name, values)
        except ValueError as exc:
            QMessageBox.warning(self, "Проверьте данные", str(exc))
            return
        except psycopg2.Error as exc:
            QMessageBox.critical(self, "Ошибка БД", format_db_error(exc))
            return
        except Exception as exc:  # noqa: BLE001
            logger.exception("Ошибка создания ENUM")
            QMessageBox.critical(self, "Ошибка", str(exc))
            return
        QMessageBox.information(self, "Готово", f"ENUM {name} создан.")
        self.enum_name.clear()
        self.enum_values.clear()
        self._refresh_types()

    def _create_composite(self) -> None:
        try:
            name = require_identifier(
                self.composite_name.text(), "имя составного типа"
            )
            fields = []
            for row in self.composite_rows:
                field_name = require_identifier(
                    row["name"].text(), "имя поля составного типа"
                )
                fields.append((field_name, row["type"].currentData()))
            if not fields:
                raise ValueError("Добавьте хотя бы одно поле.")
            self.db.create_composite(name, fields)
        except ValueError as exc:
            QMessageBox.warning(self, "Проверьте данные", str(exc))
            return
        except psycopg2.Error as exc:
            QMessageBox.critical(self, "Ошибка БД", format_db_error(exc))
            return
        except Exception as exc:  # noqa: BLE001
            logger.exception("Ошибка создания составного типа")
            QMessageBox.critical(self, "Ошибка", str(exc))
            return
        QMessageBox.information(self, "Готово", f"Составной тип {name} создан.")
        self.composite_name.clear()
        while self.composite_rows:
            self._remove_row(
                self.composite_fields_layout,
                self.composite_rows,
                self.composite_rows[0]["widget"],
            )
        self._add_composite_row()
        self._refresh_types()

    def _create_table(self) -> None:
        try:
            name = require_identifier(self.table_name.text(), "имя таблицы")
            columns = []
            for row in self.table_rows:
                column_name = require_identifier(
                    row["name"].text(), "имя столбца"
                )
                columns.append(
                    {
                        "name": column_name,
                        "type_ref": row["type"].currentData(),
                        "not_null": row["not_null"].isChecked(),
                        "primary_key": row["primary"].isChecked(),
                    }
                )
            if not columns:
                raise ValueError("Добавьте хотя бы один столбец.")
            self.db.create_table(name, columns)
        except ValueError as exc:
            QMessageBox.warning(self, "Проверьте данные", str(exc))
            return
        except psycopg2.Error as exc:
            QMessageBox.critical(self, "Ошибка БД", format_db_error(exc))
            return
        except Exception as exc:  # noqa: BLE001
            logger.exception("Ошибка создания таблицы")
            QMessageBox.critical(self, "Ошибка", str(exc))
            return
        QMessageBox.information(self, "Готово", f"Таблица {name} создана.")
        self.table_name.clear()
        while self.table_rows:
            self._remove_row(
                self.table_columns_layout,
                self.table_rows,
                self.table_rows[0]["widget"],
            )
        self._add_table_row()

    def _selected_type(self) -> str | None:
        row = self.types_table.currentRow()
        if row < 0:
            return None
        item = self.types_table.item(row, 0)
        return item.text() if item else None

    def _selected_type_info(self):
        name = self._selected_type()
        if name is None:
            return None
        return next((item for item in self.types if item.name == name), None)

    def _add_enum_value(self) -> None:
        info = self._selected_type_info()
        if info is None:
            QMessageBox.warning(self, "Нет типа", "Выберите тип в таблице.")
            return
        if info.kind != "ENUM":
            QMessageBox.warning(
                self,
                "Это не ENUM",
                "Добавлять значения можно только в перечисляемый тип ENUM.",
            )
            return
        value, ok = QInputDialog.getText(
            self, "Новое значение ENUM", f"Значение для {info.name}:"
        )
        if not ok:
            return
        try:
            self.db.add_enum_value(info.name, value)
        except ValueError as exc:
            QMessageBox.warning(self, "Проверьте данные", str(exc))
            return
        except psycopg2.Error as exc:
            QMessageBox.critical(self, "Ошибка БД", format_db_error(exc))
            return
        QMessageBox.information(
            self, "Готово", f"В тип {info.name} добавлено значение {value!r}."
        )
        self._refresh_types()

    def _rename_type(self) -> None:
        old_name = self._selected_type()
        if not old_name:
            QMessageBox.warning(self, "Нет типа", "Выберите тип в таблице.")
            return
        new_name, ok = QInputDialog.getText(
            self, "Переименовать тип", f"Новое имя для {old_name}:"
        )
        if not ok:
            return
        try:
            new_name = require_identifier(new_name, "новое имя типа")
            self.db.rename_type(old_name, new_name)
        except ValueError as exc:
            QMessageBox.warning(self, "Проверьте данные", str(exc))
            return
        except psycopg2.Error as exc:
            QMessageBox.critical(self, "Ошибка БД", format_db_error(exc))
            return
        QMessageBox.information(
            self, "Готово", f"Тип {old_name} переименован в {new_name}."
        )
        self._refresh_types()

    def _drop_type(self) -> None:
        name = self._selected_type()
        if not name:
            QMessageBox.warning(self, "Нет типа", "Выберите тип в таблице.")
            return
        answer = QMessageBox.question(
            self,
            "Удалить тип",
            f"Удалить тип {name}?\n"
            "Если он используется таблицами, PostgreSQL отклонит удаление.",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        try:
            self.db.drop_type(name)
        except psycopg2.Error as exc:
            QMessageBox.critical(self, "Ошибка БД", format_db_error(exc))
            return
        QMessageBox.information(self, "Готово", f"Тип {name} удалён.")
        self._refresh_types()
