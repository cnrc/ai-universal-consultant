# Tenant Isolation

## 1. Классификация таблиц базы данных

### 1.1. Shared таблицы

Таблицы, не имеющие поля `customer_id`, так как они содержат глобальные данные или информацию о самих тенантах на верхнем уровне.

- **`customer_account`**: Корневая запись организации, является источником `customer_id` для всех остальных сущностей.

### 1.2. Tenant-Aware таблицы

Каждая запись в этих таблицах должна содержать колонку `customer_id` с Foreign Key на `customer_account.id`.

- **Управление:** `user`, `user_invite`, `api_key`, `api_key_domain`.
- **ИИ и конфигурации:** `agent`, `llm_provider_config`, `prompt_template`.
- **База знаний:** `knowledge_document`, `knowledge_chunk`.
- **Коммерция:** `product`, `service`, `price_item`.
- **CRM и чаты:** `lead`, `dialog`, `dialog_message`, `preliminary_order`, `order_item`, `escalation_event`.
- **Служебные:** `notification_target`, `notification_log`, `analytics_snapshot`, `audit_log`.

## 2. Правила связей

- агент одного заказчика не должен ссылаться на `prompt_template` другого заказчика;
- агент одного заказчика не должен ссылаться на `llm_provider_config` другого заказчика;
- API-ключ (`api_key`) одного заказчика не должен ссылаться на агента другого заказчика;
- разрешенный домен (`api_key_domain`) одного заказчика не должен ссылаться на API-ключ другого заказчика;
- документ одного заказчика не должен быть связан с `knowledge_chunk` другого заказчика;
- позиция прайс-листа (`price_item`) одного заказчика не должна ссылаться на товар (`product`) или услугу (`service`) другого заказчика;
- сообщение (`dialog_message`) одного заказчика не должно привязываться к диалогу другого заказчика;
- пункт заказа (`order_item`) одного заказчика не должен ссылаться на предварительный заказ или товар другого заказчика;
- диалог, лид или заказ одного заказчика не должны ссылаться на сущности другого заказчика;
- приглашение (`user_invite`) одного заказчика не должно ссылаться на пользователя другого заказчика (составной FK `(customer_id, user_id)`);
- запись аудита (`audit_log`) одного заказчика не должна ссылаться на пользователя (`user`) или сущность другого заказчика.

### 2.1. Единственное намеренное исключение: роль `admin`

Роль `admin` в `user.role` — не организационная, а платформенная: `require_admin` и `get_effective_customer_id` (`app/api/dependencies.py`) проверяют `role == "admin"` глобально, без учёта `customer_id`, и именно это даёт такому пользователю переключаться на любую организацию через заголовок `X-Tenant-ID`. Это осознанное исключение из tenant isolation, а не её нарушение — но из него прямо следует, что **выдавать роль `admin` нельзя через self-service управление одной организацией**: это равносильно выдаче доступа ко всем. Поэтому API управления Managers смену роли вообще не предоставляет — ни эндпоинта, ни кнопки в UI (Managers создаются и приглашаются только с ролью `manager`, захардкожено в `ManagerService.stage_invited_manager`) — подробности в `docs/architecture/manager-lifecycle.md`.

## 3. Описание механизмов изоляции

### 3.1. Диалоги и история сообщений (Dialogs)

**Затрагиваемые таблицы:** `dialog`, `dialog_message`, `escalation_event`.

Каждый диалог создаётся в контексте конкретного агента, который привязан к `customer_id`.

**Поток входящего сообщения:**

1. Виджет или Telegram-бот передаёт токен (API Key или Telegram Bot Token) вместе с сообщением.
2. API Gateway валидирует токен и извлекает из него `customer_id` и `agent_id`. Клиент не может передать эти значения самостоятельно, они берутся исключительно из токена.
3. Новое сообщение записывается в `dialog_message` с явным `customer_id`, унаследованным от диалога.

