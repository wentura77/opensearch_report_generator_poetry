# Эксплуатация

## Окружение и зависимости

- Python 3.10+ и Poetry.
- Системные пакеты для WeasyPrint (Debian/Ubuntu):
  ```bash
  sudo apt-get update
  sudo apt-get install -y libpango-1.0-0 libpangocairo-1.0-0 fonts-dejavu
  ```
- Установка зависимостей:
  ```bash
  poetry install --without dev
  ```

## Настройка перед запуском

1. Создайте `.env` на основе `.env.example` и укажите `GITHUB_TOKEN` (рекомендуется: лимит GitHub API увеличивается с 60 до 5000 запросов/час).
2. Проверьте `config/settings.yaml`: период, `report.output_dir`, `report.projects_file`/`products_file`, параметры GitHub и переводчика.
3. Проверьте presets в `config/reports/`:
   ```bash
   poetry run python generate_report.py --list-reports
   ```
4. При необходимости отключите перевод (`translation.enabled: false`), если тексты не должны отправляться во внешний сервис.

## Запуск

```bash
# Preset по умолчанию (из report.preset или все продукты)
poetry run python generate_report.py

# Конкретный preset или несколько
poetry run python generate_report.py --report default
poetry run python generate_report.py --reports default etcd infrastructure

# Переопределение каталога и периода
poetry run python generate_report.py --report etcd \
  --output-dir output/etcd-2026-12 \
  --start-date 2026-12-01T00:00:00Z \
  --end-date 2026-12-31T23:59:59Z \
  --period-label "Декабрь 2026"
```

Результаты: `<output_dir>/<base>.xlsx`, `<output_dir>/<base>.html`, `<output_dir>/<base>.pdf`. Относительные пути разрешаются от корня проекта. Для каждого preset создаётся отдельный комплект файлов.

## Запуск по расписанию

Пример `crontab` (путь и пользователь адаптируйте под окружение):

```cron
# Общий отчёт раз в месяц (1-е число в 09:00)
0 9 1 * * cd /path/to/opensearch_report_generator_poetry && /root/.local/bin/poetry run python generate_report.py --report default >> cron.log 2>&1

# Инфраструктурный отчёт раз в неделю (понедельник 09:00)
0 9 * * 1 cd /path/to/opensearch_report_generator_poetry && /root/.local/bin/poetry run python generate_report.py --report infrastructure >> cron.log 2>&1
```

При автоматическом отчёте за предыдущий месяц включите в `config/settings.yaml`:

```yaml
period:
  auto_previous_month: true
```

Период тогда вычисляется по UTC как предыдущий календарный месяц, подпись — `"<Месяц> <Год>"`.

В systemd-юните задайте `WorkingDirectory` проекта, `Environment=GITHUB_TOKEN=...` через `EnvironmentFile` с правами `0600` (не храните токен в самом unit-файле).

## Лимиты GitHub API и ретраи

- `github.timeout` — таймаут HTTP-запроса; `github.retry_total`, `retry_backoff_factor`, `retry_statuses` — повторы urllib3 при временных сбоях.
- `github.per_page`/`max_pages` и `releases_per_page`/`releases_max_pages` ограничивают пагинацию.
- При ответе 403 с признаками rate limit клиент ждёт по `Retry-After` или `X-RateLimit-Reset`, но не дольше `github.rate_limit_max_wait`; при отсутствии заголовков используется значение по умолчанию.
- При остатке лимита ниже `github.rate_limit_warn_threshold` один раз пишется предупреждение с рекомендацией задать `GITHUB_TOKEN`.
- Ошибка по отдельному репозиторию (HTTP-ошибка, невалидный JSON, таймаут) логируется как предупреждение; данные этого репозитория считаются пустыми, отчёт по остальным продолжает строиться.
- Один и тот же репозиторий загружается один раз на запуск, даже если входит в несколько продуктов.

## Диагностика

| Симптом | Причина и действие |
|---|---|
| Код выхода `1`, `Ошибка: ...` | `ConfigError`, `GitHubApiError` или `TranslationError`; текст содержит путь к полю YAML или описание сбоя |
| Код выхода `2` | Некорректные аргументы CLI; проверьте `--help` и взаимоисключающие опции |
| `Не удалось получить релизы/advisories/issues ...` | Предупреждение по репозиторию; проверьте `owner/repo`, права токена и лимит API |
| Пустые разделы отчёта | Проверьте период, `used_versions`/линии, milestone и labels, а также предупреждения в логе |
| Нет PDF или ошибка WeasyPrint | Установите системные библиотеки Pango/Cairo и шрифты DejaVu |
| Тексты не переведены | Проверьте `translation.enabled`; при недоступности переводчика в логе будет предупреждение, отчёт использует оригиналы |
| Ссылка в отчёте пустая | URL не прошёл `sanitize_url()` (разрешены только `http://`/`https://`) |
| `ConfigError` про листы Excel | Проверьте длину и уникальность имён листов (`<prefix>-Open`/`<prefix>-Closed`, не длиннее 31 символа) |

Логи выводятся через стандартный `logging` на уровне `INFO` в `stdout`/`stderr`; перенаправляйте поток в файл при cron-запуске. Токен в логи не попадает.

## Ротация и хранение результатов

- Каталоги `output/` и `cron.log` стоит ротировать или очищать по политике хранения.
- Не коммитьте `output/`, `.env` и логи в репозиторий.
- Проверяйте права на каталог результатов: отчёты могут содержать сведения об уязвимостях и внутренних issues.
