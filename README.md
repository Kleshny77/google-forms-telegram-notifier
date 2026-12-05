# Google Forms → Telegram

**Русский** · [English](README.en.md)

Telegram-бот присылает уведомление, когда в Google Таблице появляется новый ответ на форму. Подключи несколько таблиц к одному боту и получай ответы в личном чате или в группе, которую разрешил владелец.

**Google Forms → Google Sheets → Telegram**

Бот читает таблицы через OAuth с доступом только на чтение, опрашивает их по расписанию и хранит позиции по листам в SQLite. Частоту проверок и часовой пояс можно настроить.

## Быстрый старт

Понадобятся Python 3.11+, бот от [@BotFather](https://t.me/BotFather) и настольный OAuth-клиент Google Cloud с включённым Google Sheets API. Сохрани JSON этого клиента в корне проекта как `client_secret.json`.

```bash
git clone https://github.com/Kleshny77/google-forms-telegram-notifier.git
cd google-forms-telegram-notifier
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
python auth_google.py
```

При авторизации выбери Google-аккаунт, у которого есть доступ к таблицам. В `.env` укажи токен от BotFather и свой числовой Telegram ID.

```bash
python run.py
```

В личном чате с ботом отправь `/start`, затем добавь ссылку на таблицу с ответами. Бот подключит все листы таблицы и начнёт отслеживать новые строки.

```text
/add https://docs.google.com/spreadsheets/d/YOUR_SHEET_ID/edit
/list
```

Чтобы проверить интеграцию, отправь один тестовый ответ через форму. Уведомление должно прийти после очередного опроса. Время между опросами задаёт `POLL_INTERVAL` в `.env`.

## Команды

| Команда | Действие |
| --- | --- |
| `/add <ссылка>` | Подключить таблицу |
| `/list` | Посмотреть подключённые таблицы |
| `/sheets <ссылка>` | Посмотреть имена листов |
| `/remove` | Выбрать таблицу для отключения |
| `/settings` | Настроить уведомления |
| `/allow` и `/disallow` | Разрешить или отключить уведомления в группе |

После `/allow` участники группы могут подключать таблицы, доступные Google-аккаунту бота. Используй эту команду в группах, с которыми готов делиться ответами.

Настройки перечислены в [`.env.example`](.env.example). Рабочие `.env`, OAuth-файлы и база SQLite хранятся локально. Для круглосуточного запуска есть [инструкция по Docker Compose](deploy/DEPLOY.md).

## Тесты

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
```
