from flask import Blueprint, render_template, request, redirect, url_for, flash
from flask_login import login_user, logout_user, login_required, current_user
from extensions import db
from models import User

auth_bp = Blueprint("auth", __name__, url_prefix="/auth")

@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    # If already logged in, go to dashboard
    if current_user.is_authenticated:
        return redirect(url_for("dashboard.index"))

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        remember = True if request.form.get("remember") else False

        user = User.query.filter_by(email=email).first()

        # Real check: user exists + password correct + active
        if not user or not user.check_password(password):
            flash("Wrong email or password. Try again.", "danger")
            return redirect(url_for("auth.login"))

        if not user.is_active:
            flash("This account is deactivated. Contact admin.", "danger")
            return redirect(url_for("auth.login"))

        login_user(user, remember=remember)
        flash(f"Welcome back, {user.name}!", "success")

        # Go where they wanted to go, or dashboard
        next_page = request.args.get("next")
        return redirect(next_page or url_for("dashboard.index"))

    return render_template("login.html")

@auth_bp.route("/logout")
@login_required
def logout():
    logout_user()
    flash("You have been logged out.", "info")
    return redirect(url_for("auth.login"))

@auth_bp.route("/register", methods=["GET", "POST"])
@login_required
def register():
    # Only admin can create new staff accounts - this is for selling
    # A client ISP owner can create staff, staff cannot create admin
    if current_user.role != "admin":
        flash("Only admin can create accounts.", "danger")
        return redirect(url_for("dashboard.index"))

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        phone = request.form.get("phone", "").strip()
        password = request.form.get("password", "")
        role = request.form.get("role", "staff")

        if User.query.filter_by(email=email).first():
            flash("Email already exists.", "danger")
            return redirect(url_for("auth.register"))

        if User.query.filter_by(phone=phone).first():
            flash("Phone already exists.", "danger")
            return redirect(url_for("auth.register"))

        new_user = User(name=name, email=email, phone=phone, role=role)
        new_user.set_password(password)
        db.session.add(new_user)
        db.session.commit()

        flash(f"Account created for {name} ({role})", "success")
        return redirect(url_for("dashboard.index"))

    return render_template("register.html")