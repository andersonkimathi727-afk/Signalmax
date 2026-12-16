from flask import Blueprint, render_template, request, jsonify
from flask_login import login_required
from extensions import db
from models import Customer, Payment, Subscription, Package
from datetime import datetime, timezone, timedelta

reports_bp = Blueprint("reports", __name__, url_prefix="/reports")

def now():
    return datetime.now(timezone.utc)

@reports_bp.route("/")
@login_required
def index():
    period = request.args.get("period", "month")  # today, week, month, all

    today_start = now().replace(hour=0, minute=0, second=0, microsecond=0)
    if period == "today":
        start = today_start
    elif period == "week":
        start = now() - timedelta(days=7)
    elif period == "month":
        start = now() - timedelta(days=30)
    else:
        start = datetime(2000, 1, 1, tzinfo=timezone.utc)

    payments = Payment.query.filter(
        Payment.status == "completed",
        Payment.created_at >= start
    ).order_by(Payment.created_at.desc()).all()

    total = sum(p.amount for p in payments)
    count = len(payments)

    # Breakdown by method - MPESA vs CASH
    mpesa_total = sum(p.amount for p in payments if p.method == "MPESA")
    cash_total = sum(p.amount for p in payments if p.method == "CASH")
    bank_total = sum(p.amount for p in payments if p.method == "BANK")

    # Breakdown by package - which package sells most
    package_stats = []
    for pkg in Package.query.all():
        subs = Subscription.query.filter_by(package_id=pkg.id).count()
        revenue = db.session.query(db.func.sum(Payment.amount)).join(
            Subscription, Payment.subscription_id == Subscription.id
        ).filter(Subscription.package_id == pkg.id, Payment.status == "completed").scalar() or 0
        package_stats.append({
            "name": pkg.name,
            "price": pkg.price,
            "subs": subs,
            "revenue": float(revenue)
        })

    # Customers status
    active = Customer.query.filter_by(status="active").count()
    suspended = Customer.query.filter_by(status="suspended").count()
    expired = Subscription.query.filter(Subscription.end_date < now(), Subscription.status == "active").count()

    # Daily chart last 14 days
    labels = []
    data = []
    for i in range(13, -1, -1):
        day = now() - timedelta(days=i)
        ds = day.replace(hour=0, minute=0, second=0, microsecond=0)
        de = ds + timedelta(days=1)
        amt = db.session.query(db.func.sum(Payment.amount)).filter(
            Payment.status == "completed",
            Payment.created_at >= ds,
            Payment.created_at < de
        ).scalar() or 0
        labels.append(day.strftime("%d %b"))
        data.append(float(amt))

    return render_template("reports/index.html",
        period=period, payments=payments, total=float(total), count=count,
        mpesa_total=float(mpesa_total), cash_total=float(cash_total), bank_total=float(bank_total),
        package_stats=package_stats,
        active=active, suspended=suspended, expired=expired,
        labels=labels, data=data
    )

@reports_bp.route("/api/export")
@login_required
def export_api():
    # Simple JSON export - ISP can download / print
    payments = Payment.query.filter_by(status="completed").order_by(Payment.created_at.desc()).limit(500).all()
    out = []
    for p in payments:
        out.append({
            "date": p.created_at.strftime("%Y-%m-%d %H:%M") if p.created_at else "",
            "customer": p.customer.full_name if p.customer else "Unknown",
            "phone": p.customer.phone if p.customer else "",
            "amount": p.amount,
            "method": p.method,
            "mpesa_code": p.mpesa_code or ""
        })
    return jsonify(out)