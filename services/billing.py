from datetime import datetime, timezone, timedelta
from extensions import db
from models import Customer, Subscription, Router

def now():
    return datetime.now(timezone.utc)

def check_expiring():
    """
    Run this daily (or every hour).
    Returns: {"expired": X, "expiring_soon": Y, "suspended": [...]}
    """
    expired_list = []
    expiring_soon_list = []

    # 1. Find EXPIRED - end_date passed but still marked active
    expired_subs = Subscription.query.filter(
        Subscription.status == "active",
        Subscription.end_date < now()
    ).all()

    router = Router.query.filter_by(is_active=True).first()

    for sub in expired_subs:
        customer = sub.customer
        if not customer:
            continue

        # Mark expired
        sub.status = "expired"
        customer.status = "suspended"
        expired_list.append(customer.full_name)

        # Try to cut internet on router (DEMO mode just prints)
        if router:
            try:
                from services.router import disable_user
                disable_user(router, customer.router_username or customer.phone)
            except Exception as e:
                print(f"Auto-suspend failed for {customer.full_name}: {e}")

        print(f"[BILLING] EXPIRED: {customer.full_name} - {customer.phone} - Suspended")

    # 2. Find EXPIRING SOON - expires in next 2 days
    soon_date = now() + timedelta(days=2)
    soon_subs = Subscription.query.filter(
        Subscription.status == "active",
        Subscription.end_date >= now(),
        Subscription.end_date <= soon_date
    ).all()

    for sub in soon_subs:
        customer = sub.customer
        if not customer:
            continue
        days_left = (sub.end_date - now()).days
        expiring_soon_list.append(f"{customer.full_name} ({days_left}d left)")

        # Send reminder SMS - DEMO mode just prints
        try:
            from services.notifications import send_expiry_reminder
            send_expiry_reminder(customer, days_left)
        except Exception as e:
            print(f"Reminder failed: {e}")

    db.session.commit()

    return {
        "expired": len(expired_list),
        "expiring_soon": len(expiring_soon_list),
        "expired_names": expired_list,
        "expiring_names": expiring_soon_list
    }

def renew_subscription(subscription, payment_amount=None):
    """Extend subscription after payment - called from payments.py"""
    base = subscription.end_date if subscription.end_date > now() else now()
    subscription.end_date = base + timedelta(days=subscription.package.duration_days)
    subscription.status = "active"
    if subscription.customer:
        subscription.customer.status = "active"
    db.session.commit()
    return subscription

def get_days_left(subscription):
    """How many days left? For portal + dashboard"""
    if not subscription or not subscription.end_date:
        return 0
    delta = subscription.end_date - now()
    return max(0, delta.days)