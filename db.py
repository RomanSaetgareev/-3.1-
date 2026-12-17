"""Слой работы с PostgreSQL: подключение, DDL/DML, ALTER TABLE, метаданные,
транзакции, понятные ошибки и логирование."""

from __future__ import annotations

import logging
import sys
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterable

import psycopg2
from psycopg2 import errorcodes, errors, sql

from config import DB_CONFIG

BASE_DIR = Path(__file__).resolve().parent
SCHEMA_FILE = BASE_DIR / "schema.sql"
LOG_FILE = BASE_DIR / "app.log"

SCHEMA = "cyberlab3"

ATTACK_TYPES = ("DDoS", "PHISHING", "RANSOMWARE", "MALWARE", "BENIGN")
RUN_STATUSES = ("SUCCESS", "FAILED", "RUNNING")
FRAMEWORKS = ("PyTorch", "TensorFlow", "scikit-learn", "ONNX Runtime")

COLUMN_TYPES: tuple[tuple[str, str], ...] = (
    ("INTEGER", "INTEGER"),
    ("BIGINT", "BIGINT"),
    ("SMALLINT", "SMALLINT"),
    ("NUMERIC(10,2)", "NUMERIC(10,2)"),
    ("REAL", "REAL"),
    ("DOUBLE PRECISION", "DOUBLE PRECISION"),
    ("TEXT", "TEXT"),
    ("VARCHAR(255)", "VARCHAR(255)"),
    ("BOOLEAN", "BOOLEAN"),
    ("DATE", "DATE"),
    ("TIMESTAMP", "TIMESTAMP"),
    ("TIMESTAMPTZ", "TIMESTAMPTZ"),
    ("ENUM attack_type", f"{SCHEMA}.attack_type"),
    ("ENUM run_status", f"{SCHEMA}.run_status"),
)
ALLOWED_COLUMN_TYPES = {value for _, value in COLUMN_TYPES}

ON_ACTIONS = ("NO ACTION", "RESTRICT", "CASCADE", "SET NULL", "SET DEFAULT")

logger = logging.getLogger("cyberlab3")


class SchemaMissingError(Exception):
    """Схема ещё не создана."""


class ForeignKeyDemoError(Exception):
    """Ожидаемое нарушение внешнего ключа в демонстрации."""


@dataclass(frozen=True)
class ColumnInfo:
    name: str
    type_label: str
    data_type: str
    udt_name: str


@dataclass(frozen=True)
class UserTypeInfo:
    name: str
    kind: str
    definition: str


def _type_sql(type_ref: str):
    """Преобразует выбор типа из интерфейса в SQL-тип."""
    if type_ref in ALLOWED_COLUMN_TYPES:
        return sql.SQL(type_ref)
    if type_ref.startswith("custom:"):
        name = type_ref.split(":", 1)[1]
        if name:
            return sql.Identifier(SCHEMA, name)
    raise ValueError(f"Недопустимый тип данных: {type_ref}")


def setup_logging() -> None:
    """Файловый лог с временными метками (INFO/ERROR) + вывод в консоль."""
    if logger.handlers:
        return
    logger.setLevel(logging.INFO)
    logger.propagate = False
    formatter = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S"
    )
    file_handler = logging.FileHandler(LOG_FILE, encoding="utf-8")
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)
    if sys.stderr is not None:
        console_handler = logging.StreamHandler()
        console_handler.setFormatter(formatter)
        logger.addHandler(console_handler)


def _technical_info(exc: BaseException) -> str:
    parts: list[str] = []
    pgcode = getattr(exc, "pgcode", None)
    if pgcode:
        parts.append(f"SQLSTATE {pgcode}")
    diag = getattr(exc, "diag", None)
    if diag is not None:
        if diag.constraint_name:
            parts.append(f"ограничение {diag.constraint_name}")
        if diag.column_name:
            parts.append(f"поле {diag.column_name}")
    return "; ".join(parts)


def _with_technical(message: str, exc: BaseException) -> str:
    tech = _technical_info(exc)
    return f"{message}\n\nТехническая информация: {tech}." if tech else message


