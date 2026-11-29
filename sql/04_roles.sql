-- 04_roles.sql: роли доступа. ЗАМЕНИТЕ пароли перед запуском и сохраните их в .env.

CREATE ROLE cx_loader LOGIN PASSWORD 'ЗАМЕНИТЕ_ПАРОЛЬ_ЗАГРУЗЧИКА';
CREATE ROLE cx_reader LOGIN PASSWORD 'ЗАМЕНИТЕ_ПАРОЛЬ_ЧИТАТЕЛЯ';

-- Загрузчик: чтение и запись в stg и dwh, без изменения структуры
GRANT USAGE ON SCHEMA stg, dwh TO cx_loader;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA stg TO cx_loader;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA dwh TO cx_loader;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA stg, dwh TO cx_loader;
GRANT USAGE ON SCHEMA mart TO cx_loader;
GRANT SELECT ON ALL TABLES IN SCHEMA mart TO cx_loader;

-- Читатель (аналитика, Metabase): только чтение витрин
GRANT USAGE ON SCHEMA mart TO cx_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA mart TO cx_reader;

-- Новые витрины, созданные позже, тоже становятся доступными для чтения
ALTER DEFAULT PRIVILEGES IN SCHEMA mart GRANT SELECT ON TABLES TO cx_reader, cx_loader;
