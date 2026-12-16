
from datetime import datetime, timezone
from decimal import Decimal

from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
from sqlalchemy import CheckConstraint, Index

from extensions import db


def utc_now():
    return datetime.now(timezone.utc)


class AdminUser(UserMixin, db.Model):
    __tablename__ = "admin_users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False, index=True)
    email = db.Column(db.String(150), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)

    full_name = db.Column(db.String(150), nullable=False)
    role = db.Column(db.String(30), nullable=False, default="admin")
    is_active = db.Column(db.Boolean, nullable=False, default=True)

    created_at = db.Column(db.DateTime(timezone=True), default=utc_now, nullable=False)
    last_login_at = db.Column(db.DateTime(timezone=True))

    def set_password(self, password):
        if not password or len(password) < 12:
            raise ValueError("Password must contain at least 12 characters.")

        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    def get_id(self):
        return str(self.id)


class Customer(db.Model):
    __tablename__ = "customers"

    id = db.Column(db.Integer, primary_key=True)

    customer_number = db.Column(db.String(40), unique=True, nullable=False, index=True)
    full_name = db.Column(db.String(150), nullable=False)
    phone = db.Column(db.String(30), nullable=False, index=True)
    email = db.Column(db.String(150), unique=True)

    address = db.Column(db.String(255))
    national_id_reference = db.Column(db.String(100))

    status = db.Column(db.String(30), nullable=False, default="active")
    notes = db.Column(db.Text)

    created_at = db.Column(db.DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at = db.Column(db.DateTime(timezone=True), default=utc_now, onupdate=utc_now)

    subscriptions = db.relationship(
        "Subscription",
        back_populates="customer",
        cascade="all, delete-orphan"
    )

    invoices = db.relationship(
        "Invoice",
        back_populates="customer"
    )

    payments = db.relationship(
        "Payment",
        back_populates="customer"
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('active', 'inactive', 'suspended')",
            name="ck_customer_status"
        ),
    )


class InternetPlan(db.Model):
    __tablename__ = "internet_plans"

    id = db.Column(db.Integer, primary_key=True)

    name = db.Column(db.String(100), unique=True, nullable=False)
    description = db.Column(db.Text)

    price = db.Column(db.Numeric(12, 2), nullable=False)
    duration_days = db.Column(db.Integer, nullable=False)

    download_speed_mbps = db.Column(db.Integer, nullable=False)
    upload_speed_mbps = db.Column(db.Integer, nullable=False)

    access_type = db.Column(db.String(20), nullable=False, default="pppoe")
    router_profile = db.Column(db.String(100))

    is_active = db.Column(db.Boolean, nullable=False, default=True)

    created_at = db.Column(db.DateTime(timezone=True), default=utc_now, nullable=False)

    subscriptions = db.relationship(
        "Subscription",
        back_populates="plan"
    )

    __table_args__ = (
        CheckConstraint("price >= 0", name="ck_plan_price_nonnegative"),
        CheckConstraint("duration_days > 0", name="ck_plan_duration_positive"),
        CheckConstraint("download_speed_mbps > 0", name="ck_plan_download_positive"),
        CheckConstraint("upload_speed_mbps > 0", name="ck_plan_upload_positive"),
        CheckConstraint(
            "access_type IN ('pppoe', 'hotspot')",
            name="ck_plan_access_type"
        ),
    )


class Subscription(db.Model):
    __tablename__ = "subscriptions"

    id = db.Column(db.Integer, primary_key=True)

    customer_id = db.Column(
        db.Integer,
        db.ForeignKey("customers.id"),
        nullable=False,
        index=True
    )

    plan_id = db.Column(
        db.Integer,
        db.ForeignKey("internet_plans.id"),
        nullable=False
    )

    username = db.Column(db.String(100), unique=True, index=True)
    credential_secret = db.Column(db.Text)

    status = db.Column(db.String(30), nullable=False, default="pending")

    start_date = db.Column(db.DateTime(timezone=True))
    expiry_date = db.Column(db.DateTime(timezone=True))

    router_reference = db.Column(db.String(150))
    router_sync_status = db.Column(db.String(30), default="not_synced")

    created_at = db.Column(db.DateTime(timezone=True), default=utc_now, nullable=False)

    customer = db.relationship(
        "Customer",
        back_populates="subscriptions"
    )

    plan = db.relationship(
        "InternetPlan",
        back_populates="subscriptions"
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'active', 'suspended', 'expired', 'cancelled')",
            name="ck_subscription_status"
        ),
    )


