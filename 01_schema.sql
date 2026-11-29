-- 01_schema.sql: структура хранилища cx_dwh (схемы stg, dwh, mart)
-- Выполнять в базе cx_dwh от имени postgres (pgAdmin: Query Tool).

CREATE SCHEMA IF NOT EXISTS stg;
CREATE SCHEMA IF NOT EXISTS dwh;
CREATE SCHEMA IF NOT EXISTS mart;

-- ---------- Журналы ----------
CREATE TABLE dwh.load_log (
    load_id        serial PRIMARY KEY,
    source_name    text,
    file_name      text,
    started_at     timestamptz NOT NULL DEFAULT now(),
    rows_total     integer,
    rows_accepted  integer,
    rows_rejected  integer
);

CREATE TABLE dwh.dq_log (
    dq_id      bigserial PRIMARY KEY,
    load_id    integer REFERENCES dwh.load_log(load_id),
    raw_id     bigint,
    rule_name  text NOT NULL,
    details    text,
    logged_at  timestamptz NOT NULL DEFAULT now()
);

-- ---------- Промежуточный слой ----------
CREATE TABLE stg.review_raw (
    raw_id       bigserial PRIMARY KEY,
    load_id      integer NOT NULL REFERENCES dwh.load_log(load_id),
    source_name  text,
    venue_name   text,
    review_date  text,
    rating       text,
    review_text  text,
    owner_reply  text,
    loaded_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE stg.review_clean (
    clean_id        bigserial PRIMARY KEY,
    raw_id          bigint NOT NULL REFERENCES stg.review_raw(raw_id),
    review_hash     char(64) NOT NULL UNIQUE,   -- sha256(источник|заведение|дата|текст)
    source_name     text NOT NULL,
    venue_name      text NOT NULL,
    review_date     date NOT NULL,
    rating          smallint CHECK (rating BETWEEN 1 AND 5),
    review_text     text NOT NULL,
    owner_reply     text,
    has_owner_reply boolean NOT NULL DEFAULT false
);

-- ---------- Измерения (ключ 0 = «не определено») ----------
CREATE TABLE dwh.dim_date (
    date_key   integer PRIMARY KEY,            -- ГГГГММДД; 0 = не определено
    full_date  date,
    week_no    smallint,
    month_no   smallint,
    quarter_no smallint,
    year_no    smallint,
    is_weekend boolean
);

CREATE TABLE dwh.dim_venue (                    -- SCD тип 2
    venue_key    serial PRIMARY KEY,
    venue_id     integer NOT NULL,              -- естественный ключ заведения
    name         text NOT NULL,
    address      text,
    service_type text,
    chain_name   text,
    valid_from   date NOT NULL DEFAULT current_date,
    valid_to     date,
    is_current   boolean NOT NULL DEFAULT true
);
CREATE UNIQUE INDEX ux_dim_venue_current ON dwh.dim_venue(venue_id) WHERE is_current;

CREATE TABLE dwh.dim_source (
    source_key  smallint PRIMARY KEY,
    name        text NOT NULL UNIQUE,
    source_type text NOT NULL
);

CREATE TABLE dwh.dim_journey_stage (
    stage_key smallint PRIMARY KEY,
    stage_no  smallint,
    name      text NOT NULL
);

CREATE TABLE dwh.dim_aspect (
    aspect_key    smallint PRIMARY KEY,
    name          text NOT NULL UNIQUE,
    aspect_group  text,
    priority_base smallint NOT NULL DEFAULT 1 CHECK (priority_base BETWEEN 0 AND 3),
    stage_key     smallint NOT NULL DEFAULT 0 REFERENCES dwh.dim_journey_stage(stage_key)
);

CREATE TABLE dwh.dim_sentiment (
    sentiment_key smallint PRIMARY KEY,
    label         text NOT NULL UNIQUE
);

CREATE TABLE dwh.dim_priority (                 -- priority_key = уровень + 1; 0 = не определено
    priority_key   smallint PRIMARY KEY,
    level          smallint,
    name           text NOT NULL,
    reaction_hours integer
);

CREATE TABLE dwh.dim_model (
    model_key  serial PRIMARY KEY,
    name       text NOT NULL,
    version    text NOT NULL,
    valid_from date NOT NULL DEFAULT current_date,
    UNIQUE (name, version)
);

-- ---------- Справочники правил ----------
CREATE TABLE dwh.dir_aspect_keyword (
    keyword_id serial PRIMARY KEY,
    aspect_key smallint NOT NULL REFERENCES dwh.dim_aspect(aspect_key),
    keyword    text NOT NULL,                   -- лемма (начальная форма)
    UNIQUE (aspect_key, keyword)
);

CREATE TABLE dwh.dir_priority_rule (            -- применяются по возрастанию rule_order, сработает первое подходящее
    rule_id            serial PRIMARY KEY,
    rule_order         smallint NOT NULL UNIQUE,
    sentiment_key      smallint REFERENCES dwh.dim_sentiment(sentiment_key),
    min_aspect_priority smallint,
    max_rating         smallint,
    priority_key       smallint NOT NULL REFERENCES dwh.dim_priority(priority_key)
);

-- ---------- Факты ----------
CREATE TABLE dwh.fact_review (
    review_id       bigserial PRIMARY KEY,
    review_hash     char(64) NOT NULL UNIQUE,
    clean_id        bigint REFERENCES stg.review_clean(clean_id),
    date_key        integer  NOT NULL DEFAULT 0 REFERENCES dwh.dim_date(date_key),
    venue_key       integer  NOT NULL DEFAULT 0 REFERENCES dwh.dim_venue(venue_key),
    source_key      smallint NOT NULL DEFAULT 0 REFERENCES dwh.dim_source(source_key),
    stage_key       smallint NOT NULL DEFAULT 0 REFERENCES dwh.dim_journey_stage(stage_key),
    sentiment_key   smallint NOT NULL DEFAULT 0 REFERENCES dwh.dim_sentiment(sentiment_key),
    priority_key    smallint NOT NULL DEFAULT 0 REFERENCES dwh.dim_priority(priority_key),
    model_key       integer  NOT NULL DEFAULT 0 REFERENCES dwh.dim_model(model_key),
    rating          smallint CHECK (rating BETWEEN 1 AND 5),
    sentiment_score numeric(4,3),
    confidence      numeric(4,3),
    text_length     integer,
    has_owner_reply boolean,
    review_text     text
);

CREATE TABLE dwh.fact_aspect_sentiment (
    aspect_fact_id  bigserial PRIMARY KEY,
    review_id       bigint   NOT NULL REFERENCES dwh.fact_review(review_id),
    date_key        integer  NOT NULL DEFAULT 0 REFERENCES dwh.dim_date(date_key),
    venue_key       integer  NOT NULL DEFAULT 0 REFERENCES dwh.dim_venue(venue_key),
    source_key      smallint NOT NULL DEFAULT 0 REFERENCES dwh.dim_source(source_key),
    aspect_key      smallint NOT NULL DEFAULT 0 REFERENCES dwh.dim_aspect(aspect_key),
    stage_key       smallint NOT NULL DEFAULT 0 REFERENCES dwh.dim_journey_stage(stage_key),
    sentiment_key   smallint NOT NULL DEFAULT 0 REFERENCES dwh.dim_sentiment(sentiment_key),
    priority_key    smallint NOT NULL DEFAULT 0 REFERENCES dwh.dim_priority(priority_key),
    model_key       integer  NOT NULL DEFAULT 0 REFERENCES dwh.dim_model(model_key),
    sentiment_score numeric(4,3),
    confidence      numeric(4,3),
    mention_count   smallint NOT NULL DEFAULT 1
);
CREATE INDEX ix_fas_review ON dwh.fact_aspect_sentiment(review_id);
CREATE INDEX ix_fas_venue_aspect ON dwh.fact_aspect_sentiment(venue_key, aspect_key);

CREATE TABLE dwh.fact_social_metrics (
    date_key   integer  NOT NULL REFERENCES dwh.dim_date(date_key),
    venue_key  integer  NOT NULL REFERENCES dwh.dim_venue(venue_key),
    source_key smallint NOT NULL REFERENCES dwh.dim_source(source_key),
    followers  integer,
    reactions  integer,
    comments   integer,
    reach      integer,
    PRIMARY KEY (date_key, venue_key, source_key)
);

CREATE TABLE dwh.fact_survey_response (
    response_id bigserial PRIMARY KEY,
    date_key    integer  NOT NULL REFERENCES dwh.dim_date(date_key),
    venue_key   integer  NOT NULL REFERENCES dwh.dim_venue(venue_key),
    source_key  smallint NOT NULL REFERENCES dwh.dim_source(source_key),
    stage_key   smallint NOT NULL DEFAULT 0 REFERENCES dwh.dim_journey_stage(stage_key),
    nps_score   smallint CHECK (nps_score BETWEEN 0 AND 10),
    csat_score  smallint CHECK (csat_score BETWEEN 1 AND 5)
);

-- ---------- Ручная проверка и обработка негатива ----------
CREATE TABLE dwh.review_check (
    check_id       bigserial PRIMARY KEY,
    review_id      bigint NOT NULL REFERENCES dwh.fact_review(review_id),
    aspect_fact_id bigint REFERENCES dwh.fact_aspect_sentiment(aspect_fact_id),
    model_label    text,
    human_label    text,
    checked_by     text,
    checked_at     timestamptz
);

CREATE TABLE dwh.review_handling (
    handling_id bigserial PRIMARY KEY,
    review_id   bigint NOT NULL UNIQUE REFERENCES dwh.fact_review(review_id),
    status      text NOT NULL DEFAULT 'assigned'
                CHECK (status IN ('assigned','in_progress','closed')),
    assigned_to text,
    updated_at  timestamptz NOT NULL DEFAULT now()
);