def format_db_error(exc: BaseException) -> str:
    """Преобразует ошибку PostgreSQL в понятное пользователю сообщение."""
    if not isinstance(exc, psycopg2.Error):
        return f"Непредвиденная ошибка: {exc}"

    pgcode = exc.pgcode
    diag = exc.diag
    constraint = diag.constraint_name if diag is not None else None
    column = diag.column_name if diag is not None else None

    if pgcode == errorcodes.INVALID_PASSWORD:
        return _with_technical(
            "Неверный пароль пользователя PostgreSQL. Проверьте параметры в config.py.",
            exc,
        )

    if pgcode == errorcodes.INVALID_CATALOG_NAME:
        return _with_technical(
            "База данных не найдена. Создайте её (например, cyberlab3) "
            "или укажите другое имя в config.py.",
            exc,
        )

    if pgcode == errorcodes.UNDEFINED_TABLE:
        return _with_technical(
            "Таблица не найдена. Сначала нажмите «Создать схему и таблицы».",
            exc,
        )

    if pgcode == errorcodes.UNDEFINED_COLUMN:
        return _with_technical(
            "Столбец не найден. Возможно, он был переименован или удалён.",
            exc,
        )

    if pgcode == errorcodes.DUPLICATE_COLUMN:
        return _with_technical("Столбец с таким именем уже существует в таблице.", exc)

    if pgcode == errorcodes.DUPLICATE_TABLE:
        return _with_technical("Таблица с таким именем уже существует.", exc)

    if pgcode == errorcodes.DUPLICATE_OBJECT:
        return _with_technical("Объект с таким именем уже существует.", exc)

    if pgcode == "2BP01":
        return _with_technical(
            "Нельзя удалить тип: он используется в таблице или другом объекте.",
            exc,
        )

    if pgcode == errorcodes.UNDEFINED_OBJECT:
        return _with_technical(
            "Не найден пользовательский тип или другой объект схемы. "
            "Сначала нажмите «Создать схему и таблицы».",
            exc,
        )

    if isinstance(exc, psycopg2.OperationalError):
        first_line = str(exc).strip().splitlines()[0] if str(exc).strip() else ""
        return (
            "Не удалось подключиться к PostgreSQL.\n"
            "Проверьте, что сервер запущен, база данных существует, "
            "а host/port/user/password в config.py указаны верно."
            + (f"\n\nТехническая информация: {first_line}" if first_line else "")
        )

    if pgcode == errorcodes.UNIQUE_VIOLATION:
        messages = {
            "uq_models_name": "Модель с таким названием уже есть в справочнике.",
            "uq_runs_experiment_run_no": "У этого эксперимента уже есть запуск с таким номером.",
        }
        return _with_technical(
            messages.get(
                constraint,
                "Нарушено ограничение UNIQUE: такая запись уже существует.",
            ),
            exc,
        )

    if pgcode == errorcodes.NOT_NULL_VIOLATION:
        field = f" «{column}»" if column else ""
        return _with_technical(
            f"Не заполнено обязательное поле{field} (ограничение NOT NULL).",
            exc,
        )

    if pgcode == errorcodes.CHECK_VIOLATION:
        messages = {
            "ck_models_name_len": "Имя модели должно содержать минимум 2 символа.",
            "ck_experiments_title_len": "Название эксперимента должно содержать минимум 3 символа.",
            "ck_experiments_dataset_size": "Размер датасета должен быть больше 0.",
            "ck_experiments_f1": "F1-мера должна находиться в диапазоне от 0 до 1.",
            "ck_runs_run_no": "Номер запуска должен быть больше 0.",
            "ck_runs_accuracy": "Accuracy должна находиться в диапазоне от 0 до 1.",
            "ck_runs_duration": "Длительность запуска должна быть больше 0.",
        }
        return _with_technical(
            messages.get(
                constraint,
                "Значение не прошло проверку ограничения CHECK.",
            ),
            exc,
        )

    if pgcode == errorcodes.RESTRICT_VIOLATION:
        return _with_technical(
            "Нельзя удалить запись: на неё ссылаются связанные записи "
            "(ON DELETE RESTRICT).",
            exc,
        )

    if pgcode == errorcodes.FOREIGN_KEY_VIOLATION:
        messages = {
            "fk_runs_experiment": (
                "Указанного эксперимента не существует. "
                "Сначала добавьте эксперимент, затем запуск."
            ),
            "fk_experiments_model": "Указанной модели не существует.",
        }
        return _with_technical(
            messages.get(
                constraint,
                "Нарушена ссылочная целостность: связанная запись не найдена "
                "или ещё используется.",
            ),
            exc,
        )

    if pgcode in (
        errorcodes.INVALID_TEXT_REPRESENTATION,
        errorcodes.DATATYPE_MISMATCH,
        errorcodes.INVALID_DATETIME_FORMAT,
    ):
        return _with_technical(
            "Значение не соответствует типу данных PostgreSQL. "
            "Проверьте формат введённых данных.",
            exc,
        )

    if pgcode == errorcodes.GROUPING_ERROR:
        return _with_technical(
            "Ошибка группировки: каждый неагрегированный столбец должен быть "
            "указан в GROUP BY.",
            exc,
        )

    if pgcode == errorcodes.INVALID_REGULAR_EXPRESSION:
        return _with_technical(
            "Некорректное регулярное выражение. Проверьте шаблон поиска.",
            exc,
        )

    if pgcode == errorcodes.SYNTAX_ERROR:
        return _with_technical(
            "Ошибка синтаксиса SQL. Проверьте введённое выражение.",
            exc,
        )

    if pgcode in (
        errorcodes.STRING_DATA_RIGHT_TRUNCATION,
        errorcodes.NUMERIC_VALUE_OUT_OF_RANGE,
    ):
        return _with_technical(
            "Значение выходит за допустимые пределы для этого поля.",
            exc,
        )

    if pgcode == errorcodes.INSUFFICIENT_PRIVILEGE:
        return _with_technical(
            "Недостаточно прав у пользователя PostgreSQL для этой операции.",
            exc,
        )

    first_line = str(exc).strip().splitlines()[0] if str(exc).strip() else ""
    return _with_technical(
        f"Ошибка PostgreSQL: {first_line}" if first_line else "Ошибка PostgreSQL.",
        exc,
    )