**Защита на уровне чтения (админ-панель):**

Менеджер организации работает с JWT, в payload которого зафиксирован его `customer_id`, любой запрос на получение истории диалога выполняется с обязательным составным фильтром:

```sql
SELECT * FROM dialog_message
WHERE customer_id = :cid
  AND dialog_id   = :dialog_id;
```

**Составной FK:**

```sql
-- dialog_message не может ссылаться на dialog другого тенанта
FOREIGN KEY (customer_id, dialog_id) REFERENCES dialog(customer_id, id)
```

**Эскалации (`escalation_event`)** следуют той же схеме: составной FK `(customer_id, dialog_id)` гарантирует, что событие эскалации всегда принадлежит тому же тенанту, что и диалог.

---

### 3.2. Документы базы знаний (Documents)

**Затрагиваемые таблицы:** `knowledge_document`, `knowledge_chunk`.

**Жизненный цикл документа:**

1. Администратор загружает файл через API — `customer_id` берётся из JWT.
2. Backend сохраняет файл в S3-хранилище по пути `/{bucket}/{customer_id}/documents/{uuid}.ext` и создаёт запись в `knowledge_document`.
3. Celery-воркер нарезает текст на чанки и записывает их в `knowledge_chunk` с тем же `customer_id`.
4. При удалении — воркер чистит чанки через `WHERE customer_id = :cid AND document_id = :did`.

**Составной FK:**

```sql
FOREIGN KEY (customer_id, document_id) REFERENCES knowledge_document(customer_id, id)
```

UK `(customer_id, file_name)` и `(customer_id, file_path)` предотвращают дублирование внутри тенанта, не затрагивая других.

---

### 3.3. Пути к файлам (File Paths)

**Затрагиваемые хранилища:** S3-совместимое объектное хранилище

Object Key в S3-хранилище включает `customer_id` как сегмент пути:

```
/{bucket_name}/{customer_id}/documents/{document_uuid}.{ext}
```

**Правила доступа:**

- Бакет закрыт (`bucket policy: private`), прямых URL нет.
- Любой запрос на скачивание проходит через API-backend:
  1. Проверяет JWT, извлекает `customer_id`.
  2. Ищет запись: `WHERE id = :doc_id AND customer_id = :cid` — если не найдена, возвращает 404.
  3. Скачивает объект из хранилища по сохранённому `file_path` и отдаёт байты клиенту (`GET /knowledge/documents/{id}/download`).

При деактивации тенанта все объекты по префиксу `/{bucket}/{customer_id}/` удаляются через S3 Batch Delete.

---

### 3.4. Векторные данные (Vector Data)

**Затрагиваемые таблицы:** `knowledge_chunk` (поле `embedding VECTOR(1536)`).

`pgvector` ищет по всей таблице — без явного фильтра тенанта RAG-контекст одной компании попадёт в промпт другой.

**Обязательный паттерн запроса:**

```sql
SELECT content, chunk_index, document_id
FROM knowledge_chunk
WHERE customer_id = :current_customer_id
ORDER BY embedding <=> :query_vector
LIMIT 5;
```

`WHERE customer_id = :cid` сужает выборку до строк тенанта, HNSW-индекс работает только по ним.

**Архитектурная гарантия:** метод `similarity_search` в слое репозитория (Repository/DB Layer) принимает `customer_id` как обязательный параметр.

---

### 3.5. Конфигурации провайдеров (Provider Configs)

**Затрагиваемые таблицы:** `llm_provider_config`.

**Изоляция на уровне строк:**

Составной FK в `agent` исключает использование конфигурации чужого тенанта:

```sql
FOREIGN KEY (customer_id, provider_config_id)
    REFERENCES llm_provider_config(customer_id, id)
```

**Шифрование `api_key_encrypted`:**

