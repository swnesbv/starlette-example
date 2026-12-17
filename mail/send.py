import logging

from db_config.settings import settings
from mail.verify import verify_mail

logger = logging.getLogger(__name__)


async def send_mail(text) -> None:
    """Уведомление администратору. Сбой почты не ломает уже сохранённую операцию."""
    try:
        await verify_mail(text, settings.TO_MAIL)
    except Exception:
        logger.exception("Не удалось отправить уведомление")
