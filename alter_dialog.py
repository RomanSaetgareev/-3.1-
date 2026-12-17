"""Модальное окно ALTER TABLE: изменение структуры БД."""

from __future__ import annotations

import psycopg2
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
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from db import (
    COLUMN_TYPES,
    ON_ACTIONS,
    Database,
    format_db_error,
    logger,
)
from ui_utils import require_identifier, show_error

CONSTRAINT_TYPES = {
    "c": "CHECK",
    "u": "UNIQUE",
    "f": "FOREIGN KEY",
    "p": "PRIMARY KEY",
}


class AlterDialog(QDialog):
    """Инструменты ALTER TABLE с транзакционным выполнением и откатом."""

    def __init__(self, db: Database, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.db = db
        self.meta = {}
        self.bindings: list[tuple[QComboBox, QComboBox]] = []
        self.table_combos: list[QComboBox] = []
        self.constraints: dict[str, tuple[str, str]] = {}

        self.setWindowTitle("Изменить структуру БД (ALTER TABLE)")
        self.setModal(True)
        self.resize(820, 640)
        self.setMinimumSize(700, 560)

        layout = QVBoxLayout(self)
        intro = QLabel(
            "Все изменения выполняются отдельной транзакцией: при ошибке "
            "PostgreSQL автоматически выполняется ROLLBACK."
        )
        intro.setWordWrap(True)
        intro.setStyleSheet("color: #555;")
        layout.addWidget(intro)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_columns_tab(), "Столбцы")
        self.tabs.addTab(self._build_rename_tab(), "Имена")
        self.tabs.addTab(self._build_type_tab(), "Типы")
        self.tabs.addTab(self._build_check_tab(), "CHECK / NOT NULL")
        self.tabs.addTab(self._build_unique_tab(), "UNIQUE")
        self.tabs.addTab(self._build_fk_tab(), "FOREIGN KEY")
        self.tabs.addTab(self._build_constraints_tab(), "Удаление")
        layout.addWidget(self.tabs)

        buttons = QHBoxLayout()
        buttons.addStretch()
        close_button = QPushButton("Закрыть")
        close_button.clicked.connect(self.accept)
        buttons.addWidget(close_button)
        layout.addLayout(buttons)

        self._refresh_metadata()

    # ------------------------------------------------------------- вкладки
    def _build_columns_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        add_group = QGroupBox("Добавить столбец")
        add_form = QFormLayout(add_group)
        self.add_table = QComboBox()
        self.add_name = QLineEdit()
        self.add_name.setPlaceholderText("Например, source_dataset")
        self.add_type = QComboBox()
        for label, value in COLUMN_TYPES:
            self.add_type.addItem(label, value)
        self.add_not_null = QCheckBox("NOT NULL")
        add_button = QPushButton("Добавить столбец")
        add_button.clicked.connect(self._add_column)
        add_form.addRow("Таблица", self.add_table)
        add_form.addRow("Имя столбца", self.add_name)
        add_form.addRow("Тип данных", self.add_type)
        add_form.addRow("", self.add_not_null)
        add_form.addRow(add_button)
        layout.addWidget(add_group)

        drop_group = QGroupBox("Удалить столбец")
        drop_form = QFormLayout(drop_group)
        self.drop_table = QComboBox()
        self.drop_column = QComboBox()
        drop_button = QPushButton("Удалить столбец")
        drop_button.clicked.connect(self._drop_column)
        drop_form.addRow("Таблица", self.drop_table)
        drop_form.addRow("Столбец", self.drop_column)
        drop_form.addRow(drop_button)
        layout.addWidget(drop_group)
        layout.addStretch()

        self._register(self.drop_table, self.drop_column)
        self.table_combos.extend([self.add_table, self.drop_table])
        return tab

    def _build_rename_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        table_group = QGroupBox("Переименовать таблицу")
        table_form = QFormLayout(table_group)
        self.rename_table_combo = QComboBox()
        self.new_table_name = QLineEdit()
        self.new_table_name.setPlaceholderText("Новое имя таблицы")
        rename_table_button = QPushButton("Переименовать таблицу")
        rename_table_button.clicked.connect(self._rename_table)
        table_form.addRow("Таблица", self.rename_table_combo)
        table_form.addRow("Новое имя", self.new_table_name)
        table_form.addRow(rename_table_button)
        layout.addWidget(table_group)

        column_group = QGroupBox("Переименовать столбец")
        column_form = QFormLayout(column_group)
        self.rename_column_table = QComboBox()
        self.rename_column_combo = QComboBox()
        self.new_column_name = QLineEdit()
        self.new_column_name.setPlaceholderText("Новое имя столбца")
        rename_column_button = QPushButton("Переименовать столбец")
        rename_column_button.clicked.connect(self._rename_column)
        column_form.addRow("Таблица", self.rename_column_table)
        column_form.addRow("Столбец", self.rename_column_combo)
        column_form.addRow("Новое имя", self.new_column_name)
        column_form.addRow(rename_column_button)
        layout.addWidget(column_group)
        layout.addStretch()

        self._register(self.rename_column_table, self.rename_column_combo)
        self.table_combos.extend([self.rename_table_combo, self.rename_column_table])
        return tab

    def _build_type_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        group = QGroupBox("Изменить тип данных столбца")
        form = QFormLayout(group)
        self.type_table = QComboBox()
        self.type_column = QComboBox()
        self.new_type = QComboBox()
        for label, value in COLUMN_TYPES:
            self.new_type.addItem(label, value)
        button = QPushButton("Изменить тип")
        button.clicked.connect(self._alter_type)
        form.addRow("Таблица", self.type_table)
        form.addRow("Столбец", self.type_column)
        form.addRow("Новый тип", self.new_type)
        form.addRow(button)
        hint = QLabel(
            "PostgreSQL преобразует существующие значения через CAST. "
            "Если данные несовместимы с новым типом, транзакция будет откатана."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #777;")
        form.addRow(hint)
        layout.addWidget(group)
        layout.addStretch()

        self._register(self.type_table, self.type_column)
        self.table_combos.append(self.type_table)
        return tab

    def _build_check_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        group = QGroupBox("Таблица и столбец")
        form = QFormLayout(group)
        self.def_table = QComboBox()
        self.def_column = QComboBox()
        form.addRow("Таблица", self.def_table)
        form.addRow("Столбец", self.def_column)
        layout.addWidget(group)

        null_group = QGroupBox("Ограничение NOT NULL")
        null_layout = QHBoxLayout(null_group)
        set_button = QPushButton("Установить NOT NULL")
        unset_button = QPushButton("Снять NOT NULL")
        set_button.clicked.connect(lambda: self._set_not_null(True))
        unset_button.clicked.connect(lambda: self._set_not_null(False))
        null_layout.addWidget(set_button)
        null_layout.addWidget(unset_button)
        layout.addWidget(null_group)

        check_group = QGroupBox("Добавить CHECK")
        check_form = QFormLayout(check_group)
        self.check_name = QLineEdit()
        self.check_name.setPlaceholderText("Необязательно; пусто — имя автоматически")
        self.check_expression = QLineEdit()
        self.check_expression.setPlaceholderText("Например: dataset_size > 100")
        check_button = QPushButton("Добавить CHECK")
        check_button.clicked.connect(self._add_check)
        check_form.addRow("Имя ограничения", self.check_name)
        check_form.addRow("Выражение", self.check_expression)
        check_form.addRow(check_button)
        layout.addWidget(check_group)
        layout.addStretch()

        self._register(self.def_table, self.def_column)
        self.table_combos.append(self.def_table)
        return tab

    def _build_unique_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        group = QGroupBox("Добавить ограничение UNIQUE")
        form = QFormLayout(group)
        self.unique_table = QComboBox()
        self.unique_column = QComboBox()
        self.unique_name = QLineEdit()
        self.unique_name.setPlaceholderText("Необязательно; пусто — имя автоматически")
        button = QPushButton("Добавить UNIQUE")
        button.clicked.connect(self._add_unique)
        form.addRow("Таблица", self.unique_table)
        form.addRow("Столбец", self.unique_column)
        form.addRow("Имя ограничения", self.unique_name)
        form.addRow(button)
        hint = QLabel(
            "Если в таблице уже есть повторяющиеся значения, PostgreSQL "
            "отклонит добавление ограничения и выполнит ROLLBACK."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #777;")
        form.addRow(hint)
        layout.addWidget(group)
        layout.addStretch()

        self._register(self.unique_table, self.unique_column)
        self.table_combos.append(self.unique_table)
        return tab

    def _build_fk_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        group = QGroupBox("Добавить FOREIGN KEY (один столбец)")
        form = QFormLayout(group)
        self.fk_table = QComboBox()
        self.fk_column = QComboBox()
        self.fk_parent = QComboBox()
        self.fk_parent_column = QComboBox()
        self.fk_on_delete = QComboBox()
        self.fk_on_delete.addItems(ON_ACTIONS)
        self.fk_on_delete.setCurrentText("NO ACTION")
        self.fk_on_update = QComboBox()
        self.fk_on_update.addItems(ON_ACTIONS)
        self.fk_on_update.setCurrentText("NO ACTION")
        self.fk_name = QLineEdit()
        self.fk_name.setPlaceholderText("Необязательно; пусто — имя автоматически")
        button = QPushButton("Добавить FOREIGN KEY")
        button.clicked.connect(self._add_fk)
        form.addRow("Дочерняя таблица", self.fk_table)
        form.addRow("Дочерний столбец", self.fk_column)
        form.addRow("Родительская таблица", self.fk_parent)
        form.addRow("Родительский столбец", self.fk_parent_column)
        form.addRow("ON DELETE", self.fk_on_delete)
        form.addRow("ON UPDATE", self.fk_on_update)
        form.addRow("Имя ограничения", self.fk_name)
        form.addRow(button)
        hint = QLabel(
            "Типы связываемых столбцов должны быть совместимы, а значения "
            "дочернего столбца — существовать в родительском."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #777;")
        form.addRow(hint)
        layout.addWidget(group)
        layout.addStretch()

        self._register(self.fk_table, self.fk_column)
        self._register(self.fk_parent, self.fk_parent_column)
        self.table_combos.extend([self.fk_table, self.fk_parent])
        return tab

    def _build_constraints_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        group = QGroupBox("Удалить ограничение")
        form = QFormLayout(group)
        self.con_table = QComboBox()
        self.con_combo = QComboBox()
        self.con_definition = QLabel("—")
        self.con_definition.setWordWrap(True)
        self.con_definition.setStyleSheet("color: #555;")
        button = QPushButton("Удалить ограничение")
        button.clicked.connect(self._drop_constraint)
        form.addRow("Таблица", self.con_table)
        form.addRow("Ограничение", self.con_combo)
        form.addRow("Определение", self.con_definition)
        form.addRow(button)
        layout.addWidget(group)
        hint = QLabel(
            "Здесь перечислены CHECK, UNIQUE, FOREIGN KEY и PRIMARY KEY. "
            "Для снятия NOT NULL используйте вкладку CHECK / NOT NULL."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #777;")
        layout.addWidget(hint)
        layout.addStretch()

        self.con_table.currentTextChanged.connect(self._load_constraints)
        self.con_combo.currentIndexChanged.connect(
            lambda _index: self._show_constraint_definition()
        )
        self.table_combos.append(self.con_table)
        return tab

    # ----------------------------------------------------------- метаданные
    def _register(self, table_combo: QComboBox, column_combo: QComboBox) -> None:
        self.bindings.append((table_combo, column_combo))
        table_combo.currentTextChanged.connect(
            lambda _text, tc=table_combo, cc=column_combo: self._fill_columns(tc, cc)
        )

    def _refresh_metadata(self) -> None:
        self.meta = self.db.schema_metadata()
        for combo in self.table_combos:
            current = combo.currentText()
            combo.blockSignals(True)
            combo.clear()
            combo.addItems(sorted(self.meta.keys()))
            if current in self.meta:
                combo.setCurrentText(current)
            combo.blockSignals(False)
        for table_combo, column_combo in self.bindings:
            self._fill_columns(table_combo, column_combo)
        self._load_constraints(self.con_table.currentText())

    def _fill_columns(self, table_combo: QComboBox, column_combo: QComboBox) -> None:
        table = table_combo.currentText()
        current = column_combo.currentText()
        column_combo.blockSignals(True)
        column_combo.clear()
        columns = [column.name for column in self.meta.get(table, [])]
        column_combo.addItems(columns)
        if current in columns:
            column_combo.setCurrentText(current)
        column_combo.blockSignals(False)

    def _load_constraints(self, table: str) -> None:
        self.constraints = {}
        self.con_combo.blockSignals(True)
        self.con_combo.clear()
        if table:
            try:
                rows = self.db.list_constraints(table)
            except psycopg2.Error as exc:
                logger.error("Не удалось прочитать ограничения: %s", exc)
                rows = []
            for name, contype, definition in rows:
                type_label = CONSTRAINT_TYPES.get(contype, contype)
                self.constraints[name] = (type_label, definition)
                self.con_combo.addItem(f"{name} [{type_label}]", name)
                index = self.con_combo.count() - 1
                self.con_combo.setItemData(index, definition, 3)
        self.con_combo.blockSignals(False)
        self._show_constraint_definition()

    def _show_constraint_definition(self) -> None:
        name = self.con_combo.currentData()
        if name and name in self.constraints:
            type_label, definition = self.constraints[name]
            self.con_definition.setText(f"{type_label}: {definition}")
        else:
            self.con_definition.setText("—")

    # -------------------------------------------------------------- действия
    def _perform(self, success_text: str, action) -> None:
        try:
            action()
        except ValueError as exc:
            QMessageBox.warning(self, "Проверьте данные", str(exc))
            return
        except psycopg2.Error as exc:
            QMessageBox.critical(self, "Ошибка изменения структуры", format_db_error(exc))
            return
        except Exception as exc:  # noqa: BLE001
            logger.exception("Неожиданная ошибка ALTER TABLE")
            show_error(self, exc)
            return
        QMessageBox.information(self, "Готово", success_text)
        try:
            self._refresh_metadata()
        except psycopg2.Error as exc:
            QMessageBox.critical(self, "Ошибка БД", format_db_error(exc))

    def _add_column(self) -> None:
        table = self.add_table.currentText()
        try:
            column = require_identifier(self.add_name.text(), "имя столбца")
        except ValueError as exc:
            QMessageBox.warning(self, "Проверьте данные", str(exc))
            return
        type_sql = self.add_type.currentData()
        not_null = self.add_not_null.isChecked()
        self._perform(
            f"Столбец {table}.{column} добавлен.",
            lambda: self.db.add_column(table, column, type_sql, not_null),
        )
        self.add_name.clear()

    def _drop_column(self) -> None:
        table = self.drop_table.currentText()
        column = self.drop_column.currentText()
        if not table or not column:
            QMessageBox.warning(self, "Нет данных", "Выберите таблицу и столбец.")
            return
        answer = QMessageBox.question(
            self,
            "Удалить столбец",
            f"Удалить столбец {table}.{column}?\nДанные этого столбца будут потеряны.",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        self._perform(
            f"Столбец {table}.{column} удалён.",
            lambda: self.db.drop_column(table, column),
        )

    def _rename_table(self) -> None:
        table = self.rename_table_combo.currentText()
        try:
            new_name = require_identifier(self.new_table_name.text(), "новое имя таблицы")
        except ValueError as exc:
            QMessageBox.warning(self, "Проверьте данные", str(exc))
            return
        self._perform(
            f"Таблица {table} переименована в {new_name}.",
            lambda: self.db.rename_table(table, new_name),
        )
        self.new_table_name.clear()

    def _rename_column(self) -> None:
        table = self.rename_column_table.currentText()
        column = self.rename_column_combo.currentText()
        if not column:
            QMessageBox.warning(self, "Нет данных", "Выберите столбец.")
            return
        try:
            new_name = require_identifier(
                self.new_column_name.text(), "новое имя столбца"
            )
        except ValueError as exc:
            QMessageBox.warning(self, "Проверьте данные", str(exc))
            return
        self._perform(
            f"Столбец {table}.{column} переименован в {new_name}.",
            lambda: self.db.rename_column(table, column, new_name),
        )
        self.new_column_name.clear()

    def _alter_type(self) -> None:
        table = self.type_table.currentText()
        column = self.type_column.currentText()
        if not table or not column:
            QMessageBox.warning(self, "Нет данных", "Выберите таблицу и столбец.")
            return
        type_label = self.new_type.currentText()
        type_sql = self.new_type.currentData()
        self._perform(
            f"Тип столбца {table}.{column} изменён на {type_label}.",
            lambda: self.db.alter_column_type(table, column, type_sql),
        )

    def _set_not_null(self, enabled: bool) -> None:
        table = self.def_table.currentText()
        column = self.def_column.currentText()
        if not table or not column:
            QMessageBox.warning(self, "Нет данных", "Выберите таблицу и столбец.")
            return
        action = "установлен" if enabled else "снят"
        self._perform(
            f"NOT NULL {action} для {table}.{column}.",
            lambda: self.db.set_not_null(table, column, enabled),
        )

    def _add_check(self) -> None:
        table = self.def_table.currentText()
        expression = self.check_expression.text().strip()
        name = self.check_name.text().strip()
        if name:
            try:
                name = require_identifier(name, "имя ограничения")
            except ValueError as exc:
                QMessageBox.warning(self, "Проверьте данные", str(exc))
                return
        if not expression:
            QMessageBox.warning(self, "Проверьте данные", "Введите выражение CHECK.")
            return
        self._perform(
            f"Ограничение CHECK добавлено к таблице {table}.",
            lambda: self.db.add_check(table, name, expression),
        )
        self.check_name.clear()
        self.check_expression.clear()

    def _add_unique(self) -> None:
        table = self.unique_table.currentText()
        column = self.unique_column.currentText()
        if not table or not column:
            QMessageBox.warning(self, "Нет данных", "Выберите таблицу и столбец.")
            return
        name = self.unique_name.text().strip()
        if name:
            try:
                name = require_identifier(name, "имя ограничения")
            except ValueError as exc:
                QMessageBox.warning(self, "Проверьте данные", str(exc))
                return
        self._perform(
            f"Ограничение UNIQUE добавлено на {table}.{column}.",
            lambda: self.db.add_unique(table, name, column),
        )
        self.unique_name.clear()

    def _add_fk(self) -> None:
        table = self.fk_table.currentText()
        column = self.fk_column.currentText()
        ref_table = self.fk_parent.currentText()
        ref_column = self.fk_parent_column.currentText()
        if not all((table, column, ref_table, ref_column)):
            QMessageBox.warning(
                self, "Нет данных", "Выберите таблицы и связываемые столбцы."
            )
            return
        name = self.fk_name.text().strip()
        if name:
            try:
                name = require_identifier(name, "имя ограничения")
            except ValueError as exc:
                QMessageBox.warning(self, "Проверьте данные", str(exc))
                return
        on_delete = self.fk_on_delete.currentText()
        on_update = self.fk_on_update.currentText()
        self._perform(
            f"FOREIGN KEY {table}.{column} → {ref_table}.{ref_column} добавлен.",
            lambda: self.db.add_foreign_key(
                table, name, column, ref_table, ref_column, on_delete, on_update
            ),
        )
        self.fk_name.clear()

    def _drop_constraint(self) -> None:
        table = self.con_table.currentText()
        name = self.con_combo.currentData()
        if not table or not name:
            QMessageBox.warning(
                self, "Нет ограничения", "В таблице нет ограничений для удаления."
            )
            return
        type_label, definition = self.constraints.get(name, ("ограничение", ""))
        answer = QMessageBox.question(
            self,
            "Удалить ограничение",
            f"Удалить {type_label} «{name}» из таблицы {table}?\n\n{definition}",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        self._perform(
            f"Ограничение {name} удалено.",
            lambda: self.db.drop_constraint(table, name),
        )
