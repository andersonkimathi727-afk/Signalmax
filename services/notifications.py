# SMS Notifications - DEMO MODE ON
# When client gives Africa's Talking API key, set DEMO_MODE = False

import os

DEMO_MODE = True

AT_USERNAME = os.getenv("AT_USERNAME", "sandbox")  # Client will give real one
AT_API_KEY = os.getenv("AT_API_KEY", "PASTE_FROM_CLIENT")
AT_SENDER = os.getenv("AT_SENDER", "ISP")  # Sender ID / Shortcode

def _send_real_sms(phone, message):
    """Real Africa's Talking send - only when DEMO_MODE = False"""
    try:
        import africastalking
        africastalking.initialize(AT_USERNAME, AT_API_KEY)
        sms = africastalking.SMS
        response = sms.send(message, [phone], sender_id=AT_SENDER)
        print(f"[SMS REAL] Sent to {phone}: {response}")
        return True
    except ImportError:
        print("africastalking not installed. Run: pip install africastalking")
        return False
    except Exception as e:
        print(f"SMS failed: {e}")
        return False

def send_sms(phone, message):
    """Main function - everything else calls this"""
    # Clean phone
    phone = str(phone).strip()
    if phone.startswith("0"):
        phone = "+254" + phone[1:]
    elif phone.startswith("254"):
        phone = "+" + phone

    if DEMO_MODE:
        print(f"[DEMO SMS] To {phone}: {message}")
        return True

    return _send_real_sms(phone, message)

def send_welcome(customer):
    """New customer - Welcome SMS"""
    msg = f"Welcome {customer.full_name} to our Internet! Your account is active. Pay via M-Pesa to stay connected. - Your ISP"
    return send_sms(customer.phone, msg)

def send_payment_confirmation(customer, amount, mpesa_code=""):
    """Payment received"""
    msg = f"Payment Received: KES {amount} confirmed. Code: {mpesa_code}. Thank you! - Your ISP"
    return send_sms(customer.phone, msg)

def send_expiry_reminder(customer, days_left):
    """Your package expires soon"""
    if days_left <= 0:
        msg = f"Hi {customer.full_name}, your internet package EXPIRED today. Pay now to reconnect. - Your ISP"
    elif days_left == 1:
        msg = f"Hi {customer.full_name}, your internet expires TOMORROW. Pay now to avoid disconnection. - Your ISP"
    else:
        msg = f"Hi {customer.full_name}, your internet expires in {days_left} days. Pay early to stay connected. - Your ISP"
    return send_sms(customer.phone, msg)

def send_suspension_notice(customer):
    """You have been suspended"""
    msg = f"Hi {customer.full_name}, your internet has been suspended due to expired package. Pay to reconnect. - Your ISP"
    return send_sms(customer.phone, msg)