
# ХАКАТОН ЮКАССА

# Оплачено?

Сервис для автоматизации платёжных обращений и продлений на базе MCP ЮKassa.

## Архитектура

```
Веб-консоль → FastAPI → [Детектив | Safety | Продления] → MCP ЮKassa
```

Два модуля:
- Детектив — поиск платежа по тексту обращения
- Продления — автоматическое выставление счетов и напоминания

## Установка

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m app.main
```

## Запуск

Сервер: `http://localhost:8000`
API-документация: `http://localhost:8000/docs`

## Тесты

```bash
source .venv/bin/activate
python tests/test_safety.py
```

## Конфигурация

Параметры магазина в `config/mock.yaml`:
- `token` — токен MCP ЮKassa
- `catalog` — каталог тарифов
- `llm.credentials` — ключ GigaChat
- `mcp_mode` — `mock` или `production`

## MCP-инструменты

| Инструмент | Назначение |
|---|---|
| `get_payments_list` | Поиск платежей с фильтрами |
| `get_payment` | Детализация платежа |
| `create_invoice` | Создание счёта |
| `get_invoice` | Статус счёта |
| `create_refund` | Возврат (хакатон) |

## Роли

- **ИИ** (GigaChat): извлечение параметров из текста, формирование диагноза, выбор тона напоминаний
- **Safety-слой** (код): сверка сумм с тарифами, защита от дублей, лимиты напоминаний
- **Approval**: согласование критических действий оператором

## Подключение нового клиента

Сменить `config/mock.yaml` и перезапустить контейнер.
