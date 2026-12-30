# Автоматический генератор отчетов OpenSearch (Poetry + 5 вкладок Excel + PDF)

Проект на базе **Poetry** для регулярной генерации отчетов по обновлениям, уязвимостям и багам OpenSearch (Self-Hosted / Upstream) без использования ИИ.

## Что генерирует скрипт
При запуске в папке `output/` создаются:
1. **Excel-книга (`.xlsx`)** строго из 5 вкладок:
   - `Overview` — сводка метрик, список релизов периода и таблица сроков поддержки Upstream.
   - `OpenSearch-Open` — свежие открытые баги и CVE ядра и плагинов.
   - `OpenSearch-Closed` — закрытые баги и уязвимости ядра и плагинов.
   - `OpenSearchDashboard-Open` — открытые дефекты и CVE зависимостей OpenSearch Dashboards.
   - `OpenSearchDashboard-Closed` — закрытые дефекты и обновленные зависимости OpenSearch Dashboards.
2. **PDF-бюллетень (`.pdf`)** с корпоративной версткой A4 через Jinja2 и WeasyPrint.

## Установка и запуск (Poetry)

1. Установите зависимости:
   ```bash
   poetry install --without dev
   ```
   *(Для Linux/Ubuntu также требуются системные библиотеки для WeasyPrint: `sudo apt-get install -y libpango-1.0-0 libpangocairo-1.0-0 fonts-dejavu`).*

2. Создайте `.env` на основе примера и заполните параметры:
   ```bash
   cp .env.example .env
   ```
   Основные переменные:
   - `GITHUB_TOKEN` — токен GitHub (рекомендуется для увеличения лимита API до 5000 запросов/час);
   - `AUTO_PREVIOUS_MONTH` — `true` для автоматического выбора прошлого календарного месяца;
   - `START_DATE`, `END_DATE`, `REPORT_PERIOD_LABEL` — ручной период отчёта (когда `AUTO_PREVIOUS_MONTH=false`);
   - `ENABLE_AUTO_TRANSLATE` — автоперевод на русский (`true`/`false`);
   - `TRANSLATE_REQUEST_DELAY` — пауза между запросами перевода в секундах (по умолчанию `0.3`);
   - `OUTPUT_DIR` — каталог для результатов;
   - `RELEASE_REPOS` — список всех репозиториев для сбора релизов и issues (через запятую);
   - `DASHBOARDS_REPOS` — подмножество `RELEASE_REPOS` для вкладок Dashboards;
   - `VERSION_TRACKING_REPO` — репозиторий, по релизам которого определяются последние версии веток;
   - `INITIAL_BRANCH_VERSIONS` — начальные значения последних версий веток (`2:2.19.9,3:3.10.1`);
   - `IN_USE_VERSIONS` — используемые в инфраструктуре версии для матрицы поддержки (`2.15,2.19,3.0,3.3,3.10`);
   - `MAX_ISSUES_PER_TAB` — максимальное число записей на вкладку (по умолчанию 25);
   - `MAX_WORKERS` — параллельность HTTP-запросов (по умолчанию 8);
   - `TRANSLATE_WORKERS` — потоки перевода (по умолчанию 4);
   - `REQUEST_TIMEOUT` — таймаут запросов к GitHub API в секундах (по умолчанию 15).

   Если `.env` отсутствует или переменная не задана, используются значения по умолчанию. Переменные окружения, заданные в системе, имеют приоритет над `.env`.

3. Запустите генерацию отчёта:
   ```bash
   poetry run python generate_report.py
   ```

## Структура проекта
- `generate_report.py` — точка входа (`opensearch_report.cli.main`).
- `config.py` — загрузка `.env`/окружения в `Settings` и валидация.
- `opensearch_report/models.py` — доменные модели и DTO.
- `opensearch_report/github_client.py` — клиент GitHub API (пагинация, ретраи, rate limit).
- `opensearch_report/translator.py` — потокобезопасный переводчик с кэшем и троттлингом.
- `opensearch_report/report_service.py` — бизнес-логика сбора и подготовки данных.
- `opensearch_report/excel_exporter.py`, `pdf_exporter.py` — экспорт в Excel/PDF.
- `opensearch_report/errors.py` — иерархия доменных ошибок.
- `templates/report_template.html` — HTML-шаблон PDF.

## Тесты и линтер
```bash
poetry run pytest
poetry run ruff check .
```
Pytest запускает замер покрытия (`pytest-cov`) с минимальным порогом 80%. CI-пайплайн настроен в `.github/workflows/ci.yml` (Python 3.10–3.14).

## Запуск по расписанию (Cron)
```cron
0 9 1 * * cd /path/to/opensearch_report_generator && /root/.local/bin/poetry run python generate_report.py >> cron.log 2>&1
```
