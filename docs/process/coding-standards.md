# Python style guide;


# FastAPI conventions;


# Pydantic schema conventions;


# SQLAlchemy model conventions;


# Alembic migration rules;


# TypeScript/Next.js conventions;
## Архитектура и структура папок
- src/app/: Отвечает исключительно за роутинг (маршруты). Содержит файлы page.tsx и layout.tsx.
- src/features/: Основная бизнес-логика. Каждый функциональный блок (например, mainpage) изолирован внутри своей папки и содержит собственные компоненты, хуки и API-запросы.
- src/providers/: Глобальные клиентские обертки (QueryProvider), которые подключаются в корневой layout.tsx.
- src/shared/: Общие утилиты и UI-элементы, не привязанные к конкретной фиче.
## Cтек и правила работы
- Работа с формами: Только React Hook Form в связке с Zod для валидации. Любая форма должна иметь жесткую схему валидации Zod.
- Стилизация: Tailwind CSS v4 + shadcn/ui. Единственная система стилизации. Сырой css запрещен.
- Управление серверным состоянием: TanStack Query (React Query). Все запросы к FastAPI описываются в features/[name]/api/ и оборачиваются в useQuery / useMutation

# Naming conventions;
## TypeScript/Next.js
Папки и утилиты: kebab-case (main-page, use-auth.ts).
Компоненты: PascalCase (Button.tsx, MainScreen.tsx).

# Logging conventions;


# Error handling conventions;


# env handling conventions;


# tenant-aware query rules.