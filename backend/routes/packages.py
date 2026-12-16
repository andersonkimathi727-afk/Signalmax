from flask import Blueprint, render_template, request, redirect, url_for, flash
from flask_login import login_required
from extensions import db
from models import Package, Subscription

packages_bp = Blueprint("packages", __name__, url_prefix="/packages")

@packages_bp.route("/")
@login_required
def index():
    packages = Package.query.order_by(Package.price.asc()).all()
    # Add subscriber count for each package - real data
    for p in packages:
        p.sub_count = Subscription.query.filter_by(package_id=p.id, status="active").count()
    return render_template("packages/index.html", packages=packages)

@packages_bp.route("/add", methods=["GET", "POST"])
@login_required
def add():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        speed = request.form.get("speed_mbps", "").strip()
        price = request.form.get("price", "").strip()
        duration = request.form.get("duration_days", "30").strip()
        description = request.form.get("description", "").strip()

        if not name or not speed or not price:
            flash("Name, Speed and Price are required.", "danger")
            return redirect(url_for("packages.add"))

        try:
            speed = int(speed)
            price = float(price)
            duration = int(duration)
        except ValueError:
            flash("Speed, Price and Duration must be numbers.", "danger")
            return redirect(url_for("packages.add"))

        pkg = Package(
            name=name,
            speed_mbps=speed,
            price=price,
            duration_days=duration,
            description=description,
            is_active=True
        )
        db.session.add(pkg)
        db.session.commit()
        flash(f"Package {name} - {speed}Mbps @ KES {price} created!", "success")
        return redirect(url_for("packages.index"))

    return render_template("packages/add.html")

@packages_bp.route("/<int:package_id>/edit", methods=["GET", "POST"])
@login_required
def edit(package_id):
    pkg = Package.query.get_or_404(package_id)
    if request.method == "POST":
        pkg.name = request.form.get("name", "").strip()
        pkg.speed_mbps = int(request.form.get("speed_mbps", pkg.speed_mbps))
        pkg.price = float(request.form.get("price", pkg.price))
        pkg.duration_days = int(request.form.get("duration_days", pkg.duration_days))
        pkg.description = request.form.get("description", "").strip()
        db.session.commit()
        flash("Package updated!", "success")
        return redirect(url_for("packages.index"))
    return render_template("packages/edit.html", package=pkg)

@packages_bp.route("/<int:package_id>/toggle", methods=["POST"])
@login_required
def toggle(package_id):
    pkg = Package.query.get_or_404(package_id)
    pkg.is_active = not pkg.is_active
    db.session.commit()
    status = "activated" if pkg.is_active else "deactivated"
    flash(f"Package {pkg.name} {status}.", "info")
    return redirect(url_for("packages.index"))

@packages_bp.route("/<int:package_id>/delete", methods=["POST"])
@login_required
def delete(package_id):
    pkg = Package.query.get_or_404(package_id)
    # Don't delete if active subscribers exist - protects data
    active_subs = Subscription.query.filter_by(package_id=package_id, status="active").count()
    if active_subs > 0:
        flash(f"Cannot delete - {active_subs} customers are on this package. Deactivate it instead.", "danger")
        return redirect(url_for("packages.index"))
    db.session.delete(pkg)
    db.session.commit()
    flash("Package deleted.", "info")
    return redirect(url_for("packages.index"))