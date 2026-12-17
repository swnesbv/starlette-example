import asyncio
import sys
from pathlib import Path

from starlette.exceptions import HTTPException
from starlette.responses import RedirectResponse

BASE_DIR = Path(__file__).resolve().parent.parent
_task: asyncio.subprocess.Process | None = None


async def all_sitemap(request):
    global _task
    # Запуск процессов — только администратору и не более одного сразу.
    if not getattr(request.scope.get("user"), "is_admin", False):
        raise HTTPException(403, "Только для администратора")
    if _task is None or _task.returncode is not None:
        _task = await asyncio.create_subprocess_exec(
            sys.executable, str(BASE_DIR / "generate_sitemap.py"), cwd=BASE_DIR
        )
    return RedirectResponse("/messages?msg=the%20request%20is%20being%20processed", status_code=303)
