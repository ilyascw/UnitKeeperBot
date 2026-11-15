workspace "UnitKeeper" "Runtime architecture from docker-compose.yml and application code" {
    model {
        telegram = softwareSystem "Telegram" "Mini App runtime and Bot API" {
            tags "External"
        }

        unitkeeper = softwareSystem "UnitKeeper" "Task, sprint and unit accounting" {
            miniapp = container "Mini App" "React application inside Telegram WebView" "React"
            backend = container "Backend API" "Business rules, HTTP contracts and outbox" "FastAPI"
            bot = container "Bot" "Telegram commands and notification delivery" "aiogram" {
                tags "acl"
            }
            scheduler = container "Scheduler" "Closes due sprints using backend application code" "APScheduler"
            db = container "PostgreSQL" "Product state, ledger and notification outbox" "PostgreSQL" {
                tags "Database"
            }
        }

        miniapp -> backend "Uses public HTTP API"
        bot -> backend "Uses internal HTTP API; claims and acknowledges outbox events"
        bot -> telegram "Polls updates and sends messages"
        backend -> db "Reads and writes product state"
        scheduler -> db "Closes sprints and writes outbox events"
    }

    views {
        container unitkeeper {
            include *
            autolayout lr
        }
    }
}
