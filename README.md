# Универсальный генератор отчётов по продуктам (Poetry + Excel + PDF)

Проект на базе **Poetry** для регулярной генерации сводного отчёта по обновлениям, уязвимостям и багам произвольного набора продуктов из GitHub с разбивкой по мажорным и минорным линиям версий. Работает с GitHub API без использования ИИ.

## Документация

Подробная документация по архитектуре, конфигурации, CLI, бизнес-логике, Excel/PDF, разработке, тестированию, безопасности и эксплуатации — в каталоге [`docs/`](docs/index.md).

Собранный сайт документации (MkDocs Material) публикуется на GitHub Pages: <https://wentura77.github.io/opensearch_report_generator_poetry/>. Локальный предпросмотр:

```bash
poetry install --with docs
poetry run mkdocs serve
```

## Что генерирует скрипт

При запуске в папке `output/` (или в каталоге из `config/settings.yaml`/preset) создаются:

1. **Excel-книга (`.xlsx`)** с динамической структурой:
   - `Overview` — сводка по продуктам и линиям версий, матрица поддержки версий;
   - `Releases` — релизы всех продуктов за отчётный период (продукт, линия, компонент, версия, дата, изменения, ссылка);
   - `<Prefix>-Open` / `<Prefix>-Closed` — сводные открытые и закрытые issues/advisories по продукту. В колонке `Линия` указывается линия версий (`2`, `3`, `3.5`, `3.6`, `3.5, 3.6` для backport-записей или `Other` для неопределённых); записи дедуплицируются.
2. **PDF-бюллетень (`.pdf`)** с корпоративной вёрсткой A4 через Jinja2 и WeasyPrint: Overview, релизы, затем для каждого продукта матрица поддержки по линиям версий и сводные таблицы Open/Closed с колонкой `Линия`.

## Конфигурационные файлы

Основные настройки хранятся в YAML-файлах в каталоге `config/`, а не в `.env`:

- `config/settings.yaml` — значения по умолчанию для периода отчёта, путей, названий выходных файлов, параметров GitHub API и переводчика;
- `config/report_rules.yaml` — бизнес-правила и текстовые шаблоны: статусы поддержки, примечания к версиям, лимит changelog, типы и критичность issues, подписи критичности, шаблоны описания уязвимостей;
- `config/report_style.yaml` — оформление Excel: шрифты, цвета заливок и границ, высоты строк, ширины колонок;
- `config/report_texts.yaml` — имена листов Excel, заголовки таблиц и подписи (`Other`, пустые значения, названия колонок Open/Closed);
- `templates/report_template.html` — HTML-шаблон PDF.

В `.env` указывается только `GITHUB_TOKEN`. Остальные настройки задаются в YAML-файлах (`config/settings.yaml`, `config/reports/*.yaml`, `products.d/**/*.yaml`) и аргументами CLI. Переопределение настроек через переменные окружения не поддерживается.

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

Параметр `report.products_file` в `config/settings.yaml` может указывать на каталог продуктов или на отдельный YAML-файл одного продукта:

```yaml
report:
  # Каталог продуктов (по умолчанию)
  products_file: "products.d"
  # Или отдельный файл одного продукта
  # products_file: "products.d/infrastructure/etcd.yaml"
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

Preset по умолчанию можно задать в `config/settings.yaml` параметром `report.preset`:

```yaml
report:
  preset: "etcd"
