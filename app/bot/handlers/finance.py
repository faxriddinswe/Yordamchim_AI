"""Moliya handlerlari: faqat `FinanceFlow` chaqiruvi va javob yuborish (biznes logika yo'q)."""

from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command, CommandObject, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import BufferedInputFile, Message

from app.bot.i18n import t
from app.bot.services.finance_flow import FinanceFlow
from app.bot.states import FinanceEdit
from app.core.context import UserContext


async def cmd_fin(
    message: Message, command: CommandObject, user_ctx: UserContext, finance_flow: FinanceFlow
) -> None:
    reply = await finance_flow.list_entries(user_ctx, None, command.args or "", "/fin")
    await message.answer(reply.text)


async def cmd_expenses(
    message: Message, command: CommandObject, user_ctx: UserContext, finance_flow: FinanceFlow
) -> None:
    reply = await finance_flow.list_entries(user_ctx, "expense", command.args or "", "/expenses")
    await message.answer(reply.text)


async def cmd_income(
    message: Message, command: CommandObject, user_ctx: UserContext, finance_flow: FinanceFlow
) -> None:
    reply = await finance_flow.list_entries(user_ctx, "income", command.args or "", "/income")
    await message.answer(reply.text)


async def cmd_editentry(
    message: Message, command: CommandObject, user_ctx: UserContext, finance_flow: FinanceFlow
) -> None:
    await message.answer(await finance_flow.edit_entry(user_ctx, command.args or ""))


async def cmd_delentry(
    message: Message, command: CommandObject, user_ctx: UserContext, finance_flow: FinanceFlow
) -> None:
    reply = await finance_flow.ask_delete(user_ctx, command.args or "")
    await message.answer(reply.text, reply_markup=reply.markup)


async def cmd_categories(
    message: Message, command: CommandObject, user_ctx: UserContext, finance_flow: FinanceFlow
) -> None:
    await message.answer(await finance_flow.categories(user_ctx, command.args or ""))


async def cmd_budget(
    message: Message, command: CommandObject, user_ctx: UserContext, finance_flow: FinanceFlow
) -> None:
    await message.answer(await finance_flow.budget(user_ctx, command.args or ""))


async def cmd_budgets(message: Message, user_ctx: UserContext, finance_flow: FinanceFlow) -> None:
    await message.answer(await finance_flow.budgets(user_ctx))


async def cmd_report(
    message: Message, command: CommandObject, user_ctx: UserContext, finance_flow: FinanceFlow
) -> None:
    out = await finance_flow.report(user_ctx, command.args or "")
    if out is None:
        await message.answer(t("fin.report_usage", user_ctx.locale))
        return
    if out.png is not None:
        await message.answer_photo(
            BufferedInputFile(out.png, filename="report.png"), caption=out.caption
        )
    await message.answer(out.text)


async def cmd_export(message: Message, user_ctx: UserContext, finance_flow: FinanceFlow) -> None:
    data = await finance_flow.export(user_ctx)
    if data is None:
        await message.answer(t("fin.export_empty", user_ctx.locale))
        return
    await message.answer_document(
        BufferedInputFile(data, filename="finance.csv"),
        caption=t("fin.export_caption", user_ctx.locale),
    )


async def on_edit_text(
    message: Message, state: FSMContext, user_ctx: UserContext, finance_flow: FinanceFlow
) -> None:
    await state.clear()
    reply = await finance_flow.add_text(
        user_ctx, message.text or "", message_id=message.message_id, trusted=True
    )
    await message.answer(reply.text, reply_markup=reply.markup)


def build_router() -> Router:
    router = Router(name="finance")
    # [Edit] holatidagi oddiy matn birinchi; buyruqlar (/...) holatni o'zgartirmaydi
    router.message.register(
        on_edit_text, StateFilter(FinanceEdit.waiting), F.text, ~F.text.startswith("/")
    )
    for name, fn in (
        ("fin", cmd_fin),
        ("expenses", cmd_expenses),
        ("income", cmd_income),
        ("editentry", cmd_editentry),
        ("delentry", cmd_delentry),
        ("categories", cmd_categories),
        ("budget", cmd_budget),
        ("budgets", cmd_budgets),
        ("report", cmd_report),
        ("export", cmd_export),
    ):
        router.message.register(fn, Command(name))
    return router
