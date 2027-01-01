# CLI

Точка входа — `generate_report.py`, который вызывает `report_generator.cli.main()`.

```bash
poetry run python generate_report.py [OPTIONS]
```

## Аргументы

| Аргумент | Назначение |
|---|---|
| `--report NAME` | Запустить preset из `config/reports/<NAME>.yaml` |
| `--reports NAME [NAME ...]` | Последовательно запустить несколько presets; поддерживаются пробел и запятая |
| `--list-reports` | Вывести доступные presets и выйти без обращения к GitHub |
| `--output-dir PATH` | Переопределить каталог результатов |
| `--start-date ISO8601` | Переопределить начало периода (UTC) |
| `--end-date ISO8601` | Переопределить конец периода (UTC) |
| `--period-label TEXT` | Переопределить подпись периода |

`--report`, `--reports` и `--list-reports` взаимоисключающие.

### Примеры

```bash
# Общий отчёт по preset по умолчанию из config/reports/default.yaml
poetry run python generate_report.py --report default

# Все продукты каталога без preset
poetry run python generate_report.py --report default

# Отчёт по одному продукту
poetry run python generate_report.py --report etcd

# Список доступных отчётов
poetry run python generate_report.py --list-reports

# Несколько отчётов за один запуск
poetry run python generate_report.py --reports default etcd infrastructure
poetry run python generate_report.py --reports default,etcd,infrastructure

# Переопределения на лету
poetry run python generate_report.py \
  --report etcd \
  --output-dir output/etcd-2026-12 \
  --start-date 2026-12-01T00:00:00Z \
  --end-date 2026-12-31T23:59:59Z \
  --period-label "Декабрь 2026"
```

## Приоритеты и последовательность запуска

1. Из `config/settings.yaml` загружаются базовые настройки и `report.preset`.
2. Имя preset определяется так:
   - `--reports` — список из CLI;
   - `--report` — имя из CLI;
   - иначе `report.preset` из `settings.yaml`;
   - если ничего не задано — общий отчёт по всем продуктам.
3. Preset применяется к настройкам:
   - `products_dir` → `products_file`;
   - `title` → `report_title`;
   - `output_dir` → `output_dir`.
4. CLI-переопределения применяются поверх preset:
   - `--output-dir`;
   - `--start-date`, `--end-date`, `--period-label`.
5. Настройки валидируются, продукты загружаются и фильтруются по preset.
6. Для каждого preset создаётся отдельный комплект `.xlsx`, `.html`, `.pdf` в соответствующем `output_dir`.

При изменении дат без `--period-label` подпись периода автоматически становится `START[:10] — END[:10]`.

### Период из YAML

Если `period.auto_previous_month: true`, период вычисляется как предыдущий календарный месяц UTC и подпись формируется как `"<Месяц> <Год>"` (например, `Декабрь 2026`). Если `false`, используются `start_date`, `end_date`, `label`.

## Вывод и коды возврата

- Логи выводятся в `stderr`/`stdout` через стандартный `logging` с уровнем `INFO`.
- При успешном запуске в логе перечисляются созданные файлы Excel, PDF и HTML.
- `ConfigError`, `GitHubApiError`, `TranslationError` (все наследники `ReportError`) перехватываются в `main()`: пишется сообщение `Ошибка: ...`, процесс завершается с кодом `1`.
- Ошибки разбора аргументов `argparse` завершают процесс с ненулевым кодом (обычно `2`).
- Ошибки GitHub API по отдельным репозиториям не прерывают запуск: данные этого репозитория считаются пустыми, в лог пишется предупреждение.

## Формат выводимых файлов

Имена формируются из `report.output_filename_template` и `report.timestamp_format`:

```text
<output_dir>/Product_Report_<timestamp>.xlsx
<output_dir>/Product_Report_<timestamp>.html
<output_dir>/Product_Report_<timestamp>.pdf
```

Относительные пути `output_dir`, `templates_dir` и `products_file` разрешаются от корня проекта.
