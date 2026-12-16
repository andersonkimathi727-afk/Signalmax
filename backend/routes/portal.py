from flask import Blueprint, render_template, request, redirect, url_for, flash, session
from extensions import db
from models import Customer, Subscription, Payment
from datetime import datetime, timezone

portal_bp = Blueprint("portal", __name__, url_prefix="/portal")

def now():
    return datetime.now(timezone.utc)

@portal_bp.route("/login", methods=["GET", "POST"])
def login():
    # Customer logs in with phone number only - simple for rural customers
    if request.method == "POST":
        phone = request.form.get("phone", "").strip()
        customer = Customer.query.filter_by(phone=phone).first()
        if not customer:
            flash("Phone number not found. Contact your ISP.", "danger")
            return redirect(url_for("portal.login"))
        session["portal_customer_id"] = customer.id
        return redirect(url_for("portal.home"))

    return render_template("portal/login.html")

@portal_bp.route("/")
def home():
    customer_id = session.get("portal_customer_id")
    if not customer_id:
        return redirect(url_for("portal.login"))

    customer = Customer.query.get_or_404(customer_id)
    sub = Subscription.query.filter_by(customer_id=customer.id).order_by(Subscription.id.desc()).first()
    payments = Payment.query.filter_by(customer_id=customer.id).order_by(Payment.created_at.desc()).limit(10).all()

    days_left = None
    if sub:
        days_left = (sub.end_date - now()).days

    return render_template("portal/home.html",
        customer=customer, sub=sub, payments=payments, days_left=days_left
    )

@portal_bp.route("/pay", methods=["POST"])
def pay():
    customer_id = session.get("portal_customer_id")
    if not customer_id:
        return redirect(url_for("portal.login"))

    customer = Customer.query.get_or_404(customer_id)
    amount = request.form.get("amount")

    try:
        from services.mpesa import initiate_stk_push
        result = initiate_stk_push(customer.phone, float(amount), customer.id)
        if result.get("success"):
            flash("Check your phone, enter M-Pesa PIN to complete payment.", "success")
        else:
            flash(f"Payment failed: {result.get('message')}", "danger")
    except Exception as e:
        flash(f"Error: {str(e)}", "danger")

    return redirect(url_for("portal.home"))

@portal_bp.route("/logout")
def logout():
    session.pop("portal_customer_id", None)
    flash("Logged out from portal.", "info")
    return redirect(url_for("portal.login"))