"""Модальное окно добавления данных (ЛР1)."""

from __future__ import annotations

import psycopg2
from PySide6.QtCore import QDateTime
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateTimeEdit,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from db import (
    ATTACK_TYPES,
    FRAMEWORKS,
    RUN_STATUSES,
    Database,
    SchemaMissingError,
    format_db_error,
    logger,
)
from ui_utils import show_error


def parse_list(text: str) -> list[str]:
    return [part.strip() for part in text.split(",") if part.strip()]


def parse_vector(text: str) -> list[float] | None:
    if not text.strip():
        return None
    try:
        return [float(part) for part in text.replace(";", ",").split(",") if part.strip()]
    except ValueError as exc:
        raise ValueError(
            "Вектор признаков должен состоять из чисел, разделённых запятыми. "
            "Пример: 0.15, 0.72, 0.03"
        ) from exc


class InsertDialog(QDialog):
    """Модальное окно с тремя формами: модель, эксперимент, запуск."""

    def __init__(self, db: Database, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.db = db
        self.setWindowTitle("Добавить данные")
        self.setMinimumWidth(540)
        self.setModal(True)

        layout = QVBoxLayout(self)
        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_model_tab(), "Модель")
        self.tabs.addTab(self._build_experiment_tab(), "Эксперимент")
        self.tabs.addTab(self._build_run_tab(), "Запуск")
        layout.addWidget(self.tabs)

        buttons = QHBoxLayout()
        buttons.addStretch()
        self.submit_button = QPushButton("Добавить")
        self.submit_button.setDefault(True)
        self.close_button = QPushButton("Закрыть")
        buttons.addWidget(self.submit_button)
        buttons.addWidget(self.close_button)
        layout.addLayout(buttons)

        self.submit_button.clicked.connect(self._submit)
        self.close_button.clicked.connect(self.reject)
        self.tabs.currentChanged.connect(self._update_submit_text)
        self._update_submit_text()
        self._load_choices()

    # ------------------------------------------------------------- вкладки
    def _build_model_tab(self) -> QWidget:
        tab = QWidget()
        form = QFormLayout(tab)
        form.setContentsMargins(16, 16, 16, 16)
        form.setSpacing(10)

        self.model_name = QLineEdit()
        self.model_name.setPlaceholderText("Например, CNN-DDoS-Detector")
        self.model_framework = QComboBox()
        self.model_framework.addItems(FRAMEWORKS)
        self.model_active = QCheckBox("Модель активна")
        self.model_active.setChecked(True)

        form.addRow("Название модели *", self.model_name)
        form.addRow("Фреймворк *", self.model_framework)
        form.addRow("", self.model_active)
        hint = QLabel(
            "Название уникально (UNIQUE) и должно содержать минимум 2 символа (CHECK)."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #777;")
        form.addRow(hint)
        return tab

    def _build_experiment_tab(self) -> QWidget:
        tab = QWidget()
        form = QFormLayout(tab)
        form.setContentsMargins(16, 16, 16, 16)
        form.setSpacing(8)

        self.exp_title = QLineEdit()
        self.exp_title.setPlaceholderText("Например, Детекция DDoS на CICIDS2017")
        self.exp_attack = QComboBox()
        self.exp_attack.addItems(ATTACK_TYPES)
        self.exp_model = QComboBox()
        self.exp_dataset = QSpinBox()
        self.exp_dataset.setRange(1, 100_000_000)
        self.exp_dataset.setValue(50_000)
        self.exp_dataset.setGroupSeparatorShown(True)
        self.exp_f1 = QDoubleSpinBox()
        self.exp_f1.setRange(0.0, 1.0)
        self.exp_f1.setDecimals(4)
        self.exp_f1.setSingleStep(0.01)
        self.exp_f1.setValue(0.90)
        self.exp_started = QDateTimeEdit(QDateTime.currentDateTime())
        self.exp_started.setCalendarPopup(True)
        self.exp_started.setDisplayFormat("dd.MM.yyyy HH:mm")
        self.exp_tags = QLineEdit()
        self.exp_tags.setPlaceholderText("DDoS, baseline, CICIDS2017")
        self.exp_notes = QLineEdit()
        self.exp_notes.setPlaceholderText("Необязательный комментарий")

        form.addRow("Название *", self.exp_title)
        form.addRow("Тип атаки * (ENUM)", self.exp_attack)
        form.addRow("Модель", self.exp_model)
        form.addRow("Размер датасета *", self.exp_dataset)
        form.addRow("F1-мера (0…1) *", self.exp_f1)
        form.addRow("Дата начала *", self.exp_started)
        form.addRow("Теги (TEXT[])", self.exp_tags)
        form.addRow("Заметка", self.exp_notes)
        return tab

    def _build_run_tab(self) -> QWidget:
        tab = QWidget()
        form = QFormLayout(tab)
        form.setContentsMargins(16, 16, 16, 16)
        form.setSpacing(8)

        self.run_experiment = QComboBox()
        self.run_no = QSpinBox()
        self.run_no.setRange(1, 100_000)
        self.run_status = QComboBox()
        self.run_status.addItems(RUN_STATUSES)
        self.run_accuracy = QDoubleSpinBox()
        self.run_accuracy.setRange(0.0, 1.0)
        self.run_accuracy.setDecimals(4)
        self.run_accuracy.setSingleStep(0.01)
        self.run_accuracy.setValue(0.90)
        self.run_duration = QSpinBox()
        self.run_duration.setRange(1, 86_400)
        self.run_duration.setValue(300)
        self.run_duration.setSuffix(" сек")
        self.run_vector = QLineEdit()
        self.run_vector.setPlaceholderText("0.15, 0.72, 0.03 (необязательно)")

        form.addRow("Эксперимент *", self.run_experiment)
        form.addRow("Номер запуска *", self.run_no)
        form.addRow("Статус * (ENUM)", self.run_status)
        form.addRow("Accuracy (0…1) *", self.run_accuracy)
        form.addRow("Длительность *", self.run_duration)
        form.addRow("Вектор признаков (массив)", self.run_vector)
        return tab

    # ------------------------------------------------------------ данные
    def _load_choices(self) -> None:
        try:
            models = self.db.list_models()
            experiments = self.db.list_experiments()
        except psycopg2.errors.UndefinedTable as exc:
            raise SchemaMissingError(
                "Схема cyberlab3 ещё не создана.\n"
                "Сначала нажмите «Создать схему и таблицы»."
            ) from exc

        self.exp_model.clear()
        self.exp_model.addItem("— без модели —", None)
        for model_id, name in models:
            self.exp_model.addItem(f"{model_id} — {name}", model_id)

        self.run_experiment.clear()
        if experiments:
            for experiment_id, title, attack in experiments:
                self.run_experiment.addItem(
                    f"{experiment_id} — {title} [{attack}]", experiment_id
                )
        else:
            self.run_experiment.addItem("— сначала добавьте эксперимент —", None)

    def _update_submit_text(self) -> None:
        names = ("Добавить модель", "Добавить эксперимент", "Добавить запуск")
        self.submit_button.setText(names[self.tabs.currentIndex()])

    def _submit(self) -> None:
        index = self.tabs.currentIndex()
        try:
            if index == 0:
                self._submit_model()
            elif index == 1:
                self._submit_experiment()
            else:
                self._submit_run()
        except ValueError as exc:
            QMessageBox.warning(self, "Проверьте данные", str(exc))
        except psycopg2.Error as exc:
            QMessageBox.critical(self, "Ошибка БД", format_db_error(exc))
        except Exception as exc:  # noqa: BLE001
            logger.exception("Неожиданная ошибка при вставке данных")
            show_error(self, exc)

    def _submit_model(self) -> None:
        model_id = self.db.insert_model(
            self.model_name.text().strip(),
            self.model_framework.currentText(),
            self.model_active.isChecked(),
        )
        QMessageBox.information(
            self, "Готово", f"Модель добавлена (model_id = {model_id})."
        )
        self.accept()

    def _submit_experiment(self) -> None:
        experiment_id = self.db.insert_experiment(
            title=self.exp_title.text().strip(),
            attack=self.exp_attack.currentText(),
            model_id=self.exp_model.currentData(),
            dataset_size=self.exp_dataset.value(),
            f1_score=self.exp_f1.value(),
            started_at=self.exp_started.dateTime().toPython(),
            tags=parse_list(self.exp_tags.text()),
            notes=self.exp_notes.text().strip() or None,
        )
        QMessageBox.information(
            self,
            "Готово",
            f"Эксперимент добавлен (experiment_id = {experiment_id}).",
        )
        self.accept()

    def _submit_run(self) -> None:
        experiment_id = self.run_experiment.currentData()
        if experiment_id is None:
            QMessageBox.warning(
                self,
                "Нет эксперимента",
                "Сначала добавьте эксперимент на вкладке «Эксперимент».",
            )
            return
        run_id = self.db.insert_run(
            experiment_id=experiment_id,
            run_no=self.run_no.value(),
            status=self.run_status.currentText(),
            accuracy=self.run_accuracy.value(),
            duration_sec=self.run_duration.value(),
            feature_vector=parse_vector(self.run_vector.text()),
        )
        QMessageBox.information(
            self, "Готово", f"Запуск добавлен (run_id = {run_id})."
        )
        self.accept()
