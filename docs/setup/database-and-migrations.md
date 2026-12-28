# База данных и миграции

Руководство по работе с БД в `apps/api`.

## Требования

- PostgreSQL 16 (локально или через Docker) с установленным расширением pgvector 0.8.0+
- `DATABASE_URL` задан в `apps/api/.env` (см. `.env.example`)
- Виртуальное окружение активировано, зависимости установлены:
  - **Windows:** `pip install -r requirements-dev.txt`
  - **Linux/macOS:** `make install-dev` или `pip install -r requirements-dev.txt`

---

## Установка pgvector

https://github.com/pgvector/pgvector/tree/v0.8.0

### Windows

Требуется Visual Studio Build Tools. Откройте **x64 Native Tools Command Prompt for VS** от имени администратора:

```cmd
set "PGROOT=C:\Program Files\PostgreSQL\16"
cd %TEMP%
git clone --branch v0.8.0 https://github.com/pgvector/pgvector.git
cd pgvector
nmake /F Makefile.win
nmake /F Makefile.win install
```

Перезапустите PostgreSQL:

```powershell
Restart-Service postgresql-x64-16
```

### Linux/macOS

```bash
cd /tmp
git clone --branch v0.8.0 https://github.com/pgvector/pgvector.git
cd pgvector
make
sudo make install
```

Перезапустите PostgreSQL:

```bash
sudo systemctl restart postgresql
```

### Проверка установки

Подключитесь к базе данных:

```sql
\c ai_agents_db

-- Создайте расширение
CREATE EXTENSION IF NOT EXISTS vector;

-- Проверьте версию
SELECT extversion FROM pg_extension WHERE extname = 'vector';
-- Должно вернуть: 0.8.0
```

---

## Структура Alembic

```text
apps/api/
├── alembic.ini              # Конфигурация: script_location, file_template
└── alembic/
    ├── env.py               # Среда миграций: читает DATABASE_URL из settings,
    │                        # импортирует Base.metadata, запускает async-миграции
    └── versions/            # Файлы миграций (по одному на версию)
        └── 20260505_0001_initial_foundation.py
```

**`alembic.ini`** — верхнеуровневая конфигурация. Поле `sqlalchemy.url` намеренно пустое — URL базы данных читается из переменной окружения через `settings.DATABASE_URL` в `env.py`.

**`alembic/env.py`** — запускает миграции. URL базы данных берётся из `settings.DATABASE_URL`, а не прописывается напрямую в коде. Использует `compare_type=True` для обнаружения изменений типов колонок. Принцип работы: создаёт `AsyncEngine`, получает соединение через `connect()`, затем выполняет миграции через `connection.run_sync(do_run_migrations)`.

**`alembic/versions/`** — один Python-файл на миграцию. Каждый файл содержит `revision`, `down_revision`, `upgrade()` и `downgrade()`.

---

## Применение миграций

Все команды выполняются из `apps/api/`.

### Применить все ожидающие миграции

```bash
alembic upgrade head
```

Применяет все ещё не применённые миграции по порядку. Безопасно запускать повторно.

### Откатить последнюю миграцию

```bash
alembic downgrade -1
```

### Откатить все миграции (пустая схема)

```bash
alembic downgrade base
```

### Текущий статус

```bash
alembic current
```

### История миграций

```bash
alembic history --verbose
```

---

## Создание новой миграции

### Автогенерация из изменений моделей (рекомендуется)

После добавления или изменения ORM-модели в `app/models/`:

```bash
alembic revision --autogenerate -m "add customer_account table"
```

Alembic сравнивает определения моделей в коде (`Base.metadata`) с текущей схемой базы данных и автоматически генерирует файл миграции в `alembic/versions/`. 

Всегда проверяйте сгенерированный файл вручную. Автогенерация может не распознать:
- Специальные ограничения (например, `CHECK (price > 0)`)
- Частичные индексы (например, `CREATE INDEX ... WHERE deleted_at IS NULL`)
- Значения по умолчанию, вычисляемые базой данных (например, `server_default=sa.text('gen_random_uuid()')`)
- HNSW индексы для pgvector

### Написать миграцию вручную

```bash
alembic revision -m "add hnsw index on embeddings"
```

Создаёт пустой файл. Заполните `upgrade()` и `downgrade()` самостоятельно.

---

## Подключение к PostgreSQL локально

Из `DATABASE_URL` в `apps/api/.env`:

```text
DATABASE_URL=postgresql+asyncpg://user:password@localhost:5432/ai_agents_db
```

Подключение через `psql`:

```bash
psql postgresql://user:password@localhost:5432/ai_agents_db
```

