"""
Reversible at-rest encryption for secrets that staff must be able to read back
(e.g. the pelamar's SISKOP password), unlike login passwords which are hashed.

Key: settings.FIELD_ENCRYPTION_KEY — one or more comma-separated Fernet keys
(first one encrypts, all decrypt, so keys can be rotated). When unset, a key is
derived from SECRET_KEY; in that case rotating SECRET_KEY makes existing values
unreadable, so production should set FIELD_ENCRYPTION_KEY explicitly.

Generate a key:
    python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
"""
from __future__ import annotations

import base64
import hashlib
import logging
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from django.conf import settings
from django.db import models

logger = logging.getLogger(__name__)


def _derived_key_from_secret_key() -> bytes:
    digest = hashlib.sha256(
        b"kms-connect-field-encryption:" + settings.SECRET_KEY.encode()
    ).digest()
    return base64.urlsafe_b64encode(digest)


@lru_cache(maxsize=None)
def _fernet_for(raw_keys: str, secret_key: str) -> MultiFernet:
    keys = [k.strip() for k in raw_keys.split(",") if k.strip()]
    fernets = [Fernet(k.encode()) for k in keys]
    if not fernets:
        fernets = [Fernet(_derived_key_from_secret_key())]
    return MultiFernet(fernets)


def get_fernet() -> MultiFernet:
    return _fernet_for(
        getattr(settings, "FIELD_ENCRYPTION_KEY", "") or "", settings.SECRET_KEY
    )


def encrypt_value(value: str) -> str:
    if not value:
        return ""
    return get_fernet().encrypt(value.encode()).decode()


def decrypt_value(token: str) -> str:
    if not token:
        return ""
    try:
        return get_fernet().decrypt(token.encode()).decode()
    except InvalidToken:
        # Wrong/rotated key. Never surface ciphertext as if it were the secret.
        logger.error("Encrypted field could not be decrypted (check FIELD_ENCRYPTION_KEY).")
        return ""


class EncryptedTextField(models.TextField):
    """
    TextField stored as a Fernet token; Python side always sees plaintext.
    Not filterable/searchable by value (ciphertext is randomized per save).
    """

    def from_db_value(self, value, expression, connection):
        if value is None:
            return value
        return decrypt_value(value)

    def get_prep_value(self, value):
        value = super().get_prep_value(value)
        if value is None:
            return value
        return encrypt_value(str(value))
