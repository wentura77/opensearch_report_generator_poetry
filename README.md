# Универсальный генератор отчётов по продуктам (Poetry + Excel + PDF)

Проект на базе **Poetry** для регулярной генерации сводного отчёта по обновлениям, уязвимостям и багам произвольного набора продуктов из GitHub с разбивкой по мажорным и минорным линиям версий. Работает с GitHub API без использования ИИ.

## Что генерирует скрипт

При запуске в папке `output/` (или в каталоге из `OUTPUT_DIR`/preset) создаются:

1. **Excel-книга (`.xlsx`)** с динамической структурой:
   - `Overview` — сводка по продуктам и линиям версий, матрица поддержки версий;
   - `Releases` — релизы всех продуктов за отчётный период (продукт, линия, компонент, версия, дата, изменения, ссылка);
   - `<Prefix>-Open` / `<Prefix>-Closed` — сводные открытые и закрытые issues/advisories по продукту. В колонке `Линия` указывается линия версий (`2`, `3`, `3.5`, `3.6`, `3.5, 3.6` для backport-записей или `Other` для неопределённых); записи дедуплицируются.
2. **PDF-бюллетень (`.pdf`)** с корпоративной вёрсткой A4 через Jinja2 и WeasyPrint: Overview, релизы, затем для каждого продукта матрица поддержки по линиям версий и сводные таблицы Open/Closed с колонкой `Линия`.

## Каталог продуктов

Продукты описываются в каталоге `products.d/`:

- один YAML-файл — один продукт;
- поддерживаются вложенные каталоги (`products.d/infrastructure/etcd.yaml`);
- файлы обходятся рекурсивно в лексикографическом порядке;
- скрытые файлы и файлы с расширением не `.yaml`/`.yml` игнорируются.

Пример `products.d/infrastructure/etcd.yaml`:

```yaml
key: etcd
title: ETCD
group: infrastructure
owner: platform-team
sheet_prefix: ETCD
release_repos:
  - etcd-io/etcd
tracking_repo: etcd-io/etcd
lines:
  "3.5":
    initial_latest: "3.5.37"
    used_versions: ["3.5"]
    support_note: "Поддержка ветки 3.5."
  "3.6":
    initial_latest: "3.6.18"
    used_versions: ["3.6"]
    support_note: "Получает все актуальные патчи."
```

Поля продукта:

- `key` — уникальный идентификатор продукта (`^[a-z0-9][a-z0-9_-]*$`);
- `title` — отображаемое имя продукта;
- `sheet_prefix` — префикс листов Excel (необязателен, по умолчанию `title`); уникален, без запрещённых символов Excel;
- `release_repos` — репозитории `owner/repo` для сбора релизов, issues и advisories; данные каждого уникального репозитория загружаются один раз даже при использовании в нескольких продуктах;
- `tracking_repo` — репозиторий из `release_repos`, по релизам которого определяется последняя версия каждой линии;
- `lines` — линии версий: `initial_latest` (начальная последняя версия, если релизов нет), `used_versions` (версии для матрицы поддержки), `support_note` (текст политики поддержки). Для минорной линии в `used_versions` указывается она сама, например `["3.5"]`;
- `group` — необязательная группа продуктов (`^[a-z0-9][a-z0-9_-]*$`) для выбора preset отчёта;
- `owner` — необязательный владелец продукта (команда или ответственный).

Линия версий задаётся ключом в `lines`:

- `"3"` — мажорная линия (`3.x`);
- `"3.5"` — минорная ветка (`3.5.x`).

В одном продукте нельзя одновременно задавать пересекающиеся линии (например, `"3"` и `"3.5"`).

Переменная `PRODUCTS_FILE` может указывать на каталог продуктов или на отдельный YAML-файл одного продукта:

```env
# Каталог продуктов (по умолчанию)
PRODUCTS_FILE=products.d

# Или отдельный файл одного продукта
PRODUCTS_FILE=products.d/infrastructure/etcd.yaml
```

