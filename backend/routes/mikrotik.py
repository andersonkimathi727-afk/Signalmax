from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify
from flask_login import login_required
from extensions import db
from models import Router, Customer

mikrotik_bp = Blueprint("mikrotik", __name__, url_prefix="/mikrotik")

@mikrotik_bp.route("/")
@login_required
def index():
    routers = Router.query.all()
    # Get live status for each router
    router_status = {}
    for r in routers:
        try:
            from services.router import test_connection
            router_status[r.id] = test_connection(r)
        except Exception:
            router_status[r.id] = False

    active_customers = Customer.query.filter_by(status="active").count()
    suspended_customers = Customer.query.filter_by(status="suspended").count()

    return render_template("routers/index.html",
        routers=routers,
        router_status=router_status,
        active_customers=active_customers,
        suspended_customers=suspended_customers
    )

@mikrotik_bp.route("/add", methods=["GET", "POST"])
@login_required
def add():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        host = request.form.get("host", "").strip()
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "").strip()
        api_port = request.form.get("api_port", "8728").strip()

        if not name or not host or not username:
            flash("Name, Host and Username required.", "danger")
            return redirect(url_for("mikrotik.add"))

        router = Router(
            name=name, host=host, username=username,
            password=password, api_port=int(api_port or 8728)
        )
        db.session.add(router)
        db.session.commit()
        flash(f"Router {name} added!", "success")
        return redirect(url_for("mikrotik.index"))

    return render_template("routers/add.html")

@mikrotik_bp.route("/<int:router_id>/test")
@login_required
def test(router_id):
    router = Router.query.get_or_404(router_id)
    try:
        from services.router import test_connection
        ok = test_connection(router)
        if ok:
            flash(f"Connected to {router.name} ({router.host})!", "success")
        else:
            flash(f"Failed to connect to {router.name}. Check IP / Port / Password.", "danger")
    except Exception as e:
        flash(f"Connection error: {str(e)}", "danger")
    return redirect(url_for("mikrotik.index"))

@mikrotik_bp.route("/customer/<int:customer_id>/activate", methods=["POST"])
@login_required
def activate_customer(customer_id):
    customer = Customer.query.get_or_404(customer_id)
    router = Router.query.filter_by(is_active=True).first()
    if not router:
        flash("No active router configured.", "danger")
        return redirect(url_for("mikrotik.index"))
    try:
        from services.router import enable_user
        ok = enable_user(router, customer.router_username or customer.phone)
        if ok:
            customer.status = "active"
            db.session.commit()
            flash(f"{customer.full_name} ACTIVATED on router.", "success")
        else:
            flash("Router said failed. Check if user exists on MikroTik.", "danger")
    except Exception as e:
        flash(f"Router error: {str(e)}", "danger")
    return redirect(url_for("customers.detail", customer_id=customer_id))

@mikrotik_bp.route("/customer/<int:customer_id>/suspend", methods=["POST"])
@login_required
def suspend_customer(customer_id):
    customer = Customer.query.get_or_404(customer_id)
    router = Router.query.filter_by(is_active=True).first()
    if not router:
        flash("No active router configured.", "danger")
        return redirect(url_for("mikrotik.index"))
    try:
        from services.router import disable_user
        ok = disable_user(router, customer.router_username or customer.phone)
        if ok:
            customer.status = "suspended"
            db.session.commit()
            flash(f"{customer.full_name} SUSPENDED on router.", "warning")
        else:
            flash("Router said failed. Check if user exists on MikroTik.", "danger")
    except Exception as e:
        flash(f"Router error: {str(e)}", "danger")
    return redirect(url_for("customers.detail", customer_id=customer_id))

@mikrotik_bp.route("/api/online")
@login_required
def online_api():
    # For dashboard - who is online right now
    router = Router.query.filter_by(is_active=True).first()
    if not router:
        return jsonify({"online": 0, "error": "No router"})
    try:
        from services.router import get_online_users
        users = get_online_users(router)
        return jsonify({"online": len(users), "users": users})
    except Exception as e:
        return jsonify({"online": 0, "error": str(e)})