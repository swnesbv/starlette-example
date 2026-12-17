"""Общая логика create/update для Item, Rent, Service и расписаний."""
from datetime import datetime

from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException
from starlette.responses import RedirectResponse

from account.models import User
from auth_privileged.opt_slc import get_privileged_user, owner_prv
from db_config.storage_config import async_session
from mail.send import send_mail
from utils import clean_html, int_value, owned, templates, text_field

from .img.img import remove_web_path

BASEWIDTH = 800


def _upload(form):
    file = form.get("file")
    return file if isinstance(file, UploadFile) and file.filename else None


def _base_fields(form) -> dict:
    return {
        "title": text_field(form, "title", 30),
        "description": clean_html(text_field(form, "description", 20000, required=False)),
    }


async def parent_create(request, model, kind, img):
    async with async_session() as session:
        prv = await get_privileged_user(request, session)
        if request.method != "POST":
            return templates.TemplateResponse(request, f"{kind}/create.html")

        async with request.form() as form:
            new = model(
                **_base_fields(form),
                categories=[c.strip()[:30] for c in form.getlist("categories") if c.strip()],
                owner=prv.id,
                created_at=datetime.now(),
            )
            session.add(new)
            await session.flush()
            if file := _upload(form):
                user = await session.get(User, prv.id)
                new.file = await img.im_creat(file, user.email, new.id, BASEWIDTH)
            await session.commit()

    await send_mail(f"A new object has been created - {new.id}: {new.title}")
    return RedirectResponse(f"/item/{kind}/details/{new.id}", status_code=303)


async def child_img_create(request, parent, model, kind, img):
    """Rent/Service внутри своего Item."""
    async with async_session() as session:
        prv = await get_privileged_user(request, session)
        if request.method != "POST":
            obj_item = await owner_prv(session, parent, prv)
            if not obj_item:
                return RedirectResponse("/item/create", status_code=303)
            return templates.TemplateResponse(request, f"{kind}/create.html", {"obj_item": obj_item})

        async with request.form() as form:
            # Нельзя прикрепить объект к чужому Item.
            item = await owned(session, parent, int_value(form.get("belongs")), prv.id)
            new = model(**_base_fields(form), owner=prv.id, created_at=datetime.now())
            setattr(new, f"{kind}_belongs", item.id)
            session.add(new)
            await session.flush()
            if file := _upload(form):
                user = await session.get(User, prv.id)
                new.file = await img.im_creat(file, user.email, item.id, new.id, BASEWIDTH)
            await session.commit()
    return RedirectResponse(f"/item/{kind}/details/{new.id}", status_code=303)


async def child_img_update(request, model, id_, kind, img):
    async with async_session() as session:
        prv = await get_privileged_user(request, session)
        row = await owned(session, model, id_, prv.id)
        if request.method != "POST":
            return templates.TemplateResponse(request, f"{kind}/update.html", {"i": row})

        async with request.form() as form:
            fields = _base_fields(form)
            old_file = row.file
            new_file = None
            if file := _upload(form):
                user = await session.get(User, prv.id)
                if kind == "item":
                    new_file = await img.im_creat(file, user.email, row.id, BASEWIDTH)
                else:
                    belongs = getattr(row, f"{kind}_belongs")
                    new_file = await img.im_creat(file, user.email, belongs, row.id, BASEWIDTH)
                row.file = new_file
            elif form.get("del_bool"):
                row.file = None
            for key, value in fields.items():
                setattr(row, key, value)
            row.modified_at = datetime.now()
            await session.commit()

    if old_file and old_file != row.file:
        remove_web_path(old_file)
    await send_mail(f"changes were made at the facility - {row.id}: {row.title}")
    return RedirectResponse(f"/item/{kind}/details/{row.id}", status_code=303)


async def child_create(request, context, parent, build, kind, redirect_to):
    """Расписания. build(session, form, owner_id) возвращает новый объект."""
    async with async_session() as session:
        prv = await get_privileged_user(request, session)
        if request.method != "POST":
            obj_list = await owner_prv(session, parent, prv)
            if not obj_list:
                return RedirectResponse(f"/item/{redirect_to}/create", status_code=303)
            return templates.TemplateResponse(
                request, f"{kind}/create.html", {**context, "obj_list": obj_list}
            )
        async with request.form() as form:
            new = await build(session, form, prv.id)
        if new is None:
            raise HTTPException(400, "Некорректные данные")
        new.owner = prv.id
        new.created_at = datetime.now()
        session.add(new)
        await session.commit()
    return RedirectResponse(f"/item/{kind}/details/{new.id}", status_code=303)


async def child_update(request, context, model, id_, parse, kind):
    async with async_session() as session:
        prv = await get_privileged_user(request, session)
        row = await owned(session, model, id_, prv.id)
        if request.method != "POST":
            return templates.TemplateResponse(request, f"{kind}/update.html", {**context, "i": row})
        async with request.form() as form:
            for key, value in parse(form).items():
                setattr(row, key, value)
        row.modified_at = datetime.now()
        await session.commit()
    await send_mail(f"changes were made at the facility - {row.id}: {row.title}")
    return RedirectResponse(f"/item/{kind}/details/{row.id}", status_code=303)
