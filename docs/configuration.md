# Конфигурация

Все настройки приложения хранятся в YAML-файлах каталога `config/`, в `products.d/` и `templates/`. Единственная переменная окружения, которую читает приложение, — `GITHUB_TOKEN` (из окружения или `.env`). Остальные переменные окружения игнорируются.

## Порядок применения настроек

1. `config/settings.yaml` — базовые значения.
2. Preset из `config/reports/<name>.yaml` может переопределить `title`, `output_dir` и `products_dir`.
3. Аргументы CLI имеют наивысший приоритет:
   - `--output-dir`;
   - `--start-date`, `--end-date`, `--period-label`.
4. `report.preset` в `settings.yaml` задаёт preset по умолчанию, если не передан `--report`/`--reports`.
5. `GITHUB_TOKEN` читается только из `os.environ`/`.env`; если токена нет, запросы к GitHub выполняются анонимно.

## `config/settings.yaml`

### Секция `period`

| Поле | Назначение | Ограничения |
|---|---|---|
| `auto_previous_month` | Если `true`, период вычисляется как предыдущий календарный месяц UTC, а `start_date`, `end_date`, `label` из YAML игнорируются | bool |
| `start_date` | Начало периода в ISO 8601 UTC | корректная дата, `start_dt <= end_dt` |
| `end_date` | Конец периода в ISO 8601 UTC | корректная дата; если микросекунды равны нулю, выставляется `999999` |
| `label` | Человекочитаемая подпись периода | непустая строка |

### Секция `report`

| Поле | Назначение | Ограничения |
|---|---|---|
| `title` | Заголовок отчёта для Excel и PDF | непустая строка |
| `preset` | Имя preset по умолчанию; пустая строка — без preset | имя файла в `reports_dir` |
| `products_file` | Каталог продуктов или отдельный YAML-файл продукта | непустой путь относительно корня проекта или абсолютный |
| `output_dir` | Каталог итоговых файлов | непустой путь; относительный разрешается от корня проекта |
| `max_issues_per_tab` | Лимит записей в сводных таблицах и по каждой линии | > 0 |
| `reports_dir` | Каталог presets | непустой путь |
| `templates_dir` | Каталог HTML-шаблонов PDF | непустой путь |
| `template_name` | Имя HTML-шаблона | непустая строка |
| `output_filename_template` | Шаблон базового имени файлов | обязан содержать `{timestamp}` |
| `timestamp_format` | Формат `strftime` для timestamp в имени файлов | непустая строка |
| `generated_at_format` | Формат `strftime` для времени генерации в PDF (UTC) | непустая строка |

Итоговые имена файлов: `<output_dir>/<output_filename_template с timestamp>.xlsx|.html|.pdf`.

### Секция `translation`

| Поле | Назначение | Ограничения |
|---|---|---|
| `enabled` | Включает автоперевод | bool |
| `request_delay` | Минимальная пауза между запросами перевода, сек | >= 0 |
| `workers` | Число потоков перевода | > 0 |
| `source_language` | Исходный язык | непустая строка |
| `target_language` | Целевой язык | непустая строка |
| `max_text_length` | Максимальная длина переводимого текста | > 0 |
| `cache_max_entries` | Максимум записей кэша; при переполнении кэш очищается | > 0 |
| `max_retries` | Количество попыток перевода | > 0 |
| `retry_backoff_base` | Основание экспоненциальной паузы | > 0 |
| `retry_backoff_max` | Максимальная пауза между попытками, сек | >= 0 |

### Секция `github`

| Поле | Назначение | Ограничения |
|---|---|---|
| `base_url` | Базовый URL GitHub API | непустая строка |
| `timeout` | Таймаут HTTP-запроса, сек | > 0 |
| `max_workers` | Число потоков загрузки репозиториев | > 0 |
| `per_page` | Размер страницы обычных списочных запросов | > 0 |
| `max_pages` | Максимум страниц обычных списочных запросов | > 0 |
| `releases_per_page` | Размер страницы релизов | > 0 |
| `releases_max_pages` | Максимум страниц релизов | > 0 |
| `rate_limit_max_wait` | Максимальная пауза при rate limit, сек | > 0 |
| `rate_limit_warn_threshold` | Порог остатка лимита для предупреждения | >= 0 |
| `retry_total` | Количество повторов urllib3 | >= 0 |
| `retry_backoff_factor` | Множитель backoff urllib3 | >= 0 |
| `retry_statuses` | HTTP-статусы для повтора | непустой список целых |

