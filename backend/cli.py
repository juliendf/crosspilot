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
"""

from __future__ import annotations

import argparse
import secrets
import string
import sys
from typing import Optional

from db.session import get_db_session
from db.models import User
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
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
