"""Local user management CLI (Phase 2 recovery escape hatch).

Run inside the container (no SMTP required):

    docker exec crosspilot python -m cli reset-password <email> [--password <pw>]
    docker exec crosspilot python -m cli promote-admin <email>

``reset-password`` generates a random password when ``--password`` is
omitted, hashes it with Argon2id, updates ``users.password_hash`` and
revokes every active refresh token for that account.
``promote-admin`` grants the admin role and beta approval.
``prune`` runs the retention cleanup (issue #29) on demand: expired/revoked
refresh tokens, expired rate-limit windows, old regeneration events and
legacy orphan shared workouts, in bounded batches.
``rotate-ai-key`` (issue #36) re-encrypts the stored AI provider key
(``app_settings`` row ``ai_config``) after a key rotation:

    python -m cli rotate-ai-key --from-key <old-AI_ENCRYPTION_KEY-or-SECRET_KEY> \
        [--to-key <new-AI_ENCRYPTION_KEY>]

When ``--to-key`` is omitted, the key currently configured in the
environment is used (``AI_ENCRYPTION_KEY`` falling back to ``SECRET_KEY``).
Run it once after rotating the encryption key so previously encrypted keys
keep working.
"""

from __future__ import annotations

import argparse
import secrets
import string
import sys
from datetime import datetime, timezone
from typing import Optional

from db.session import get_db_session
from db.models import AppSetting, User
from services.auth_service import (
    hash_password,
    revoke_all_refresh_tokens,
)


def cmd_reset_password(email: str, password: str | None) -> int:
    """Set a new password for the account, revoking existing sessions."""
    new_password = password
    if not new_password:
        alphabet = string.ascii_letters + string.digits
        new_password = "".join(secrets.choice(alphabet) for _ in range(16))

    hashed = hash_password(new_password)
    with get_db_session() as session:
        user = (
            session.query(User)
            .filter(User.email == email.strip().lower())
            .one_or_none()
        )
        if user is None:
            print(f"Error: no account found for email: {email}", file=sys.stderr)
            return 1
        user_id = user.id
        user_email = user.email
        user.password_hash = hashed
        # Invalidate outstanding access tokens (tv claim no longer matches).
        user.token_version = (user.token_version or 0) + 1
        session.commit()

    revoke_all_refresh_tokens(user_id)

    if password:
        print(f"Password updated for {user_email}.")
    else:
        print(f"Temporary password for {user_email}: {new_password}")
    return 0


def cmd_promote_admin(email: str) -> int:
    """Grant the admin role (and beta approval) to an account."""
    with get_db_session() as session:
        user = (
            session.query(User)
            .filter(User.email == email.strip().lower())
            .one_or_none()
        )
        if user is None:
            print(f"Error: no account found for email: {email}", file=sys.stderr)
            return 1
        user.role = "admin"
        user.beta_approved = True
        user_email = user.email
        session.commit()

    print(f"{user_email} is now an admin.")
    return 0


def cmd_prune(dry_run: bool, batch_size: Optional[int]) -> int:
    """Run the retention cleanup (issue #29) and print per-table counts."""
    from services.retention_service import run_retention_cleanup

    try:
        report = run_retention_cleanup(batch_size=batch_size, dry_run=dry_run)
    except Exception as exc:
        print(f"Error: retention cleanup failed: {exc}", file=sys.stderr)
        return 1
    label = "would delete (dry run)" if dry_run else "deleted"
    for table, count in report.as_dict().items():
        print(f"{table}: {label} {count}")
    if report.disabled_rules:
        print(f"Rules kept forever (days=0): {', '.join(report.disabled_rules)}")
    return 0


class _RotateDecryptError(Exception):
    """Raised internally when --from-key cannot decrypt the stored key."""