В репозитории уже есть примеры каталога: `products.d/opensearch.yaml`, `products.d/dashboards.yaml`, `products.d/infrastructure/etcd.yaml`, `products.d/databases/redis.yaml`, `products.d/databases/scylla.yaml` и `products.d/databases/arangodb.yaml`.

Валидация проверяет уникальность `key` и `sheet_prefix`, формат `owner/repo`, вхождение `tracking_repo` в `release_repos`, формат и непересечение линий, соответствие `initial_latest`/`used_versions` своей линии, формат `group`, а также длину (не более 31 символа) и уникальность имён листов Excel.

## Presets отчётов

Preset описывает, какие продукты включить в отчёт, его заголовок и каталог результатов. Presets лежат в `config/reports/<имя>.yaml`:

```yaml
# config/reports/etcd.yaml
title: "Отчёт по ETCD"
products:
  - etcd
output_dir: output/etcd
```

```yaml
# config/reports/infrastructure.yaml
title: "Отчёт по инфраструктурным продуктам"
groups:
  - infrastructure
output_dir: output/infrastructure
```

Поля preset:

- `products` — список ключей продуктов; порядок продуктов в отчёте соответствует порядку списка;
- `groups` — список групп; продукты из групп добавляются в порядке каталога;
- `title` — необязательный заголовок отчёта;
- `output_dir` — необязательный каталог результатов;
- `products_dir` — необязательный путь к каталогу продуктов (по умолчанию `products.d`).

Если не задать ни `products`, ни `groups`, в отчёт попадут все продукты каталога. При наличии обоих фильтров результаты объединяются без дублей. Ссылки на неизвестные продукты или группы приводят к ошибке конфигурации.

### Запуск отчёта по preset

```bash
# Общий отчёт по продуктам из config/reports/default.yaml
poetry run python generate_report.py --report default

# Отчёт только по ETCD
poetry run python generate_report.py --report etcd

# Отчёт по группе infrastructure
poetry run python generate_report.py --report infrastructure

# Отчёт по продуктам поиска (OpenSearch + OpenSearch Dashboards)
poetry run python generate_report.py --report opensearch

# Отчёты по продуктам баз данных
poetry run python generate_report.py --report redis
poetry run python generate_report.py --report scylla
poetry run python generate_report.py --report arangodb
```

Preset можно выбрать и переменной окружения `REPORT_PRESET`:

```env
REPORT_PRESET=etcd
```

### Несколько отчётов за один запуск

Опция `--reports` принимает несколько preset через пробел или запятую и последовательно создаёт отдельный комплект файлов для каждого:

```bash
poetry run python generate_report.py --reports default etcd infrastructure
poetry run python generate_report.py --reports default,etcd,infrastructure
```

Для общего отчёта по всем продуктам каталога используйте `--report default` или запуск без `--report`/`--reports`. Опции `--report`, `--reports` и `--list-reports` взаимоисключающие.

### Список доступных отчётов

Опция `--list-reports` выводит все presets из `config/reports/*.yaml` в алфавитном порядке с их заголовками, продуктами и группами. Настройки окружения и GitHub API при этом не используются:

```bash
poetry run python generate_report.py --list-reports
```

Пример вывода:

```text
Доступные отчёты:
 - arangodb — Отчёт по ArangoDB (products: arangodb)
 - default — все продукты
 - etcd — Отчёт по ETCD (products: etcd)
 - infrastructure — Отчёт по инфраструктурным продуктам (groups: infrastructure)
 - opensearch — Отчёт по OpenSearch (groups: search)
 - redis — Отчёт по Redis (products: redis)
 - scylla — Отчёт по ScyllaDB (products: scylla)
```

Переопределения на лету имеют приоритет над preset:

```bash
poetry run python generate_report.py \
  --report etcd \
  --output-dir output/etcd-2026-12 \
  --start-date 2026-12-01T00:00:00Z \
  --end-date 2026-12-31T23:59:59Z \
  --period-label "Декабрь 2026"
```

### Классификация записей по линиям версий

