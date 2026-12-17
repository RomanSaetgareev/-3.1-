"""Окно вывода данных: сводная таблица и конструктор SELECT."""

from __future__ import annotations

import psycopg2
from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from db import ATTACK_TYPES, Database, SchemaMissingError, format_db_error, logger
from expression_dialogs import CaseDialog, CoalesceDialog, NullIfDialog
from query_builder import (
    AGGREGATES,
    FILTER_OPERATORS,
    HAVING_OPERATORS,
    ORDER_DIRECTIONS,
    TEXT_SEARCH_TYPES,
    Aggregate,
    ComputedColumn,
    Condition,
    SubqueryFilter,
    build_select,
)
from string_dialog import StringFunctionsDialog
from subquery_dialog import SubqueryDialog
from ui_utils import fill_table, show_error

SUMMARY_HEADERS = (
    "ID",
    "Эксперимент",
    "Атака",
    "Модель",
    "Дата начала",
    "Датасет",
    "F1",
    "Теги",
    "Запусков",
    "Лучшая accuracy",
)


class ViewDialog(QDialog):
    """Модальное окно: сводная таблица ЛР1 + расширенный конструктор SELECT."""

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
        self.where_rows: list[dict] = []
        self.computed_columns: list[ComputedColumn] = []
        self.subquery_filter: SubqueryFilter | None = None

        self.setWindowTitle("Показать данные")
        self.setModal(True)
        self.resize(1150, 790)
        self.setMinimumSize(980, 680)

        layout = QVBoxLayout(self)
        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_summary_tab(), "Сводная таблица")
        self.tabs.addTab(self._build_builder_tab(), "Конструктор SELECT")
        layout.addWidget(self.tabs)

        bottom = QHBoxLayout()
        self.string_button = QPushButton("Строковые функции")
        self.string_button.clicked.connect(self._open_string_functions)
        bottom.addWidget(self.string_button)
        bottom.addStretch()
        close_button = QPushButton("Закрыть")
        close_button.clicked.connect(self.accept)
        bottom.addWidget(close_button)
        layout.addLayout(bottom)

        self._load_summary()
        self._on_table_changed()

    # ------------------------------------------------------- сводная таблица
    def _build_summary_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        filters = QGroupBox("Фильтры")
        filter_layout = QHBoxLayout(filters)
        self.attack_filter = QComboBox()
        self.attack_filter.addItem("Все атаки", None)
        for attack in ATTACK_TYPES:
            self.attack_filter.addItem(attack, attack)
        self.date_check = QCheckBox("С даты:")
        self.date_edit = QDateEdit(QDate.currentDate().addMonths(-1))
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setDisplayFormat("dd.MM.yyyy")
        self.date_edit.setEnabled(False)
        self.f1_check = QCheckBox("F1 не ниже:")
        self.f1_spin = QDoubleSpinBox()
        self.f1_spin.setRange(0.0, 1.0)
        self.f1_spin.setDecimals(2)
        self.f1_spin.setSingleStep(0.05)
        self.f1_spin.setValue(0.80)
        self.f1_spin.setEnabled(False)
        apply_button = QPushButton("Применить")

        filter_layout.addWidget(QLabel("Тип атаки:"))
        filter_layout.addWidget(self.attack_filter)
        filter_layout.addSpacing(8)
        filter_layout.addWidget(self.date_check)
        filter_layout.addWidget(self.date_edit)
        filter_layout.addSpacing(8)
        filter_layout.addWidget(self.f1_check)
        filter_layout.addWidget(self.f1_spin)
        filter_layout.addStretch()
        filter_layout.addWidget(apply_button)
        layout.addWidget(filters)

        self.summary_table = QTableWidget(0, len(SUMMARY_HEADERS))
        self.summary_table.setHorizontalHeaderLabels(SUMMARY_HEADERS)
        self.summary_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.summary_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.summary_table.setAlternatingRowColors(True)
        self.summary_table.verticalHeader().setVisible(False)
        layout.addWidget(self.summary_table)

        self.summary_count = QLabel("Найдено экспериментов: 0")
        self.summary_count.setStyleSheet("color: #555;")
        layout.addWidget(self.summary_count)

        self.date_check.toggled.connect(self.date_edit.setEnabled)
        self.f1_check.toggled.connect(self.f1_spin.setEnabled)
        apply_button.clicked.connect(self._load_summary)
        return tab

    def _load_summary(self) -> None:
        attack = self.attack_filter.currentData()
        date_from = (
            self.date_edit.date().toPython() if self.date_check.isChecked() else None
        )
        min_f1 = self.f1_spin.value() if self.f1_check.isChecked() else None
        try:
            rows = self.db.fetch_summary(
                attack=attack, date_from=date_from, min_f1=min_f1
            )
        except psycopg2.Error as exc:
            QMessageBox.critical(self, "Ошибка БД", format_db_error(exc))
            return
        fill_table(self.summary_table, list(SUMMARY_HEADERS), rows)
        self.summary_count.setText(f"Найдено экспериментов: {len(rows)}")

    # ---------------------------------------------------- конструктор SELECT
    def _build_builder_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        source_row = QHBoxLayout()
        source_row.addWidget(QLabel("Таблица:"))
        self.source_table = QComboBox()
        self.source_table.addItems(self.tables)
        if "experiments" in self.tables:
            self.source_table.setCurrentText("experiments")
        source_row.addWidget(self.source_table)
        source_row.addSpacing(16)
        source_row.addWidget(QLabel("Лимит строк:"))
        self.limit_spin = QSpinBox()
        self.limit_spin.setRange(1, 100_000)
        self.limit_spin.setValue(200)
        self.limit_spin.setGroupSeparatorShown(True)
        source_row.addWidget(self.limit_spin)
        source_row.addStretch()
        self.run_button = QPushButton("Выполнить запрос")
        self.run_button.setDefault(True)
        self.run_button.clicked.connect(self._run_query)
        source_row.addWidget(self.run_button)
        layout.addLayout(source_row)

        splitter = QSplitter(Qt.Vertical)
        settings = QWidget()
        settings_layout = QVBoxLayout(settings)
        settings_layout.setContentsMargins(0, 0, 0, 0)

        columns_row = QHBoxLayout()
        columns_group = QGroupBox("Столбцы для вывода")
        columns_layout = QVBoxLayout(columns_group)
        self.columns_list = self._make_check_list()
        columns_layout.addWidget(self.columns_list)
        columns_row.addWidget(columns_group, 2)

        group_group = QGroupBox("GROUP BY")
        group_layout = QVBoxLayout(group_group)
        self.group_list = self._make_check_list()
        group_layout.addWidget(self.group_list)
        columns_row.addWidget(group_group, 1)

        aggregate_group = QGroupBox("Агрегаты")
        aggregate_layout = QVBoxLayout(aggregate_group)
        self.aggregate_table = QTableWidget(0, 3)
        self.aggregate_table.setHorizontalHeaderLabels(("Функция", "Столбец", ""))
        self.aggregate_table.verticalHeader().setVisible(False)
        self.aggregate_table.setMaximumHeight(125)
        header = self.aggregate_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        header.setSectionResizeMode(2, QHeaderView.Fixed)
        self.aggregate_table.setColumnWidth(2, 32)
        aggregate_layout.addWidget(self.aggregate_table)
        add_aggregate_button = QPushButton("+ агрегат")
        add_aggregate_button.clicked.connect(self._add_aggregate_row)
        aggregate_layout.addWidget(add_aggregate_button)
        columns_row.addWidget(aggregate_group, 2)
        settings_layout.addLayout(columns_row)

        filters_row = QHBoxLayout()
        where_group = QGroupBox("WHERE — условия")
        where_layout = QVBoxLayout(where_group)
        self.where_layout = QVBoxLayout()
        where_layout.addLayout(self.where_layout)
        add_where_button = QPushButton("+ условие")
        add_where_button.clicked.connect(self._add_where_row)
        where_layout.addWidget(add_where_button)
        filters_row.addWidget(where_group, 3)

        search_group = QGroupBox("Поиск по тексту: LIKE / POSIX")
        search_form = QFormLayout(search_group)
        self.search_column = QComboBox()
        self.search_type = QComboBox()
        for label, value in TEXT_SEARCH_TYPES:
            self.search_type.addItem(label, value)
        self.search_value = QLineEdit()
        self.search_value.setPlaceholderText("Шаблон: %DDoS% или ^DDoS.*$")
        search_form.addRow("Столбец", self.search_column)
        search_form.addRow("Тип поиска", self.search_type)
        search_form.addRow("Шаблон", self.search_value)
        filters_row.addWidget(search_group, 2)
        settings_layout.addLayout(filters_row)

        subquery_group = QGroupBox("Фильтр-подзапрос (EXISTS / ANY / ALL)")
        subquery_layout = QHBoxLayout(subquery_group)
        self.subquery_enabled = QCheckBox("Использовать")
        self.subquery_enabled.setEnabled(False)
        self.subquery_summary = QLabel("не задан")
        self.subquery_summary.setStyleSheet("color: #555;")
        configure_subquery = QPushButton("Настроить подзапрос…")
        configure_subquery.clicked.connect(self._configure_subquery)
        subquery_layout.addWidget(self.subquery_enabled)
        subquery_layout.addWidget(self.subquery_summary, 1)
        subquery_layout.addWidget(configure_subquery)
        settings_layout.addWidget(subquery_group)

        having_row = QHBoxLayout()
        computed_group = QGroupBox("Вычисляемые столбцы")
        computed_layout = QVBoxLayout(computed_group)
        self.computed_list = QListWidget()
        self.computed_list.setMaximumHeight(62)
        computed_layout.addWidget(self.computed_list)
        computed_buttons = QHBoxLayout()
        case_button = QPushButton("+ CASE")
        coalesce_button = QPushButton("+ COALESCE")
        nullif_button = QPushButton("+ NULLIF")
        remove_computed = QPushButton("−")
        remove_computed.setFixedWidth(30)
        case_button.clicked.connect(self._add_case)
        coalesce_button.clicked.connect(self._add_coalesce)
        nullif_button.clicked.connect(self._add_nullif)
        remove_computed.clicked.connect(self._remove_computed)
        computed_buttons.addWidget(case_button)
        computed_buttons.addWidget(coalesce_button)
        computed_buttons.addWidget(nullif_button)
        computed_buttons.addWidget(remove_computed)
        computed_layout.addLayout(computed_buttons)
        having_row.addWidget(computed_group, 3)

        having_group = QGroupBox("HAVING — фильтр групп")
        having_layout = QVBoxLayout(having_group)
        self.having_enabled = QCheckBox("Использовать HAVING")
        having_layout.addWidget(self.having_enabled)
        having_form_layout = QHBoxLayout()
        self.having_function = QComboBox()
        self.having_function.addItems(AGGREGATES)
        self.having_column = QComboBox()
        self.having_operator = QComboBox()
        self.having_operator.addItems(HAVING_OPERATORS)
        self.having_value = QLineEdit()
        self.having_value.setPlaceholderText("значение")
        having_form_layout.addWidget(self.having_function)
        having_form_layout.addWidget(self.having_column)
        having_form_layout.addWidget(self.having_operator)
        having_form_layout.addWidget(self.having_value)
        having_layout.addLayout(having_form_layout)
        having_row.addWidget(having_group, 2)

        order_group = QGroupBox("ORDER BY")
        order_form = QFormLayout(order_group)
        self.order_column = QComboBox()
        self.order_direction = QComboBox()
        self.order_direction.addItems(ORDER_DIRECTIONS)
        order_form.addRow("Столбец", self.order_column)
        order_form.addRow("Направление", self.order_direction)
        having_row.addWidget(order_group, 1)
        settings_layout.addLayout(having_row)

        splitter.addWidget(settings)
        results = QWidget()
        results_layout = QVBoxLayout(results)
        results_layout.setContentsMargins(0, 0, 0, 0)
        self.result_count = QLabel("Выполните запрос, чтобы увидеть результат.")
        self.result_count.setStyleSheet("color: #555;")
        results_layout.addWidget(self.result_count)
        self.result_table = QTableWidget(0, 0)
        self.result_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.result_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.result_table.setAlternatingRowColors(True)
        self.result_table.verticalHeader().setVisible(False)
        results_layout.addWidget(self.result_table)
        splitter.addWidget(results)
        splitter.setSizes([430, 280])
        layout.addWidget(splitter)

        self.source_table.currentTextChanged.connect(
            lambda _text: self._on_table_changed()
        )
        self.having_enabled.toggled.connect(self._update_having_enabled)
        self._update_having_enabled(False)
        self._add_where_row()
        return tab

    def _make_check_list(self) -> QListWidget:
        widget = QListWidget()
        widget.setMaximumHeight(120)
        return widget

    @staticmethod
    def _checked_names(widget: QListWidget) -> list[str]:
        names = []
        for index in range(widget.count()):
            item = widget.item(index)
            if item.checkState() == Qt.CheckState.Checked:
                names.append(item.text())
        return names

    def _fill_check_list(
        self, widget: QListWidget, names: list[str], check_first: int = 0
    ) -> None:
        widget.clear()
        for index, name in enumerate(names):
            item = QListWidgetItem(name)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(
                Qt.CheckState.Checked
                if index < check_first
                else Qt.CheckState.Unchecked
            )
            widget.addItem(item)

    def _current_columns(self) -> list[str]:
        table = self.source_table.currentText()
        return [column.name for column in self.meta.get(table, [])]

    def _on_table_changed(self) -> None:
        columns = self._current_columns()
        self._fill_check_list(self.columns_list, columns, check_first=4)
        self._fill_check_list(self.group_list, columns, check_first=0)

        for row in range(self.aggregate_table.rowCount()):
            combo = self.aggregate_table.cellWidget(row, 1)
            if isinstance(combo, QComboBox):
                self._fill_column_combo(combo, columns, include_star=True)

        for row in self.where_rows:
            self._fill_column_combo(row["column"], columns, include_star=False)

        current_search = self.search_column.currentText()
        self.search_column.clear()
        self.search_column.addItems(columns)
        if current_search in columns:
            self.search_column.setCurrentText(current_search)
        elif "title" in columns:
            self.search_column.setCurrentText("title")

        current_having = self.having_column.currentText()
        self.having_column.clear()
        self.having_column.addItem("*", "*")
        for column in columns:
            self.having_column.addItem(column, column)
        if current_having:
            index = self.having_column.findData(current_having)
            if index >= 0:
                self.having_column.setCurrentIndex(index)

        current_order = self.order_column.currentData()
        self.order_column.clear()
        self.order_column.addItem("— без сортировки —", None)
        for column in columns:
            self.order_column.addItem(column, column)
        if current_order is not None:
            index = self.order_column.findData(current_order)
            if index >= 0:
                self.order_column.setCurrentIndex(index)

        self.computed_columns.clear()
        self.computed_list.clear()
        self.subquery_filter = None
        self.subquery_enabled.setChecked(False)
        self.subquery_enabled.setEnabled(False)
        self.subquery_summary.setText("не задан")

    @staticmethod
    def _fill_column_combo(
        combo: QComboBox, columns: list[str], include_star: bool
    ) -> None:
        current = combo.currentText()
        combo.blockSignals(True)
        combo.clear()
        if include_star:
            combo.addItem("*", "*")
        for column in columns:
            combo.addItem(column, column)
        if current:
            index = combo.findText(current)
            if index >= 0:
                combo.setCurrentIndex(index)
        combo.blockSignals(False)

    def _add_where_row(self) -> None:
        row_widget = QWidget()
        row_layout = QHBoxLayout(row_widget)
        row_layout.setContentsMargins(0, 0, 0, 0)
        column = QComboBox()
        self._fill_column_combo(column, self._current_columns(), include_star=False)
        operator = QComboBox()
        operator.addItems(FILTER_OPERATORS)
        value = QLineEdit()
        value.setPlaceholderText("значение")
        remove = QPushButton("×")
        remove.setFixedWidth(28)
        row_layout.addWidget(column, 3)
        row_layout.addWidget(operator, 2)
        row_layout.addWidget(value, 3)
        row_layout.addWidget(remove)
        operator.currentTextChanged.connect(
            lambda text, edit=value: edit.setEnabled(
                text not in ("IS NULL", "IS NOT NULL")
            )
        )
        remove.clicked.connect(
            lambda _checked=False, widget=row_widget: self._remove_where_row(widget)
        )
        self.where_layout.addWidget(row_widget)
        self.where_rows.append(
            {"widget": row_widget, "column": column, "operator": operator, "value": value}
        )

    def _remove_where_row(self, widget: QWidget) -> None:
        self.where_layout.removeWidget(widget)
        widget.deleteLater()
        self.where_rows = [
            row for row in self.where_rows if row["widget"] is not widget
        ]

    def _add_aggregate_row(self) -> None:
        row = self.aggregate_table.rowCount()
        self.aggregate_table.insertRow(row)
        function = QComboBox()
        function.addItems(AGGREGATES)
        column = QComboBox()
        self._fill_column_combo(column, self._current_columns(), include_star=True)
        remove = QPushButton("×")
        remove.setFixedWidth(28)
        remove.clicked.connect(
            lambda _checked=False, button=remove: self._remove_aggregate_button(button)
        )
        self.aggregate_table.setCellWidget(row, 0, function)
        self.aggregate_table.setCellWidget(row, 1, column)
        self.aggregate_table.setCellWidget(row, 2, remove)

    def _remove_aggregate_button(self, button: QPushButton) -> None:
        for row in range(self.aggregate_table.rowCount()):
            if self.aggregate_table.cellWidget(row, 2) is button:
                self.aggregate_table.removeRow(row)
                return

    def _update_having_enabled(self, enabled: bool) -> None:
        for widget in (
            self.having_function,
            self.having_column,
            self.having_operator,
            self.having_value,
        ):
            widget.setEnabled(enabled)

    def _configure_subquery(self) -> None:
        dialog = SubqueryDialog(
            self.db,
            self.source_table.currentText(),
            self._current_columns(),
            self.meta,
            self,
        )
        if dialog.exec() == QDialog.Accepted and dialog.filter is not None:
            self.subquery_filter = dialog.filter
            self.subquery_summary.setText(dialog.summary())
            self.subquery_enabled.setEnabled(True)
            self.subquery_enabled.setChecked(True)

    def _add_case(self) -> None:
        dialog = CaseDialog(self._current_columns(), self)
        if dialog.exec() == QDialog.Accepted and dialog.computed is not None:
            self.computed_columns.append(dialog.computed)
            self._refresh_computed_list()

    def _add_coalesce(self) -> None:
        dialog = CoalesceDialog(self._current_columns(), self)
        if dialog.exec() == QDialog.Accepted and dialog.computed is not None:
            self.computed_columns.append(dialog.computed)
            self._refresh_computed_list()

    def _add_nullif(self) -> None:
        dialog = NullIfDialog(self._current_columns(), self)
        if dialog.exec() == QDialog.Accepted and dialog.computed is not None:
            self.computed_columns.append(dialog.computed)
            self._refresh_computed_list()

    def _remove_computed(self) -> None:
        row = self.computed_list.currentRow()
        if row < 0:
            return
        self.computed_columns.pop(row)
        self._refresh_computed_list()

    def _refresh_computed_list(self) -> None:
        self.computed_list.clear()
        for item in self.computed_columns:
            label = f"{item.kind}: {item.alias}"
            list_item = QListWidgetItem(label)
            if item.kind.upper() == "CASE":
                list_item.setToolTip(
                    f"CASE, веток WHEN: {len(item.branches)}, ELSE={item.else_value}"
                )
            else:
                list_item.setToolTip(
                    f"{item.kind}({item.column}, {item.value!r})"
                )
            self.computed_list.addItem(list_item)

    def _run_query(self) -> None:
        columns = self._checked_names(self.columns_list)
        group_by = self._checked_names(self.group_list)

        aggregates: list[Aggregate] = []
        for row in range(self.aggregate_table.rowCount()):
            function = self.aggregate_table.cellWidget(row, 0)
            column = self.aggregate_table.cellWidget(row, 1)
            if not isinstance(function, QComboBox) or not isinstance(column, QComboBox):
                continue
            function_name = function.currentText()
            column_name = column.currentText()
            if column_name == "*" and function_name != "COUNT":
                QMessageBox.warning(
                    self,
                    "Проверьте агрегаты",
                    "Символ * можно использовать только с COUNT(*)",
                )
                return
            aggregates.append(Aggregate(function_name, column_name))

        conditions: list[Condition] = []
        for row in self.where_rows:
            column_name = row["column"].currentText()
            operator = row["operator"].currentText()
            if not column_name:
                continue
            if operator in ("IS NULL", "IS NOT NULL"):
                conditions.append(Condition(column_name, operator, None))
            else:
                value_text = row["value"].text()
                if value_text == "":
                    continue
                conditions.append(Condition(column_name, operator, value_text))

        search = None
        pattern = self.search_value.text()
        if pattern:
            search = (
                self.search_column.currentText(),
                self.search_type.currentData(),
                pattern,
            )

        having = None
        if self.having_enabled.isChecked():
            if not self.having_value.text().strip():
                QMessageBox.warning(
                    self,
                    "Проверьте HAVING",
                    "Введите значение для HAVING.",
                )
                return
            having = (
                self.having_function.currentText(),
                self.having_column.currentData(),
                self.having_operator.currentText(),
                self.having_value.text(),
            )

        order_by = None
        order_column = self.order_column.currentData()
        if order_column is not None:
            order_by = (order_column, self.order_direction.currentText())

        try:
            query, params = build_select(
                table=self.source_table.currentText(),
                columns=columns,
                aggregates=aggregates,
                group_by=group_by,
                conditions=conditions,
                text_search=search,
                having=having,
                order_by=order_by,
                limit=self.limit_spin.value(),
                computed=self.computed_columns,
                subquery=(
                    self.subquery_filter
                    if self.subquery_enabled.isChecked()
                    else None
                ),
            )
            result_columns, rows = self.db.fetch(
                query, params, description="конструктор SELECT"
            )
        except ValueError as exc:
            QMessageBox.warning(self, "Проверьте параметры", str(exc))
            return
        except psycopg2.Error as exc:
            QMessageBox.critical(self, "Ошибка БД", format_db_error(exc))
            return
        except Exception as exc:  # noqa: BLE001
            logger.exception("Неожиданная ошибка конструктора SELECT")
            show_error(self, exc)
            return

        fill_table(self.result_table, result_columns, rows)
        self.result_count.setText(
            f"Строк в результате: {len(rows)}; таблица: {self.source_table.currentText()}"
        )

    def _open_string_functions(self) -> None:
        dialog = StringFunctionsDialog(self.db, self)
        dialog.exec()
