"""TASK-023: accounts – hashed invite / reset tokens, account closing, onboarding, last login.

Schema:
- `account_tokens` (new): single-use invite and password-reset links, stored as the SHA-256
  of the token only. The existing `invites` rows move into it (their codes are hashed, so an
  open invite keeps working) and `invites` is dropped.
- `users`: `last_login_at`, `deleted_at`, `purge_after` (all NULL on existing rows).
- `profiles`: `onboarding_done`. Existing profiles get TRUE (they never see the first-login
  steps); new profiles default to FALSE.

Plans, sessions, items and logs are not touched. Prints the number of rows changed.

Downgrade: `invites` comes back with the invites' history; their codes can't be recovered
from the hashes, so open invites are stored as expired.

Revision ID: 0015
Revises: 0014
"""

import hashlib
from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op
from fastapi_users_db_sqlalchemy.generics import GUID, TIMESTAMPAware

revision: str = "0015"
down_revision: str | Sequence[str] | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def upgrade() -> None:
    conn = op.get_bind()
    op.create_table(
        "account_tokens",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("kind", sa.String(length=8), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=True),
        sa.Column("note", sa.String(length=80), nullable=True),
        sa.Column("user_id", GUID(), nullable=True),
        sa.Column("created_by", GUID(), nullable=True),
        sa.Column("created_at", TIMESTAMPAware(timezone=True), nullable=False),
        sa.Column("expires_at", TIMESTAMPAware(timezone=True), nullable=False),
        sa.Column("used_at", TIMESTAMPAware(timezone=True), nullable=True),
        sa.Column("used_by", GUID(), nullable=True),
        sa.Column("revoked_at", TIMESTAMPAware(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["used_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash"),
    )
    op.create_index("ix_account_tokens_user_id", "account_tokens", ["user_id"])

    # the invites, with their codes hashed (an open invite's code keeps working)
    tokens = sa.table(
        "account_tokens",
        sa.column("kind"), sa.column("token_hash"), sa.column("email"),
        sa.column("created_by", GUID()), sa.column("created_at", TIMESTAMPAware(timezone=True)),
        sa.column("expires_at", TIMESTAMPAware(timezone=True)),
        sa.column("used_at", TIMESTAMPAware(timezone=True)), sa.column("used_by", GUID()),
    )  # fmt: skip
    invites = sa.table(
        "invites",
        sa.column("code"), sa.column("email"), sa.column("created_by", GUID()),
        sa.column("created_at", TIMESTAMPAware(timezone=True)),
        sa.column("expires_at", TIMESTAMPAware(timezone=True)),
        sa.column("used_at", TIMESTAMPAware(timezone=True)), sa.column("used_by", GUID()),
    )  # fmt: skip
    rows = conn.execute(sa.select(invites)).mappings().all()
    if rows:
        op.bulk_insert(tokens, [
            {"kind": "invite", "token_hash": _hash(r["code"]), "email": r["email"],
             "created_by": r["created_by"], "created_at": r["created_at"],
             "expires_at": r["expires_at"], "used_at": r["used_at"], "used_by": r["used_by"]}
            for r in rows
        ])  # fmt: skip
    op.drop_table("invites")

    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("last_login_at", TIMESTAMPAware(timezone=True), nullable=True))
        batch.add_column(sa.Column("deleted_at", TIMESTAMPAware(timezone=True), nullable=True))
        batch.add_column(sa.Column("purge_after", TIMESTAMPAware(timezone=True), nullable=True))

    # existing profiles: done (TRUE); then the default for new profiles becomes FALSE
    with op.batch_alter_table("profiles") as batch:
        batch.add_column(
            sa.Column("onboarding_done", sa.Boolean(), nullable=False, server_default=sa.true())
        )
    with op.batch_alter_table("profiles") as batch:
        batch.alter_column("onboarding_done", server_default=sa.false())
    profiles = conn.execute(sa.text("SELECT count(*) FROM profiles")).scalar()
    print(f"0015: {len(rows)} invite(s) moved to account_tokens (codes hashed); "
          f"onboarding_done = true on {profiles} existing profile(s)")  # fmt: skip


def downgrade() -> None:
    conn = op.get_bind()
    op.create_table(
        "invites",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=True),
        sa.Column("created_by", GUID(), nullable=True),
        sa.Column("created_at", TIMESTAMPAware(timezone=True), nullable=False),
        sa.Column("expires_at", TIMESTAMPAware(timezone=True), nullable=False),
        sa.Column("used_at", TIMESTAMPAware(timezone=True), nullable=True),
        sa.Column("used_by", GUID(), nullable=True),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["used_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code"),
    )
    tokens = sa.table(
        "account_tokens",
        sa.column("id"), sa.column("kind"), sa.column("email"), sa.column("created_by", GUID()),
        sa.column("created_at", TIMESTAMPAware(timezone=True)),
        sa.column("expires_at", TIMESTAMPAware(timezone=True)),
        sa.column("used_at", TIMESTAMPAware(timezone=True)), sa.column("used_by", GUID()),
    )  # fmt: skip
    rows = (
        conn.execute(sa.select(tokens).where(tokens.c.kind == "invite").order_by(tokens.c.id))
        .mappings()
        .all()
    )
    now = datetime.now(UTC)
    invites = sa.table(
        "invites",
        sa.column("code"), sa.column("email"), sa.column("created_by", GUID()),
        sa.column("created_at", TIMESTAMPAware(timezone=True)),
        sa.column("expires_at", TIMESTAMPAware(timezone=True)),
        sa.column("used_at", TIMESTAMPAware(timezone=True)), sa.column("used_by", GUID()),
    )  # fmt: skip
    if rows:
        op.bulk_insert(invites, [
            {"code": f"migrated-{r['id']}", "email": r["email"], "created_by": r["created_by"],
             "created_at": r["created_at"],
             # the code is gone: an open (or revoked) invite comes back expired
             "expires_at": r["expires_at"] if r["used_at"] else min(r["expires_at"], now),
             "used_at": r["used_at"], "used_by": r["used_by"]}
            for r in rows
        ])  # fmt: skip
    op.drop_index("ix_account_tokens_user_id", table_name="account_tokens")
    op.drop_table("account_tokens")
    with op.batch_alter_table("profiles") as batch:
        batch.drop_column("onboarding_done")
    with op.batch_alter_table("users") as batch:
        batch.drop_column("purge_after")
        batch.drop_column("deleted_at")
        batch.drop_column("last_login_at")
