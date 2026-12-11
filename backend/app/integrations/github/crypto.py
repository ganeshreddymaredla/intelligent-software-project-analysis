import base64
from dataclasses import dataclass
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import Settings, get_settings
from app.core.exceptions import AppException

AES_GCM_NONCE_BYTES = 12


class TokenEncryptionError(AppException):
    """Raised when token encryption/decryption configuration or operation fails."""

    def __init__(
        self,
        message: str = "GitHub credential security operation failed.",
        status_code: int = 500,
    ) -> None:
        super().__init__(message=message, status_code=status_code)


class TokenEncryptionConfigError(TokenEncryptionError):
    """Raised when encryption keys are missing or invalid."""

    def __init__(self, message: str = "GitHub token encryption is not properly configured.") -> None:
        super().__init__(message=message, status_code=503)


class TokenDecryptionError(TokenEncryptionError):
    """Raised when ciphertext fails authentication tag verification or uses an unknown key."""

    def __init__(self, message: str = "Stored GitHub credentials could not be verified.") -> None:
        super().__init__(message=message, status_code=500)


@dataclass(frozen=True)
class EncryptedTokenPayload:
    """Ciphertext paired with the key version required for future decryption or rotation."""

    ciphertext: str
    key_version: str


class VersionedTokenCipher:
    """AES-256-GCM authenticated cipher supporting multiple versioned encryption keys."""

    def __init__(self, keyring: dict[str, bytes], active_version: str) -> None:
        if not keyring:
            raise TokenEncryptionConfigError("Encryption keyring cannot be empty.")
        if active_version not in keyring:
            raise TokenEncryptionConfigError("Active encryption key version is not present in keyring.")
        self._keyring = {version: bytes(key) for version, key in keyring.items()}
        self._active_version = active_version

    @classmethod
    def from_settings(cls, settings: Settings | None = None) -> "VersionedTokenCipher":
        resolved = settings or get_settings()
        try:
            keyring, active_version = resolved.require_github_encryption_keyring()
        except ValueError as exc:
            raise TokenEncryptionConfigError(str(exc)) from exc
        return cls(keyring=keyring, active_version=active_version)

    @property
    def active_version(self) -> str:
        return self._active_version

    @staticmethod
    def _build_aad(key_version: str) -> bytes:
        return f"github-token:v:{key_version}".encode("utf-8")

    def encrypt(self, plaintext: str, key_version: str | None = None) -> EncryptedTokenPayload:
        """Encrypt a secret string using a unique 96-bit nonce and AES-256-GCM."""
        if not isinstance(plaintext, str) or not plaintext:
            raise TokenEncryptionError("Token plaintext must be a non-empty string.")

        version = key_version or self._active_version
        key = self._keyring.get(version)
        if key is None:
            raise TokenEncryptionConfigError(f"Unknown encryption key version '{version}'.")

        nonce = os.urandom(AES_GCM_NONCE_BYTES)
        aesgcm = AESGCM(key)
        ciphertext_with_tag = aesgcm.encrypt(
            nonce,
            plaintext.encode("utf-8"),
            self._build_aad(version),
        )
        encoded = base64.urlsafe_b64encode(nonce + ciphertext_with_tag).decode("ascii")
        return EncryptedTokenPayload(ciphertext=encoded, key_version=version)

    def decrypt(self, ciphertext: str, key_version: str) -> str:
        """Verify AES-256-GCM authentication tag and decrypt a stored credential."""
        if not isinstance(ciphertext, str) or not ciphertext:
            raise TokenDecryptionError("Encrypted credential payload is missing.")

        key = self._keyring.get(key_version)
        if key is None:
            raise TokenDecryptionError(
                f"Configured keyring lacks key version '{key_version}' needed to decrypt credential."
            )

        try:
            raw = base64.urlsafe_b64decode(ciphertext.encode("ascii"))
        except Exception as exc:
            raise TokenDecryptionError("Stored credential encoding is invalid.") from exc

        if len(raw) <= AES_GCM_NONCE_BYTES + 16:
            raise TokenDecryptionError("Stored credential payload is truncated.")

        nonce = raw[:AES_GCM_NONCE_BYTES]
        ciphertext_with_tag = raw[AES_GCM_NONCE_BYTES:]
        aesgcm = AESGCM(key)
        try:
            plaintext_bytes = aesgcm.decrypt(
                nonce,
                ciphertext_with_tag,
                self._build_aad(key_version),
            )
        except InvalidTag as exc:
            raise TokenDecryptionError() from exc

        return plaintext_bytes.decode("utf-8")

    def reencrypt(self, ciphertext: str, current_key_version: str) -> EncryptedTokenPayload:
        """Decrypt with an older key version and re-encrypt using the active key version."""
        plaintext = self.decrypt(ciphertext, current_key_version)
        return self.encrypt(plaintext, key_version=self._active_version)
