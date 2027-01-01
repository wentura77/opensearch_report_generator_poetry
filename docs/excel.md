# Excel

Экспорт Excel полностью вынесен в пакет `report_generator/excel/`.

## Структура пакета

```text
report_generator/excel/
|-- __init__.py       # публичный интерфейс: export_excel, build_workbook
|-- report_style.py   # загрузка config/report_style.yaml -> ExcelStyle
|-- report_texts.py   # загрузка config/report_texts.yaml -> ExcelTexts
|-- styling.py        # adapter ExcelStyle -> объекты openpyxl и применение стилей
|-- sheets.py         # построение листов Overview, Releases, Open/Closed
`-- workbook.py       # сборка книги и публичная функция export_excel
```

Внешний код импортирует публичный API из пакета:

```python
from report_generator.excel import export_excel
```

## Слои и ответственность

| Модуль | Ответственность | Не знает о |
|---|---|---|
| `report_style.py` | Типы `ExcelStyle`, `FontStyle`, парсинг YAML, кэш `get_report_style()` | openpyxl, листах, моделях отчёта |
| `report_texts.py` | Типы `ExcelTexts`, `SheetNames`, `OverviewTexts` и др., парсинг YAML, кэш `get_report_texts()` | openpyxl, листах, моделях отчёта |
| `styling.py` | `ExcelStyles` (границы, заливки, шрифты, высоты, ширины) и функции применения оформления к ячейкам/строкам | текстах и структуре отчёта |
| `sheets.py` | Построение конкретных листов из `ReportData` и текстов/правил | сохранении файла |
| `workbook.py` | Создание `Workbook`, вызов построителей листов, разрешение конфигурации по умолчанию, сохранение файла | деталях оформления ячеек |

## Публичные функции

### `export_excel`

```python
def export_excel(
    path: str | Path,
    data: ReportData,
    settings: Settings,
    *,
    style: ExcelStyle | None = None,
    texts: ExcelTexts | None = None,
    rules: ReportRules | None = None,
) -> None:
```

- Если `style`, `texts` или `rules` не переданы, используются закэшированные значения из YAML (`get_report_style()`, `get_report_texts()`, `get_report_rules()`).
- Создаёт книгу через `build_workbook()` и сохраняет по пути `path`.
- Может выбросить `OSError` при ошибке записи.

### `build_workbook`

```python
def build_workbook(
    data: ReportData,
    settings: Settings,
    *,
    style: ExcelStyle,
    texts: ExcelTexts,
    rules: ReportRules,
) -> openpyxl.Workbook:
```

Создаёт `Workbook`, применяет стили и строит листы. Возвращает объект книги без сохранения — удобно для тестов и переиспользования.

## Листы книги

### `Overview`

Строится функцией `build_overview_sheet()`:

1. Имя листа из `texts.sheets.overview`, включена сетка.
2. Строка 1: объединённый баннер `A1:<последняя колонка>1` с текстом
   `"{report_title} — {report_period_label} ({banner_suffix})"`.
3. Строка 3: заголовок раздела `texts.overview.title` со стилем подзаголовка.
4. Таблица сводки: заголовки из `texts.overview.headers`.
5. Для каждого продукта и каждой линии:
   - продукт;
   - линия с суффиксом `texts.line_suffix`;
   - последняя версия с датой (`LineReport.latest_version_label`);
   - количество открытых и закрытых записей;
   - максимальная критичность (`resolve_max_severity`).
6. Если у продукта есть нераспределённые записи, добавляется строка с `texts.other_line` и суммарными счётчиками.
7. Если есть продукты, добавляется строка периода: `texts.overview.period_label`, `start[:10] — end[:10]`, `report_period_label` и пустые значения в остальных колонках.
8. Через пустую строку добавляется раздел поддержки:
   - заголовок `texts.support.title`;
   - заголовки `texts.support.headers`;
   - строки по продуктам/линиям/версиям: продукт, линия, версия, статус, примечание.
   - колонка статуса (4-я) окрашивается в `fill_ok`/`font_ok` для `rules.support.supported_status` и в `fill_eol`/`font_body` для остальных.
9. Ширины колонок берутся из `style.column_widths["overview"]`.

### `Releases`

Строится функцией `build_releases_sheet()`:

- имя листа из `texts.sheets.releases`, включена сетка, закреплена строка заголовков;
- заголовки из `texts.releases.headers`;
- строки из `data.all_releases()`: продукт (по `product_key`), линия с суффиксом, репозиторий, версия, дата, changelog через `"; "`, ссылка;
- при отсутствии релизов добавляется строка из `texts.empty_value`, в предпоследней колонке — `texts.releases.empty_note`;
- для непустой ссылки ячейка получает hyperlink и стиль ссылки;
- автофильтр `A1:<последняя колонка><последняя строка>`, ширины из `style.column_widths["releases"]`.

### `<prefix>-Open` и `<prefix>-Closed`

Строятся функцией `build_summary_sheet()` для каждого продукта:

- имя листа: `sheet_prefix + texts.sheets.open_suffix` или `closed_suffix`;
- сетка включена, строка заголовков закреплена;
- заголовки: `summary.headers_before_date`, затем `open_date_column`/`closed_date_column`, затем `summary.headers_after_date`;
- строки из `product.summary_open` / `product.summary_closed`:
  - линия (`SummaryItem.line`), ID, компонент, тип, критичность, дата, версии, описание, ссылка;
- оформление ячейки критичности по значению (`high`/`critical` — красная заливка, `medium` — жёлтая);
- ссылка в последней колонке получает hyperlink и стиль ссылки;
- автофильтр и ширины из `style.column_widths["summary"]`.

## Стили и тексты

- Параметры оформления — `config/report_style.yaml`, структура описана в [конфигурации](configuration.md).
- Тексты и заголовки — `config/report_texts.yaml`.
- Соответствие «стиль из YAML → объект openpyxl» инкапсулировано в `ExcelStyles`:
  - `Side`, `Border`, `PatternFill`, `Font`;
  - готовые экземпляры шрифтов и заливок хранятся в атрибутах;
  - функции `apply_banner_cell_style`, `apply_header_row_style`, `apply_body_row_style`, `apply_support_row_style`, `apply_issue_row_style`, `apply_column_widths`.
- Магические значения колонок вынесены в константы модулей (например, `_SUPPORT_STATUS_COLUMN = 4`).

## Как изменить Excel-отчёт

- **Цвета, шрифты, ширины, высоты** — правка `config/report_style.yaml`.
- **Заголовки, имена листов, подписи** — правка `config/report_texts.yaml`.
- **Состав строк или новый лист** — изменение `report_generator/excel/sheets.py` и при необходимости `workbook.py`.
- **Новое правило критичности/статуса** — `config/report_rules.yaml` и `report_generator/report_rules.py`.

## Тестирование

Основные проверки Excel находятся в `tests/test_exporters.py`:

- `test_export_excel_creates_summary_sheets_and_rows` проверяет имена листов, значения, hyperlink, релизы, `Overview` и матрицу поддержки;
- `test_export_excel_handles_empty_releases` проверяет строку-заглушку и пустые сводные листы;
- тесты конфигурации стилей и текстов — в `tests/test_report_config.py`.
