"""Лабораторная работа №3: PostgreSQL + PySide6.

Дополнительно к ЛР1: ALTER TABLE, конструктор SELECT, LIKE/POSIX-поиск,
строковые функции и мастер JOIN.
"""

from __future__ import annotations

import sys

import psycopg2
from PySide6.QtWidgets import (
    QApplication,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from alter_dialog import AlterDialog
from config import DB_CONFIG
from db import (
    LOG_FILE,
    Database,
    SchemaMissingError,
    format_db_error,
    logger,
    setup_logging,
)
from insert_dialog import InsertDialog
from join_dialog import JoinDialog
from types_dialog import TypesDialog
from ui_utils import show_error
from view_dialog import ViewDialog


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.db = Database()
        self.setWindowTitle("Лабораторная работа №3 — PostgreSQL")
        self.setMinimumSize(680, 580)
        self.resize(680, 580)
        self._build_ui()

    def _build_ui(self) -> None:
        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(24, 20, 24, 16)
        layout.setSpacing(9)

        title = QLabel("Эксперименты по обнаружению кибератак")
        title.setStyleSheet("font-size: 18px; font-weight: 600;")
        subtitle = QLabel(
            "Лабораторная работа №3 · PostgreSQL + PySide6\n"
            "Схема cyberlab3: модели, эксперименты и запуски обучения.\n"
            "Дополнительно: ALTER TABLE, подзапросы, пользовательские типы, "
            "SIMILAR TO, CASE, COALESCE/NULLIF, JOIN."
        )
        subtitle.setWordWrap(True)
        subtitle.setStyleSheet("color: #555;")
        layout.addWidget(title)
        layout.addWidget(subtitle)
        layout.addSpacing(4)

        self.create_button = QPushButton("Создать схему и таблицы")
        self.insert_button = QPushButton("Внести данные")
        self.view_button = QPushButton("Показать данные")
        self.alter_button = QPushButton("Изменить структуру БД (ALTER TABLE)")
        self.types_button = QPushButton("Пользовательские типы данных")
        self.join_button = QPushButton("Мастер соединений (JOIN)")
        self.fk_button = QPushButton("Проверить ссылочную целостность (FK)")

        buttons = (
            self.create_button,
            self.insert_button,
            self.view_button,
            self.alter_button,
            self.types_button,
            self.join_button,
            self.fk_button,
        )
        for button in buttons:
            button.setMinimumHeight(34)
            layout.addWidget(button)

        self.create_button.setToolTip(
            "Выполняет schema.sql: заново создаёт схему cyberlab3, ENUM и таблицы"
        )
        self.insert_button.setToolTip("Модальное окно добавления данных")
        self.view_button.setToolTip(
            "Сводная таблица, конструктор SELECT, подзапросы, поиск, "
            "CASE/COALESCE/NULLIF и строковые функции"
        )
        self.alter_button.setToolTip(
            "Добавление/удаление столбцов, переименование, смена типов, ограничения"
        )
        self.types_button.setToolTip(
            "Создание ENUM и составных типов, создание таблиц с их использованием"
        )
        self.join_button.setToolTip("INNER/LEFT/RIGHT/FULL JOIN с выбором полей связи")
        self.fk_button.setToolTip(
            "Показывает, что СУБД не позволяет нарушить ссылочную целостность"
        )

        layout.addStretch()
        info = QLabel(
            f"БД: {DB_CONFIG['host']}:{DB_CONFIG['port']}/{DB_CONFIG['dbname']}   ·   "
            f"Лог: {LOG_FILE.name}"
        )
        info.setStyleSheet("color: #777; font-size: 11px;")
        layout.addWidget(info)
        self.setCentralWidget(central)
        self.statusBar().showMessage("Готово")

        self.create_button.clicked.connect(self._create_schema)
        self.insert_button.clicked.connect(self._open_insert)
        self.view_button.clicked.connect(self._open_view)
        self.alter_button.clicked.connect(self._open_alter)
        self.types_button.clicked.connect(self._open_types)
        self.join_button.clicked.connect(self._open_join)
        self.fk_button.clicked.connect(self._check_fk)

    def _create_schema(self) -> None:
        answer = QMessageBox.question(
            self,
            "Создать схему",
            "Схема cyberlab3 будет создана заново.\n"
            "Все существующие объекты этой схемы и их данные будут удалены.\n\n"
            "Продолжить?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        self.statusBar().showMessage("Создание схемы...")
        try:
            self.db.create_schema()
        except psycopg2.Error as exc:
            self.statusBar().showMessage("Ошибка")
            QMessageBox.critical(self, "Ошибка БД", format_db_error(exc))
            return
        except Exception as exc:  # noqa: BLE001
            logger.exception("Не удалось создать схему")
            self.statusBar().showMessage("Ошибка")
            show_error(self, exc)
            return
        self.statusBar().showMessage("Схема создана")
        QMessageBox.information(
            self,
            "Готово",
            "Схема cyberlab3 создана:\n"
            "• типы attack_type и run_status;\n"
            "• таблицы models, experiments, runs;\n"
            "• ограничения NOT NULL, UNIQUE, CHECK, PRIMARY KEY, FOREIGN KEY.",
        )

    def _open_insert(self) -> None:
        try:
            dialog = InsertDialog(self.db, self)
        except SchemaMissingError as exc:
            QMessageBox.warning(self, "Схема не создана", str(exc))
            return
        except psycopg2.Error as exc:
            QMessageBox.critical(self, "Ошибка БД", format_db_error(exc))
            return
        logger.info("Открыто окно «Добавить данные»")
        dialog.exec()
        self.statusBar().showMessage("Готово")

    def _open_view(self) -> None:
        try:
            dialog = ViewDialog(self.db, self)
        except SchemaMissingError as exc:
            QMessageBox.warning(self, "Схема не создана", str(exc))
            return
        except psycopg2.Error as exc:
            QMessageBox.critical(self, "Ошибка БД", format_db_error(exc))
            return
        logger.info("Открыто окно «Показать данные»")
        dialog.exec()
        self.statusBar().showMessage("Готово")

    def _open_alter(self) -> None:
        try:
            dialog = AlterDialog(self.db, self)
        except SchemaMissingError as exc:
            QMessageBox.warning(self, "Схема не создана", str(exc))
            return
        except psycopg2.Error as exc:
            QMessageBox.critical(self, "Ошибка БД", format_db_error(exc))
            return
        logger.info("Открыто окно «Изменить структуру БД»")
        dialog.exec()
        self.statusBar().showMessage("Готово")

    def _open_types(self) -> None:
        try:
            dialog = TypesDialog(self.db, self)
        except SchemaMissingError as exc:
            QMessageBox.warning(self, "Схема не создана", str(exc))
            return
        except psycopg2.Error as exc:
            QMessageBox.critical(self, "Ошибка БД", format_db_error(exc))
            return
        logger.info("Открыто окно «Пользовательские типы данных»")
        dialog.exec()
        self.statusBar().showMessage("Готово")

    def _open_join(self) -> None:
        try:
            dialog = JoinDialog(self.db, self)
        except SchemaMissingError as exc:
            QMessageBox.warning(self, "Схема не создана", str(exc))
            return
        except psycopg2.Error as exc:
            QMessageBox.critical(self, "Ошибка БД", format_db_error(exc))
            return
        logger.info("Открыт «Мастер соединений (JOIN)»")
        dialog.exec()
        self.statusBar().showMessage("Готово")

    def _check_fk(self) -> None:
        self.statusBar().showMessage("Проверка внешнего ключа...")
        try:
            message = self.db.demonstrate_fk_violation()
        except SchemaMissingError as exc:
            self.statusBar().showMessage("Схема не создана")
            QMessageBox.warning(self, "Схема не создана", str(exc))
            return
        except psycopg2.Error as exc:
            self.statusBar().showMessage("Ошибка")
            QMessageBox.critical(self, "Ошибка БД", format_db_error(exc))
            return
        except Exception as exc:  # noqa: BLE001
            logger.exception("Ошибка демонстрации FK")
            self.statusBar().showMessage("Ошибка")
            show_error(self, exc)
            return
        self.statusBar().showMessage("Проверка выполнена")
        QMessageBox.information(
            self,
            "Ссылочная целостность работает",
            "Попытка вставить запуск со ссылкой на несуществующий эксперимент "
            "(experiment_id = 999999) отклонена СУБД.\n\n"
            f"{message}\n\n"
            "Транзакция автоматически откатана (ROLLBACK). "
            "Нарушить связи между таблицами через приложение нельзя.",
        )


def main() -> None:
    setup_logging()
    logger.info("Запуск приложения (ЛР3)")
    app = QApplication(sys.argv)
    app.setApplicationName("LR2 PostgreSQL")
    app.setStyle("Fusion")
    window = MainWindow()
    window.show()
    exit_code = app.exec()
    logger.info("Завершение приложения (ЛР3)")
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