- Алгоритм: **AES-256-GCM**.
- На каждую запись — уникальный **вектор инициализации (IV, 96 бит)**: случайное число, гарантирующее что одинаковые ключи дают разный шифртекст. Хранится вместе с шифртекстом: `base64(iv + ciphertext + tag)`.
- **Мастер-ключ** (`APP_ENCRYPTION_KEYS`) — только в env сервера, в БД отсутствует. Формат: `JSON-словарь` версий ключей, каждый ключ `base64` или `urlsafe-base64`.
- **Key Versioning**: реализована через префиксы версий, активная версия указывается в `ACTIVE_ENCRYPTION_KEY_VERSION`, при шифровании к данным добавляется префикс, например, `v2:base64(...)`.

---

### 3.6. Лиды (Leads)

**Затрагиваемые таблицы:** `lead`.

`customer_id` берётся из токена при создании лида — клиент не может указать его самостоятельно.

UK `(customer_id, external_id)` исключает дублирование лида внутри тенанта, при этом один и тот же Telegram user ID может существовать у разных тенантов независимо.

**Доступ из админ-панели:**

```sql
-- получение по ID
SELECT * FROM lead WHERE customer_id = :cid AND id = :lead_id;

-- поиск по телефону
SELECT * FROM lead WHERE customer_id = :cid AND phone = :phone;
```

**Каскадная изоляция:** `dialog` и `preliminary_order` связаны с `lead` через составные FK `(customer_id, lead_id)` — данные лида не могут быть привязаны к сущностям другого тенанта.

---

### 3.7. Заказы (Orders)

**Затрагиваемые таблицы:** `preliminary_order`, `order_item`.

**Цепочка составных FK:**

```
lead (customer_id, id)
 └── preliminary_order (customer_id, lead_id)
      └── order_item   (customer_id, order_id)
           ├── product (customer_id, product_id)
           └── service (customer_id, service_id)
```

Каждое звено исключает межтенантные ссылки на уровне СУБД.

**Запрос заказов лида:**

```sql
SELECT po.*, oi.*
FROM preliminary_order po
JOIN order_item oi
  ON oi.customer_id = po.customer_id
 AND oi.order_id    = po.id
WHERE po.customer_id = :cid
  AND po.lead_id     = :lead_id;
```

**Аналитика:**

```sql
SELECT COUNT(*), AVG(total_amount)
FROM preliminary_order
WHERE customer_id = :cid
  AND status = 'confirmed';
```

---

### 3.8. Аналитика и фоновые задачи (Analytics & Tasks)

**Затрагиваемые таблицы:** `analytics_snapshot`, `audit_log`.

**Агрегация метрик:**

Celery-задача из слоя `tasks` получает `customer_id` явным параметром и обращается к данным через репозиторий, который автоматически фильтрует все запросы по `customer_id`:

```python
@celery.task
def compute_analytics_snapshot(customer_id: UUID) -> None:
    repo = AnalyticsRepository(session, customer_id)
    dialogs_count = repo.count_dialogs()
    repo.save_snapshot(metric_name="dialogs_count", metric_value=dialogs_count)
```

**Журнал аудита:**

Каждое действие сотрудника записывается с `customer_id` и `user_id`. Составной FK исключает привязку записи аудита к пользователю другого тенанта:

```sql
FOREIGN KEY (customer_id, user_id) REFERENCES "user"(customer_id, id)
```

Чтение лога всегда с фильтром тенанта:

```sql
SELECT * FROM audit_log WHERE customer_id = :cid ORDER BY created_at DESC;
```

## 4. Защита на архитектурных слоях

Для предотвращения человеческого фактора фильтрация внедрена на нескольких уровнях:

1. **`api/routers`:** Идентифицирует `customer_id` из JWT (админка) или API-ключа (виджет).
2. **`services`:** Бизнес-логика всегда принимает `customer_id` как обязательный аргумент.
3. **`repositories`:** Базовый класс репозитория автоматически дописывает `.filter(Model.customer_id == self.customer_id)` к операциям `select`, `update` и `delete`.