class Database:
    """Все операции открывают отдельное соединение и выполняются в транзакции."""

    def __init__(self, config: dict[str, Any] | None = None) -> None:
        self.config = dict(config or DB_CONFIG)

    def _target(self) -> str:
        return (
            f"{self.config['host']}:{self.config['port']}/"
            f"{self.config['dbname']} (пользователь {self.config['user']})"
        )

    @contextmanager
    def _connection(self, action: str):
        logger.info("Подключение к PostgreSQL %s — %s", self._target(), action)
        try:
            conn = psycopg2.connect(**self.config)
        except psycopg2.Error as exc:
            logger.error(
                "Ошибка подключения к %s: %s", self._target(), format_db_error(exc)
            )
            raise
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            logger.error("Транзакция откатана (ROLLBACK) — %s", action)
            raise
        finally:
            conn.close()

    # ------------------------------------------------------------------ DDL
    def create_schema(self) -> None:
        """Выполняет schema.sql: DROP/CREATE схемы, типов, таблиц, индексов."""
        if not SCHEMA_FILE.exists():
            raise FileNotFoundError(f"Не найден файл {SCHEMA_FILE}")
        text = SCHEMA_FILE.read_text(encoding="utf-8")
        logger.info(
            "DDL: выполнение schema.sql (DROP SCHEMA IF EXISTS %s CASCADE; "
            "CREATE SCHEMA/TYPE/TABLE/INDEX)",
            SCHEMA,
        )
        try:
            with self._connection("создание схемы") as conn:
                with conn.cursor() as cur:
                    cur.execute(text)
        except psycopg2.Error as exc:
            logger.error("Ошибка DDL при создании схемы: %s", format_db_error(exc))
            raise
        logger.info("DDL: схема %s успешно создана", SCHEMA)

    def execute_ddl(self, statement, description: str) -> None:
        """Выполняет один DDL-оператор в транзакции с откатом при ошибке."""
        logger.info("DDL: %s", description)
        try:
            with self._connection(description) as conn:
                with conn.cursor() as cur:
                    cur.execute(statement)
        except psycopg2.Error as exc:
            logger.error("Ошибка DDL (%s): %s", description, format_db_error(exc))
            raise
        logger.info("DDL: выполнено — %s", description)

    # ------------------------------------------------------- ALTER TABLE
    def add_column(
        self, table: str, column: str, type_sql: str, not_null: bool = False
    ) -> None:
        if type_sql not in ALLOWED_COLUMN_TYPES:
            raise ValueError("Недопустимый тип данных.")
        statement = (
            sql.SQL("ALTER TABLE {} ADD COLUMN {} {}").format(
                sql.Identifier(SCHEMA, table),
                sql.Identifier(column),
                sql.SQL(type_sql),
            )
            + (sql.SQL(" NOT NULL") if not_null else sql.SQL(""))
        )
        self.execute_ddl(statement, f"ADD COLUMN {table}.{column} {type_sql}")

    def drop_column(self, table: str, column: str) -> None:
        statement = sql.SQL("ALTER TABLE {} DROP COLUMN {}").format(
            sql.Identifier(SCHEMA, table), sql.Identifier(column)
        )
        self.execute_ddl(statement, f"DROP COLUMN {table}.{column}")

    def rename_table(self, old_name: str, new_name: str) -> None:
        statement = sql.SQL("ALTER TABLE {} RENAME TO {}").format(
            sql.Identifier(SCHEMA, old_name), sql.Identifier(new_name)
        )
        self.execute_ddl(statement, f"RENAME TABLE {old_name} -> {new_name}")

    def rename_column(self, table: str, old_name: str, new_name: str) -> None:
        statement = sql.SQL("ALTER TABLE {} RENAME COLUMN {} TO {}").format(
            sql.Identifier(SCHEMA, table),
            sql.Identifier(old_name),
            sql.Identifier(new_name),
        )
        self.execute_ddl(statement, f"RENAME COLUMN {table}.{old_name} -> {new_name}")

    def alter_column_type(self, table: str, column: str, type_sql: str) -> None:
        if type_sql not in ALLOWED_COLUMN_TYPES:
            raise ValueError("Недопустимый тип данных.")
        statement = sql.SQL("ALTER TABLE {} ALTER COLUMN {} TYPE {} USING {}::{}").format(
            sql.Identifier(SCHEMA, table),
            sql.Identifier(column),
            sql.SQL(type_sql),
            sql.Identifier(column),
            sql.SQL(type_sql),
        )
        self.execute_ddl(statement, f"ALTER COLUMN {table}.{column} TYPE {type_sql}")

    def set_not_null(self, table: str, column: str, enabled: bool) -> None:
        action = "SET NOT NULL" if enabled else "DROP NOT NULL"
        statement = sql.SQL("ALTER TABLE {} ALTER COLUMN {} {}").format(
            sql.Identifier(SCHEMA, table),
            sql.Identifier(column),
            sql.SQL(action),
        )
        self.execute_ddl(statement, f"{action} {table}.{column}")

    def add_check(self, table: str, name: str, expression: str) -> None:
        expression = expression.strip()
        if not expression:
            raise ValueError("Введите выражение для CHECK.")
        if ";" in expression:
            raise ValueError("В выражении CHECK нельзя использовать точку с запятой.")
        constraint = sql.SQL("")
        if name:
            constraint = sql.SQL("CONSTRAINT {} ").format(sql.Identifier(name))
        statement = sql.SQL("ALTER TABLE {} ADD {}CHECK ({})").format(
            sql.Identifier(SCHEMA, table), constraint, sql.SQL(expression)
        )
        self.execute_ddl(statement, f"ADD CHECK {name or '(auto)'} ON {table}")

    def add_unique(self, table: str, name: str, column: str) -> None:
        constraint = sql.SQL("")
        if name:
            constraint = sql.SQL("CONSTRAINT {} ").format(sql.Identifier(name))
        statement = sql.SQL("ALTER TABLE {} ADD {}UNIQUE ({})").format(
            sql.Identifier(SCHEMA, table),
            constraint,
            sql.Identifier(column),
        )
        self.execute_ddl(statement, f"ADD UNIQUE {name or '(auto)'} ({table}.{column})")

    def add_foreign_key(
        self,
        table: str,
        name: str,
        column: str,
        ref_table: str,
        ref_column: str,
        on_delete: str,
        on_update: str,
    ) -> None:
        for action, label in ((on_delete, "ON DELETE"), (on_update, "ON UPDATE")):
            if action not in ON_ACTIONS:
                raise ValueError(f"Недопустимое действие {label}: {action}.")
        constraint = sql.SQL("")
        if name:
            constraint = sql.SQL("CONSTRAINT {} ").format(sql.Identifier(name))
        statement = sql.SQL(
            "ALTER TABLE {} ADD {}FOREIGN KEY ({}) "
            "REFERENCES {} ({}) ON DELETE {} ON UPDATE {}"
        ).format(
            sql.Identifier(SCHEMA, table),
            constraint,
            sql.Identifier(column),
            sql.Identifier(SCHEMA, ref_table),
            sql.Identifier(ref_column),
            sql.SQL(on_delete),
            sql.SQL(on_update),
        )
        self.execute_ddl(
            statement,
            f"ADD FOREIGN KEY {name or '(auto)'} {table}.{column} -> "
            f"{ref_table}.{ref_column} ON DELETE {on_delete} ON UPDATE {on_update}",
        )

    def drop_constraint(self, table: str, name: str) -> None:
        statement = sql.SQL("ALTER TABLE {} DROP CONSTRAINT {}").format(
            sql.Identifier(SCHEMA, table), sql.Identifier(name)
        )
        self.execute_ddl(statement, f"DROP CONSTRAINT {name} ON {table}")

    # ------------------------------------------------------------- DML
    def insert_model(self, name: str, framework: str, is_active: bool) -> int:
        statement = sql.SQL(
            "INSERT INTO {} (name, framework, is_active) "
            "VALUES (%s, %s, %s) RETURNING model_id"
        ).format(sql.Identifier(SCHEMA, "models"))
        logger.info("DML: INSERT INTO models (name, framework, is_active)")
        try:
            with self._connection("вставка модели") as conn:
                with conn.cursor() as cur:
                    cur.execute(statement, (name, framework, is_active))
                    model_id = cur.fetchone()[0]
        except psycopg2.Error as exc:
            logger.error("Ошибка вставки модели: %s", format_db_error(exc))
            raise
        logger.info("DML: добавлена модель model_id=%s, name=%r", model_id, name)
        return model_id

    def insert_experiment(
        self,
        title: str,
        attack: str,
        model_id: int | None,
        dataset_size: int,
        f1_score: float,
        started_at: datetime,
        tags: list[str],
        notes: str | None,
    ) -> int:
        statement = sql.SQL(
            "INSERT INTO {} (title, attack, model_id, dataset_size, f1_score, "
            "started_at, tags, notes) VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
            "RETURNING experiment_id"
        ).format(sql.Identifier(SCHEMA, "experiments"))
        logger.info("DML: INSERT INTO experiments")
        try:
            with self._connection("вставка эксперимента") as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        statement,
                        (
                            title,
                            attack,
                            model_id,
                            dataset_size,
                            f1_score,
                            started_at,
                            tags,
                            notes,
                        ),
                    )
                    experiment_id = cur.fetchone()[0]
        except psycopg2.Error as exc:
            logger.error("Ошибка вставки эксперимента: %s", format_db_error(exc))
            raise
        logger.info(
            "DML: добавлен эксперимент experiment_id=%s, title=%r, attack=%s",
            experiment_id,
            title,
            attack,
        )
        return experiment_id

    def insert_run(
        self,
        experiment_id: int,
        run_no: int,
        status: str,
        accuracy: float,
        duration_sec: int,
        feature_vector: list[float] | None,
    ) -> int:
        statement = sql.SQL(
            "INSERT INTO {} (experiment_id, run_no, status, accuracy, "
            "duration_sec, feature_vector) VALUES (%s, %s, %s, %s, %s, %s) "
            "RETURNING run_id"
        ).format(sql.Identifier(SCHEMA, "runs"))
        logger.info("DML: INSERT INTO runs")
        try:
            with self._connection("вставка запуска") as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        statement,
                        (
                            experiment_id,
                            run_no,
                            status,
                            accuracy,
                            duration_sec,
                            feature_vector,
                        ),
                    )
                    run_id = cur.fetchone()[0]
        except psycopg2.Error as exc:
            logger.error("Ошибка вставки запуска: %s", format_db_error(exc))
            raise
        logger.info(
            "DML: добавлен запуск run_id=%s (experiment_id=%s, run_no=%s)",
            run_id,
            experiment_id,
            run_no,
        )
        return run_id

    # ------------------------------------------------------------ SELECT
    def fetch(
        self, statement, params: Iterable[Any] = (), description: str = "SELECT"
    ) -> tuple[list[str], list[tuple]]:
        """Выполняет произвольный SELECT (собранный билдером) и возвращает данные."""
        try:
            with self._connection(description) as conn:
                with conn.cursor() as cur:
                    cur.execute(statement, tuple(params))
                    columns = [desc[0] for desc in cur.description] if cur.description else []
                    rows = cur.fetchall() if cur.description else []
                    query_text = ""
                    if cur.query is not None:
                        query_text = cur.query.decode("utf-8", "replace")
        except psycopg2.Error as exc:
            logger.error("Ошибка SELECT (%s): %s", description, format_db_error(exc))
            raise
        one_line = " ".join(query_text.split())
        logger.info(
            "SELECT [%s]: строк=%s; запрос: %s",
            description,
            len(rows),
            one_line[:800],
        )
        return columns, rows

    def list_models(self) -> list[tuple[int, str]]:
        statement = sql.SQL("SELECT model_id, name FROM {} ORDER BY name").format(
            sql.Identifier(SCHEMA, "models")
        )
        try:
            with self._connection("чтение списка моделей") as conn:
                with conn.cursor() as cur:
                    cur.execute(statement)
                    rows = cur.fetchall()
        except psycopg2.Error as exc:
            logger.error("Ошибка чтения моделей: %s", format_db_error(exc))
            raise
        return rows

    def list_experiments(self) -> list[tuple[int, str, str]]:
        statement = sql.SQL(
            "SELECT experiment_id, title, attack::text FROM {} ORDER BY experiment_id"
        ).format(sql.Identifier(SCHEMA, "experiments"))
        try:
            with self._connection("чтение списка экспериментов") as conn:
                with conn.cursor() as cur:
                    cur.execute(statement)
                    rows = cur.fetchall()
        except psycopg2.Error as exc:
            logger.error("Ошибка чтения экспериментов: %s", format_db_error(exc))
            raise
        return rows

    def fetch_summary(
        self,
        attack: str | None = None,
        date_from: date | None = None,
        min_f1: float | None = None,
    ) -> list[tuple]:
        """Сводная таблица экспериментов с JOIN моделей и запусков (ЛР1)."""
        conditions: list[str] = []
        params: list[Any] = []
        if attack:
            conditions.append("e.attack = %s::cyberlab3.attack_type")
            params.append(attack)
        if date_from is not None:
            conditions.append("e.started_at >= %s")
            params.append(date_from)
        if min_f1 is not None:
            conditions.append("e.f1_score >= %s")
            params.append(min_f1)
        where = ("WHERE " + " AND ".join(conditions)) if conditions else ""

        statement = f"""
            SELECT
                e.experiment_id,
                e.title,
                e.attack::text,
                COALESCE(m.name, '—'),
                e.started_at,
                e.dataset_size,
                e.f1_score,
                array_to_string(e.tags, ', '),
                COUNT(r.run_id),
                MAX(r.accuracy)
            FROM cyberlab3.experiments e
            LEFT JOIN cyberlab3.models m ON m.model_id = e.model_id
            LEFT JOIN cyberlab3.runs r ON r.experiment_id = e.experiment_id
            {where}
            GROUP BY e.experiment_id, m.name
            ORDER BY e.experiment_id
        """
        logger.info(
            "SELECT: сводка экспериментов (attack=%r, date_from=%r, min_f1=%r)",
            attack,
            date_from,
            min_f1,
        )
        try:
            with self._connection("чтение сводной таблицы") as conn:
                with conn.cursor() as cur:
                    cur.execute(statement, params)
                    rows = cur.fetchall()
        except psycopg2.Error as exc:
            logger.error("Ошибка чтения сводной таблицы: %s", format_db_error(exc))
            raise
        return rows

    # ------------------------------------------------------- Метаданные
    def schema_exists(self) -> bool:
        try:
            with self._connection("проверка схемы") as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT EXISTS (SELECT 1 FROM information_schema.schemata "
                        "WHERE schema_name = %s)",
                        (SCHEMA,),
                    )
                    return bool(cur.fetchone()[0])
        except psycopg2.Error as exc:
            logger.error("Ошибка проверки схемы: %s", format_db_error(exc))
            raise

    def schema_metadata(self) -> dict[str, list[ColumnInfo]]:
        """Таблицы схемы и их столбцы (для ALTER, SELECT и JOIN)."""
        if not self.schema_exists():
            raise SchemaMissingError(
                "Схема cyberlab3 ещё не создана. "
                "Сначала нажмите «Создать схему и таблицы»."
            )
        try:
            with self._connection("чтение метаданных схемы") as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT table_name, column_name, data_type, udt_name,
                               character_maximum_length, numeric_precision,
                               numeric_scale,
                               (SELECT t.typtype
                                FROM pg_type t
                                JOIN pg_namespace nt ON nt.oid = t.typnamespace
                                WHERE nt.nspname = c.udt_schema
                                  AND t.typname = c.udt_name) AS type_kind
                        FROM information_schema.columns c
                        WHERE table_schema = %s
                        ORDER BY table_name, ordinal_position
                        """,
                        (SCHEMA,),
                    )
                    rows = cur.fetchall()
        except psycopg2.Error as exc:
            logger.error("Ошибка чтения метаданных: %s", format_db_error(exc))
            raise

        metadata: dict[str, list[ColumnInfo]] = {}
        for (
            table,
            column,
            data_type,
            udt_name,
            char_len,
            num_precision,
            num_scale,
            type_kind,
        ) in rows:
            if data_type == "USER-DEFINED":
                if type_kind == "e":
                    type_label = f"ENUM {udt_name}"
                elif type_kind == "c":
                    type_label = f"COMPOSITE {udt_name}"
                else:
                    type_label = f"USER TYPE {udt_name}"
            elif data_type in ("character varying", "character"):
                type_label = f"{data_type}({char_len})" if char_len else data_type
            elif data_type == "numeric" and num_precision:
                type_label = f"numeric({num_precision},{num_scale or 0})"
            else:
                type_label = data_type
            metadata.setdefault(table, []).append(
                ColumnInfo(column, type_label, data_type, udt_name)
            )
        return metadata

    def list_constraints(self, table: str) -> list[tuple[str, str, str]]:
        """Ограничения таблицы: (имя, тип, определение)."""
        try:
            with self._connection(f"чтение ограничений {table}") as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT c.conname, c.contype, pg_get_constraintdef(c.oid)
                        FROM pg_constraint c
                        JOIN pg_class t ON t.oid = c.conrelid
                        JOIN pg_namespace n ON n.oid = t.relnamespace
                        WHERE n.nspname = %s AND t.relname = %s
                          AND c.contype IN ('c', 'u', 'f', 'p')
                        ORDER BY c.conname
                        """,
                        (SCHEMA, table),
                    )
                    rows = cur.fetchall()
        except psycopg2.Error as exc:
            logger.error("Ошибка чтения ограничений: %s", format_db_error(exc))
            raise
        return rows

    # -------------------------------------------- Пользовательские типы
    def list_user_types(self) -> list[UserTypeInfo]:
        """ENUM и составные типы схемы с их составом."""
        try:
            with self._connection("чтение пользовательских типов") as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT t.typname, t.typtype,
                               CASE
                                   WHEN t.typtype = 'e' THEN (
                                       SELECT string_agg(e.enumlabel, ', '
                                                         ORDER BY e.enumsortorder)
                                       FROM pg_enum e
                                       WHERE e.enumtypid = t.oid
                                   )
                                   ELSE (
                                       SELECT string_agg(
                                                  a.attname || ' ' ||
                                                  format_type(a.atttypid, a.atttypmod),
                                                  ', ' ORDER BY a.attnum)
                                       FROM pg_attribute a
                                       WHERE a.attrelid = t.typrelid
                                         AND a.attnum > 0
                                         AND NOT a.attisdropped
                                   )
                               END AS definition
                        FROM pg_type t
                        JOIN pg_namespace n ON n.oid = t.typnamespace
                        LEFT JOIN pg_class c ON c.oid = t.typrelid
                        WHERE n.nspname = %s
                          AND (t.typtype = 'e'
                               OR (t.typtype = 'c' AND c.relkind = 'c'))
                        ORDER BY t.typname
                        """,
                        (SCHEMA,),
                    )
                    rows = cur.fetchall()
        except psycopg2.Error as exc:
            logger.error("Ошибка чтения типов: %s", format_db_error(exc))
            raise
        return [
            UserTypeInfo(
                name=name,
                kind="ENUM" if type_kind == "e" else "COMPOSITE",
                definition=definition or "",
            )
            for name, type_kind, definition in rows
        ]

    def create_enum(self, name: str, values: list[str]) -> None:
        values = [value.strip() for value in values if value.strip()]
        if not values:
            raise ValueError("Добавьте хотя бы одно значение ENUM.")
        labels = sql.SQL(", ").join(sql.Literal(value) for value in values)
        statement = sql.SQL("CREATE TYPE {} AS ENUM ({})").format(
            sql.Identifier(SCHEMA, name), labels
        )
        self.execute_ddl(statement, f"CREATE TYPE {name} AS ENUM")

    def create_composite(
        self, name: str, fields: list[tuple[str, str]]
    ) -> None:
        if not fields:
            raise ValueError("Добавьте хотя бы одно поле составного типа.")
        definitions = []
        for field_name, type_ref in fields:
            definitions.append(
                sql.Identifier(field_name) + sql.SQL(" ") + _type_sql(type_ref)
            )
        statement = sql.SQL("CREATE TYPE {} AS ({})").format(
            sql.Identifier(SCHEMA, name),
            sql.SQL(", ").join(definitions),
        )
        self.execute_ddl(statement, f"CREATE TYPE {name} AS COMPOSITE")

    def rename_type(self, old_name: str, new_name: str) -> None:
        statement = sql.SQL("ALTER TYPE {} RENAME TO {}").format(
            sql.Identifier(SCHEMA, old_name), sql.Identifier(new_name)
        )
        self.execute_ddl(statement, f"RENAME TYPE {old_name} -> {new_name}")

    def add_enum_value(self, type_name: str, value: str) -> None:
        value = value.strip()
        if not value:
            raise ValueError("Введите значение ENUM.")
        statement = sql.SQL("ALTER TYPE {} ADD VALUE {}").format(
            sql.Identifier(SCHEMA, type_name), sql.Literal(value)
        )
        self.execute_ddl(statement, f"ADD VALUE {value!r} TO ENUM {type_name}")

    def drop_type(self, name: str) -> None:
        statement = sql.SQL("DROP TYPE {}").format(sql.Identifier(SCHEMA, name))
        self.execute_ddl(statement, f"DROP TYPE {name}")

    def create_table(self, table: str, columns: list[dict]) -> None:
        """Создаёт таблицу, в том числе со столбцами пользовательских типов."""
        if not columns:
            raise ValueError("Добавьте хотя бы один столбец.")
        primary_keys = sum(1 for column in columns if column.get("primary_key"))
        if primary_keys > 1:
            raise ValueError("PRIMARY KEY можно отметить только у одного столбца.")
        definitions = []
        for column in columns:
            name = column["name"].strip()
            if not name:
                raise ValueError("У каждого столбца должно быть имя.")
            definition = (
                sql.Identifier(name)
                + sql.SQL(" ")
                + _type_sql(column["type_ref"])
            )
            if column.get("not_null"):
                definition += sql.SQL(" NOT NULL")
            if column.get("primary_key"):
                definition += sql.SQL(" PRIMARY KEY")
            definitions.append(definition)
        statement = sql.SQL("CREATE TABLE {} ({})").format(
            sql.Identifier(SCHEMA, table),
            sql.SQL(", ").join(definitions),
        )
        self.execute_ddl(statement, f"CREATE TABLE {table}")

    # ------------------------------------------------------- Демонстрация FK
    def demonstrate_fk_violation(self) -> str:
        """Пытается вставить запуск со ссылкой на несуществующий эксперимент.

        СУБД обязана отклонить вставку, после чего выполняется ROLLBACK.
        """
        statement = sql.SQL(
            "INSERT INTO {} (experiment_id, run_no, accuracy) "
            "VALUES (999999, 1, 0.5)"
        ).format(sql.Identifier(SCHEMA, "runs"))
        logger.info("FK-демонстрация: попытка вставить запуск с experiment_id=999999")
        try:
            with self._connection("демонстрация FOREIGN KEY") as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT to_regclass(%s)",
                        (f"{SCHEMA}.runs",),
                    )
                    if cur.fetchone()[0] is None:
                        raise SchemaMissingError(
                            "Схема cyberlab3 ещё не создана. "
                            "Сначала нажмите «Создать схему и таблицы»."
                        )
                    try:
                        cur.execute(statement)
                    except errors.ForeignKeyViolation as exc:
                        message = format_db_error(exc)
                        logger.warning(
                            "FK-демонстрация: СУБД отклонила вставку — %s", message
                        )
                        raise ForeignKeyDemoError(message) from exc
                    raise RuntimeError(
                        "СУБД неожиданно разрешила вставить запись "
                        "с несуществующим experiment_id."
                    )
        except ForeignKeyDemoError as exc:
            return str(exc)
