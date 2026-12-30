# Автоматический генератор отчетов продуктов OpenSearch (Poetry + Excel + PDF)

Проект на базе **Poetry** для регулярной генерации сводного отчета по обновлениям, уязвимостям и багам нескольких продуктов (OpenSearch, OpenSearch Dashboards и др.) с разбивкой по мажорным версиям. Работает с GitHub API без использования ИИ.

## Что генерирует скрипт

При запуске в папке `output/` создаются:

1. **Excel-книга (`.xlsx`)** с динамической структурой:
   - `Overview` — сводка по продуктам и мажорным линиям, матрица поддержки версий;
   - `Releases` — релизы всех продуктов за отчетный период (продукт, major, компонент, версия, дата, изменения, ссылка);
   - `<Prefix>-Open` / `<Prefix>-Closed` — сводные открытые и закрытые issues/advisories по продукту. В колонке `Major` указывается мажорная линия (`2`, `3`, `2, 3` для backport-записей или `Other` для неопределенных); записи дедуплицируются.
2. **PDF-бюллетень (`.pdf`)** с корпоративной версткой A4 через Jinja2 и WeasyPrint: Overview, релизы, затем для каждого продукта матрица поддержки по мажорным линиям и сводные таблицы Open/Closed с колонкой Major.

## Конфигурация продуктов (`products.yaml`)

Продукты, их репозитории и мажорные линии описываются в `products.yaml` в корне проекта:

```yaml
products:
  - key: opensearch
    title: OpenSearch
    sheet_prefix: OpenSearch
    release_repos:
      - opensearch-project/OpenSearch
      - opensearch-project/security
    tracking_repo: opensearch-project/OpenSearch
    majors:
      "2":
        initial_latest: "2.19.9"
        used_versions: ["2.15", "2.19"]
        support_note: "Поддержка продлится до выхода OpenSearch 4.0."
      "3":
        initial_latest: "3.10.1"
        used_versions: ["3.0", "3.3", "3.10"]
        support_note: "Получает все актуальные патчи."
```

- `key` — уникальный идентификатор продукта (`^[a-z0-9][a-z0-9_-]*$`);
- `title` — отображаемое имя продукта;
- `sheet_prefix` — префикс листов Excel (необязателен, по умолчанию `title`); уникален, без запрещенных символов Excel;
- `release_repos` — репозитории `owner/repo` для сбора релизов, issues и advisories; данные каждого уникального репозитория загружаются один раз даже при использовании в нескольких продуктах;
- `tracking_repo` — репозиторий из `release_repos`, по релизам которого определяется последняя версия каждой мажорной линии;
- `majors` — мажорные линии: `initial_latest` (начальная последняя версия, если релизов нет), `used_versions` (версии для матрицы поддержки), `support_note` (текст политики поддержки).

Валидация `products.yaml` проверяет уникальность `key` и `sheet_prefix`, формат `owner/repo`, вхождение `tracking_repo` в `release_repos`, цифровые уникальные `major`, соответствие `initial_latest`/`used_versions` своему major, а также длину (не более 31 символа) и уникальность будущих имен листов Excel.

### Классификация записей по мажорным линиям

- **Issues**: сначала по milestone, затем по labels (`backport/2.x`, `v3.0` и т.п.). Если найдено несколько мажорных линий (например, backport в 2.x и 3.x), в сводной таблице запись показывается один раз с подписью `2, 3`. Если major не определен или не настроен — запись попадает в сводную таблицу с подписью `Other`.
- **Security advisories**: по пересечению `vulnerable_version_range` с диапазоном major-линии; при неразбираемом диапазоне используется major из `first_patched_version`. Записи без совпадения с настроенными линиями получают подпись `Other`. Если advisory затрагивает несколько major, для каждой линии отдельно определяется статус Open/Closed (закрыт, только если все затрагивающие линию уязвимости имеют исправленную версию); в сводных таблицах запись отображается с теми major, для которых она соответственно открыта или закрыта.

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
   - `REPORT_TITLE` — заголовок отчёта в Excel/PDF;
   - `PRODUCTS_FILE` — путь к файлу продуктов (по умолчанию `products.yaml`);
   - `ENABLE_AUTO_TRANSLATE` — автоперевод на русский (`true`/`false`);
   - `TRANSLATE_REQUEST_DELAY` — пауза между запросами перевода в секундах (по умолчанию `0.3`);
   - `OUTPUT_DIR` — каталог для результатов;
   - `MAX_ISSUES_PER_TAB` — максимальное число записей в сводной таблице Open/Closed продукта (по умолчанию 25);
   - `MAX_WORKERS` — параллельность HTTP-запросов (по умолчанию 8);
   - `TRANSLATE_WORKERS` — потоки перевода (по умолчанию 4);
   - `REQUEST_TIMEOUT` — таймаут запросов к GitHub API в секундах (по умолчанию 15).

   Если `.env` отсутствует или переменная не задана, используются значения по умолчанию. Переменные окружения, заданные в системе, имеют приоритет над `.env`.

   **Совместимость со старыми настройками:** если файл `PRODUCTS_FILE` не найден, а в окружении задан `RELEASE_REPOS`, продукты собираются из legacy-переменных `RELEASE_REPOS`, `DASHBOARDS_REPOS`, `VERSION_TRACKING_REPO`, `INITIAL_BRANCH_VERSIONS`, `IN_USE_VERSIONS`. Этот режим предназначен для периода миграции; рекомендуется перейти на `products.yaml`.

3. Запустите генерацию отчёта:
   ```bash
   poetry run python generate_report.py
   ```

## Структура проекта
- `generate_report.py` — точка входа (`opensearch_report.cli.main`).
- `config.py` — загрузка `.env`/окружения в `Settings` и валидация глобальных настроек.
- `products.yaml` — конфигурация продуктов, репозиториев и мажорных линий.
- `opensearch_report/product_config.py` — загрузка и валидация `products.yaml` (с fallback на legacy env).
- `opensearch_report/models.py` — доменные модели и DTO (продукты, мажорные линии, релизы, issues/advisories).
- `opensearch_report/major_detection.py` — определение мажорных линий для issues и advisories.
- `opensearch_report/github_client.py` — клиент GitHub API (пагинация, ретраи, rate limit).
- `opensearch_report/translator.py` — потокобезопасный переводчик с кэшем и троттлингом.
- `opensearch_report/report_service.py` — кэширующий сбор данных по репозиториям и формирование многопродуктового отчёта.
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
