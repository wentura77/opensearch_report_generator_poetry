"""Иерархия доменных ошибок проекта."""


class ReportError(Exception):
    """Базовая ошибка приложения."""


class ConfigError(ReportError):
    """Ошибка конфигурации или валидации настроек."""


class GitHubApiError(ReportError):
    """Ошибка обращения к GitHub API."""


class TranslationError(ReportError):
    """Ошибка сервиса перевода."""
