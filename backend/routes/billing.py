from datetime import datetime, timedelta, timezone
from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify
from flask_login import login_required
from extensions import db
from models import Customer, Subscription, Payment, Package

billing_bp = Blueprint("billing", __name__, url_prefix="/billing")

def now():
    return datetime.now(timezone.utc)

@billing_bp.route("/")
@login_required
def index():
    # Real data: all subscriptions + payments
    subscriptions = Subscription.query.order_by(Subscription.end_date.asc()).all()
    payments = Payment.query.order_by(Payment.created_at.desc()).limit(50).all()

    # Real stats for billing page
    total_collected = db.session.query(db.func.sum(Payment.amount)).filter_by(status="completed").scalar() or 0
    pending_count = Payment.query.filter_by(status="pending").count()
    expired_count = Subscription.query.filter(Subscription.end_date < now(), Subscription.status == "active").count()

    return render_template("billing/index.html",
        subscriptions=subscriptions,
        payments=payments,
        total_collected=total_collected,
        pending_count=pending_count,
        expired_count=expired_count
    )

@billing_bp.route("/generate/<int:customer_id>", methods=["POST"])
@login_required
def generate_invoice(customer_id):
    customer = Customer.query.get_or_404(customer_id)
    sub = Subscription.query.filter_by(customer_id=customer_id, status="active").order_by(Subscription.id.desc()).first()

    if not sub:
        flash("Customer has no active subscription.", "danger")
        return redirect(url_for("billing.index"))

    # Create pending payment = invoice
    payment = Payment(
        customer_id=customer.id,
        subscription_id=sub.id,
        amount=sub.package.price,
        method="MPESA",
        status="pending"
    )
    db.session.add(payment)
    db.session.commit()
    flash(f"Invoice of KES {sub.package.price} created for {customer.full_name}", "success")
    return redirect(url_for("billing.index"))

@billing_bp.route("/confirm-payment/<int:payment_id>", methods=["POST"])
@login_required
def confirm_payment(payment_id):
    payment = Payment.query.get_or_404(payment_id)
    mpesa_code = request.form.get("mpesa_code", "").strip().upper()

    if not mpesa_code:
        flash("Enter M-Pesa code.", "danger")
        return redirect(url_for("billing.index"))

    # Check duplicate code - prevents fraud
    exists = Payment.query.filter_by(mpesa_code=mpesa_code).first()
    if exists:
        flash("This M-Pesa code was already used!", "danger")
        return redirect(url_for("billing.index"))

    payment.mpesa_code = mpesa_code
    payment.status = "completed"
    payment.created_at = now()

    # REAL LOGIC: Extend subscription
    sub = Subscription.query.get(payment.subscription_id)
    if sub:
        # If expired, start from now. If still active, add to end date.
        base = sub.end_date if sub.end_date > now() else now()
        sub.end_date = base + timedelta(days=sub.package.duration_days)
        sub.status = "active"
        # Also reactivate customer
        customer = Customer.query.get(payment.customer_id)
        if customer:
            customer.status = "active"

    db.session.commit()
    flash(f"Payment KES {payment.amount} confirmed! Subscription extended.", "success")
    return redirect(url_for("billing.index"))

@billing_bp.route("/api/stats")
@login_required
def stats_api():
    # For dashboard charts - real data
    today = now().replace(hour=0, minute=0, second=0, microsecond=0)
    today_total = db.session.query(db.func.sum(Payment.amount)).filter(Payment.status=="completed", Payment.created_at >= today).scalar() or 0
    month_total = db.session.query(db.func.sum(Payment.amount)).filter_by(status="completed").scalar() or 0
    return jsonify({
        "today": float(today_total),
        "total": float(month_total),
        "pending": Payment.query.filter_by(status="pending").count()
    })