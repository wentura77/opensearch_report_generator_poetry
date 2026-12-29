import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from functools import lru_cache

import openpyxl
import requests
import weasyprint
from jinja2 import Environment, FileSystemLoader
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

import config

try:
    from deep_translator import GoogleTranslator

    HAS_TRANSLATOR = True
except ImportError:
    HAS_TRANSLATOR = False

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

HEADERS = {"Accept": "application/vnd.github+json"}
if config.GITHUB_TOKEN:
    HEADERS["Authorization"] = f"Bearer {config.GITHUB_TOKEN}"

MAX_WORKERS = 8
TRANSLATE_WORKERS = 4
TRANSLATE_MAX_RETRIES = 3

_SESSION_LOCAL = threading.local()
_RATE_LIMIT_WARNED = False
_TRANSLATION_WARNED = False
_TRANSLATOR_LOCAL = threading.local()
_TRANSLATE_LOCK = threading.Lock()
_LAST_TRANSLATE_TS = 0.0


def _get_session() -> requests.Session:
    session = getattr(_SESSION_LOCAL, "session", None)
    if session is None:
        session = requests.Session()
        session.headers.update(HEADERS)
        retry = Retry(
            total=3,
            backoff_factor=1,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=frozenset(["GET"]),
            respect_retry_after_header=True,
        )
        adapter = HTTPAdapter(max_retries=retry)
        session.mount("https://", adapter)
        session.mount("http://", adapter)
        _SESSION_LOCAL.session = session
    return session


def github_get(url: str, params: dict | None = None, timeout: int = 15) -> requests.Response:
    global _RATE_LIMIT_WARNED
    resp = _get_session().get(url, params=params, timeout=timeout)
    remaining = resp.headers.get("X-RateLimit-Remaining")
    if not _RATE_LIMIT_WARNED and remaining is not None and remaining.isdigit() and int(remaining) <= 1:
        _RATE_LIMIT_WARNED = True
        reset = resp.headers.get("X-RateLimit-Reset", "?")
        print(f"[WARN] Лимит GitHub API почти исчерпан (осталось {remaining}, reset={reset}). Задайте GITHUB_TOKEN.")
    return resp


def _get_translator():
    if not HAS_TRANSLATOR:
        return None
    translator = getattr(_TRANSLATOR_LOCAL, "translator", None)
    if translator is None:
        translator = GoogleTranslator(source="en", target="ru")
        _TRANSLATOR_LOCAL.translator = translator
    return translator


def _wait_translate_slot():
    global _LAST_TRANSLATE_TS
    delay = max(config.TRANSLATE_REQUEST_DELAY, 0.0)
    with _TRANSLATE_LOCK:
        now = time.monotonic()
        scheduled = max(now, _LAST_TRANSLATE_TS + delay)
        _LAST_TRANSLATE_TS = scheduled
        wait = scheduled - now
    if wait > 0:
        time.sleep(wait)


@lru_cache(maxsize=2048)
def _translate_cached(text: str) -> str:
    global _TRANSLATION_WARNED
    translator = _get_translator()
    if translator is None:
        return text
    last_exc = None
    for attempt in range(1, TRANSLATE_MAX_RETRIES + 1):
        _wait_translate_slot()
        try:
            return translator.translate(text[:4500]) or text
        except Exception as exc:  # noqa: BLE001 - библиотека перевода бросает разные типы ошибок
            last_exc = exc
            if attempt < TRANSLATE_MAX_RETRIES:
                time.sleep(min(2**attempt, 10))
    if not _TRANSLATION_WARNED:
        _TRANSLATION_WARNED = True
        print(f"[WARN] Автоперевод недоступен, используется оригинальный текст: {last_exc}")
    return text


def translate_text(text: str) -> str:
    if not config.ENABLE_AUTO_TRANSLATE or not HAS_TRANSLATOR or not text:
        return text
    return _translate_cached(text)


