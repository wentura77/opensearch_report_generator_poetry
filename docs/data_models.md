# Модели данных

Все модели — dataclass-ы из `report_generator/models.py` и конфигурационных модулей. Они типизированы и передаются между слоями вместо сырых словарей.

## DTO GitHub API

Сырые данные из ответов GitHub API; заполняются `github_client.py` и не зависят от конфигурации продукта.

| Класс | Поля | Назначение |
|---|---|---|
| `RawRelease` | `tag`, `published_at`, `html_url`, `body` | Релиз до фильтрации по периоду и линиям |
| `RawVulnerability` | `vulnerable_range`, `first_patched_version: str \| None` | Уязвимость внутри advisory |
| `RawAdvisory` | `published_at`, `html_url`, `cve_id`, `summary`, `severity`, `vulnerabilities: tuple[RawVulnerability, ...]` | Security advisory GitHub |
| `RawIssue` | `number`, `html_url`, `title`, `created_at`, `closed_at`, `milestone`, `labels: tuple[str, ...]`, `is_pull_request` | Issue или pull request GitHub |

Все DTO — `@dataclass(frozen=True, slots=True)`.

## Доменные модели отчёта

Создаются `report_service.py` и потребляются экспортёрами.

| Класс | Поля | Назначение |
|---|---|---|
| `Release` | `repo`, `version`, `date`, `url`, `notes: list[str]`, `product_key`, `line` | Релиз в отчёте; `repo` — имя без владельца, `date` — `YYYY-MM-DD` |
| `IssueItem` | `id`, `component`, `type`, `severity`, `date`, `versions`, `title`, `url`, `product_key`, `lines: tuple[str, ...]` | Открытая/закрытая запись (issue или advisory) |
| `SummaryItem` | `line`, `item: IssueItem` | Строка сводной таблицы с подписью линий (например, `3.5, 3.6` или `Other`) |
| `SupportStatus` | `version`, `status`, `badge_cls`, `note` | Строка матрицы поддержки версий |
| `LineReport` | `line`, `latest_version`, `latest_release_date`, `support_matrix`, `releases`, `open_items`, `closed_items` | Отчёт по одной линии версий продукта |
| `ProductReport` | `key`, `title`, `sheet_prefix`, `lines`, `unassigned_open`, `unassigned_closed`, `summary_open`, `summary_closed` | Отчёт по продукту |
| `ReportData` | `products: list[ProductReport]` | Полный набор данных для Excel и PDF |

### Свойства и методы

- `LineReport.latest_version_label` — `"<version> (<date>)"` или только версия.
- `LineReport.all_items()` — `open_items + closed_items`.
- `ProductReport.releases` — релизы всех линий.
- `ProductReport.all_items()` — записи всех линий плюс `unassigned_open`/`unassigned_closed`.
- `ReportData.all_items()` и `ReportData.all_releases()` — агрегаты по всем продуктам.

`Release`, `IssueItem`, `SummaryItem`, `SupportStatus`, `LineReport`, `ProductReport`, `ReportData` используют `@dataclass(slots=True)` (изменяемые в процессе сборки и локализации).

## Конфигурационные модели

### `config.Settings`

`@dataclass(frozen=True, slots=True)`; поля заполняются `load_settings()` и соответствуют секциям `config/settings.yaml`:

- период: `start_date`, `end_date`, `start_dt`, `end_dt`, `report_period_label`;
- отчёт: `report_title`, `report_preset`, `products_file`, `max_issues_per_tab`, `output_dir`, `reports_dir`, `templates_dir`, `template_name`, `output_filename_template`, `timestamp_format`, `generated_at_format`;
- GitHub: `github_token`, `max_workers`, `request_timeout`, `github_base_url`, `github_per_page`, `github_max_pages`, `github_releases_per_page`, `github_releases_max_pages`, `github_rate_limit_max_wait`, `github_rate_limit_warn_threshold`, `github_retry_total`, `github_retry_backoff_factor`, `github_retry_statuses`;
- перевод: `enable_auto_translate`, `translate_request_delay`, `translate_workers`, `translate_source_language`, `translate_target_language`, `translate_max_text_length`, `translate_cache_max_entries`, `translate_max_retries`, `translate_retry_backoff_base`, `translate_retry_backoff_max`.

### Продукты (`product_config.py`)

- `VersionLineConfig` — линия версий продукта: ключ/диапазон, `initial_latest`, `used_versions`, `support_note`.
- `ProductConfig` — продукт: `key`, `title`, `sheet_prefix`, `release_repos`, `tracking_repo`, `lines`, `group`, `owner`. frozen dataclass.

### Presets (`report_preset.py`)

- `ReportPreset` — `name`, `title`, `output_dir`, `products_dir`, `product_keys`, `groups`. frozen dataclass.

### Бизнес-правила (`report_rules.py`)

- `SupportRules`, `ReleaseRules`, `IssueRules`, `SeverityLabel`, `SeverityRules`, `ReportRules` — типизированное представление `config/report_rules.yaml`.
- `get_report_rules()` и загрузчики кэшируют результат через `lru_cache`.

### Excel (`report_generator/excel/`)

- `FontStyle`, `ExcelStyle` (`report_style.py`) — оформление из `config/report_style.yaml`.
- `SheetNames`, `OverviewTexts`, `SupportTexts`, `ReleaseTexts`, `SummaryTexts`, `ExcelTexts` (`report_texts.py`) — тексты из `config/report_texts.yaml`.
- `ExcelStyles` (`styling.py`) — адаптер `ExcelStyle` к объектам openpyxl.

## Поток моделей

```text
GitHub JSON
  -> RawRelease / RawAdvisory / RawIssue (github_client)
  -> ReportService + ProductConfig + ReportRules
  -> Release / IssueItem / SupportStatus / LineReport / ProductReport / ReportData
  -> Excel (openpyxl) и PDF (Jinja2 view-модели)
```

При изменении модели обновляйте все слои: загрузчик/валидатор, сборку в `report_service.py`, экспортёры и тесты.
