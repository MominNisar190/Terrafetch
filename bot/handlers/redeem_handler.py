"""
TerraFetch – Verification key redemption handler.
"""
from __future__ import annotations

from aiogram import Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import Message, CallbackQuery

from services.key_service import redeem_key
from utils.validators import is_valid_verification_key
from bot.keyboards.user_keyboards import back_to_start_keyboard, cancel_keyboard

router = Router()


class RedeemStates(StatesGroup):
    waiting_key = State()


@router.message(Command("redeem"))
async def cmd_redeem(message: Message, state: FSMContext) -> None:
    await state.set_state(RedeemStates.waiting_key)
    await message.answer(
        "🔑 <b>Redeem Verification Key</b>\n\n"
        "Enter your key below.\n"
        "Format: <code>TF-XXXX-XXXX-XXXX</code>",
        parse_mode="HTML",
        reply_markup=cancel_keyboard(),
    )


@router.callback_query(lambda c: c.data == "redeem_key")
async def cb_redeem_key(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    await state.set_state(RedeemStates.waiting_key)
    await callback.message.edit_text(
        "🔑 <b>Redeem Verification Key</b>\n\n"
        "Enter your key below.\n"
        "Format: <code>TF-XXXX-XXXX-XXXX</code>",
        parse_mode="HTML",
        reply_markup=cancel_keyboard(),
    )


@router.message(RedeemStates.waiting_key)
async def process_key(message: Message, state: FSMContext) -> None:
    key_input = message.text.strip().upper() if message.text else ""

    if not is_valid_verification_key(key_input):
        await message.answer(
            "❌ Invalid key format. Keys look like: <code>TF-XXXX-XXXX-XXXX</code>\n"
            "Please check and try again:",
            parse_mode="HTML",
            reply_markup=cancel_keyboard(),
        )
        return

    success, msg = await redeem_key(key_input, message.from_user.id)
    await state.clear()
    await message.answer(msg, parse_mode="Markdown", reply_markup=back_to_start_keyboard())
