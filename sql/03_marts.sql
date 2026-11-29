-- 03_marts.sql: витрины для аналитики (схема mart). Выполнять после 01 и 02.

-- Динамика по месяцам и заведениям
CREATE OR REPLACE VIEW mart.v_review_monthly AS
SELECT d.year_no,
       d.month_no,
       make_date(d.year_no, d.month_no, 1)                        AS month_start,
       v.venue_id,
       v.name                                                     AS venue_name,
       count(*)                                                   AS reviews_cnt,
       round(avg(f.rating), 2)                                    AS avg_rating,
       count(*) FILTER (WHERE s.label = 'положительная')          AS positive_cnt,
       count(*) FILTER (WHERE s.label = 'нейтральная')            AS neutral_cnt,
       count(*) FILTER (WHERE s.label = 'отрицательная')          AS negative_cnt,
       round((count(*) FILTER (WHERE s.label = 'положительная')
            - count(*) FILTER (WHERE s.label = 'отрицательная'))::numeric
            / nullif(count(*) FILTER (WHERE s.label IN ('положительная','нейтральная','отрицательная')), 0), 3)
                                                                  AS sentiment_index
FROM dwh.fact_review f
JOIN dwh.dim_date d      ON d.date_key = f.date_key
JOIN dwh.dim_venue v     ON v.venue_key = f.venue_key
JOIN dwh.dim_sentiment s ON s.sentiment_key = f.sentiment_key
WHERE f.date_key <> 0
GROUP BY d.year_no, d.month_no, v.venue_id, v.name;

-- Тепловая карта: аспект x заведение
CREATE OR REPLACE VIEW mart.v_aspect_heatmap AS
SELECT v.venue_id,
       v.name                                             AS venue_name,
       a.name                                             AS aspect_name,
       count(*)                                           AS mentions,
       count(*) FILTER (WHERE s.label = 'отрицательная')  AS negative_cnt,
       round(count(*) FILTER (WHERE s.label = 'отрицательная')::numeric / count(*), 3)
                                                          AS negative_share,
       round(avg(f.sentiment_score), 3)                   AS avg_score
FROM dwh.fact_aspect_sentiment f
JOIN dwh.dim_venue v     ON v.venue_key = f.venue_key
JOIN dwh.dim_aspect a    ON a.aspect_key = f.aspect_key
JOIN dwh.dim_sentiment s ON s.sentiment_key = f.sentiment_key
WHERE f.aspect_key <> 0
GROUP BY v.venue_id, v.name, a.name;

-- Очередь негативных отзывов с приоритетом и статусом обработки
CREATE OR REPLACE VIEW mart.v_negative_queue AS
SELECT f.review_id,
       dd.full_date                                        AS review_date,
       v.name                                              AS venue_name,
       src.name                                            AS source_name,
       p.level                                             AS priority_level,
       p.name                                              AS priority_name,
       p.reaction_hours,
       f.rating,
       f.confidence,
       coalesce(h.status, 'не назначен')                   AS handling_status,
       h.assigned_to,
       f.review_text
FROM dwh.fact_review f
JOIN dwh.dim_sentiment s ON s.sentiment_key = f.sentiment_key
JOIN dwh.dim_priority p  ON p.priority_key = f.priority_key
JOIN dwh.dim_venue v     ON v.venue_key = f.venue_key
JOIN dwh.dim_source src  ON src.source_key = f.source_key
JOIN dwh.dim_date dd     ON dd.date_key = f.date_key
LEFT JOIN dwh.review_handling h ON h.review_id = f.review_id
WHERE s.label = 'отрицательная'
  AND coalesce(h.status, 'assigned') <> 'closed'
ORDER BY p.level DESC, dd.full_date DESC;

-- Соцсети и отзывы по месяцам
CREATE OR REPLACE VIEW mart.v_social_vs_reviews AS
WITH soc AS (
    SELECT d.year_no, d.month_no, v.venue_id,
           sum(m.reactions) AS reactions, sum(m.comments) AS comments, sum(m.reach) AS reach
    FROM dwh.fact_social_metrics m
    JOIN dwh.dim_date d  ON d.date_key = m.date_key
    JOIN dwh.dim_venue v ON v.venue_key = m.venue_key
    GROUP BY d.year_no, d.month_no, v.venue_id
)
SELECT r.year_no, r.month_no, r.venue_id, r.venue_name,
       r.reviews_cnt, r.avg_rating, r.sentiment_index,
       soc.reactions, soc.comments, soc.reach
FROM mart.v_review_monthly r
LEFT JOIN soc USING (year_no, month_no, venue_id);

-- NPS и CSAT по месяцам и заведениям
CREATE OR REPLACE VIEW mart.v_nps AS
SELECT d.year_no, d.month_no, v.venue_id, v.name AS venue_name,
       count(*) FILTER (WHERE r.nps_score IS NOT NULL)            AS nps_answers,
       round(100.0 * (count(*) FILTER (WHERE r.nps_score >= 9)
                    - count(*) FILTER (WHERE r.nps_score <= 6))
             / nullif(count(*) FILTER (WHERE r.nps_score IS NOT NULL), 0), 1) AS nps,
       round(avg(r.csat_score), 2)                                AS csat_avg
FROM dwh.fact_survey_response r
JOIN dwh.dim_date d  ON d.date_key = r.date_key
JOIN dwh.dim_venue v ON v.venue_key = r.venue_key
GROUP BY d.year_no, d.month_no, v.venue_id, v.name;
