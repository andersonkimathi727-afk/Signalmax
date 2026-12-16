from flask import Blueprint, render_template
from flask_login import login_required
from extensions import db
from models import Customer, Subscription, Payment, Package, Ticket
from datetime import datetime, timezone, timedelta

dashboard_bp = Blueprint("dashboard", __name__, url_prefix="/dashboard")

def now():
    return datetime.now(timezone.utc)

@dashboard_bp.route("/")
@login_required
def index():
    today_start = now().replace(hour=0, minute=0, second=0, microsecond=0)

    # REAL COUNTS - from DB
    total_customers = Customer.query.count()
    active_customers = Customer.query.filter_by(status="active").count()
    suspended_customers = Customer.query.filter_by(status="suspended").count()
    total_packages = Package.query.filter_by(is_active=True).count()

    # REAL MONEY
    total_revenue = db.session.query(db.func.sum(Payment.amount)).filter_by(status="completed").scalar() or 0
    today_revenue = db.session.query(db.func.sum(Payment.amount)).filter(
        Payment.status == "completed",
        Payment.created_at >= today_start
    ).scalar() or 0
    pending_payments = Payment.query.filter_by(status="pending").count()

    # REAL EXPIRING / EXPIRED
    expiring_soon = Subscription.query.filter(
        Subscription.status == "active",
        Subscription.end_date <= now() + timedelta(days=3),
        Subscription.end_date >= now()
    ).order_by(Subscription.end_date.asc()).limit(10).all()

    expired = Subscription.query.filter(
        Subscription.end_date < now(),
        Subscription.status == "active"
    ).order_by(Subscription.end_date.asc()).limit(10).all()

    # Recent activity
    recent_payments = Payment.query.order_by(Payment.created_at.desc()).limit(8).all()
    recent_customers = Customer.query.order_by(Customer.created_at.desc()).limit(5).all()
    open_tickets = Ticket.query.filter_by(status="open").count()

    # Chart data - last 7 days revenue
    chart_labels = []
    chart_data = []
    for i in range(6, -1, -1):
        day = now() - timedelta(days=i)
        day_start = day.replace(hour=0, minute=0, second=0, microsecond=0)
        day_end = day_start + timedelta(days=1)
        amount = db.session.query(db.func.sum(Payment.amount)).filter(
            Payment.status == "completed",
            Payment.created_at >= day_start,
            Payment.created_at < day_end
        ).scalar() or 0
        chart_labels.append(day.strftime("%a"))
        chart_data.append(float(amount))

    return render_template("dashboard/index.html",
        total_customers=total_customers,
        active_customers=active_customers,
        suspended_customers=suspended_customers,
        total_packages=total_packages,
        total_revenue=float(total_revenue),
        today_revenue=float(today_revenue),
        pending_payments=pending_payments,
        expiring_soon=expiring_soon,
        expired=expired,
        recent_payments=recent_payments,
        recent_customers=recent_customers,
        open_tickets=open_tickets,
        chart_labels=chart_labels,
        chart_data=chart_data
    )