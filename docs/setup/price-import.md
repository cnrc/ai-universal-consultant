# Импорт прайса из .xlsx

Поток: **загрузка → parsing → validation → preview → подтверждение → import**.
Внешние URL и whitelist в сценарии не участвуют.

## API (`pricing.write` / `pricing.read`)

| Метод | Путь | Что делает |
|---|---|---|
| POST | `/api/v1/prices/imports` | multipart, поле `file` (.xlsx). Возвращает preview. **Данные прайса не меняются.** |
| GET | `/api/v1/prices/imports/{import_id}` | Тот же preview / текущее состояние |
| POST | `/api/v1/prices/imports/{import_id}/confirm` | Ставит запись в очередь `imports` (202). Повтор возвращает ту же задачу |
| GET | `/api/v1/prices/import/{task_id}` | Статус задачи: `pending → processing → completed/failed` |

Админ-панель: вкладка «Импорт» на странице прайса — выбор файла, предпросмотр (новые / обновляемые / ошибки со строкой и колонкой), подтверждение и статус задачи.

Preview: `total_rows`, `new_rows`, `update_rows`, `error_rows`, `errors[]` (`row`, `column`, `code`, `message`),
`can_confirm`. Номер строки — как в Excel (1 = заголовок).

## Шаблон

Колонки: `type, sku, name, description, category, unit, duration_minutes, price, currency`.
Обязательны заголовки `type`, `name`, `price`; `sku` обязателен для `product`; `currency` по умолчанию `RUB`.
Бизнес-ключ: товар — `sku`, услуга — `name` (в пределах организации). Дубли ключа в файле — ошибка.
Пустая ячейка в необязательной колонке при обновлении **затирает** прежнее значение (файл — источник истины).

## Гарантии

- Только `.xlsx` (расширение, Content-Type, сигнатура zip, структура OOXML, лимиты размера/строк/распакованного объёма). `.xls` и `.xlsm` отклоняются.
- Файл с ошибками в строках подтвердить нельзя — частичный импорт не выполняется. Такой файл **не попадает в хранилище**: сохраняется только результат проверки (счётчики и ошибки), пользователь загружает исправленный файл заново.
- Запись — одна транзакция с `INSERT ... ON CONFLICT DO UPDATE` пачками (`PRICING_IMPORT_BULK_CHUNK_SIZE`); сбой откатывает всё.
- Upsert tenant-aware; повтор задачи идемпотентен по бизнес-ключу.
- Preview живёт `PRICING_IMPORT_PREVIEW_TTL_SECONDS` (по умолчанию 24 ч).

## Настройки

`PRICING_IMPORT_MAX_FILE_SIZE` (10 МБ), `PRICING_IMPORT_MAX_UNCOMPRESSED_SIZE`, `PRICING_IMPORT_MAX_ROWS` (50 000),
`PRICING_IMPORT_MAX_REPORTED_ERRORS`, `PRICING_IMPORT_BULK_CHUNK_SIZE`, `PRICING_IMPORT_PREVIEW_TTL_SECONDS`.
`PRICING_IMPORT_ALLOWED_HOSTS` удалена. Миграция `0025` добавляет `price_import` и уникальные индексы цен.
