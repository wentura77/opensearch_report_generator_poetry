# PDF и HTML

PDF-бюллетень формируется из HTML-шаблона через Jinja2 и WeasyPrint. Вся вёрстка и CSS находятся в `templates/report_template.html`, Python-код отвечает только за подготовку view-моделей и рендер.

## Модуль `pdf_exporter.py`

### View-модели

- `_LineView` — представление линии версий: номер линии, последняя версия с датой, релизы, матрица поддержки, открытые/закрытые записи, максимальная критичность и CSS-класс бейджа.
- `_ProductView` — представление продукта: ключ, заголовок, линии, нераспределённые записи, их максимальная критичность, сводные списки Open/Closed.

`_build_views(data)`:

- для каждой линии вычисляет максимальную критичность через `resolve_max_severity`;
- для нераспределённых записей продукта вычисляет отдельную максимальную критичность;
- сохраняет порядок продуктов и линий из `ReportData`.

### `render_report_html`

```python
def render_report_html(
    data: ReportData,
    settings: Settings,
    templates_dir: str | Path,
    generated_at: str | None = None,
) -> str:
```

- Создаёт Jinja2 `Environment` с `FileSystemLoader(templates_dir)` и `autoescape=select_autoescape(["html", "xml"])`.
- Загружает шаблон с именем `settings.template_name`.
- Вычисляет общую максимальную критичность по `data.all_items()`.
- Передаёт в шаблон:
  - `report_title`, `period`, `start_date` (YYYY-MM-DD), `end_date` (YYYY-MM-DD);
  - `products` (view-модели);
  - `max_severity`, `max_badge`;
  - `generated_at` — переданное значение или текущее UTC-время в формате `settings.generated_at_format`.

### `export_pdf`

```python
def export_pdf(
    html_path: str | Path,
    pdf_path: str | Path,
    data: ReportData,
    settings: Settings,
    templates_dir: str | Path,
) -> None:
```

1. Рендерит HTML через `render_report_html`.
2. Записывает его в `html_path` в UTF-8.
3. Генерирует PDF: `weasyprint.HTML(filename=str(html_path)).write_pdf(str(pdf_path))`.

Может выбросить `OSError` при ошибке записи.

## Шаблон `templates/report_template.html`

Один файл содержит и CSS, и HTML-разметку Jinja2.

### Страницы и печать

- `@page` — A4 portrait, поля `20mm 18mm`; в нижнем колонтитуле:
  - справа: `Страница N из M`;
  - слева: `report_title — period`.
- `@page landscape` — A4 landscape.
- Класс `.landscape-section { page: landscape; }` переключает секцию на альбомную ориентацию.
- `h2` начинается с новой страницы (`break-before: page`), кроме первого и заголовков внутри `.support-section`.
- Таблицы допускают разрыв между строками, но не внутри строки; заголовок таблицы повторяется на новых страницах (`thead { display: table-header-group; }`).

### Структура документа

1. **Header banner** — заголовок отчёта, подпись Self-Hosted/Upstream и период.
2. **Overview** — паспорт отчёта (период, продукты, общий уровень критичности, время генерации) и таблица продуктов/линий с количеством открытых/закрытых записей и максимальной критичностью, включая строку `Other`.
3. **Сводка по категориям** — альбомная секция с таблицей продуктов/линий и количеством записей.
4. **Выпущенные релизы** — карточки релизов по продуктам и линиям; если релизов нет — сообщение.
5. **Матрица поддержки** — альбомная секция `.landscape-section.support-section`: для каждой линии таблица версий, статусов и примечаний.
6. **Сводные таблицы Open/Closed** — макрос `issue_table` для каждого продукта: линия, ID, тип, риск, описание и ссылка.

### Стили и бейджи

- Шрифт: `DejaVu Sans`, fallback `Arial, sans-serif`.
- Палитра: тёмный `#0f172a`, акцент `#0284c7`, светлые границы `#cbd5e1`.
- Бейджи: `.badge-high`, `.badge-medium`, `.badge-low`, `.badge-info`, `.badge-ok`, `.badge-eol`.
- CSS-классы критичности и статусов приходят из `config/report_rules.yaml` (`severity.labels`, `badge_cls`).

### Безопасность шаблона

- Autoescape включён для `.html` и `.xml`, поэтому заголовки, описания и URL экранируются.
- URL перед попаданием в `ReportData` проходят `sanitize_url()` и допускаются только со схемами `http://`/`https://`.
- Не отключайте autoescape и не используйте `|safe` для данных из GitHub.

## Отличия от Excel-текстов

- Тексты и заголовки PDF в основном зашиты в HTML-шаблоне; бизнес-подписи (статусы, критичность, шаблоны уязвимостей) берутся из `config/report_rules.yaml`.
- Excel использует `config/report_texts.yaml` и `config/report_style.yaml`, потому что формируется императивно через openpyxl.
- При изменении подписей критичности в `report_rules.yaml` синхронно меняются бейджи PDF; для Excel цвета заливок и шрифтов задаются отдельно в `report_style.yaml`.

## Как менять PDF

- **Вёрстка, отступы, шрифты, цвета, разрывы страниц** — `templates/report_template.html`.
- **Поля отчёта и время генерации** — `config/settings.yaml` (`report.title`, `period`, `generated_at_format`).
- **Тексты статусов и критичности** — `config/report_rules.yaml`.
- **Другой шаблон** — положите файл в `templates/` и укажите `report.template_name` в `settings.yaml`.
- После изменений запускайте `poetry run pytest tests/test_exporters.py` — тесты проверяют экранирование, альбомные секции, наличие ключевых заголовков и генерацию непустого PDF.

## Системные требования

Для WeasyPrint в Linux нужны системные библиотеки и шрифты с кириллицей:

```bash
sudo apt-get install -y libpango-1.0-0 libpangocairo-1.0-0 fonts-dejavu
```

Эти же пакеты устанавливаются в CI.