## `config/report_rules.yaml`

Бизнес-правила и текстовые шаблоны, общие для сбора данных, Excel и PDF.

### `support`

| Поле | Назначение |
|---|---|
| `supported_status` | Текст статуса поддерживаемой ветки |
| `eol_status` | Текст статуса неподдерживаемой ветки |
| `no_data_status` | Текст статуса при отсутствии данных о последнем релизе |
| `default_support_note` | Примечание по умолчанию для линии |
| `missing_latest_note` | Шаблон без данных; поддерживает `{series}` |
| `supported_note` | Шаблон поддерживаемой ветки; поддерживает `{series}`, `{latest}` |
| `eol_note` | Шаблон устаревшей ветки; поддерживает `{latest}` |

### `releases`

| Поле | Назначение | Ограничения |
|---|---|---|
| `max_notes` | Максимум пунктов changelog в релизе | > 0 |
| `fallback_note` | Текст, если changelog пуст | непустая строка |

### `issues`

| Поле | Назначение |
|---|---|
| `default_advisory_title` | Заголовок advisory без summary |
| `default_milestone` | Подпись milestone по умолчанию для issue |
| `default_type` | Тип issue по умолчанию |
| `security_type` | Тип записи безопасности |
| `enhancement_type` | Тип улучшения |
| `default_severity` | Критичность issue по умолчанию |
| `critical_severity`, `high_severity`, `low_severity` | Отображаемые значения критичности |
| `type_keywords.security` | Ключевые слова label для типа безопасности |
| `type_keywords.enhancement` | Ключевые слова label для улучшения |
| `severity_keywords.critical` | Ключевые слова label для критичной критичности |
| `severity_keywords.high` | Ключевые слова label для высокой критичности |
| `severity_keywords.low` | Ключевые слова label для низкой критичности |
| `no_vulnerabilities_note` | Описание при отсутствии vulnerabilities |
| `vulnerability_range_fallback` | Диапазон по умолчанию, если он не указан |
| `vulnerability_patched_template` | Шаблон с `{range}` и `{version}` |
| `vulnerability_pending_template` | Шаблон с `{range}` |

### `severity`

| Поле | Назначение |
|---|---|
| `no_data_label`, `no_data_badge` | Подпись и CSS-класс при отсутствии записей |
| `default_key` | Ключ критичности по умолчанию; должен быть в `ranks` и `labels` |
| `ranks` | Числовые веса ключей критичности |
| `labels.<key>.text` | Отображаемый текст |
| `labels.<key>.badge` | CSS-класс бейджа в PDF |

`ranks` и `labels` должны быть непустыми.

## `config/report_style.yaml`

Оформление Excel. Корневая секция — `excel`.

| Поле | Назначение | Обязательные ключи |
|---|---|---|
| `font_family` | Семейство шрифтов | — |
| `border_style` | Стиль границ openpyxl (`thin` и т.п.) | — |
| `border_color` | Цвет границ, HEX без `#` | — |
| `fills` | Цвета заливок | `banner`, `header`, `high`, `medium`, `ok`, `eol` |
| `fonts` | Параметры шрифтов | `banner`, `header`, `subheader`, `body`, `link`, `high`, `medium`, `ok` |
| `fonts.<name>` | `size`, `bold`, `color`, `underline` | `underline` может быть `null` или строкой |
| `row_heights` | Высоты строк | `title`, `header` |
| `column_widths` | Ширины колонок по листам | `overview`, `releases`, `summary` |

## `config/report_texts.yaml`

Тексты и имена листов Excel. Корневая секция — `excel`.