```

Аргумент CLI `--report` имеет приоритет над значением из настроек.

### Несколько отчётов за один запуск

Опция `--reports` принимает несколько preset через пробел или запятую и последовательно создаёт отдельный комплект файлов для каждого:

```bash
poetry run python generate_report.py --reports default etcd infrastructure
poetry run python generate_report.py --reports default,etcd,infrastructure
```

Для общего отчёта по всем продуктам каталога используйте `--report default` или запуск без `--report`/`--reports`. Опции `--report`, `--reports` и `--list-reports` взаимоисключающие.

### Список доступных отчётов

Опция `--list-reports` выводит все presets из `config/reports/*.yaml` в алфавитном порядке с их заголовками, продуктами и группами. Генерация отчёта и GitHub API при этом не используются:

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

2. При необходимости создайте `.env` и укажите только токен:
   ```bash
   cp .env.example .env
   ```
   ```env
   GITHUB_TOKEN=...
   ```
   `GITHUB_TOKEN` рекомендуется для увеличения лимита GitHub API до 5000 запросов/час. Остальные настройки находятся в `config/settings.yaml` и других YAML-файлах из раздела «Конфигурационные файлы»; переменные окружения для их переопределения не используются.

3. Запустите генерацию отчёта:
   ```bash
   poetry run python generate_report.py
   ```

## Структура проекта

```text
opensearch_report_generator_poetry/
|-- generate_report.py                  # Точка входа CLI
|-- config.py                           # Загрузка настроек из YAML и GITHUB_TOKEN из окружения
|-- pyproject.toml                      # Зависимости, Poetry, pytest/ruff/mypy/interrogate
|-- poetry.lock
|-- README.md
|-- LICENSE
|-- .env.example                        # Пример окружения (GITHUB_TOKEN)
|
|-- config/
|   |-- settings.yaml                   # Настройки запуска, путей, GitHub, переводчика
|   |-- report_rules.yaml               # Бизнес-правила и текстовые шаблоны отчёта
|   |-- report_style.yaml               # Стили Excel: шрифты, цвета, ширины
|   |-- report_texts.yaml               # Листы, заголовки и подписи Excel
|   `-- reports/                        # Presets отчётов
|       |-- default.yaml
|       |-- etcd.yaml
|       |-- infrastructure.yaml
|       |-- opensearch.yaml
|       |-- redis.yaml
|       |-- scylla.yaml
|       `-- arangodb.yaml
|
|-- products.d/                         # Каталог продуктов (YAML на продукт)
|   |-- opensearch.yaml
|   |-- dashboards.yaml
|   |-- infrastructure/
|   |   `-- etcd.yaml
|   `-- databases/
|       |-- redis.yaml
|       |-- scylla.yaml
|       `-- arangodb.yaml
|
|-- templates/
|   `-- report_template.html            # HTML/Jinja2 шаблон PDF
|
|-- report_generator/
|   |-- __init__.py
|   |-- cli.py                          # CLI: разбор аргументов, запуск отчётов
|   |-- errors.py                       # Доменные исключения
|   |-- models.py                       # Доменные модели и DTO
|   |-- product_config.py               # Загрузка и валидация каталога продуктов
|   |-- report_preset.py                # Загрузка presets и выбор продуктов
|   |-- line_detection.py               # Определение линий версий
|   |-- github_client.py                # Клиент GitHub API: пагинация, ретраи, rate limit
|   |-- translator.py                   # Потокобезопасный переводчик с кэшем
|   |-- report_service.py               # Сбор данных и формирование отчёта
|   |-- excel/                          # Пакет формирования Excel-отчёта
|   |   |-- __init__.py                 # Публичный интерфейс: export_excel
|   |   |-- report_style.py             # Загрузка стилей из report_style.yaml
|   |   |-- report_texts.py             # Загрузка текстов из report_texts.yaml
|   |   |-- styling.py                  # Стили openpyxl и оформление ячеек
|   |   |-- sheets.py                   # Построение листов отчёта
|   |   `-- workbook.py                 # Сборка и сохранение книги Excel
|   |-- pdf_exporter.py                 # Экспорт в PDF
|   |-- report_rules.py                 # Типизированная загрузка report_rules.yaml
|   `-- yaml_config.py                  # YamlNode и общие помощники загрузки YAML
|
|-- tests/
|   |-- test_cli.py                     # CLI: аргументы, presets, запуск отчёта
|   |-- test_config.py                  # Настройки из YAML, GITHUB_TOKEN и валидация Settings
|   |-- test_exporters.py               # Генерация Excel и PDF, содержимое отчётов
|   |-- test_github_client.py           # GitHub API: пагинация, ретраи, rate limit
|   |-- test_line_detection.py          # Определение линий версий по релизам/issues
|   |-- test_product_config.py          # Загрузка и валидация каталога продуктов
|   |-- test_report_config.py           # Загрузка YAML-правил, стилей и текстов
|   |-- test_report_preset.py           # Presets: выбор продуктов, групп и ошибки
|   |-- test_report_service.py          # Сборка отчёта, классификация, локализация
|   `-- test_translator.py              # Переводчик: кэш, повторы, троттлинг, ошибки
|
|-- typings/
|   |-- deep_translator/__init__.pyi     # Заглушки типов для mypy
|   `-- weasyprint/__init__.pyi
|
`-- .github/
    `-- workflows/
        `-- ci.yml                      # CI-пайплайн
```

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
