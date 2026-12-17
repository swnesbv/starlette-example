"""Загрузки item/rent/service: проверка содержимого, запись в thread pool."""
import shutil

from starlette.concurrency import run_in_threadpool

from auth_privileged.img import (
    UPLOAD_ROOT, _ext_of, _read_limited, _safe_id, _safe_segment, _store,
    remove_web_path,
)

__all__ = ["item_img", "item_img_creat", "del_tm", "del_rent", "del_service", "remove_web_path"]


async def item_img(name, save_path, file, basewidth):
    """save_path: './static/upload/...'. name не используется: имя уникально."""
    parts = save_path.removeprefix("./static/upload/").split("/")
    directory = UPLOAD_ROOT.joinpath(
        *(_safe_segment(part, "path") for part in parts if part)
    )
    ext = _ext_of(file)
    data = await _read_limited(file)
    return await _store(data, directory, ext, int(basewidth))


async def item_img_creat(file, email, id_, basewidth):
    return await item_img("", f"./static/upload/{email}/item/{_safe_id(id_)}_tm", file, basewidth)


async def _rmtree(email, *parts):
    target = UPLOAD_ROOT.joinpath(_safe_segment(email, "email"), "item", *parts).resolve()
    if target.is_relative_to(UPLOAD_ROOT) and target.is_dir():
        await run_in_threadpool(shutil.rmtree, target, True)


async def del_tm(email, id_):
    await _rmtree(email, f"{_safe_id(id_)}_tm")


async def del_rent(email, tm_id, id_):
    await _rmtree(email, f"{_safe_id(tm_id)}_tm", "rent", _safe_id(id_))


async def del_service(email, tm_id, id_):
    await _rmtree(email, f"{_safe_id(tm_id)}_tm", "service", _safe_id(id_))