def cmd_rotate_ai_key(from_key: str, to_key: Optional[str]) -> int:
    """Re-encrypt the stored AI provider key after an encryption-key rotation.

    Decrypts ``app_settings.ai_config.api_key_encrypted`` with the old key
    and re-encrypts it with the new key (``--to-key`` or, when omitted, the
    currently configured ``AI_ENCRYPTION_KEY`` / ``SECRET_KEY``) inside a
    single DB transaction (issued #36).
    """
    from config import get_settings
    from services.ai_settings_service import AI_SETTINGS_KEY, fernet_from_secret

    from_key = (from_key or "").strip()
    if not from_key:
        print(
            "Error: --from-key is required (the AI_ENCRYPTION_KEY or SECRET_KEY "
            "the stored AI API key was encrypted with).",
            file=sys.stderr,
        )
        return 1

    settings = get_settings()
    new_secret = (to_key or "").strip() or settings.ai_encryption_key or settings.secret_key or ""
    if not new_secret:
        print(
            "Error: no --to-key given and no AI_ENCRYPTION_KEY/SECRET_KEY is "
            "configured in the environment.",
            file=sys.stderr,
        )
        return 1
    if len(new_secret) < 32:
        print(
            "Error: the new AI encryption key must be at least 32 characters.",
            file=sys.stderr,
        )
        return 1

    old_fernet = fernet_from_secret(from_key)
    new_fernet = fernet_from_secret(new_secret)

    try:
        with get_db_session() as session:
            row = session.get(AppSetting, AI_SETTINGS_KEY)
            if row is None or not isinstance(row.value_json, dict):
                print("No AI settings row found; nothing to re-encrypt.")
                return 0
            encrypted = row.value_json.get("api_key_encrypted")
            if not isinstance(encrypted, str) or not encrypted:
                print("AI settings row has no encrypted API key; nothing to re-encrypt.")
                return 0
            try:
                plaintext = old_fernet.decrypt(encrypted.encode("utf-8")).decode("utf-8")
            except Exception as exc:  # InvalidToken / ValueError / TypeError
                raise _RotateDecryptError(str(exc)) from exc
            row.value_json = {
                **row.value_json,
                "api_key_encrypted": new_fernet.encrypt(plaintext.encode("utf-8")).decode("utf-8"),
            }
            row.updated_at = datetime.now(timezone.utc)
            # get_db_session commits on success and rolls back on error.
    except _RotateDecryptError:
        print(
            "Error: decryption with --from-key failed. The stored AI API key "
            "was not encrypted with that key (transaction rolled back, "
            "nothing changed).",
            file=sys.stderr,
        )
        return 1

    print("Stored AI provider API key re-encrypted with the new key.")
    return 0


def main(argv: list[str] | None = None) -> int:
    """Entry point for ``python -m cli``."""
    parser = argparse.ArgumentParser(prog="cli", description="CrossPilot user management")
    sub = parser.add_subparsers(dest="command", required=True)

    p_reset = sub.add_parser("reset-password", help="Set a new password for an account")
    p_reset.add_argument("email")
    p_reset.add_argument("--password", default=None, help="New password (random when omitted)")

    p_promote = sub.add_parser("promote-admin", help="Grant the admin role to an account")
    p_promote.add_argument("email")

    p_prune = sub.add_parser(
        "prune",
        aliases=["cleanup-retention"],
        help="Run the retention cleanup (expired tokens, windows, events, legacy shares)",
    )
    p_prune.add_argument(
        "--dry-run",
        action="store_true",
        help="Report the rows that would be deleted without deleting anything",
    )
    p_prune.add_argument(
        "--batch-size",
        type=int,
        default=None,
        help="Rows per DELETE batch (overrides RETENTION_BATCH_SIZE)",
    )

    p_rotate = sub.add_parser(
        "rotate-ai-key",
        help="Re-encrypt the stored AI provider key after rotating the encryption key",
    )
    p_rotate.add_argument(
        "--from-key",
        required=True,
        help="Previous AI_ENCRYPTION_KEY (or SECRET_KEY) the stored key was encrypted with",
    )
    p_rotate.add_argument(
        "--to-key",
        default=None,
        help="New AI_ENCRYPTION_KEY (default: the AI_ENCRYPTION_KEY/SECRET_KEY from the environment)",
    )

    args = parser.parse_args(argv)

    if args.command == "reset-password":
        if args.password and len(args.password) < 8:
            print("Error: password must be at least 8 characters.", file=sys.stderr)
            return 1
        return cmd_reset_password(args.email, args.password)
    if args.command == "promote-admin":
        return cmd_promote_admin(args.email)
    if args.command in ("prune", "cleanup-retention"):
        if args.batch_size is not None and args.batch_size < 1:
            print("Error: --batch-size must be >= 1.", file=sys.stderr)
            return 1
        return cmd_prune(dry_run=args.dry_run, batch_size=args.batch_size)
    if args.command == "rotate-ai-key":
        return cmd_rotate_ai_key(args.from_key, args.to_key)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