- **Issues**: сначала по milestone, затем по labels (`backport/3.5`, `release-3.6`, `v3.5.2` и т.п.). Для минорной линии учитывается минорный номер, для мажорной — только major. Если найдено несколько линий (например, backport в 3.5 и 3.6), в сводной таблице запись показывается один раз с подписью `3.5, 3.6`. Если линия не определена или не настроена — запись попадает в сводную таблицу с подписью `Other`.
- **Security advisories**: по пересечению `vulnerable_version_range` с диапазоном линии (`[3.5.0, 3.6.0)` для `3.5`); при неразбираемом диапазоне используется линия из `first_patched_version`. Записи без совпадения с настроенными линиями получают подпись `Other`. Если advisory затрагивает несколько линий, для каждой линии отдельно определяется статус Open/Closed (закрыт, только если все затрагивающие линию уязвимости имеют исправленную версию); в сводных таблицах запись отображается с теми линиями, для которых она соответственно открыта или закрыта.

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
   - `PRODUCTS_FILE` — путь к каталогу продуктов или отдельному YAML-файлу продукта (по умолчанию `products.d`);
   - `REPORT_PRESET` — имя preset из `config/reports` (альтернатива `--report`);
   - `ENABLE_AUTO_TRANSLATE` — автоперевод на русский (`true`/`false`);
   - `TRANSLATE_REQUEST_DELAY` — пауза между запросами перевода в секундах (по умолчанию `0.3`);
   - `OUTPUT_DIR` — каталог для результатов;
   - `MAX_ISSUES_PER_TAB` — максимальное число записей в сводной таблице Open/Closed продукта (по умолчанию 25);
   - `MAX_WORKERS` — параллельность HTTP-запросов (по умолчанию 8);
   - `TRANSLATE_WORKERS` — потоки перевода (по умолчанию 4);
   - `REQUEST_TIMEOUT` — таймаут запросов к GitHub API в секундах (по умолчанию 15).

   Если `.env` отсутствует или переменная не задана, используются значения по умолчанию. Переменные окружения, заданные в системе, имеют приоритет над `.env`.

3. Запустите генерацию отчёта:
   ```bash
   poetry run python generate_report.py
   ```

## Структура проекта

- `generate_report.py` — точка входа (`report_generator.cli.main`).
- `config.py` — загрузка `.env`/окружения в `Settings` и валидация глобальных настроек.
- `products.d/` — каталог продуктов: один YAML-файл на продукт.
- `config/reports/` — presets отчётов (`default.yaml`, `etcd.yaml`, `infrastructure.yaml`, `opensearch.yaml`, `redis.yaml`, `scylla.yaml`, `arangodb.yaml`).
- `report_generator/product_config.py` — загрузка и валидация каталога или файла продукта.
- `report_generator/report_preset.py` — загрузка presets, выбор продуктов по ключам и группам.
- `report_generator/models.py` — доменные модели и DTO (продукты, линии версий, релизы, issues/advisories).
- `report_generator/line_detection.py` — определение линий версий для релизов, issues и advisories.
- `report_generator/github_client.py` — клиент GitHub API (пагинация, ретраи, rate limit).
- `report_generator/translator.py` — потокобезопасный переводчик с кэшем и троттлингом.
- `report_generator/report_service.py` — кэширующий сбор данных по репозиториям и формирование многопродуктового отчёта.
- `report_generator/excel_exporter.py`, `pdf_exporter.py` — экспорт в Excel/PDF.
- `report_generator/errors.py` — иерархия доменных ошибок.
- `templates/report_template.html` — HTML-шаблон PDF.

## Тесты и линтер

```bash
poetry run pytest
poetry run ruff check .
poetry run mypy
poetry run interrogate .
```

Pytest запускает замер покрытия (`pytest-cov`) с минимальным порогом 80%. CI-пайплайн настроен в `.github/workflows/ci.yml` (Python 3.10–3.14).

## Запуск по расписанию (Cron)

```cron
# Общий отчёт раз в месяц
0 9 1 * * cd /path/to/product_report_generator && /root/.local/bin/poetry run python generate_report.py --report default >> cron.log 2>&1

# Инфраструктурный отчёт раз в неделю
0 9 * * 1 cd /path/to/product_report_generator && /root/.local/bin/poetry run python generate_report.py --report infrastructure >> cron.log 2>&1
```
