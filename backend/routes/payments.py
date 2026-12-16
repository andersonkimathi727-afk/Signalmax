from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify
from flask_login import login_required
from extensions import db
from models import Customer, Payment, Subscription
from datetime import datetime, timezone, timedelta

payments_bp = Blueprint("payments", __name__, url_prefix="/payments")

def now():
    return datetime.now(timezone.utc)

@payments_bp.route("/")
@login_required
def index():
    status = request.args.get("status", "all")
    search = request.args.get("search", "").strip()

    query = Payment.query
    if status != "all":
        query = query.filter_by(status=status)
    if search:
        # Search by mpesa code or customer phone
        query = query.join(Customer).filter(
            (Payment.mpesa_code.ilike(f"%{search}%")) |
            (Customer.phone.ilike(f"%{search}%")) |
            (Customer.full_name.ilike(f"%{search}%"))
        )

    payments = query.order_by(Payment.created_at.desc()).limit(100).all()
    total_completed = db.session.query(db.func.sum(Payment.amount)).filter_by(status="completed").scalar() or 0
    total_pending = db.session.query(db.func.sum(Payment.amount)).filter_by(status="pending").scalar() or 0

    return render_template("payments/index.html",
        payments=payments,
        total_completed=float(total_completed),
        total_pending=float(total_pending),
        status=status, search=search
    )

@payments_bp.route("/record", methods=["GET", "POST"])
@login_required
def record():
    customers = Customer.query.order_by(Customer.full_name.asc()).all()
    if request.method == "POST":
        customer_id = request.form.get("customer_id")
        amount = request.form.get("amount")
        method = request.form.get("method", "MPESA")
        mpesa_code = request.form.get("mpesa_code", "").strip().upper()

        if not customer_id or not amount:
            flash("Customer and Amount required.", "danger")
            return redirect(url_for("payments.record"))

        customer = Customer.query.get(int(customer_id))
        sub = Subscription.query.filter_by(customer_id=customer.id, status="active").order_by(Subscription.id.desc()).first()

        # If MPESA, code must be unique - anti-fraud
        if method == "MPESA" and mpesa_code:
            if Payment.query.filter_by(mpesa_code=mpesa_code).first():
                flash("This M-Pesa code already used!", "danger")
                return redirect(url_for("payments.record"))

        payment = Payment(
            customer_id=customer.id,
            subscription_id=sub.id if sub else None,
            amount=float(amount),
            method=method,
            mpesa_code=mpesa_code or None,
            status="completed",
            created_at=now()
        )
        db.session.add(payment)

        # Extend subscription - REAL renewal
        if sub:
            base = sub.end_date if sub.end_date > now() else now()
            sub.end_date = base + timedelta(days=sub.package.duration_days)
            sub.status = "active"
            customer.status = "active"

        db.session.commit()
        flash(f"KES {amount} recorded for {customer.full_name}", "success")
        return redirect(url_for("payments.index"))

    return render_template("payments/record.html", customers=customers)

@payments_bp.route("/<int:payment_id>/void", methods=["POST"])
@login_required
def void(payment_id):
    payment = Payment.query.get_or_404(payment_id)
    payment.status = "failed"
    db.session.commit()
    flash("Payment voided.", "warning")
    return redirect(url_for("payments.index"))

# --- MPESA DARAJA CALLBACK - Safaricom will call this ---
@payments_bp.route("/mpesa/callback", methods=["POST"])
def mpesa_callback():
    # This is called by Safaricom automatically after STK Push
    # We handle it in services/mpesa.py next
    try:
        data = request.get_json(force=True, silent=True) or {}
        from services.mpesa import handle_callback
        handle_callback(data)
        return jsonify({"ResultCode": 0, "ResultDesc": "Accepted"}), 200
    except Exception as e:
        print(f"Callback error: {e}")
        return jsonify({"ResultCode": 1, "ResultDesc": "Failed"}), 200

@payments_bp.route("/stk-push", methods=["POST"])
@login_required
def stk_push():
    # Trigger STK Push from dashboard
    customer_id = request.form.get("customer_id")
    amount = request.form.get("amount")
    customer = Customer.query.get_or_404(int(customer_id))

    try:
        from services.mpesa import initiate_stk_push
        result = initiate_stk_push(customer.phone, float(amount), customer.id)
        if result.get("success"):
            flash(f"STK Push sent to {customer.phone}. Ask customer to enter PIN.", "success")
        else:
            flash(f"STK Failed: {result.get('message')}", "danger")
    except Exception as e:
        flash(f"STK Error: {str(e)} - Check Daraja credentials in config.py", "danger")

    return redirect(url_for("payments.index"))