| Поле | Назначение |
|---|---|
| `sheets.overview` | Имя листа сводки |
| `sheets.releases` | Имя листа релизов |
| `sheets.open_suffix` | Суффикс листа открытых записей |
| `sheets.closed_suffix` | Суффикс листа закрытых записей |
| `banner_suffix` | Суффикс верхнего баннера `Overview` |
| `line_suffix` | Суффикс подписи линии (по умолчанию `.x`) |
| `other_line` | Подпись записей без линии (`Other`) |
| `empty_value` | Значение пустой ячейки (`—`) |
| `overview.title` | Заголовок раздела сводки |
| `overview.headers` | Заголовки таблицы сводки (6 колонок) |
| `overview.period_label` | Подпись строки периода |
| `support.title` | Заголовок раздела поддержки |
| `support.headers` | Заголовки таблицы поддержки (5 колонок) |
| `releases.headers` | Заголовки таблицы релизов (7 колонок) |
| `releases.empty_note` | Текст при отсутствии релизов |
| `summary.headers_before_date` | Заголовки колонок до даты |
| `summary.headers_after_date` | Заголовки колонок после даты |
| `summary.open_date_column` | Заголовок даты для открытых записей |
| `summary.closed_date_column` | Заголовок даты для закрытых записей |

Ширины колонок в `report_style.yaml` должны соответствовать количеству колонок соответствующих таблиц.

## `products.d/**/*.yaml`

Один YAML-файл описывает один продукт. Поддерживаются вложенные каталоги; файлы обходятся в лексикографическом порядке относительных путей. Скрытые файлы и файлы с расширением не `.yaml`/`.yml` игнорируются.

```yaml
key: etcd
title: ETCD
group: infrastructure       # необязательно
owner: platform-team        # необязательно
sheet_prefix: ETCD          # необязательно, по умолчанию title или key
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
```

### Поля продукта

| Поле | Обязательность | Правила |
|---|---|---|
| `key` | да | `^[a-z0-9][a-z0-9_-]*$`, уникален |
| `title` | да | непустая строка |
| `sheet_prefix` | нет | по умолчанию `title` или `key`; без символов `[ ] : * ? / \`; уникален без учёта регистра; имена листов `<prefix>-Open`/`<prefix>-Closed` не длиннее 31 символа и уникальны без учёта регистра |
| `release_repos` | да | непустой список `owner/repo`, без дублей |
| `tracking_repo` | да | формат `owner/repo`, входит в `release_repos` |
| `group` | нет | `^[a-z0-9][a-z0-9_-]*$` |
| `owner` | нет | непустая строка, если задано |
| `lines` | да | непустой объект линий |

### Поля линии

| Поле | Обязательность | Правила |
|---|---|---|
| ключ линии | да | `major` (`3`) или `major.minor` (`3.5`); линии не должны повторяться или пересекаться |
| `initial_latest` | да | версия вида `3.10.1`, относящаяся к линии |
| `used_versions` | да | непустой список версий, относящихся к линии |
| `support_note` | нет | по умолчанию `support.default_support_note` из `report_rules.yaml` |

Каталог продуктов задаётся `report.products_file`; допускается также путь к одному YAML-файлу продукта. Старый формат с обёрткой `products:` отклоняется.

## `config/reports/*.yaml`

Preset описывает выбор продуктов, заголовок и каталог результатов.

```yaml
title: "Отчёт по ETCD"       # необязательно
output_dir: output/etcd      # необязательно
products_dir: products.d     # необязательно, по умолчанию из settings.yaml
products:
  - etcd
groups:
  - infrastructure
```

| Поле | Назначение |
|---|---|
| `products` | Список ключей продуктов в нужном порядке |
| `groups` | Список групп продуктов |
| `title` | Заголовок отчёта |
| `output_dir` | Каталог результатов |
| `products_dir` | Каталог продуктов для этого preset |

Правила выбора:

- если `products` и `groups` не заданы — выбираются все продукты;
- продукты из `products` идут в порядке списка, затем продукты из `groups` в порядке каталога;
- дубли устраняются;
- неизвестные продукт или группа — `ConfigError`;
- имя preset должно соответствовать `^[a-z0-9][a-z0-9_-]*$`;
- presets загружаются из `config/reports/<name>.yaml` в алфавитном порядке.
