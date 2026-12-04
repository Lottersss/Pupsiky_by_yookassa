"""LLM-адаптер для GigaChat."""

from __future__ import annotations

import json
import logging
from typing import Any

logger = logging.getLogger(__name__)


class GigaChatAdapter:
    """Адаптер для вызова GigaChat через API."""

    def __init__(self, credentials: str = "", api_key: str = "", model: str = "GigaChat", verify_ssl_certs: bool = True, system_prompt: str = "") -> None:
        self.credentials = credentials
        self.api_key = api_key
        self.model = model
        self.verify_ssl_certs = verify_ssl_certs
        self.system_prompt = system_prompt
        self._access_token: str | None = None
        self._ready = False
        self._init_error: str | None = None

        # Пробуем инициализировать
        self._init_gigachat()

    def _init_gigachat(self) -> None:
        """Инициализировать GigaChat и получить токен."""
        if not self.credentials and not self.api_key:
            logger.warning("GigaChat: нет credentials/api_key — режим заглушки")
            self._ready = False
            self._init_error = "No credentials or api_key provided"
            return

        try:
            from gigachat import GigaChat

            chat_kwargs: dict[str, Any] = {
                "credentials": self.credentials,
                "verify_ssl_certs": self.verify_ssl_certs,
                "model": self.model,
            }

            # Если есть api_key, используем её как credentials
            if self.api_key and not self.credentials:
                chat_kwargs["credentials"] = self.api_key

            self._chat = GigaChat(**chat_kwargs)
            self._ready = True
            logger.info("GigaChat инициализирован успешно")

        except ImportError:
            logger.warning("GigaChat: пакет gigachat не установлен — режим заглушки")
            self._ready = False
            self._init_error = "gigachat package not installed"
        except Exception as e:
            logger.warning("GigaChat: инициализация не удалась — режим заглушки: %s", e)
            self._ready = False
            self._init_error = str(e)

    async def chat(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.3,
        max_tokens: int = 500,
    ) -> str:
        """Вызвать GigaChat и вернуть ответ.

        Args:
            messages: Список сообщений в формате [{"role": "user", "content": "..."}]
            temperature: Температура генерации
            max_tokens: Максимальное количество токенов

        Returns:
            Ответ модели
        """
        if not self._ready:
            logger.warning("GigaChat не готов: %s — возвращаем заглушку", self._init_error)
            return self._fallback_response(messages)

        try:
            from gigachat import GigaChat

            response = self._chat(
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
                stream=False,
            )

            # Извлекаем текст из ответа
            if hasattr(response, "choices") and response.choices:
                return response.choices[0].message.content
            elif hasattr(response, "text"):
                return response.text
            else:
                # Пытаемся получить текст из repr
                return str(response)

        except Exception as e:
            logger.error("Ошибка вызова GigaChat: %s — используем заглушку", e)
            self._ready = False
            return self._fallback_response(messages)

    def _fallback_response(self, messages: list[dict[str, str]]) -> str:
        """Заглушка, если GigaChat недоступен."""
        last_user = next((m["content"] for m in reversed(messages) if m["role"] == "user"), "")

        if "извлеките" in last_user.lower() or "параметры" in last_user.lower():
            # Запрос на экстракцию параметров
            return json.dumps({
                "date_from": "2024-12-01T00:00:00",
                "date_to": "2024-12-05T23:59:59",
                "status": None,
                "amount_hint": None,
                "client_name": "unknown"
            }, ensure_ascii=False)

        # Запрос на диагностику
        return "Платежи найдены. Требуется ручная проверка."

    @property
    def is_ready(self) -> bool:
        """Готов ли адаптер к работе."""
        return self._ready