def translate_many(texts: list[str]) -> dict[str, str]:
    """Переводит уникальные тексты параллельно с общим троттлингом запросов."""
    if not config.ENABLE_AUTO_TRANSLATE or not HAS_TRANSLATOR:
        return {}
    unique = list(dict.fromkeys(text for text in texts if text))
    if not unique:
        return {}
    if len(unique) == 1:
        return {unique[0]: translate_text(unique[0])}
    workers = min(TRANSLATE_WORKERS, len(unique))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        translated = list(pool.map(translate_text, unique))
    return dict(zip(unique, translated))


def detect_type_and_severity(labels: list) -> tuple[str, str]:
    names = [lbl.get("name", "").lower() for lbl in labels]
    item_type = "Bug"
    if any("security" in n or "cve" in n or "vulnerability" in n for n in names):
        item_type = "Security / CVE"
    elif any("enhancement" in n or "feature" in n for n in names):
        item_type = "Enhancement"

    severity = "Medium"
    if any("critical" in n or "sevr:1" in n or "p0" in n for n in names):
        severity = "Critical"
    elif any("high" in n or "sevr:2" in n or "p1" in n for n in names):
        severity = "High"
    elif any("low" in n or "sevr:4" in n or "p3" in n for n in names):
        severity = "Low"
    return item_type, severity

