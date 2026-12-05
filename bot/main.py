import logging
import sys

from telegram import Update
from telegram.ext import (
    AIORateLimiter,
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    JobQueue,
    MessageHandler,
    filters,
)

from bot.config import (
    GOOGLE_TOKEN_PATH,
    POLL_INTERVAL,
    TELEGRAM_BOT_TOKEN,
    TELEGRAM_OWNER_ID,
    TELEGRAM_PROXY,
)
from bot.database import Database
from bot.formatters import marker, set_emoji_ids, strip_custom_emoji
from bot.health import beat, start_watchdog
from bot.handlers import (
    add_sheet,
    allow_chat,
    cancel,
    disallow_chat,
    handle_text,
    help_command,
    list_sheets,
    on_chat_migration,
    remove_callback,
    remove_sheet,
    show_sheets,
    start,
)
from bot.monitor import heartbeat, notify_restart, poll_sheets
from bot.settings_menu import settings_callback, settings_entry
from bot.sheets import SheetsClient

logger = logging.getLogger(__name__)


async def _post_init(app: Application) -> None:
    # Убираем меню команд (кнопка «/» в поле ввода) — в группах управление
    # идёт через упоминание бота: @bot add <ссылка>
    await app.bot.delete_my_commands()


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    logger.error("Необработанная ошибка", exc_info=context.error)
    if isinstance(update, Update) and update.effective_message:
        text = f"{marker('🤖')} Что-то пошло не так. Попробуй ещё раз."
        try:
            try:
                await update.effective_message.reply_html(text)
            except Exception:
                await update.effective_message.reply_html(strip_custom_emoji(text))
        except Exception:
            logger.exception("Не удалось отправить сообщение об ошибке")


def main() -> None:
    logging.basicConfig(
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        level=logging.INFO,
    )
    # httpx логирует каждый запрос getUpdates — шумно
    logging.getLogger("httpx").setLevel(logging.WARNING)

    if not TELEGRAM_BOT_TOKEN:
        print("Укажи TELEGRAM_BOT_TOKEN в .env")
        sys.exit(1)

    if not GOOGLE_TOKEN_PATH.exists():
        print("Сначала подключи личный Google-аккаунт: python auth_google.py")
        sys.exit(1)

    if TELEGRAM_OWNER_ID == 0:
        logger.warning(
            "TELEGRAM_OWNER_ID не задан — бот будет отвечать ЛЮБОМУ пользователю! "
            "Укажи свой ID в .env (его покажет /start)."
        )

    db = Database()
    set_emoji_ids(db.get_custom_emoji())
    sheets = SheetsClient()

    builder = (
        Application.builder()
        .token(TELEGRAM_BOT_TOKEN)
        .connect_timeout(30.0)
        .read_timeout(30.0)
        .get_updates_connect_timeout(30.0)
        .get_updates_read_timeout(30.0)
        # При всплеске уведомлений не упираемся во flood control Telegram
        .rate_limiter(AIORateLimiter(max_retries=3))
        .post_init(_post_init)
    )
    if TELEGRAM_PROXY:
        # Прокси нужен и для отправки сообщений, и для getUpdates —
        # у них отдельные HTTP-клиенты
        builder = builder.proxy(TELEGRAM_PROXY).get_updates_proxy(TELEGRAM_PROXY)
    app = builder.build()

    app.bot_data["db"] = db
    app.bot_data["sheets"] = sheets

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("cancel", cancel))
    app.add_handler(CommandHandler("add", add_sheet))
    app.add_handler(CommandHandler("list", list_sheets))
    app.add_handler(CommandHandler("remove", remove_sheet))
    app.add_handler(CommandHandler("sheets", show_sheets))
    app.add_handler(CommandHandler("settings", settings_entry))
    app.add_handler(CommandHandler("allow", allow_chat))
    app.add_handler(CommandHandler("disallow", disallow_chat))
    app.add_handler(CallbackQueryHandler(remove_callback, pattern=r"^remove:.+$"))
    app.add_handler(CallbackQueryHandler(settings_callback, pattern=r"^st:"))
    app.add_handler(MessageHandler(filters.StatusUpdate.MIGRATE, on_chat_migration))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))
    app.add_error_handler(on_error)

    job_queue: JobQueue = app.job_queue
    job_queue.run_repeating(poll_sheets, interval=POLL_INTERVAL, first=5)
    # Пульс раз в 30 сек — независимый от опроса индикатор живости event loop
    job_queue.run_repeating(heartbeat, interval=30, first=1)
    if TELEGRAM_OWNER_ID:
        job_queue.run_once(notify_restart, when=2)

    # Сторож перезапустит процесс, только если event loop мёртв (зомби): тогда
    # перестаёт тикать пульс. Медленный опрос loop не блокирует и пульсу не мешает
    beat()
    start_watchdog(max_silence=max(1200.0, POLL_INTERVAL * 15))

    print(f"Бот запущен. Интервал опроса: {POLL_INTERVAL} сек.")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
