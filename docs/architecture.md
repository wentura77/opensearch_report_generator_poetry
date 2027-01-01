# Архитектура

Проект — CLI-генератор многопродуктового отчёта по данным GitHub API. Он собирает релизы, issues и security advisories, классифицирует их по линиям версий и формирует Excel-книгу, HTML и PDF.

## Поток данных

```text
generate_report.py
        |
        v
report_generator/cli.py
        |
        +--> config.py --------------------> config/settings.yaml + GITHUB_TOKEN
        +--> report_preset.py -------------> config/reports/*.yaml
        +--> product_config.py -----------> products.d/**/*.yaml
        |
        v
report_generator/report_service.py
        |
        +--> github_client.py -----------> GitHub REST API
        +--> line_detection.py ----------> линии версий и advisory
        +--> report_rules.py ------------> config/report_rules.yaml
        +--> translator.py --------------> Google Translate (опционально)
        |
        v
ReportData (models.py)
        |
        +--> report_generator/excel/ ----> .xlsx
        |        |
        |        +-- report_style.yaml
        |        +-- report_texts.yaml
        |
        +--> pdf_exporter.py ------------> .html + .pdf
                 |
                 +-- templates/report_template.html
```

## Слои и ответственность

| Слой | Модули | Ответственность |
|---|---|---|
| Точка входа и CLI | `generate_report.py`, `report_generator/cli.py` | Разбор аргументов, порядок применения presets и overrides, запуск сбора и экспорта, централизованная обработка `ReportError` |
| Конфигурация | `config.py`, `yaml_config.py`, `product_config.py`, `report_preset.py`, `report_rules.py` | Чтение YAML, строгая типизация (`YamlNode`), валидация и преобразование в frozen dataclasses |
| Внешние интеграции | `github_client.py`, `translator.py` | HTTP-запросы к GitHub API с ретраями и rate limit, перевод текстов с кэшем и повторами |
| Доменная логика | `report_service.py`, `line_detection.py`, `models.py` | Сбор данных по продуктам, классификация релизов/issues/advisories, линии версий, матрица поддержки, сводные таблицы, локализация |
| Экспорт Excel | `report_generator/excel/` | Загрузка стилей и текстов, адаптация openpyxl-стилей, построение листов, сборка и сохранение книги |
| Экспорт PDF | `pdf_exporter.py` | Построение view-моделей, рендер Jinja2-шаблона, запись HTML и генерация PDF через WeasyPrint |
| Шаблоны и справочники | `templates/`, `config/` | HTML/CSS-вёрстка PDF и декларативные настройки/правила/тексты |

## Направление зависимостей

- Внешние слои (CLI, экспортёры) зависят от конфигурации и доменных моделей.
- Доменная логика не зависит от экспортёров: `ReportService` возвращает `ReportData`, а не HTML или Excel.
- Загрузчики YAML не содержат бизнес-логики и не обращаются к сети.
- Сетевые клиенты и переводчик внедряются в `ReportService` через протоколы `GitHubClientProtocol` и `TranslatorProtocol`, что позволяет тестировать сервис без сети.
- `report_generator/excel/` — самостоятельный пакет. Внешний код использует только `from report_generator.excel import export_excel` (и при необходимости `build_workbook`).

## Жизненный цикл запуска

1. `cli.main()` настраивает логирование и разбирает аргументы.
2. При `--list-reports` загружаются presets и выводится список без обращения к GitHub.
3. `load_settings()` читает `config/settings.yaml` и только `GITHUB_TOKEN` из окружения/`.env`.
4. Для каждого выбранного preset:
   - preset загружается из `config/reports/<name>.yaml`;
   - `apply_report_preset()` подставляет `products_dir`, `title` и `output_dir`;
   - CLI-переопределения `--output-dir` и параметров периода применяются поверх;
   - `validate_settings()` проверяет итоговые настройки;
   - `load_products()` читает и валидирует продукты из `products.d/**/*.yaml`;
   - `select_preset_products()` выбирает продукты по ключам/группам.
5. `cli.run()` создаёт `GitHubClient`, `Translator` и `ReportService`, вызывает `collect()`.
6. `ReportService`:
   - загружает данные каждого уникального репозитория один раз через `RepositoryDataProvider`;
   - строит отчёты продуктов и линии версий;
   - применяет бизнес-правила из `config/report_rules.yaml`;
   - локализует названия и changelog через переводчик.
7. `export_excel()` сохраняет `.xlsx`, `export_pdf()` сохраняет `.html` и `.pdf`.
8. Доменные ошибки (`ConfigError`, `GitHubApiError`, `TranslationError`) наследуются от `ReportError` и перехватываются в `cli.main()` с кодом выхода `1`.

## Особенности обработки ошибок

- Ошибки конфигурации собраны в одном исключении `ConfigError` с перечислением всех найденных проблем, где это возможно (настройки, продукты, presets, правила).
- Ошибки GitHub API по отдельному репозиторию перехватываются в `RepositoryDataProvider`: предупреждение пишется в лог, а данные этого репозитория считаются пустыми. Отчёт по остальным репозиториям и продуктам продолжает формироваться.
- Недоступность переводчика приводит к предупреждению в логе и использованию оригинальных текстов.
- Ошибки записи файлов (`OSError`) не подавляются и доходят до верхнего уровня.

## Точки расширения

- Новый продукт — YAML-файл в `products.d/` без изменения кода.
- Новый preset — YAML-файл в `config/reports/`.
- Изменение правил, текстов, заголовков и стилей Excel — правка соответствующих YAML-файлов.
- Новая вёрстка PDF — правка `templates/report_template.html` или подключение другого шаблона через `report.template_name`.
- Новый лист Excel — функция в `report_generator/excel/sheets.py` и вызов из `excel/workbook.py`.
- Новый источник данных — реализация протокола `GitHubClientProtocol` и использование через внедрение зависимостей.
