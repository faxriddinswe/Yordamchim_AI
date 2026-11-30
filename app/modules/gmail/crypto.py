"""Token shifrlash: Fernet (cryptography) + MultiFernet kalit rotatsiyasi (S23).

`APP_ENCRYPTION_KEY` birinchi (yozish) kalit; rotatsiyada eskilari `extra_keys` da qoladi va
faqat o'qish uchun ishlatiladi. Qiymat/kalit hech qachon logga/xatoga tushmaydi.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from typing import Any

from cryptography.fernet import Fernet, InvalidToken, MultiFernet

from app.modules.gmail.errors import GmailError


class TokenCipher:
    def __init__(self, key: str, extra_keys: Iterable[str] = ()) -> None:
        keys = [key, *extra_keys]
        self._primary = Fernet(key.encode("ascii"))
        self._fernet = MultiFernet([Fernet(k.encode("ascii")) for k in keys])

    def encrypt_json(self, data: dict[str, Any]) -> str:
        raw = json.dumps(data, separators=(",", ":")).encode("utf-8")
        return self._fernet.encrypt(raw).decode("ascii")

    def decrypt_json(self, token: str) -> dict[str, Any]:
        try:
            raw = self._fernet.decrypt(token.encode("ascii"))
            data = json.loads(raw)
        except (InvalidToken, ValueError):
            # kalit almashgan yoki buzilgan: xabarda hech narsa yo'q
            raise GmailError(
                "token shifrini ochib bo'lmadi", code="gmail_token_undecryptable"
            ) from None
        if not isinstance(data, dict):
            raise GmailError("token tuzilmasi noto'g'ri", code="gmail_token_undecryptable")
        return data

    def needs_rotation(self, token: str) -> bool:
        """True: birinchi (joriy) kalit bilan ochilmaydi (eski kalit bilan shifrlangan)."""
        try:
            self._primary.decrypt(token.encode("ascii"))
        except InvalidToken:
            return True
        return False

    def rotate(self, token: str) -> str:
        """Eski kalit bilan shifrlangan tokenni birinchi kalitga qayta shifrlaydi."""
        try:
            return self._fernet.rotate(token.encode("ascii")).decode("ascii")
        except InvalidToken:
            raise GmailError(
                "token shifrini ochib bo'lmadi", code="gmail_token_undecryptable"
            ) from None
