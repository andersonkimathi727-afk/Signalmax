from flask import Blueprint, render_template, request, redirect, url_for, flash
from flask_login import login_required
from extensions import db
from models import Customer, Package, Subscription, Payment
from datetime import datetime, timezone, timedelta

customers_bp = Blueprint("customers", __name__, url_prefix="/customers")

def now():
    return datetime.now(timezone.utc)

@customers_bp.route("/")
@login_required
def index():
    search = request.args.get("search", "").strip()
    status_filter = request.args.get("status", "all")

    query = Customer.query
    if search:
        query = query.filter(
            (Customer.full_name.ilike(f"%{search}%")) |
            (Customer.phone.ilike(f"%{search}%")) |
            (Customer.location.ilike(f"%{search}%"))
        )
    if status_filter != "all":
        query = query.filter_by(status=status_filter)

    customers = query.order_by(Customer.created_at.desc()).all()
    packages = Package.query.filter_by(is_active=True).all()
    return render_template("customers/index.html", customers=customers, packages=packages, search=search, status_filter=status_filter)

@customers_bp.route("/add", methods=["GET", "POST"])
@login_required
def add():
    packages = Package.query.filter_by(is_active=True).all()
    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        phone = request.form.get("phone", "").strip()
        email = request.form.get("email", "").strip()
        location = request.form.get("location", "").strip()
        house_number = request.form.get("house_number", "").strip()
        package_id = request.form.get("package_id")
        id_number = request.form.get("id_number", "").strip()

        if not full_name or not phone or not package_id:
            flash("Name, Phone and Package are required.", "danger")
            return redirect(url_for("customers.add"))

        if Customer.query.filter_by(phone=phone).first():
            flash("Phone number already exists!", "danger")
            return redirect(url_for("customers.add"))

        # Create customer
        customer = Customer(
            full_name=full_name, phone=phone, email=email or None,
            location=location, house_number=house_number,
            id_number=id_number or None, status="active",
            router_username=phone  # Use phone as PPPoE username - standard for ISPs
        )
        db.session.add(customer)
        db.session.flush()  # Get customer.id without commit

        # Create subscription - REAL
        package = Package.query.get(int(package_id))
        sub = Subscription(
            customer_id=customer.id,
            package_id=package.id,
            start_date=now(),
            end_date=now() + timedelta(days=package.duration_days),
            status="active"
        )
        db.session.add(sub)

        # Create first invoice - pending
        payment = Payment(
            customer_id=customer.id,
            subscription_id=sub.id,
            amount=package.price,
            method="MPESA",
            status="pending"
        )
        db.session.add(payment)
        db.session.commit()

        flash(f"Customer {full_name} added + {package.name} subscription created!", "success")
        return redirect(url_for("customers.index"))

    return render_template("customers/add.html", packages=packages)

@customers_bp.route("/<int:customer_id>")
@login_required
def detail(customer_id):
    customer = Customer.query.get_or_404(customer_id)
    subs = Subscription.query.filter_by(customer_id=customer_id).order_by(Subscription.id.desc()).all()
    payments = Payment.query.filter_by(customer_id=customer_id).order_by(Payment.created_at.desc()).all()
    return render_template("customers/detail.html", customer=customer, subs=subs, payments=payments)

@customers_bp.route("/<int:customer_id>/suspend", methods=["POST"])
@login_required
def suspend(customer_id):
    customer = Customer.query.get_or_404(customer_id)
    customer.status = "suspended"
    # Also suspend subscription
    sub = Subscription.query.filter_by(customer_id=customer_id, status="active").first()
    if sub:
        sub.status = "suspended"
    db.session.commit()
    flash(f"{customer.full_name} suspended. Internet should be cut via MikroTik.", "warning")
    return redirect(url_for("customers.detail", customer_id=customer_id))

@customers_bp.route("/<int:customer_id>/activate", methods=["POST"])
@login_required
def activate(customer_id):
    customer = Customer.query.get_or_404(customer_id)
    customer.status = "active"
    sub = Subscription.query.filter_by(customer_id=customer_id, status="suspended").order_by(Subscription.id.desc()).first()
    if sub:
        sub.status = "active"
    db.session.commit()
    flash(f"{customer.full_name} activated.", "success")
    return redirect(url_for("customers.detail", customer_id=customer_id))

@customers_bp.route("/<int:customer_id>/delete", methods=["POST"])
@login_required
def delete(customer_id):
    customer = Customer.query.get_or_404(customer_id)
    db.session.delete(customer)
    db.session.commit()
    flash("Customer deleted.", "info")
    return redirect(url_for("customers.index"))