def parse_version(version_str: str) -> tuple[int, ...]:
    """Преобразует строку версии ('3.10.1') в кортеж чисел ((3, 10, 1)) для корректного сравнения."""
    parts = []
    for part in version_str.split("."):
        digits = "".join(ch for ch in part if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def parse_github_dt(value: str):
    """Парсит ISO 8601 дату GitHub в timezone-aware UTC datetime."""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def in_period(value: str) -> bool:
    dt = parse_github_dt(value)
    return dt is not None and config.START_DT <= dt <= config.END_DT


def github_get_paginated(url: str, params: dict | None = None, per_page: int = 100, max_pages: int = 10) -> list:
    """Загружает все страницы ответа GitHub API (список) с ограничением max_pages."""
    results = []
    base_params = dict(params or {})
    for page in range(1, max_pages + 1):
        query = {**base_params, "per_page": per_page, "page": page}
        resp = github_get(url, params=query)
        if resp.status_code != 200:
            break
        data = resp.json()
        if not isinstance(data, list) or not data:
            break
        results.extend(data)
        if len(data) < per_page:
            break
    return results


def _fetch_repo_releases(repo: str) -> tuple[list, dict]:
    releases = []
    latest_major = {}
    url = f"https://api.github.com/repos/{repo}/releases"
    try:
        resp = github_get(url, params={"per_page": 15})
    except requests.RequestException as exc:
        print(f"[WARN] Не удалось получить релизы {repo}: {exc}")
        return releases, latest_major
    if resp.status_code != 200:
        print(f"[WARN] Не удалось получить релизы {repo}: HTTP {resp.status_code}")
        return releases, latest_major

    for rel in resp.json():
        if rel.get("prerelease") or rel.get("draft"):
            continue
        pub_date = rel.get("published_at", "")
        tag = rel.get("tag_name", "").lstrip("v")

        major = tag.split(".")[0] if "." in tag else ""
        if repo == config.VERSION_TRACKING_REPO and major in config.INITIAL_BRANCH_VERSIONS:
            current = latest_major.get(major)
            if current is None or parse_version(tag) > parse_version(current):
                latest_major[major] = tag

        if in_period(pub_date):
            raw_lines = [
                line.strip("-* ").strip()
                for line in (rel.get("body") or "").splitlines()
                if line.strip().startswith(("-", "*"))
            ][:6]
            releases.append({
                "repo": repo.split("/")[1],
                "version": tag,
                "date": pub_date[:10],
                "url": rel.get("html_url", ""),
                "notes": raw_lines,
            })
    return releases, latest_major


def fetch_github_releases():
    releases = []
    latest_by_branch = dict(config.INITIAL_BRANCH_VERSIONS)
    repos = config.RELEASE_REPOS
    if not repos:
        return releases, latest_by_branch

    with ThreadPoolExecutor(max_workers=min(MAX_WORKERS, len(repos))) as pool:
        results = list(pool.map(_fetch_repo_releases, repos))

    for repo, (repo_releases, latest_major) in zip(repos, results):
        releases.extend(repo_releases)
        if repo == config.VERSION_TRACKING_REPO:
            for major, tag in latest_major.items():
                if major in latest_by_branch and parse_version(tag) > parse_version(latest_by_branch[major]):
                    latest_by_branch[major] = tag
    return releases, latest_by_branch


def _fetch_repo_advisories(repo: str) -> tuple[list, list]:
    open_items = []
    closed_items = []
    seen_urls = set()
    adv_url = f"https://api.github.com/repos/{repo}/security-advisories"
    try:
        advisories = github_get_paginated(adv_url)
    except requests.RequestException as exc:
        print(f"[WARN] Не удалось получить advisories {repo}: {exc}")
        return open_items, closed_items

    for adv in advisories:
        pub_date = adv.get("published_at", "")
        if not in_period(pub_date):
            continue
        html_url = adv.get("html_url", "")
        if html_url in seen_urls:
            continue
        seen_urls.add(html_url)

        vulns = adv.get("vulnerabilities") or [{}]
        patched = vulns[0].get("first_patched_version")
        cve_id = adv.get("cve_id") or adv.get("ghsa_id")
        vuln_range = vulns[0].get("vulnerable_version_range", "см. бюллетень")
        item = {
            "id": cve_id,
            "component": repo.split("/")[1],
            "type": "Security / CVE",
            "severity": (adv.get("severity") or "medium").capitalize(),
            "date": pub_date[:10],
            "versions": f"{vuln_range}" + (f" (фикс: {patched})" if patched else " (патч ожидается)"),
            "title": adv.get("summary") or "Бюллетень безопасности OpenSearch",
            "url": html_url,
        }
        if patched:
            closed_items.append(item)
        else:
            open_items.append(item)
    return open_items, closed_items


def _fetch_repo_issues(repo: str, state: str) -> list:
    items = []
    url = f"https://api.github.com/repos/{repo}/issues"
    params = {
        "state": state,
        "since": config.START_DATE,
        "sort": "updated",
        "direction": "desc",
    }
    try:
        issues = github_get_paginated(url, params=params)
    except requests.RequestException as exc:
        print(f"[WARN] Не удалось получить issues {repo} ({state}): {exc}")
        return items

    for issue in issues:
        if "pull_request" in issue:
            continue
        target_date = issue.get("created_at", "") if state == "open" else (issue.get("closed_at") or "")
        if not in_period(target_date):
            continue

        item_type, severity = detect_type_and_severity(issue.get("labels", []))
        milestone = (issue.get("milestone") or {}).get("title") or "В работе / Без вехи"
        items.append({
            "id": f"#{issue['number']}",
            "component": repo.split("/")[1],
            "type": item_type,
            "severity": severity,
            "date": target_date[:10],
            "versions": milestone,
            "title": issue.get("title", ""),
            "url": issue.get("html_url", ""),
        })
    return items


def _finalize_items(items: list) -> list:
    seen_urls = set()
    unique = []
    for item in items:
        if item["url"] in seen_urls:
            continue
        seen_urls.add(item["url"])
        unique.append(item)
    unique.sort(key=lambda item: item["date"], reverse=True)
    return unique[:config.MAX_ISSUES_PER_TAB]


def fetch_all_issues(core_repos: list, dash_repos: list):
    """Параллельно собирает advisories и issues, возвращает 4 готовых списка для вкладок."""
    repo_is_dash = {repo: False for repo in core_repos}
    for repo in dash_repos:
        repo_is_dash[repo] = True
    repos = list(repo_is_dash)
    groups = {False: ([], []), True: ([], [])}
    if not repos:
        return [], [], [], []

    with ThreadPoolExecutor(max_workers=min(MAX_WORKERS, len(repos) * 3)) as pool:
        adv_futures = {repo: pool.submit(_fetch_repo_advisories, repo) for repo in repos}
        open_futures = {repo: pool.submit(_fetch_repo_issues, repo, "open") for repo in repos}
        closed_futures = {repo: pool.submit(_fetch_repo_issues, repo, "closed") for repo in repos}

        for repo in repos:
            adv_open, adv_closed = adv_futures[repo].result()
            open_bucket, closed_bucket = groups[repo_is_dash[repo]]
            open_bucket.extend(adv_open)
            open_bucket.extend(open_futures[repo].result())
            closed_bucket.extend(adv_closed)
            closed_bucket.extend(closed_futures[repo].result())

    core_open, core_closed = groups[False]
    dash_open, dash_closed = groups[True]
    return (
        _finalize_items(core_open),
        _finalize_items(core_closed),
        _finalize_items(dash_open),
        _finalize_items(dash_closed),
    )


def localize_report(releases: list, *item_lists: list):
    """Переводит только итоговые записи отчёта (после отбора и обрезки)."""
    texts = []
    for rel in releases:
        if rel["notes"]:
            texts.extend(rel["notes"])
    for items in item_lists:
        texts.extend(item["title"] for item in items)
    mapping = translate_many(texts)

    for rel in releases:
        if rel["notes"]:
            rel["notes"] = [mapping.get(note, note) for note in rel["notes"]]
        else:
            rel["notes"] = ["Плановый выпуск исправлений и обновлений безопасности."]
    for items in item_lists:
        for item in items:
            item["title"] = mapping.get(item["title"], item["title"])


def build_support_matrix(versions, latest_by_branch):
    matrix = []
    for v in versions:
        major = v.split(".")[0]
        latest = latest_by_branch.get(major, "")
        latest_minor = ".".join(latest.split(".")[:2]) if latest else ""

        if not latest:
            status = "Нет данных"
            badge_cls = "badge-eol"
            note = f"Не удалось определить актуальный релиз серии {major}.x."
        elif v == latest_minor:
            status = "На поддержке"
            badge_cls = "badge-ok"
            note = (
                f"Актуальная минорная ветка серии {major}.x (текущий релиз — {latest}). "
                + ("Поддержка продлится до выхода OpenSearch 4.0." if major == "2" else "Получает все актуальные патчи.")
            )
        else:
            status = "Не поддерживается"
            badge_cls = "badge-eol"
            note = f"Устаревший минорный релиз. В Upstream бэкпорты не выпускаются; требуется обновление до {latest}."

        matrix.append({
            "version": v,
            "status": status,
            "badge_cls": badge_cls,
            "note": note,
        })
    return matrix


def export_excel_5_tabs(
    xlsx_path,
    releases,
    os_open,
    os_closed,
    dash_open,
    dash_closed,
    support_matrix,
):
    wb = openpyxl.Workbook()

    thin = Side(style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    fill_banner = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    fill_hdr = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    fill_high = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")
    fill_med = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")
    fill_ok = PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid")
    fill_eol = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")

    font_banner = Font(name="Calibri", size=13, bold=True, color="FFFFFF")
    font_hdr = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    font_subhdr = Font(name="Calibri", size=11, bold=True, color="0F172A")
    font_body = Font(name="Calibri", size=10, color="1E293B")
    font_link = Font(name="Calibri", size=10, color="0284C7", underline="single")
    font_high = Font(name="Calibri", size=10, bold=True, color="B91C1C")
    font_med = Font(name="Calibri", size=10, bold=True, color="B45309")
    font_ok = Font(name="Calibri", size=10, bold=True, color="15803D")

    ws_ov = wb.active
    ws_ov.title = "Overview"
    ws_ov.views.sheetView[0].showGridLines = True

    ws_ov.merge_cells("A1:E1")
    ws_ov["A1"] = f"Обзор исправлений и выявленных багов OpenSearch — {config.REPORT_PERIOD_LABEL} (Self-Hosted / Upstream)"
    ws_ov["A1"].font = font_banner
    ws_ov["A1"].fill = fill_banner
    ws_ov["A1"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws_ov.row_dimensions[1].height = 30

    ws_ov["A3"] = "1. Сводка за отчетный период"
    ws_ov["A3"].font = font_subhdr

    metrics_headers = ["Показатель", "Значение", "Детализация / Источник"]
    ws_ov.append(metrics_headers)
    for col_idx in range(1, 4):
        cell = ws_ov.cell(row=4, column=col_idx)
        cell.font = font_hdr
        cell.fill = fill_hdr
        cell.border = border

    metrics_rows = [
        ["Отчетный период", f"{config.START_DATE[:10]} — {config.END_DATE[:10]}", config.REPORT_PERIOD_LABEL],
        ["Инфраструктура", "Self-Hosted (Upstream)", "Облачные сервисы (AWS) исключены из отчета"],
        ["OpenSearch-Open", len(os_open), "Открытые баги и уязвимости ядра и плагинов за период"],
        ["OpenSearch-Closed", len(os_closed), "Закрытые баги и CVE ядра и плагинов за период"],
        ["OpenSearchDashboard-Open", len(dash_open), "Открытые дефекты и уязвимости зависимостей Dashboards"],
        ["OpenSearchDashboard-Closed", len(dash_closed), "Закрытые дефекты и обновленные зависимости Dashboards"],
    ]
    for r in metrics_rows:
        ws_ov.append(r)
        for c in range(1, 4):
            cell = ws_ov.cell(row=ws_ov.max_row, column=c)
            cell.font = font_body
            cell.border = border
            cell.alignment = Alignment(wrap_text=True, vertical="top")

    start_rel_row = ws_ov.max_row + 2
    ws_ov.cell(row=start_rel_row, column=1, value="2. Выпущенные релизы в отчетном периоде").font = font_subhdr
    rel_headers = ["Компонент", "Версия", "Дата выхода", "Ключевые изменения", "Ссылка на релиз"]
    ws_ov.append(rel_headers)
    hdr_row_idx = ws_ov.max_row
    for c in range(1, 6):
        cell = ws_ov.cell(row=hdr_row_idx, column=c)
        cell.font = font_hdr
        cell.fill = fill_hdr
        cell.border = border

    if releases:
        for rel in releases:
            ws_ov.append([
                rel["repo"],
                rel["version"],
                rel["date"],
                "; ".join(rel["notes"]),
                rel["url"],
            ])
            curr_r = ws_ov.max_row
            for c in range(1, 6):
                cell = ws_ov.cell(row=curr_r, column=c)
                cell.border = border
                cell.alignment = Alignment(wrap_text=True, vertical="top")
                if c == 5 and rel["url"]:
                    cell.hyperlink = rel["url"]
                    cell.font = font_link
                else:
                    cell.font = font_body
    else:
        ws_ov.append(["—", "—", "—", "В данном периоде новых релизов не выходило", "—"])

    start_sup_row = ws_ov.max_row + 2
    ws_ov.cell(row=start_sup_row, column=1, value="3. Статус поддержки релизов (Upstream Maintenance Policy)").font = font_subhdr
    sup_headers = ["Версия", "Статус поддержки", "Примечание и целевой путь обновления"]
    ws_ov.append(sup_headers)
    sup_hdr_idx = ws_ov.max_row
    for c in range(1, 4):
        cell = ws_ov.cell(row=sup_hdr_idx, column=c)
        cell.font = font_hdr
        cell.fill = fill_hdr
        cell.border = border

    for m in support_matrix:
        ws_ov.append([m["version"], m["status"], m["note"]])
        curr_r = ws_ov.max_row
        for c in range(1, 4):
            cell = ws_ov.cell(row=curr_r, column=c)
            cell.border = border
            cell.alignment = Alignment(wrap_text=True, vertical="top")
            if c == 2:
                if m["status"] == "На поддержке":
                    cell.fill = fill_ok
                    cell.font = font_ok
                else:
                    cell.fill = fill_eol
                    cell.font = font_body
            else:
                cell.font = font_body

    ov_widths = [28, 22, 24, 55, 42]
    for idx, w in enumerate(ov_widths, start=1):
        ws_ov.column_dimensions[get_column_letter(idx)].width = w

    def populate_issue_tab(sheet_title: str, rows_data: list, date_col_name: str):
        ws = wb.create_sheet(sheet_title)
        ws.views.sheetView[0].showGridLines = True
        ws.freeze_panes = "A2"

        headers = [
            "ID / CVE",
            "Компонент",
            "Тип",
            "Критичность",
            date_col_name,
            "Затронутые / Целевые версии",
            "Описание проблемы / исправления",
            "Ссылка на источник",
        ]
        ws.append(headers)
        for c in range(1, len(headers) + 1):
            cell = ws.cell(row=1, column=c)
            cell.font = font_hdr
            cell.fill = fill_hdr
            cell.border = border
            cell.alignment = Alignment(horizontal="left", vertical="center")
        ws.row_dimensions[1].height = 24

        for item in rows_data:
            ws.append([
                item["id"],
                item["component"],
                item["type"],
                item["severity"],
                item["date"],
                item["versions"],
                item["title"],
                item["url"],
            ])
            r_idx = ws.max_row
            for c in range(1, len(headers) + 1):
                cell = ws.cell(row=r_idx, column=c)
                cell.border = border
                cell.alignment = Alignment(wrap_text=True, vertical="top")

                if c == 4:
                    sev_low = item["severity"].lower()
                    if "high" in sev_low or "critical" in sev_low:
                        cell.fill = fill_high
                        cell.font = font_high
                    elif "medium" in sev_low:
                        cell.fill = fill_med
                        cell.font = font_med
                    else:
                        cell.font = font_body
                elif c == 8 and item["url"]:
                    cell.hyperlink = item["url"]
                    cell.font = font_link
                else:
                    cell.font = font_body

        if ws.max_row > 1:
            ws.auto_filter.ref = f"A1:H{ws.max_row}"

        col_widths = [18, 22, 16, 15, 16, 26, 58, 42]
        for idx, w in enumerate(col_widths, start=1):
            ws.column_dimensions[get_column_letter(idx)].width = w

    populate_issue_tab("OpenSearch-Open", os_open, "Дата создания")
    populate_issue_tab("OpenSearch-Closed", os_closed, "Дата закрытия")
    populate_issue_tab("OpenSearchDashboard-Open", dash_open, "Дата создания")
    populate_issue_tab("OpenSearchDashboard-Closed", dash_closed, "Дата закрытия")

    wb.save(xlsx_path)


SEVERITY_RANK = {"low": 1, "medium": 2, "high": 3, "critical": 4}
SEVERITY_LABELS = {
    "critical": ("CRITICAL / КРИТИЧЕСКИЙ", "badge-high"),
    "high": ("HIGH / ВЫСОКИЙ", "badge-high"),
    "medium": ("MEDIUM / СРЕДНИЙ", "badge-medium"),
    "low": ("LOW / НИЗКИЙ", "badge-low"),
}


def resolve_max_severity(items: list) -> tuple[str, str]:
    """Возвращает подпись и CSS-класс максимальной критичности по всем записям отчёта."""
    if not items:
        return "НЕТ ДАННЫХ", "badge-eol"
    best = "low"
    for item in items:
        key = (item.get("severity") or "medium").lower()
        if SEVERITY_RANK.get(key, 2) > SEVERITY_RANK[best]:
            best = key
    return SEVERITY_LABELS[best]


def validate_config():
    errors = []
    if not config.RELEASE_REPOS:
        errors.append("не задан RELEASE_REPOS")
    if not config.DASHBOARDS_REPOS:
        errors.append("не задан DASHBOARDS_REPOS")
    if not config.VERSION_TRACKING_REPO:
        errors.append("не задан VERSION_TRACKING_REPO")
    elif config.RELEASE_REPOS and config.VERSION_TRACKING_REPO not in config.RELEASE_REPOS:
        errors.append("VERSION_TRACKING_REPO должен входить в RELEASE_REPOS")
    missing_dashboards = [r for r in config.DASHBOARDS_REPOS if r not in config.RELEASE_REPOS]
    if missing_dashboards:
        errors.append(
            "DASHBOARDS_REPOS должен быть подмножеством RELEASE_REPOS: "
            + ", ".join(missing_dashboards)
        )
    if errors:
        raise SystemExit(
            "Ошибка конфигурации: " + "; ".join(errors) + ". Проверьте .env (пример — .env.example)."
        )


def resolve_output_dir() -> str:
    output_dir = config.OUTPUT_DIR
    if not os.path.isabs(output_dir):
        output_dir = os.path.join(BASE_DIR, output_dir)
    return output_dir


def main():
    validate_config()
    output_dir = resolve_output_dir()
    os.makedirs(output_dir, exist_ok=True)
    print(f"Период отчета: {config.REPORT_PERIOD_LABEL} ({config.START_DATE[:10]} — {config.END_DATE[:10]})")

    print("1. Сбор релизов из GitHub API...")
    releases, latest_by_branch = fetch_github_releases()

    print("2. Сбор issues и advisories из GitHub API...")
    core_repos = [repo for repo in config.RELEASE_REPOS if repo not in config.DASHBOARDS_REPOS]
    os_open, os_closed, dash_open, dash_closed = fetch_all_issues(core_repos, config.DASHBOARDS_REPOS)

    print("3. Автоперевод итоговых записей...")
    localize_report(releases, os_open, os_closed, dash_open, dash_closed)

    support_matrix = build_support_matrix(config.IN_USE_VERSIONS, latest_by_branch)

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    xlsx_file = os.path.join(output_dir, f"OpenSearch_Report_{ts}.xlsx")
    html_file = os.path.join(output_dir, f"OpenSearch_Report_{ts}.html")
    pdf_file = os.path.join(output_dir, f"OpenSearch_Report_{ts}.pdf")

    print("4. Генерация 5-вкладочного Excel (.xlsx)...")
    export_excel_5_tabs(
        xlsx_file,
        releases,
        os_open,
        os_closed,
        dash_open,
        dash_closed,
        support_matrix,
    )

    print("5. Генерация PDF через Jinja2 + WeasyPrint...")
    all_items = os_open + os_closed + dash_open + dash_closed
    max_severity, max_badge = resolve_max_severity(all_items)

    env = Environment(loader=FileSystemLoader(os.path.join(BASE_DIR, "templates")))
    template = env.get_template("report_template.html")
    rendered_html = template.render(
        period=config.REPORT_PERIOD_LABEL,
        start_date=config.START_DATE[:10],
        end_date=config.END_DATE[:10],
        releases=releases,
        os_open=os_open,
        os_closed=os_closed,
        dash_open=dash_open,
        dash_closed=dash_closed,
        support_matrix=support_matrix,
        max_severity=max_severity,
        max_badge=max_badge,
        generated_at=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
    )

    with open(html_file, "w", encoding="utf-8") as f:
        f.write(rendered_html)

    weasyprint.HTML(html_file).write_pdf(pdf_file)

    print("Готово! Сформированы файлы:")
    print(f" - Excel (5 вкладок): {xlsx_file}")
    print(f" - PDF:               {pdf_file}")
    print(f" - HTML:              {html_file}")


if __name__ == "__main__":
    main()
