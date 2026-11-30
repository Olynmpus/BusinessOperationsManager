import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    JSON,
    String,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utc_now():
    return datetime.now(timezone.utc)


def new_id():
    return str(uuid.uuid4())


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=new_id
    )

    username: Mapped[str] = mapped_column(
        String(100), unique=True, nullable=False, index=True
    )

    display_name: Mapped[str] = mapped_column(
        String(150), nullable=False
    )

    password_hash: Mapped[str] = mapped_column(
        String(255), nullable=False
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, nullable=False
    )

    must_change_password: Mapped[bool] = mapped_column(
        Boolean, default=True, nullable=False
    )

    failed_login_attempts: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False
    )

    locked_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    password_changed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    last_login_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class Role(Base):
    __tablename__ = "roles"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=new_id
    )

    name: Mapped[str] = mapped_column(
        String(100), unique=True, nullable=False
    )

    description: Mapped[str] = mapped_column(
        String(255), nullable=False
    )

    is_system_role: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )


class Permission(Base):
    __tablename__ = "permissions"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=new_id
    )

    code: Mapped[str] = mapped_column(
        String(150), unique=True, nullable=False
    )

    module: Mapped[str] = mapped_column(
        String(100), nullable=False
    )

    action: Mapped[str] = mapped_column(
        String(100), nullable=False
    )

    description: Mapped[str] = mapped_column(
        String(255), nullable=False
    )


class UserRole(Base):
    __tablename__ = "user_roles"

    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True
    )

    role_id: Mapped[str] = mapped_column(
        ForeignKey("roles.id", ondelete="CASCADE"),
        primary_key=True
    )

    assigned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    assigned_by_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class RolePermission(Base):
    __tablename__ = "role_permissions"

    role_id: Mapped[str] = mapped_column(
        ForeignKey("roles.id", ondelete="CASCADE"),
        primary_key=True
    )

    permission_id: Mapped[str] = mapped_column(
        ForeignKey("permissions.id", ondelete="CASCADE"),
        primary_key=True
    )
    granted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    granted_by_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class UserPermission(Base):
    __tablename__ = "user_permissions"

    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True
    )

    permission_id: Mapped[str] = mapped_column(
        ForeignKey("permissions.id", ondelete="CASCADE"),
        primary_key=True
    )

    allowed: Mapped[bool] = mapped_column(
        Boolean, nullable=False
    )

    reason: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )

    granted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    granted_by_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now,
        onupdate=utc_now, nullable=False
    )


class UserSession(Base):
    __tablename__ = "user_sessions"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=new_id
    )

    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False, index=True
    )

    token_hash: Mapped[str] = mapped_column(
        String(255), unique=True, nullable=False
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )

    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=new_id
    )

    actor_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True, index=True
    )

    event_type: Mapped[str] = mapped_column(
        String(100), nullable=False
    )

    entity_type: Mapped[str] = mapped_column(
        String(100), nullable=False
    )

    entity_id: Mapped[str | None] = mapped_column(
        String(100), nullable=True
    )

    details: Mapped[dict] = mapped_column(
        JSON, default=dict, nullable=False
    )

    success: Mapped[bool] = mapped_column(
        Boolean, default=True, nullable=False
    )

    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

class Business(Base):
    __tablename__ = "businesses"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=new_id
    )

    legal_name: Mapped[str] = mapped_column(
        String(200), nullable=False
    )

    trading_name: Mapped[str | None] = mapped_column(
        String(200), nullable=True
    )

    abn: Mapped[str | None] = mapped_column(
        String(11), nullable=True
    )

    business_email: Mapped[str | None] = mapped_column(
        String(254), nullable=True
    )

    phone: Mapped[str | None] = mapped_column(
        String(50), nullable=True
    )

    website: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )

    business_address: Mapped[dict | None] = mapped_column(
        JSON, nullable=True
    )

    created_by_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        onupdate=utc_now,
        nullable=False
    )

