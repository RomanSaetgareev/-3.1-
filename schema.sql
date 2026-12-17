-- Лабораторная работа №3.
-- Предметная область: платформа экспериментов по обнаружению кибератак (ML).
-- Схема создаётся заново, поэтому ранее созданные объекты удаляются.

DROP SCHEMA IF EXISTS cyberlab3 CASCADE;

CREATE SCHEMA cyberlab3;

-- Пользовательские перечисления (ENUM)
CREATE TYPE cyberlab3.attack_type AS ENUM (
    'DDoS',
    'PHISHING',
    'RANSOMWARE',
    'MALWARE',
    'BENIGN'
);

CREATE TYPE cyberlab3.run_status AS ENUM (
    'SUCCESS',
    'FAILED',
    'RUNNING'
);

-- Справочник ML-моделей
CREATE TABLE cyberlab3.models (
    model_id    SERIAL PRIMARY KEY,
    name        TEXT NOT NULL,
    framework   TEXT NOT NULL,
    is_active   BOOLEAN NOT NULL DEFAULT TRUE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_models_name UNIQUE (name),
    CONSTRAINT ck_models_name_len CHECK (char_length(name) >= 2)
);

-- Эксперименты: родительская таблица по отношению к запускам
CREATE TABLE cyberlab3.experiments (
    experiment_id  SERIAL PRIMARY KEY,
    title          TEXT NOT NULL,
    attack         cyberlab3.attack_type NOT NULL,
    model_id       INTEGER,
    dataset_size   INTEGER NOT NULL,
    f1_score       NUMERIC(5, 4),
    started_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    tags           TEXT[] NOT NULL DEFAULT '{}',
    notes          TEXT,
    CONSTRAINT ck_experiments_title_len CHECK (char_length(title) >= 3),
    CONSTRAINT ck_experiments_dataset_size CHECK (dataset_size > 0),
    CONSTRAINT ck_experiments_f1 CHECK (f1_score BETWEEN 0 AND 1),
    CONSTRAINT fk_experiments_model FOREIGN KEY (model_id)
        REFERENCES cyberlab3.models (model_id)
        ON DELETE RESTRICT
        ON UPDATE CASCADE
);

-- Запуски обучения: дочерняя таблица
CREATE TABLE cyberlab3.runs (
    run_id         SERIAL PRIMARY KEY,
    experiment_id  INTEGER NOT NULL,
    run_no         INTEGER NOT NULL,
    status         cyberlab3.run_status NOT NULL DEFAULT 'RUNNING',
    accuracy       NUMERIC(5, 4) NOT NULL,
    duration_sec   INTEGER,
    feature_vector DOUBLE PRECISION[],
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT ck_runs_run_no CHECK (run_no > 0),
    CONSTRAINT ck_runs_accuracy CHECK (accuracy BETWEEN 0 AND 1),
    CONSTRAINT ck_runs_duration CHECK (duration_sec > 0),
    CONSTRAINT uq_runs_experiment_run_no UNIQUE (experiment_id, run_no),
    CONSTRAINT fk_runs_experiment FOREIGN KEY (experiment_id)
        REFERENCES cyberlab3.experiments (experiment_id)
        ON DELETE CASCADE
        ON UPDATE CASCADE
);

CREATE INDEX idx_experiments_attack ON cyberlab3.experiments (attack);
CREATE INDEX idx_experiments_started_at ON cyberlab3.experiments (started_at);