class Invoice(db.Model):
    __tablename__ = "invoices"

    id = db.Column(db.Integer, primary_key=True)

    invoice_number = db.Column(db.String(50), unique=True, nullable=False, index=True)

    customer_id = db.Column(
        db.Integer,
        db.ForeignKey("customers.id"),
        nullable=False,
        index=True
    )

    subscription_id = db.Column(
        db.Integer,
        db.ForeignKey("subscriptions.id")
    )

    amount = db.Column(db.Numeric(12, 2), nullable=False)
    amount_paid = db.Column(db.Numeric(12, 2), nullable=False, default=Decimal("0.00"))

    currency = db.Column(db.String(3), nullable=False, default="KES")

    status = db.Column(db.String(30), nullable=False, default="unpaid")

    issue_date = db.Column(db.DateTime(timezone=True), default=utc_now, nullable=False)
    due_date = db.Column(db.DateTime(timezone=True))
    paid_at = db.Column(db.DateTime(timezone=True))

    description = db.Column(db.Text)

    created_at = db.Column(db.DateTime(timezone=True), default=utc_now, nullable=False)

    customer = db.relationship(
        "Customer",
        back_populates="invoices"
    )

    payments = db.relationship(
        "Payment",
        back_populates="invoice"
    )

    __table_args__ = (
        CheckConstraint("amount >= 0", name="ck_invoice_amount_nonnegative"),
        CheckConstraint("amount_paid >= 0", name="ck_invoice_paid_nonnegative"),
        CheckConstraint(
            "status IN ('unpaid', 'partially_paid', 'paid', 'cancelled', 'overdue')",
            name="ck_invoice_status"
        ),
    )

    @property
    def balance(self):
        return max(
            Decimal("0.00"),
            Decimal(self.amount or 0) - Decimal(self.amount_paid or 0)
        )


class Payment(db.Model):
    __tablename__ = "payments"

    id = db.Column(db.Integer, primary_key=True)

    customer_id = db.Column(
        db.Integer,
        db.ForeignKey("customers.id"),
        nullable=False,
        index=True
    )

    invoice_id = db.Column(
        db.Integer,
        db.ForeignKey("invoices.id"),
        nullable=False,
        index=True
    )

    amount = db.Column(db.Numeric(12, 2), nullable=False)
    currency = db.Column(db.String(3), nullable=False, default="KES")

    method = db.Column(db.String(30), nullable=False)
    status = db.Column(db.String(30), nullable=False, default="pending")

    phone_number = db.Column(db.String(30))

    checkout_request_id = db.Column(
        db.String(150),
        unique=True,
        index=True
    )

    merchant_request_id = db.Column(db.String(150))
    mpesa_receipt_number = db.Column(db.String(50), unique=True)

    transaction_reference = db.Column(db.String(150))

    initiated_at = db.Column(db.DateTime(timezone=True), default=utc_now, nullable=False)
    completed_at = db.Column(db.DateTime(timezone=True))

    failure_reason = db.Column(db.Text)

    customer = db.relationship(
        "Customer",
        back_populates="payments"
    )

    invoice = db.relationship(
        "Invoice",
        back_populates="payments"
    )

    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_payment_amount_positive"),
        CheckConstraint(
            "method IN ('mpesa', 'cash', 'bank', 'manual')",
            name="ck_payment_method"
        ),
        CheckConstraint(
            "status IN ('pending', 'completed', 'failed', 'cancelled')",
            name="ck_payment_status"
        ),
    )


class BusinessSettings(db.Model):
    __tablename__ = "business_settings"

    id = db.Column(db.Integer, primary_key=True)

    business_name = db.Column(db.String(150), nullable=False)
    business_phone = db.Column(db.String(30))
    business_email = db.Column(db.String(150))
    business_address = db.Column(db.String(255))

    currency = db.Column(db.String(3), nullable=False, default="KES")
    timezone = db.Column(db.String(80), nullable=False, default="Africa/Nairobi")

    setup_completed = db.Column(db.Boolean, nullable=False, default=False)

    updated_at = db.Column(
        db.DateTime(timezone=True),
        default=utc_now,
        onupdate=utc_now
    )


class AuditLog(db.Model):
    __tablename__ = "audit_logs"

    id = db.Column(db.Integer, primary_key=True)

    admin_id = db.Column(
        db.Integer,
        db.ForeignKey("admin_users.id")
    )

    action = db.Column(db.String(100), nullable=False)
    entity_type = db.Column(db.String(80))
    entity_id = db.Column(db.String(80))

    description = db.Column(db.Text)
    ip_address = db.Column(db.String(45))

    created_at = db.Column(db.DateTime(timezone=True), default=utc_now, nullable=False)

    admin = db.relationship("AdminUser")
