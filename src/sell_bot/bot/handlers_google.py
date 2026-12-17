"""Google Sheets/Drive admin commands (secondary data channel)."""

from __future__ import annotations

import html

from aiogram import Router
from aiogram.filters import Command

from sell_bot.db.repositories import CustomerRepository
from sell_bot.i18n import translate
from sell_bot.security.roles import resolve_actor
from sell_bot.services.errors import DomainError
from sell_bot.services.google_sync import GoogleClient, GoogleSyncService

router = Router(name="google")


def _args(message) -> list[str]:
    return (message.text or "").split()[1:]


async def _context(session, message, shop_id, settings):
    customer, _ = await CustomerRepository(session, shop_id).get_or_create(
        message.from_user.id,
        display_name=message.from_user.first_name or "",
        username=message.from_user.username,
    )
    actor = await resolve_actor(session, message.from_user.id, shop_id, settings.platform_admin_ids)
    return actor, customer.language


def _service(session, shop_id, cipher, settings) -> GoogleSyncService:
    return GoogleSyncService(
        session,
        shop_id,
        cipher,
        GoogleClient(service_account_file=settings.google_service_account_file),
    )


@router.message(Command("admin_google_config"))
async def admin_google_config(message, shop_id, session_factory, cipher, settings):
    """Usage: /admin_google_config <spreadsheet_id> <drive_folder_id> [interval_min] [keep]"""
    if shop_id is None or message.from_user is None:
        return
    args = _args(message)
    async with session_factory() as session:
        actor, language = await _context(session, message, shop_id, settings)
        try:
            if len(args) < 2:
                raise DomainError("usage")
            config = await _service(session, shop_id, cipher, settings).configure(
                actor,
                spreadsheet_id=args[0],
                drive_folder_id=args[1],
                sync_enabled=True,
                sync_interval_minutes=int(args[2]) if len(args) > 2 else None,
                backup_keep=int(args[3]) if len(args) > 3 else None,
            )
            await session.commit()
            text = translate(
                "done",
                language,
                detail=(
                    f"spreadsheet={config.spreadsheet_id} folder={config.drive_folder_id} "
                    f"interval={config.sync_interval_minutes} keep={config.backup_keep}"
                ),
            )
        except (DomainError, PermissionError, ValueError) as exc:
            await session.rollback()
            detail = (
                translate("usage_admin_sheet_sync", language)
                if str(exc) == "usage"
                else html.escape(str(exc))
            )
            text = translate("error_generic", language, detail=detail)
    await message.answer(text)


@router.message(Command("admin_google_create"))
async def admin_google_create(message, shop_id, session_factory, cipher, settings):
    """Usage: /admin_google_create [share_email] [force]"""
    if shop_id is None or message.from_user is None:
        return
    args = _args(message)
    force = "force" in args
    email = next((a for a in args if a != "force"), "")
    async with session_factory() as session:
        actor, language = await _context(session, message, shop_id, settings)
        service = _service(session, shop_id, cipher, settings)
        try:
            result = await service.create_workspace(actor, email, force=force)
            await session.commit()
            key = "google_workspace_created" if result["created"] else "google_workspace_existing"
            text = translate(
                key,
                language,
                sheet_url=result["spreadsheet_url"],
                folder_url=result["drive_folder_url"],
            )
            if result["shared_with"]:
                text += "\n" + translate(
                    "google_workspace_shared", language, email=html.escape(result["shared_with"])
                )
        except (DomainError, PermissionError) as exc:
            await session.rollback()
            text = translate("sheet_sync_failed", language, detail=html.escape(str(exc)))
    await message.answer(text, disable_web_page_preview=True)


@router.message(Command("admin_sheet_sync"))
async def admin_sheet_sync(message, shop_id, session_factory, cipher, settings):
    if shop_id is None or message.from_user is None:
        return
    args = _args(message)
    async with session_factory() as session:
        actor, language = await _context(session, message, shop_id, settings)
        service = _service(session, shop_id, cipher, settings)
        try:
            if args:
                await service.configure(actor, spreadsheet_id=args[0], sync_enabled=True)
            result = await service.sync_sheets(actor)
            await session.commit()
            text = translate("sheet_sync_done", language, tabs=result["tabs"], rows=result["rows"])
        except (DomainError, PermissionError) as exc:
            await session.commit()  # keep recorded sync error status
            text = translate("sheet_sync_failed", language, detail=html.escape(str(exc)))
    await message.answer(text)


@router.message(Command("admin_drive_backup"))
async def admin_drive_backup(message, shop_id, session_factory, cipher, settings):
    if shop_id is None or message.from_user is None:
        return
    args = _args(message)
    async with session_factory() as session:
        actor, language = await _context(session, message, shop_id, settings)
        service = _service(session, shop_id, cipher, settings)
        try:
            if args:
                await service.configure(actor, drive_folder_id=args[0])
            config = await service.config()
            result = await service.backup_to_drive(actor)
            await session.commit()
            text = translate(
                "drive_backup_done",
                language,
                name=html.escape(result["file"]),
                keep=config.backup_keep,
            )
        except (DomainError, PermissionError) as exc:
            await session.commit()
            text = translate("sheet_sync_failed", language, detail=html.escape(str(exc)))
    await message.answer(text)
