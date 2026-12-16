import os
import base64
import requests
from datetime import datetime

# ===== CONFIG - Will come from config.py / client later =====
# For now DEMO_MODE = True so you can demo without Daraja
DEMO_MODE = True

CONSUMER_KEY = os.getenv("DARAJA_CONSUMER_KEY", "PASTE_FROM_CLIENT")
CONSUMER_SECRET = os.getenv("DARAJA_CONSUMER_SECRET", "PASTE_FROM_CLIENT")
SHORTCODE = os.getenv("DARAJA_SHORTCODE", "174379")  # Sandbox default
PASSKEY = os.getenv("DARAJA_PASSKEY", "PASTE_FROM_CLIENT")
CALLBACK_URL = os.getenv("DARAJA_CALLBACK_URL", "https://your-domain.com/payments/mpesa/callback")

# Daraja URLs
BASE_URL = "https://sandbox.safaricom.co.ke"  # Change to https://api.safaricom.co.ke for LIVE

def get_access_token():
    """Get Daraja token. Returns None in DEMO mode."""
    if DEMO_MODE:
        return "DEMO_TOKEN"
    url = f"{BASE_URL}/oauth/v1/generate?grant_type=client_credentials"
    auth = base64.b64encode(f"{CONSUMER_KEY}:{CONSUMER_SECRET}".encode()).decode()
    headers = {"Authorization": f"Basic {auth}"}
    resp = requests.get(url, headers=headers, timeout=30)
    return resp.json().get("access_token")

def initiate_stk_push(phone, amount, customer_id, account_ref="ISP"):
    """
    Push STK to customer's phone.
    Returns: {"success": True/False, "message": "...", "checkout_id": "..."}
    """
    # Clean phone: 0712345678 -> 254712345678
    phone = str(phone).strip().replace(" ", "").replace("-", "")
    if phone.startswith("0"):
        phone = "254" + phone[1:]
    elif phone.startswith("+"):
        phone = phone[1:]

    # ===== DEMO MODE - For showing client, no real money moves =====
    if DEMO_MODE:
        print(f"[DEMO STK] Would send KES {amount} to {phone} for customer {customer_id}")
        # Create a fake pending payment so dashboard looks real
        try:
            from extensions import db
            from models import Payment
            # We don't create here - payments.py handles it
            pass
        except Exception:
            pass
        return {
            "success": True,
            "message": f"DEMO MODE: STK Push would go to {phone}. Paste Daraja keys to go LIVE.",
            "checkout_id": f"DEMO-{customer_id}-{int(datetime.now().timestamp())}"
        }

    # ===== REAL DARAJA MODE - Runs when DEMO_MODE = False =====
    try:
        token = get_access_token()
        timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
        password = base64.b64encode(f"{SHORTCODE}{PASSKEY}{timestamp}".encode()).decode()

        payload = {
            "BusinessShortCode": SHORTCODE,
            "Password": password,
            "Timestamp": timestamp,
            "TransactionType": "CustomerPayBillOnline",
            "Amount": int(amount),
            "PartyA": phone,
            "PartyB": SHORTCODE,
            "PhoneNumber": phone,
            "CallBackURL": CALLBACK_URL,
            "AccountReference": f"{account_ref}-{customer_id}",
            "TransactionDesc": "Internet Payment"
        }
        headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
        resp = requests.post(f"{BASE_URL}/mpesa/stkpush/v1/processrequest", json=payload, headers=headers, timeout=30)
        data = resp.json()
        if data.get("ResponseCode") == "0":
            return {"success": True, "message": "STK Push sent. Ask customer to enter PIN.", "checkout_id": data.get("CheckoutRequestID")}
        else:
            return {"success": False, "message": data.get("ResponseDescription", "STK Failed")}
    except Exception as e:
        return {"success": False, "message": str(e)}

def handle_callback(data):
    """
    Called by Safaricom after customer pays.
    Safaricom sends: Body -> stkCallback -> CallbackMetadata
    We save payment + extend subscription automatically.
    """
    try:
        from extensions import db
        from models import Payment, Customer, Subscription
        from datetime import timezone, timedelta

        callback = data.get("Body", {}).get("stkCallback", {})
        if callback.get("ResultCode") != 0:
            print(f"STK Failed: {callback.get('ResultDesc')}")
            return False

        # Extract metadata
        items = callback.get("CallbackMetadata", {}).get("Item", [])
        meta = {i.get("Name"): i.get("Value") for i in items}
        mpesa_code = meta.get("MpesaReceiptNumber", "")
        amount = meta.get("Amount", 0)
        phone = str(meta.get("PhoneNumber", ""))

        # Find customer by phone
        # Phone comes as 254... convert to 07...
        local_phone = phone
        if phone.startswith("254"):
            local_phone = "0" + phone[3:]

        customer = Customer.query.filter_by(phone=local_phone).first()
        if not customer:
            customer = Customer.query.filter_by(phone=phone).first()
        if not customer:
            print(f"Callback: Customer not found for {phone}")
            return False

        # Avoid duplicate
        if Payment.query.filter_by(mpesa_code=mpesa_code).first():
            print(f"Callback: Duplicate code {mpesa_code}")
            return True

        sub = Subscription.query.filter_by(customer_id=customer.id, status="active").order_by(Subscription.id.desc()).first()

        payment = Payment(
            customer_id=customer.id,
            subscription_id=sub.id if sub else None,
            amount=float(amount),
            method="MPESA",
            mpesa_code=mpesa_code,
            status="completed"
        )
        db.session.add(payment)

        # Auto-renew
        if sub:
            now = datetime.now(timezone.utc)
            base = sub.end_date if sub.end_date > now else now
            sub.end_date = base + timedelta(days=sub.package.duration_days)
            sub.status = "active"
            customer.status = "active"

        db.session.commit()
        print(f"Callback: KES {amount} from {customer.full_name} saved.")
        return True

    except Exception as e:
        print(f"handle_callback error: {e}")
        return False