Или с отдельными флагами:

```bash
psql -h localhost -p 5432 -U user -d ai_agents_db
```

---

## Роль pgvector в проекте

Расширение `pgvector` позволяет хранить векторные представления текстов и искать похожие документы по смыслу.

**Для чего используется:**

Агенты отвечают на вопросы клиентов, используя загруженные документы (PDF, TXT, DOCX) и прайс-листы. Чтобы найти нужную информацию:

1. Документы разбиваются на небольшие фрагменты (чанки)
2. Каждый фрагмент преобразуется в вектор из 1536 чисел через OpenAI API
3. Векторы сохраняются в PostgreSQL с помощью pgvector
4. При вопросе клиента его текст тоже преобразуется в вектор
5. База данных находит самые похожие фрагменты и возвращает их агенту

Это называется RAG (Retrieval-Augmented Generation) — поиск информации для генерации ответа.

**Пример использования:**

- Модели объявляют колонку типа `Vector(1536)` из библиотеки `pgvector.sqlalchemy`
- Начальная миграция включает расширение: `CREATE EXTENSION IF NOT EXISTS vector`
- Для быстрого поиска используются HNSW-индексы:

```sql
CREATE INDEX ON document_chunks USING hnsw (embedding vector_cosine_ops);
```

- Все запросы фильтруются по `customer_id` для изоляции данных разных клиентов

---

## Изменение схемы

**Alembic — единственный разрешённый способ изменять схему БД.**
DDL-команды (`CREATE TABLE`, `ALTER TABLE`, `DROP TABLE` и т.д.), выполненные напрямую в базе данных, запрещены.

**Почему:**

- Прямые изменения не отслеживаются в системе контроля версий
- Их нельзя откатить через `alembic downgrade`
- Они ломают `alembic upgrade head` на других окружениях
- Нарушают воспроизводимость для staging и production

**Правильный процесс:**

1. Изменить ORM-модель в `app/models/`
2. Запустить `alembic revision --autogenerate -m "<описание>"`
3. Проверить и при необходимости отредактировать сгенерированный файл
4. Применить локально: `alembic upgrade head`
5. Закоммитить изменение модели и файл миграции вместе

---

## Конвенция тенант-зависимых моделей

`BaseModel` не включает `customer_id` по умолчанию - для каждой tenant-aware модели необходимо объявить `customer_id`:

```python
from sqlalchemy import ForeignKey
from sqlalchemy.orm import Mapped, mapped_column
import uuid

class MyTenantModel(BaseModel):
    __tablename__ = "my_tenant_table"

    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("customer_account.id"),
        nullable=False,
        index=True,
    )
    # ... остальные колонки
```

**Правила:**

- `customer_id` — **не nullable**: строка без тенанта недопустима
- `customer_id` — **с индексом**: для эффективных запросов по тенанту
- Базовый класс репозитория автоматически добавляет `.where(Model.customer_id == customer_id)` к каждому запросу
- Векторные поиски включают `WHERE customer_id = :cid` перед оператором сортировки по сходству
- Ключи объектов в S3-хранилище используют префикс `/{bucket}/{customer_id}/...`

Модели, не являющиеся Tenant Entity не содержат `customer_id`.

---

## Миграция метаданных чанков (0024)

Миграция `20261028_0024_add_chunk_metadata` добавляет в `knowledge_chunk`
nullable-колонки `page`, `section`, `heading`, `source`, `token_count`, а
`20261223_0025_expand_chunk_source_text` приводит `source` к типу `Text`
(согласован с `knowledge_document.source_url`) в том числе на базах, где `0024`
уже была применена с `VARCHAR(500)`. Откат `0025` проверяет длину значений и
прерывается до сужения типа, если есть `source` длиннее 500 символов (без
потери данных). Исторические
документы остаются доступны на действующей версии чанков; миграция не делает
backfill и не запускает массовую переиндексацию. После обновления конфигурации
чанкинга документы переиндексируются через Reparse — см.
[`knowledge-chunking.md`](./knowledge-chunking.md).

---

## Тестирование

### Запуск интеграционных тестов

```bash
cd apps/api
pytest -m integration tests/test_foundation_migration.py -v
```

### Тестовая БД

Интеграционные тесты используют `TEST_DATABASE_URL` из `.env`.

**Создать БД и применить миграции:**

```bash
createdb -U postgres ai_agents_test
cd apps/api
alembic -x test=true upgrade head
```

**Запуск:**

```bash
pytest -m unit        # без БД
pytest -m integration # нужна тестовая БД
pytest                # все тесты
```