class Client(Base):
    __tablename__ = "clients"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=new_id
    )

    client_type: Mapped[str] = mapped_column(
        String(20), nullable=False
    )

    legal_name: Mapped[str] = mapped_column(
        String(200), nullable=False
    )

    trading_name: Mapped[str | None] = mapped_column(
        String(200), nullable=True
    )

    country_code: Mapped[str] = mapped_column(
        String(2), nullable=False
    )

    business_identifier: Mapped[str | None] = mapped_column(
        String(100), nullable=True
    )

    identifier_type: Mapped[str | None] = mapped_column(
        String(50), nullable=True
    )

    email: Mapped[str | None] = mapped_column(
        String(254), nullable=True
    )

    phone: Mapped[str | None] = mapped_column(
        String(50), nullable=True
    )

    website: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )

    billing_address: Mapped[dict | None] = mapped_column(
        JSON, nullable=True
    )

    notes: Mapped[str | None] = mapped_column(
        String(5000), nullable=True
    )

    created_by_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        onupdate=utc_now,
        nullable=False
    )


class Contact(Base):
    __tablename__ = "contacts"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=new_id
    )

    client_id: Mapped[str] = mapped_column(
        ForeignKey("clients.id", ondelete="RESTRICT"),
        nullable=False,
        index=True
    )

    first_name: Mapped[str] = mapped_column(
        String(100), nullable=False
    )

    last_name: Mapped[str] = mapped_column(
        String(100), nullable=False
    )

    job_title: Mapped[str | None] = mapped_column(
        String(150), nullable=True
    )

    email: Mapped[str | None] = mapped_column(
        String(254), nullable=True
    )

    phone: Mapped[str | None] = mapped_column(
        String(50), nullable=True
    )

    is_primary: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )

    notes: Mapped[str | None] = mapped_column(
        String(5000), nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        onupdate=utc_now,
        nullable=False
    )

class Engagement(Base):
    __tablename__ = "engagements"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=new_id
    )

    client_id: Mapped[str] = mapped_column(
        ForeignKey("clients.id", ondelete="RESTRICT"),
        nullable=False,
        index=True
    )

    reference: Mapped[str] = mapped_column(
        String(50), unique=True, nullable=False
    )

    name: Mapped[str] = mapped_column(
        String(200), nullable=False
    )

    description: Mapped[str | None] = mapped_column(
        String(5000), nullable=True
    )

    start_date: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    end_date: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    agreed_budget: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )

    budget_currency: Mapped[str] = mapped_column(
        String(3), default="AUD", nullable=False
    )

    status: Mapped[str] = mapped_column(
        String(20), default="planning", nullable=False
    )

    notes: Mapped[str | None] = mapped_column(
        String(5000), nullable=True
    )

    created_by_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        onupdate=utc_now,
        nullable=False
    )


class EngagementFundTransaction(Base):
    __tablename__ = "engagement_fund_transactions"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=new_id
    )

    engagement_id: Mapped[str] = mapped_column(
        ForeignKey("engagements.id", ondelete="RESTRICT"),
        nullable=False,
        index=True
    )

    transaction_type: Mapped[str] = mapped_column(
        String(20), nullable=False
    )

    amount_minor_units: Mapped[int] = mapped_column(
        Integer, nullable=False
    )

    currency: Mapped[str] = mapped_column(
        String(3), nullable=False
    )

    transaction_date: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )

    payment_reference: Mapped[str | None] = mapped_column(
        String(150), nullable=True
    )

    evidence_reference: Mapped[str | None] = mapped_column(
        String(500), nullable=True
    )

    notes: Mapped[str | None] = mapped_column(
        String(5000), nullable=True
    )

    created_by_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


class ParticipantPayment(Base):
    __tablename__ = "participant_payments"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=new_id
    )

    engagement_id: Mapped[str] = mapped_column(
        ForeignKey("engagements.id", ondelete="RESTRICT"),
        nullable=False,
        index=True
    )

    participant_reference: Mapped[str] = mapped_column(
        String(100), nullable=False
    )

    payment_source: Mapped[str] = mapped_column(
        String(20), nullable=False
    )

    amount_minor_units: Mapped[int] = mapped_column(
        Integer, nullable=False
    )

    currency: Mapped[str] = mapped_column(
        String(3), nullable=False
    )

    status: Mapped[str] = mapped_column(
        String(20), default="planned", nullable=False
    )

    authorised_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    paid_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    payment_reference: Mapped[str | None] = mapped_column(
        String(150), nullable=True
    )

    evidence_reference: Mapped[str | None] = mapped_column(
        String(500), nullable=True
    )

    notes: Mapped[str | None] = mapped_column(
        String(5000), nullable=True
    )

    created_by_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        onupdate=utc_now,
        nullable=False
    )