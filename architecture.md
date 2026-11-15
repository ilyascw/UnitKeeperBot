# UnitKeeper Architecture

Проверяемая AS-IS модель находится в [architecture.dsl](architecture.dsl). Она
составлена по `docker-compose.yml` и runtime-связям в коде; `depends_on` в Compose
описывает только порядок запуска. Одноразовый `migrate` показан только в Compose,
а `common` — пакет схемы и миграций, не отдельный процесс. CI запускает
`npx --yes aact@3.0.1 check` для C4-модели и
`npx --yes aact@3.0.1 check docker-compose.yml` для топологии запуска.
Правила ниже применяются к C4-модели и к графу `depends_on` из Compose.
Compose не описывает все runtime-обращения, поэтому соответствие модели коду
автоматически не проверяется.
Для просмотра в VS Code с расширением PlantUML открой `architecture.puml`.
Это производный файл; после изменения `architecture.dsl` обнови его командой
`npx --yes aact@3.0.1 generate --format plantuml --output architecture.puml`.

## Архитектурные правила

| Правило AACT | Проверяемое ограничение |
| --- | --- |
| `acyclic` | Между компонентами нет циклических зависимостей. |
| `acl` | Обращение к внешнему Telegram идёт через контейнер с тегом `acl` (бот). |
| `databaseAccess` | К PostgreSQL могут обращаться только backend, scheduler и одноразовые миграции; Mini App и бот используют HTTP API backend. |

`crud` и `dbPerService` не включены: репозитории здесь модули одного backend,
а база общая. Их требования к отдельным CRUD-контейнерам и БД на сервис
не соответствуют этой архитектуре.

## Граница БД в Compose

`db`, `migrate`, `backend` и `scheduler` подключены к закрытой `data_network`.
Mini App и бот находятся только в `app_network`; backend соединяет сети.
В production backend и Mini App дополнительно подключены к `web_network` для
Traefik. У PostgreSQL нет опубликованного порта.

CI проверяет итоговый `docker compose config` для обычного и production запуска,
обязательно с профилем `telegram`. Скрипт
[`scripts/check_compose_networks.py`](scripts/check_compose_networks.py) требует
точный состав сетей и `internal: true` у `data_network`. Если боту понадобится
прямой доступ к БД и его подключат к этой сети, проверка упадёт. AACT отдельно
проверяет связи C4-модели и `depends_on`; он не анализирует сети Compose.

## Контекст системы

Compose описывает шесть процессов:

1. `miniapp` — ежедневный интерфейс внутри Telegram WebView;
2. `backend` — единственный владелец бизнес-правил и HTTP-контрактов;
3. `bot` — transport для команд, уведомлений и deep links;
4. `scheduler` — отдельный процесс закрытия спринтов;
5. `migrate` — одноразовое применение миграций;
6. `db` — PostgreSQL.

`common` — общий пакет моделей и миграций, используемый backend и мигратором.
Бот запускается через профиль Compose `telegram`.

```mermaid
C4Context
    title UnitKeeper system context
    Person(user, "Участник группы", "Планирует и подтверждает повторяющиеся задачи")
    System_Ext(telegram, "Telegram", "Mini Apps runtime и Bot API")
    System(unitkeeper, "UnitKeeper", "Спринты, задачи, approvals и баланс нагрузки")
    SystemDb(postgres, "PostgreSQL", "Состояние продукта, ledger, outbox")

    Rel(user, telegram, "Работает через")
    Rel(telegram, unitkeeper, "initData, updates, Bot API")
    Rel(unitkeeper, postgres, "SQLAlchemy / Alembic")
```

## Контейнеры и потоки данных

```mermaid
sequenceDiagram
    actor User as Пользователь
    participant UI as Mini App
    participant API as FastAPI
    participant DB as PostgreSQL
    participant Job as Scheduler
    participant Bot as aiogram bot

    User->>UI: Открывает приложение
    UI->>API: POST /auth/telegram (signed initData)
    API->>API: Проверка HMAC и выпуск сессии
    API-->>UI: Access token + current context

    User->>UI: Отмечает задачу выполненной
    UI->>API: POST /tasks/{id}/done
    API->>DB: Task log + outbox event в одной транзакции
    Bot->>API: Claim pending notification
    Bot->>User: Approval request
    Bot->>API: Ack / fail delivery

    Job->>API: Application service: close due sprint
    API->>DB: Sprint result + zero-sum ledger + reports
```

## Backend

Backend разделён по направлению зависимостей:

```text
api/                 FastAPI routers, auth dependencies, Pydantic schemas
application/         use cases, ports, orchestration и jobs
domain/              ошибки и чистая sprint math
infrastructure/      SQLAlchemy repositories, UoW, auth, clock
entrypoints/         API и отдельный scheduler process
```

FastAPI router не содержит SQL и расчётов. Application service работает с
портами и Unit of Work; конкретные SQLAlchemy-репозитории подключаются через
Dishka.

## Data model

Основные агрегаты:

- `groups`, `group_memberships`, `group_member_weights`;
- `tasks`, `task_logs`;
- `sprint_runs`, `sprint_member_results`;
- `balances`, `balance_transactions`;
- `notification_outbox_events`, `notification_delivery_attempts`;
- `idempotency_keys`.

`balances.current_balance` — быстрый read model. Аудируемым источником изменений
служит append-only `balance_transactions`. Логическая операция объединяет
проводки через `transaction_group_id`; сумма `amount_delta` в группе должна
равняться нулю.

## Надёжность и безопасность

- Telegram `initData` проверяется на backend по токену бота и TTL.
- Bot использует отдельный internal transport с shared secret.
- Scheduler запускается отдельным процессом; duplicate protection хранится в БД.
- Scheduler тикает каждые 5 минут; окно спринта считается в timezone группы и
  закрывается только после того, как полностью закончилось по локальному
  времени. Пропущенные окна догоняются от старого к новому.
- Outbox отделяет фиксацию бизнес-события от нестабильного Telegram API.
- Ошибки доставки подтверждаются через `ack`/`fail`, retries не теряют исходное
  событие и correlation ID.
- Alembic smoke test проверяет полное развёртывание схемы с нуля.

## Известные компромиссы

- Групповой join code пока хранится как прикладной secret, а не как отдельная
  invitation entity.
- Timezone группы задаётся только при создании; менять её после этого пока
  негде — ни в UI, ни через endpoint.
- Ledger имеет структурные ограничения на отдельные проводки; периодическая
  reconciliation-проверка read model пока не реализована.
