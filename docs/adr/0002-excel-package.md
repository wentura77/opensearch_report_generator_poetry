# ADR 0002: Выделение Excel-экспорта в пакет `report_generator/excel/`

## Статус

Принято.

## Контекст

Экспорт Excel разрастался: в одном модуле смешивались загрузка стилей и текстов из YAML, адаптация стилей к openpyxl, построение листов и сохранение книги. Это затрудняло тестирование и нарушало разделение ответственности.

## Решение

Разделить экспорт на пакет `report_generator/excel/`:

- `report_style.py` — загрузка и валидация `config/report_style.yaml` в `ExcelStyle`;
- `report_texts.py` — загрузка и валидация `config/report_texts.yaml` в `ExcelTexts`;
- `styling.py` — адаптер `ExcelStyles` и функции применения стилей openpyxl;
- `sheets.py` — построение листов `Overview`, `Releases`, `<Prefix>-Open`/`<Prefix>-Closed`;
- `workbook.py` — сборка книги и публичные `build_workbook()`/`export_excel()`.

Внешний код импортирует публичный API из `report_generator.excel`; старые модули `excel_exporter.py`, `report_style.py`, `report_texts.py` удалены.

## Последствия

- Плюсы: каждый модуль решает одну задачу, стили/тексты/листы тестируются независимо, загрузчики YAML не зависят от openpyxl и доменных моделей.
- Минусы: больше файлов и необходимость поддерживать публичный ре-экспорт в `__init__.py`.
