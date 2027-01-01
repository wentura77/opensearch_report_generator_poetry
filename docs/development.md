# Разработка

## Требования

- Python `>=3.10,<4.0`;
- Poetry;
- системные библиотеки для WeasyPrint (Linux/Ubuntu):
  ```bash
  sudo apt-get install -y libpango-1.0-0 libpangocairo-1.0-0 fonts-dejavu
  ```

## Установка

```bash
poetry install --with dev
```

Для запуска без dev-зависимостей:

```bash
poetry install --without dev
```

## Обязательные проверки

Перед отправкой изменений должны проходить все команды:

```bash
poetry run ruff check .
poetry run mypy
poetry run interrogate .
poetry run pytest
```

| Проверка | Что контролирует | Порог |
|---|---|---|
| `ruff` | стиль и импорты, `line-length = 120`, target Python 3.10 | без ошибок |
| `mypy` | строгий режим `strict = true`, включая тесты | без ошибок |
| `interrogate` | docstring-покрытие | >= 90% (в проекте 100%) |
| `pytest` | тесты и покрытие `report_generator` + `config.py` | >= 80% (в проекте 95%) |

В CI (`.github/workflows/ci.yml`) те же проверки выполняются для Python 3.10–3.14.

## Правила изменений

- Внешние данные (YAML, JSON GitHub API, аргументы) преобразуются в типизированные DTO/dataclass на границе; не передавайте сырые словари вглубь логики.
- Все функции и классы имеют аннотации типов и Google-style docstrings.
- Бизнес-правила, тексты и стили не хардкодятся в Python-коде: используйте `config/report_rules.yaml`, `config/report_texts.yaml`, `config/report_style.yaml`.
- Переопределения настроек через переменные окружения не добавляются. Единственная читаемая переменная — `GITHUB_TOKEN`.
- Новые настройки добавляются в `config/settings.yaml`, затем в `config.Settings`, `load_settings()`, `validate_settings()` и тесты.
- Внешние зависимости внедряются через параметры конструктора или протоколы (`GitHubClientProtocol`, `TranslatorProtocol`, `TranslationBackend`), а не создаются внутри бизнес-логики.
- Для сетевых вызовов задавайте таймауты; ресурсы освобождайте контекстными менеджерами.

## Как расширять проект

### Добавить продукт

1. Создайте `products.d/<каталог>/<key>.yaml` по формату из [конфигурации](configuration.md).
2. Убедитесь, что `tracking_repo` входит в `release_repos`, а линии не пересекаются.
3. При необходимости добавьте продукт в существующий preset или создайте новый.

### Добавить preset

1. Создайте `config/reports/<name>.yaml`.
2. Укажите `products` и/или `groups`, при необходимости `title`, `output_dir`, `products_dir`.
3. Проверьте список: `poetry run python generate_report.py --list-reports`.

### Изменить правило или текст

- Бизнес-правила, статусы, шаблоны критичности — `config/report_rules.yaml`.
- Тексты и заголовки Excel — `config/report_texts.yaml`.
- Стили Excel — `config/report_style.yaml`.
- Вёрстка и тексты PDF — `templates/report_template.html`.
- Соответствующие dataclasses и загрузчики: `report_generator/report_rules.py`, `report_generator/excel/report_texts.py`, `report_generator/excel/report_style.py`.

### Добавить лист Excel

1. Реализуйте функцию построения листа в `report_generator/excel/sheets.py`, используя helpers из `report_generator/excel/styling.py`.
2. При необходимости добавьте тексты в `config/report_texts.yaml` и `excel/report_texts.py`, стили — в `config/report_style.yaml` и `excel/report_style.py`.
3. Вызовите функцию из `report_generator/excel/workbook.py`.
4. Добавьте проверку содержимого книги в `tests/test_exporters.py`.

### Добавить поле в отчёт

1. Обновите модель в `report_generator/models.py` или `config.py`.
2. Прочитайте значение из YAML в соответствующем загрузчике с валидацией.
3. Обновите сбор данных (`report_service.py`) и экспортёры (`excel/`, `pdf_exporter.py`).
4. Синхронизируйте шаблон PDF, тексты Excel и тесты.

### Добавить внешний клиент или переводчик

Реализуйте соответствующий протокол и передайте объект в `ReportService`/`Translator`. В тестах используйте заглушки без сетевых вызовов.
