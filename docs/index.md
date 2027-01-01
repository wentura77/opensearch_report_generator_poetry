# Документация проекта

Индекс документации генератора отчётов по продуктам.

| Документ | Назначение |
|---|---|
| [Архитектура](architecture.md) | Слои, модули, поток данных и жизненный цикл отчёта |
| [Конфигурация](configuration.md) | Справочник по всем YAML-файлам, полям и валидации |
| [CLI](cli.md) | Аргументы командной строки, presets и примеры запуска |
| [Бизнес-логика отчёта](report_logic.md) | Линии версий, issues, advisories, поддержка и локализация |
| [Excel](excel.md) | Устройство пакета `report_generator/excel/` и листов книги |
| [PDF и HTML](pdf_and_html.md) | Jinja2-шаблон, CSS, WeasyPrint и вёрстка PDF |
| [Модели данных](data_models.md) | DTO GitHub API, доменные модели и конфигурационные структуры |
| [Разработка](development.md) | Установка, проверки, правила изменений и расширение проекта |
| [Тестирование](testing.md) | Карта тестов, моки, негативные сценарии и покрытие |
| [Безопасность](security.md) | Секреты, экранирование данных и безопасная обработка входов |
| [Эксплуатация](operations.md) | Запуск по расписанию, лимиты GitHub API и диагностика |
| [ADR](adr/0001-yaml-configuration.md) | Архитектурные решения проекта |
| [Changelog](CHANGELOG.md) | История изменений |

ADR:

- [0001 — YAML-конфигурация](adr/0001-yaml-configuration.md)
- [0002 — Пакет Excel](adr/0002-excel-package.md)
- [0003 — HTML-шаблон PDF](adr/0003-html-template-pdf.md)

Основная точка входа для пользователя — [README репозитория](https://github.com/wentura77/opensearch_report_generator_poetry#readme).
