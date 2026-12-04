"""
TradingFirm — PocketTrading's settings (spec docs/specs/pocket-trading.md §2).

Every field is a compose line on both blocks (S24, `tests/test_config.py`). What is never here, by design (mail 003
point 2, R5): a Redis URL, any `*_TOKEN`, a vendor or model key, the main database role's password. A test walks this
class and both compose blocks for those names.
"""

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=None, extra="ignore")

    service_name: str = "pocket"
    #: The public https address the links are made with (the Funnel address on the Mac) — R14: on a VPS only this
    #: changes. Empty: `/health` is degraded and the links script refuses to make a link.
    pocket_public_url: str = ""
    #: The `pocket_app` / `pocket_dev` role's URL (spec §9.4); written into .env by scripts/pocket_secrets.sh.
    pocket_database_url: SecretStr = SecretStr("")
    #: VAPID (RFC 8292): the P-256 private scalar and public point, base64url without padding.
    pocket_vapid_private_key: SecretStr = SecretStr("")
    pocket_vapid_public_key: str = ""
    #: The VAPID `sub` claim: `mailto:` or `https:` (Apple accepts either, spec §14).
    pocket_vapid_subject: str = ""
    scanner_url: str = ""
    #: Read by nothing since mail 021 (no scorer reads, no result lines); kept so both compose blocks and the twin's
    #: lock stay as chunk 1 made them. A later part that shows results reads it again.
    scorer_url: str = ""
    regime_url: str = ""
    #: The poller's switch (spec §8.6): prod true from its go, the twin false.
    pocket_events_enabled: bool = False
    pocket_public_port: int = 8008
    pocket_internal_port: int = 8009


settings = Settings()
