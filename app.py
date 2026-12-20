import hmac
import os
import sqlite3
import random
import string
import base64
import requests
import threading
from pathlib import Path
from datetime import datetime, timedelta
from flask import Flask, render_template, request, redirect, url_for, session, flash, g, jsonify
from flask_login import LoginManager, UserMixin, login_user, logout_user, login_required, current_user

app = Flask(__name__)

app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'signalmax-nalmax-2026-keep-this-same-dont-change-every-time')
app.config['ADMIN_USERNAME'] = os.environ.get('ADMIN_USERNAME', 'admin')
app.config['ADMIN_PASSWORD'] = os.environ.get('ADMIN_PASSWORD', 'ChangeMe123!')
app.config['DATABASE'] = os.environ.get('DATABASE', str(Path(app.instance_path) / 'signalmax.db'))
Path(app.instance_path).mkdir(parents=True, exist_ok=True)

app.config['SESSION_PERMANENT'] = True
app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(days=7)
app.config['REMEMBER_COOKIE_DURATION'] = timedelta(days=7)
app.config['REMEMBER_COOKIE_HTTPONLY'] = True
app.config['REMEMBER_COOKIE_SAMESITE'] = 'Lax'

# ===== AUTO APPROVE - SANDBOX TEST MODE =====
AUTO_APPROVE = os.environ.get("AUTO_APPROVE", "true").lower() == "true"

MIKROTIK_HOST = os.environ.get("MIKROTIK_HOST", "192.168.88.1")
MIKROTIK_USER = os.environ.get("MIKROTIK_USER", "admin")
MIKROTIK_PASS = os.environ.get("MIKROTIK_PASS", "your-mikrotik-password")
MIKROTIK_HOTSPOT_URL = os.environ.get("MIKROTIK_HOTSPOT_URL", "http://192.168.88.1/login")
MPESA_NUMBER = os.environ.get("MPESA_NUMBER", "0725661226")

DARAJA_CONSUMER_KEY = os.environ.get("DARAJA_CONSUMER_KEY", "")
DARAJA_CONSUMER_SECRET = os.environ.get("DARAJA_CONSUMER_SECRET", "")
DARAJA_PASSKEY = os.environ.get("DARAJA_PASSKEY", "")
DARAJA_SHORTCODE = os.environ.get("DARAJA_SHORTCODE", "174379")
DARAJA_CALLBACK_URL = os.environ.get("DARAJA_CALLBACK_URL", "https://signalmax.onrender.com/api/callback")
DARAJA_BASE_URL = os.environ.get("DARAJA_BASE_URL", "https://sandbox.safaricom.co.ke")

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'
login_manager.login_message_category = 'warning'

class User(UserMixin):
    def __init__(self, id, username):
        self.id = str(id)
        self.username = username
    def get_id(self):
        return str(self.id)

@login_manager.user_loader
def load_user(user_id):
    if str(user_id) == '1':
        return User(id='1', username=app.config['ADMIN_USERNAME'])
    return None

def get_db():
    if 'db' not in g:
        g.db = sqlite3.connect(app.config['DATABASE'])
        g.db.row_factory = sqlite3.Row
        g.db.execute('PRAGMA foreign_keys = ON')
    return g.db

@app.teardown_appcontext
def close_db(e=None):
    db = g.pop('db', None)
    if db is not None:
        db.close()

def init_db():
    db = get_db()
    db.execute('CREATE TABLE IF NOT EXISTS customers (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, phone TEXT DEFAULT "", email TEXT DEFAULT "", location TEXT DEFAULT "", package TEXT DEFAULT "", status TEXT DEFAULT "Active", expiry TEXT DEFAULT "", created_at TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS routers (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, host TEXT DEFAULT "", username TEXT DEFAULT "", status TEXT DEFAULT "Saved", created_at TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS transactions (id INTEGER PRIMARY KEY AUTOINCREMENT, customer_id INTEGER, amount REAL DEFAULT 0, reference TEXT DEFAULT "", description TEXT DEFAULT "", status TEXT DEFAULT "Pending", created_at TEXT NOT NULL, FOREIGN KEY(customer_id) REFERENCES customers(id) ON DELETE SET NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS packages (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, speed TEXT DEFAULT "", price REAL DEFAULT 0, description TEXT DEFAULT "", status TEXT DEFAULT "Active", created_at TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS invoices (id INTEGER PRIMARY KEY AUTOINCREMENT, customer_id INTEGER NOT NULL, amount REAL DEFAULT 0, due_date TEXT DEFAULT "", status TEXT DEFAULT "Unpaid", created_at TEXT NOT NULL, FOREIGN KEY(customer_id) REFERENCES customers(id) ON DELETE CASCADE)')
    db.execute('CREATE TABLE IF NOT EXISTS payments (id INTEGER PRIMARY KEY AUTOINCREMENT, phone TEXT NOT NULL, amount REAL DEFAULT 0, plan TEXT DEFAULT "", status TEXT DEFAULT "PENDING", username TEXT DEFAULT "", password TEXT DEFAULT "", expires TEXT DEFAULT "", created_at TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS vouchers (id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT UNIQUE NOT NULL, plan TEXT DEFAULT "", price REAL DEFAULT 0, used INTEGER DEFAULT 0, created_at TEXT NOT NULL)')
    try:
        cols = [r[1] for r in db.execute("PRAGMA table_info(customers)").fetchall()]
        if 'expiry' not in cols:
            db.execute("ALTER TABLE customers ADD COLUMN expiry TEXT DEFAULT ''")
    except Exception:
        pass
    db.commit()
    if db.execute('SELECT COUNT(*) FROM packages').fetchone()[0] == 0:
        now = datetime.now().isoformat(timespec='seconds')
        packs = [('1hour','MAX 7mbps',5,'1 Hour'),('2hours','MAX 7mbps',10,'2 Hours'),('4hours','MAX 7mbps',20,'4 Hours'),('12hours','MAX 7mbps',30,'12 Hours'),('24hours','MAX 10mbps',40,'24 Hours'),('Weekly','MAX 10mbps',300,'Weekly'),('Monthly','MAX 10mbps',900,'Monthly')]
        for n,s,p,d in packs:
            db.execute('INSERT INTO packages (name,speed,price,description,status,created_at) VALUES (?,?,?,?,?,?)', (n,s,p,d,'Active',now))
        db.commit()

with app.app_context():
    init_db()

def get_plan_duration(plan):
    m = {'1hour':'1h','2hours':'2h','4hours':'4h','12hours':'12h','24hours':'1d','Weekly':'7d','Monthly':'30d'}
    return m.get(plan, '1d')

def create_mikrotik_user(username, password, plan):
    try:
        from routeros_api import RouterOsApiPool
        pool = RouterOsApiPool(MIKROTIK_HOST, username=MIKROTIK_USER, password=MIKROTIK_PASS, plaintext_login=True)
        api = pool.get_api()
        try:
            api.get_resource('/ip/hotspot/user').add(name=username, password=password, profile=plan, limit_uptime=get_plan_duration(plan))
        except Exception:
            api.get_resource('/ip/hotspot/user').add(name=username, password=password, profile='default', limit_uptime=get_plan_duration(plan))
        pool.disconnect()
        print(f"[MikroTik] Created {username} plan {plan}")
        return True
    except Exception as e:
        print(f"[MikroTik] OFF / Error: {e}")
        return False

def make_user_pass(phone):
    username = "SIG" + str(random.randint(1000,9999))
    password = ''.join(random.choices(string.digits, k=4))
    return username, password

def auto_approve_payment(payment_id):
    db = get_db()
    row = db.execute("SELECT * FROM payments WHERE id=?", (payment_id,)).fetchone()
    if not row or row['status'] == 'PAID':
        return None
    username, password = make_user_pass(row['phone'])
    hours_map = {'1hour':1,'2hours':2,'4hours':4,'12hours':12,'24hours':24,'Weekly':24*7,'Monthly':24*30}
    hrs = hours_map.get(row['plan'], 24)
    expires = (datetime.now() + timedelta(hours=hrs)).strftime('%Y-%m-%d %H:%M')
    create_mikrotik_user(username, password, row['plan'])
    db.execute("UPDATE payments SET status='PAID', username=?, password=?, expires=? WHERE id=?", (username, password, expires, payment_id))
    db.execute("INSERT INTO transactions (customer_id,amount,reference,description,status,created_at) VALUES (NULL,?,?,?,'Completed',?)", (row['amount'], f"TILL {row['phone']}", f"SIGNALMAX {row['plan']} - {username}", datetime.now().isoformat(timespec='seconds')))
    exists = db.execute("SELECT id FROM customers WHERE phone=?", (row['phone'],)).fetchone()
    if not exists:
        db.execute("INSERT INTO customers (name,phone,package,status,expiry,created_at) VALUES (?,?,?,?,?,?)", (row['phone'], row['phone'], row['plan'], 'Active', expires, datetime.now().isoformat(timespec='seconds')))
    else:
        db.execute("UPDATE customers SET package=?, status='Active', expiry=? WHERE id=?", (row['plan'], expires, exists['id']))
    db.commit()
    print(f"[AUTO] PAID {row['phone']} KSH {row['amount']} {row['plan']} -> {username}")
    return (username, password, expires)

def delayed_auto_approve(payment_id, delay=10):
    def run():
        import time
        time.sleep(delay)
        with app.app_context():
            result = auto_approve_payment(payment_id)
            print(f"[AUTO TIMER] Payment {payment_id} -> {result}")
    threading.Thread(target=run, daemon=True).start()

def get_dashboard_real_data():
    db = get_db()
    now = datetime.now()
    labels, data = [], []
    for i in range(6, -1, -1):
        day = (now - timedelta(days=i)).date()
        labels.append(day.strftime('%a'))
        row = db.execute("SELECT COALESCE(SUM(amount),0) FROM transactions WHERE status='Completed' AND date(created_at)=?", (str(day),)).fetchone()
        data.append(float(row[0] or 0))
    expiring = []
    try:
        rows = db.execute("SELECT phone, plan, expires FROM payments WHERE status='PAID' AND expires != '' ORDER BY expires ASC LIMIT 20").fetchall()
        for r in rows:
            try:
                exp_dt = datetime.strptime(r['expires'], '%Y-%m-%d %H:%M')
                if now <= exp_dt <= now + timedelta(days=3):
                    expiring.append({'name': r['phone'], 'username': r['phone'], 'phone': r['phone'], 'expiry': r['expires'], 'package': r['plan']})
            except: pass
    except Exception as e:
        print("Expiring error:", e)
    online_now = 0
    try:
        rows = db.execute("SELECT expires FROM payments WHERE status='PAID'").fetchall()
        for r in rows:
            try:
                if datetime.strptime(r['expires'], '%Y-%m-%d %H:%M') > now:
                    online_now += 1
            except: pass
    except: pass
    router_status = "MikroTik: Checking..."
    try:
        import socket
        s = socket.socket(); s.settimeout(1)
        s.connect((MIKROTIK_HOST, 8728))
        s.close()
        router_status = "MikroTik: Online ✅"
    except:
        router_status = "MikroTik: Offline / Unreachable ⚠️"
    return labels, data, expiring, online_now, router_status

def daraja_token():
    if not DARAJA_CONSUMER_KEY or not DARAJA_CONSUMER_SECRET:
        raise ValueError("Daraja keys not set in Environment Variables")
    url = f"{DARAJA_BASE_URL}/oauth/v1/generate?grant_type=client_credentials"
    r = requests.get(url, auth=(DARAJA_CONSUMER_KEY, DARAJA_CONSUMER_SECRET), timeout=15)
    return r.json().get('access_token')

def send_stk_push(phone, amount, plan):
    if phone.startswith('0'):
        phone = '254' + phone[1:]
    elif phone.startswith('+'):
        phone = phone[1:]
    timestamp = datetime.now().strftime('%Y%m%d%H%M%S')
    password = base64.b64encode(f"{DARAJA_SHORTCODE}{DARAJA_PASSKEY}{timestamp}".encode()).decode()
    token = daraja_token()
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    payload = {"BusinessShortCode": DARAJA_SHORTCODE, "Password": password, "Timestamp": timestamp, "TransactionType": "CustomerPayBillOnline", "Amount": int(amount), "PartyA": phone, "PartyB": DARAJA_SHORTCODE, "PhoneNumber": phone, "CallBackURL": DARAJA_CALLBACK_URL, "AccountReference": f"SIGNALMAX-{plan}", "TransactionDesc": "WIFI PAYMENT"}
    url = f"{DARAJA_BASE_URL}/mpesa/stkpush/v1/processrequest"
    r = requests.post(url, json=payload, headers=headers, timeout=20)
    print("STK Response:", r.text)
    return r.json()

@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
    if request.method == 'POST':
        u = request.form.get('username', '')
        p = request.form.get('password', '')
        if hmac.compare_digest(u, app.config['ADMIN_USERNAME']) and hmac.compare_digest(p, app.config['ADMIN_PASSWORD']):
            login_user(User(id='1', username=u), remember=True)
            session.permanent = True
            flash('Welcome back!', 'success')
            return redirect(url_for('dashboard'))
        flash('Invalid username or password.', 'danger')
    return render_template('login.html')

@app.route('/logout')
@login_required
def logout():
    logout_user()
    session.clear()
    flash('Logged out.', 'success')
    return redirect(url_for('login'))

@app.route('/')
def index():
    return redirect(url_for('dashboard'))

@app.route('/dashboard')
@login_required
def dashboard():
    db = get_db()
    tc = db.execute('SELECT COUNT(*) FROM customers').fetchone()[0]
    ac = db.execute("SELECT COUNT(*) FROM customers WHERE status='Active'").fetchone()[0]
    tr = db.execute('SELECT COUNT(*) FROM routers').fetchone()[0]
    rev = db.execute("SELECT COALESCE(SUM(amount),0) FROM transactions WHERE status='Completed'").fetchone()[0]
    pi = db.execute("SELECT COUNT(*) FROM invoices WHERE status='Unpaid'").fetchone()[0]
    try:
        today_revenue = db.execute("SELECT COALESCE(SUM(amount),0) FROM transactions WHERE status='Completed' AND date(created_at) = date('now')").fetchone()[0]
    except Exception:
        today_revenue = rev
    try:
        pending_pay = db.execute("SELECT COUNT(*) FROM payments WHERE status='PENDING'").fetchone()[0]
    except Exception:
        pending_pay = 0
    recent = db.execute('SELECT transactions.*, customers.name AS customer_name FROM transactions LEFT JOIN customers ON transactions.customer_id=customers.id ORDER BY transactions.id DESC LIMIT 10').fetchall()
    chart_labels, chart_data, expiring_customers, online_now, router_status = get_dashboard_real_data()
    return render_template('dashboard.html', total_customers=tc, active_customers=ac, total_routers=tr, total_revenue=rev, today_revenue=today_revenue, pending_invoices=pi, recent_transactions=recent, pending_payments=pending_pay, chart_labels=chart_labels, chart_data=chart_data, expiring_customers=expiring_customers, online_now=online_now, router_status=router_status)

@app.route('/api/live-stats')
@login_required
def live_stats():
    db = get_db()
    tc = db.execute('SELECT COUNT(*) FROM customers').fetchone()[0]
    ac = db.execute("SELECT COUNT(*) FROM customers WHERE status='Active'").fetchone()[0]
    rev = db.execute("SELECT COALESCE(SUM(amount),0) FROM transactions WHERE status='Completed'").fetchone()[0]
    today = db.execute("SELECT COALESCE(SUM(amount),0) FROM transactions WHERE status='Completed' AND date(created_at)=date('now')").fetchone()[0]
    pending = db.execute("SELECT COUNT(*) FROM payments WHERE status='PENDING'").fetchone()[0]
    pi = db.execute("SELECT COUNT(*) FROM invoices WHERE status='Unpaid'").fetchone()[0]
    online = 0
    try:
        rows = db.execute("SELECT expires FROM payments WHERE status='PAID'").fetchall()
        for r in rows:
            try:
                if datetime.strptime(r['expires'], '%Y-%m-%d %H:%M') > datetime.now():
                    online += 1
            except: pass
    except: pass
    _, _, _, _, router_status = get_dashboard_real_data()
    recent = db.execute("SELECT phone, amount, plan, status, created_at FROM payments ORDER BY id DESC LIMIT 5").fetchall()
    return jsonify({'total_customers': tc, 'active_customers': ac, 'total_revenue': float(rev or 0), 'today_revenue': float(today or 0), 'pending_payments': pending, 'pending_invoices': pi, 'online_now': online, 'router_status': router_status, 'recent': [dict(r) for r in recent]})

# ===== NEW: LIVE DASHBOARD API FOR CENTIPID-STYLE DASHBOARD =====
@app.route('/api/admin-stats')
@login_required
def admin_stats():
    db = get_db()
    tc = db.execute('SELECT COUNT(*) FROM customers').fetchone()[0]
    rev = db.execute("SELECT COALESCE(SUM(amount),0) FROM transactions WHERE status='Completed'").fetchone()[0]
    today = db.execute("SELECT COALESCE(SUM(amount),0) FROM transactions WHERE status='Completed' AND date(created_at)=date('now')").fetchone()[0]
    pending = db.execute("SELECT COUNT(*) FROM payments WHERE status='PENDING'").fetchone()[0]
    pi = db.execute("SELECT COUNT(*) FROM invoices WHERE status='Unpaid'").fetchone()[0]
    tr = db.execute('SELECT COUNT(*) FROM routers').fetchone()[0]
    online = 0
    try:
        rows = db.execute("SELECT expires FROM payments WHERE status='PAID'").fetchall()
        for r in rows:
            try:
                if datetime.strptime(r['expires'], '%Y-%m-%d %H:%M') > datetime.now():
                    online += 1
            except: pass
    except: pass
    payments = db.execute("SELECT id, phone, amount, plan, status, username, password, expires, created_at FROM payments ORDER BY id DESC LIMIT 10").fetchall()
    return jsonify({
        "ok": True,
        "total_customers": tc,
        "total_revenue": float(rev or 0),
        "today_revenue": float(today or 0),
        "online_now": online,
        "total_routers": tr,
        "pending": pending,
        "pending_invoices": pi,
        "payments": [dict(p) for p in payments]
    })

@app.route('/api/admin-payments')
@login_required
def api_admin_payments():
    db = get_db()
    rows = db.execute("SELECT * FROM payments ORDER BY id DESC LIMIT 20").fetchall()
    return jsonify({"ok": True, "payments": [dict(r) for r in rows]})

@app.route('/api/account-status')
def api_account_status():
    # Portal calls this - return empty safe values so portal never breaks
    return jsonify({"user": {"name": "-", "plan": "-", "expires": "-", "timeLeft": "-", "data": "-"}, "points": 0, "worth": "0.00"})

@app.route('/customers')
@login_required
def customers():
    search = request.args.get('search','').strip()
    db = get_db()
    if search:
        like = f"%{search}%"
        rows = db.execute('SELECT * FROM customers WHERE name LIKE ? OR phone LIKE ? OR package LIKE ? ORDER BY id DESC', (like, like, like)).fetchall()
    else:
        rows = db.execute('SELECT * FROM customers ORDER BY id DESC').fetchall()
    return render_template('customers.html', customers=rows, search=search)

@app.route('/customers/add', methods=['GET', 'POST'])
@login_required
def add_customer():
    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        if not name:
            flash('Name required', 'danger')
            return redirect(url_for('add_customer'))
        db = get_db()
        db.execute('INSERT INTO customers (name,phone,email,location,package,status,expiry,created_at) VALUES (?,?,?,?,?,?,?,?)', (name, request.form.get('phone',''), request.form.get('email',''), request.form.get('location',''), request.form.get('package',''), 'Active', request.form.get('expiry',''), datetime.now().isoformat(timespec='seconds')))
        db.commit()
        flash('Customer added.', 'success')
        return redirect(url_for('customers'))
    return render_template('add_customer.html')

@app.route('/customers/delete/<int:cid>', methods=['POST'])
@login_required
def delete_customer(cid):
    db = get_db()
    db.execute('DELETE FROM customers WHERE id=?', (cid,))
    db.commit()
    flash('Customer deleted.', 'success')
    return redirect(url_for('customers'))

@app.route('/routers')
@login_required
def routers():
    rows = get_db().execute('SELECT * FROM routers ORDER BY id DESC').fetchall()
    return render_template('routers.html', routers=rows)

@app.route('/routers/add', methods=['GET', 'POST'])
@login_required
def add_router():
    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        if not name:
            flash('Router name required', 'danger')
            return redirect(url_for('add_router'))
        db = get_db()
        db.execute('INSERT INTO routers (name,host,username,status,created_at) VALUES (?,?,?,?,?)', (name, request.form.get('host',''), request.form.get('username',''), 'Saved', datetime.now().isoformat(timespec='seconds')))
        db.commit()
        flash('Router saved.', 'success')
        return redirect(url_for('routers'))
    return render_template('add_router.html')

@app.route('/packages')
@login_required
def packages():
    rows = get_db().execute('SELECT * FROM packages ORDER BY id DESC').fetchall()
    return render_template('packages.html', packages=rows)

@app.route('/packages/add', methods=['GET', 'POST'])
@login_required
def add_package():
    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        try: price = float(request.form.get('price', 0))
        except: price = 0
        if not name:
            flash('Package name required', 'danger')
            return redirect(url_for('add_package'))
        db = get_db()
        db.execute('INSERT INTO packages (name,speed,price,description,status,created_at) VALUES (?,?,?,?,?,?)', (name, request.form.get('speed',''), price, request.form.get('description',''), 'Active', datetime.now().isoformat(timespec='seconds')))
        db.commit()
        flash('Package added.', 'success')
        return redirect(url_for('packages'))
    return render_template('add_package.html')

@app.route('/packages/new', methods=['POST'])
@login_required
def create_package():
    db = get_db()
    name = request.form.get('name', '').strip()
    try: price = float(request.form.get('price', 0))
    except: price = 0
    if not name:
        flash('Package name required', 'danger')
        return redirect(url_for('packages'))
    db.execute('INSERT INTO packages (name,speed,price,description,status,created_at) VALUES (?,?,?,?,?,?)', (name, request.form.get('speed',''), price, request.form.get('description',''), 'Active', datetime.now().isoformat(timespec='seconds')))
    db.commit()
    flash('Package added.', 'success')
    return redirect(url_for('packages'))

@app.route('/packages/<int:package_id>/edit', methods=['POST'])
@login_required
def edit_package(package_id):
    db = get_db()
    try: price = float(request.form.get('price', 0) or 0)
    except: price = 0
    db.execute('UPDATE packages SET name=?, speed=?, price=?, description=? WHERE id=?', (request.form.get('name','').strip(), request.form.get('speed','').strip(), price, request.form.get('description',''), package_id))
    db.commit()
    flash('Package updated.', 'success')
    return redirect(url_for('packages'))

@app.route('/packages/<int:package_id>/delete', methods=['POST'])
@login_required
def delete_package(package_id):
    db = get_db()
    db.execute('DELETE FROM packages WHERE id=?', (package_id,))
    db.commit()
    flash('Package deleted.', 'success')
    return redirect(url_for('packages'))

@app.route('/api/packages')
def api_packages():
    db = get_db()
    rows = db.execute('SELECT id, name, price, speed, description FROM packages WHERE status="Active" ORDER BY price ASC').fetchall()
    return jsonify([{"id": r["id"], "name": r["name"], "price": r["price"], "speed": r["speed"], "description": r["description"] or ""} for r in rows])

@app.route('/transactions')
@login_required
def transactions():
    rows = get_db().execute('SELECT transactions.*, customers.name AS customer_name FROM transactions LEFT JOIN customers ON transactions.customer_id=customers.id ORDER BY transactions.id DESC').fetchall()
    return render_template('transactions.html', transactions=rows)

@app.route('/transactions/add', methods=['GET', 'POST'])
@login_required
def add_transaction():
    if request.method == 'POST':
        try: amount = float(request.form.get('amount', 0))
        except: amount = 0
        if amount <= 0:
            flash('Enter valid amount', 'danger')
            return redirect(url_for('add_transaction'))
        db = get_db()
        db.execute('INSERT INTO transactions (customer_id,amount,reference,description,status,created_at) VALUES (?,?,?,?,?,?)', (request.form.get('customer_id') or None, amount, request.form.get('reference',''), request.form.get('description',''), 'Pending', datetime.now().isoformat(timespec='seconds')))
        db.commit()
        flash('Transaction recorded.', 'success')
        return redirect(url_for('transactions'))
    cust = get_db().execute('SELECT id,name FROM customers ORDER BY name').fetchall()
    return render_template('add_transaction.html', customers=cust)

@app.route('/invoices')
@login_required
def invoices():
    rows = get_db().execute('SELECT invoices.*, customers.name AS customer_name FROM invoices JOIN customers ON invoices.customer_id=customers.id ORDER BY invoices.id DESC').fetchall()
    return render_template('invoices.html', invoices=rows)

@app.route('/invoices/add', methods=['GET', 'POST'])
@login_required
def add_invoice():
    if request.method == 'POST':
        try:
            cid = int(request.form.get('customer_id'))
            amount = float(request.form.get('amount', 0))
        except:
            flash('Enter valid invoice', 'danger')
            return redirect(url_for('add_invoice'))
        if amount <= 0:
            flash('Enter valid amount', 'danger')
            return redirect(url_for('add_invoice'))
        db = get_db()
        db.execute('INSERT INTO invoices (customer_id,amount,due_date,status,created_at) VALUES (?,?,?,?,?)', (cid, amount, request.form.get('due_date',''), 'Unpaid', datetime.now().isoformat(timespec='seconds')))
        db.commit()
        flash('Invoice created.', 'success')
        return redirect(url_for('invoices'))
    cust = get_db().execute('SELECT id,name FROM customers ORDER BY name').fetchall()
    return render_template('add_invoice.html', customers=cust)

@app.route('/portal')
def portal():
    rows = get_db().execute('SELECT * FROM packages WHERE status="Active" ORDER BY price ASC').fetchall()
    return render_template('portal.html', mpesa_number=MPESA_NUMBER, packages=rows)

@app.route('/api/pay', methods=['POST'])
def api_pay():
    data = request.get_json(force=True, silent=True) or {}
    phone = str(data.get('phone','')).strip()
    try: amount = float(data.get('amount', 0))
    except: amount = 0
    plan = str(data.get('plan',''))
    if len(phone) < 10 or amount <= 0:
        return jsonify({"ok": False, "message": "Invalid phone/amount"}), 400
    db = get_db()
    cur = db.execute("INSERT INTO payments (phone, amount, plan, status, created_at) VALUES (?,?,?,'PENDING',?)", (phone, amount, plan, datetime.now().isoformat(timespec='seconds')))
    payment_id = cur.lastrowid
    db.commit()
    print(f"[REAL] NEW PAYMENT ATTEMPT {phone} KSH {amount} {plan} ID {payment_id}")
    if AUTO_APPROVE:
        delayed_auto_approve(payment_id, delay=10)
        return jsonify({"ok": True, "message": "Payment received! Auto-approving in 10 seconds... Your Username + Password will appear automatically.", "payment_id": payment_id, "auto": True})
    try:
        resp = send_stk_push(phone, amount, plan)
        if resp.get('ResponseCode') == '0':
            return jsonify({"ok": True, "message": "STK Sent! Check your phone, enter PIN", "checkout_id": resp.get('CheckoutRequestID'), "payment_id": payment_id})
        else:
            return jsonify({"ok": False, "message": "STK Failed: " + str(resp.get('ResponseDescription', resp)) + " - You can still approve manually in dashboard"})
    except Exception as e:
        print("STK Error:", e)
        return jsonify({"ok": False, "message": f"STK Error: {e}. Check Daraja keys. Payment saved as PENDING for manual approve."})

@app.route('/api/callback', methods=['POST'])
def daraja_callback():
    data = request.get_json(force=True, silent=True) or {}
    print("CALLBACK RECEIVED:", data)
    try:
        stk = data['Body']['stkCallback']
        result_code = stk['ResultCode']
        if result_code == 0:
            phone = ""
            for item in stk.get('CallbackMetadata', {}).get('Item', []):
                if item['Name'] == 'PhoneNumber':
                    phone = str(item['Value'])
            if phone.startswith('254'):
                phone = '0' + phone[3:]
            db = get_db()
            row = db.execute("SELECT * FROM payments WHERE phone=? AND status='PENDING' ORDER BY id DESC LIMIT 1", (phone,)).fetchone()
            if row:
                result = auto_approve_payment(row['id'])
                print(f"AUTO-APPROVED {phone} -> {result}")
    except Exception as e:
        print("Callback Error:", e)
    return jsonify({"ResultCode": 0, "ResultDesc": "Accepted"})

@app.route('/api/check')
def api_check():
    phone = request.args.get('phone','')
    amount = request.args.get('amount','')
    db = get_db()
    try: amt = float(amount)
    except: amt = 0
    row = db.execute("SELECT * FROM payments WHERE phone=? AND amount=? ORDER BY id DESC LIMIT 1", (phone, amt)).fetchone()
    if row and row['status'] == 'PAID':
        return jsonify({"status":"PAID","username":row['username'],"password":row['password'],"expires":row['expires'],"plan":row['plan'],"hotspot_url":MIKROTIK_HOTSPOT_URL})
    return jsonify({"status":"PENDING"})

@app.route('/api/simulate-payment', methods=['POST'])
def simulate_payment():
    data = request.get_json(force=True, silent=True) or {}
    phone = str(data.get('phone','')).strip()
    try: amount = float(data.get('amount', 5))
    except: amount = 5
    plan = str(data.get('plan','1hour')) or '1hour'
    if len(phone) < 10:
        return jsonify({"ok": False, "message": "Enter phone"}), 400
    db = get_db()
    cur = db.execute("INSERT INTO payments (phone, amount, plan, status, created_at) VALUES (?,?,?,'PENDING',?)", (phone, amount, plan, datetime.now().isoformat(timespec='seconds')))
    payment_id = cur.lastrowid
    db.commit()
    result = auto_approve_payment(payment_id)
    if not result:
        return jsonify({"ok": False, "message": "Already approved"}), 400
    username, password, expires = result
    print(f"[SIMULATE] FAKE PAID {phone} -> {username}")
    return jsonify({"ok": True, "status": "PAID", "username": username, "password": password, "expires": expires, "plan": plan, "hotspot_url": MIKROTIK_HOTSPOT_URL})

@app.route('/api/voucher', methods=['POST'])
def api_voucher():
    data = request.get_json(force=True, silent=True) or {}
    code = str(data.get('code','')).strip().upper()
    if not code:
        return jsonify({"ok":False,"message":"Enter voucher"})
    db = get_db()
    v = db.execute("SELECT * FROM vouchers WHERE code=? AND used=0", (code,)).fetchone()
    if not v:
        return jsonify({"ok":False,"message":"Invalid or used voucher"})
    username, password = make_user_pass("voucher")
    create_mikrotik_user(username, password, v['plan'])
    db.execute("UPDATE vouchers SET used=1 WHERE code=?", (code,))
    db.commit()
    return jsonify({"ok":True,"message":f"Voucher activated! Username: {username} Password: {password} Plan: {v['plan']}"})

@app.route('/admin/payments')
@login_required
def admin_payments():
    rows = get_db().execute('SELECT * FROM payments ORDER BY id DESC LIMIT 100').fetchall()
    html = """<!DOCTYPE html><html><head><meta name="viewport" content="width=device-width, initial-scale=1"><title>Approve Payments</title>
    <style>body{background:#0a0a0a;color:white;font-family:Arial;padding:15px;margin:0}.card{background:#1e1e1e;padding:15px;margin:12px 0;border-radius:12px;border:1px solid #333}.btn{background:#00ff88;color:black;border:none;padding:13px;width:100%;border-radius:8px;font-weight:bold;font-size:17px;cursor:pointer;display:block;text-align:center;text-decoration:none}a{color:#00ff88}</style></head>
    <body><h2>💰 Approve Payments</h2><a href="/dashboard">← Dashboard</a><p style="color:#aaa">AUTO MODE ON - Payments approve themselves in 10 sec</p>"""
    if not rows:
        html += "<p>No payments yet</p>"
    for p in rows:
        color = "#00ff88" if p['status']=='PAID' else "orange"
        html += f"""<div class="card"><b style="font-size:18px">{p['phone']}</b><br>KES {p['amount']} - {p['plan']}<br>Status: <b style="color:{color}">{p['status']}</b><br>"""
        if p['status']=='PAID':
            html += f"""<br>Username: <b>{p['username']}</b><br>Password: <b>{p['password']}</b><br>Expires: {p['expires']}<br>"""
        html += f"""<small style="color:#888">{p['created_at']}</small><br><br>"""
        if p['status'] != 'PAID':
            html += f"""<a class="btn" href="/admin/quick-approve/{p['id']}">✅ APPROVE MANUALLY</a>"""
        else:
            html += """<b style="color:#00ff88">✅ PAID - AUTO APPROVED</b>"""
        html += "</div>"
    html += "</body></html>"
    return html

@app.route('/admin/payments/approve/<int:pid>', methods=['POST'])
@login_required
def approve_payment(pid):
    result = auto_approve_payment(pid)
    if not result:
        flash('Payment not found or already approved', 'danger')
        return redirect(url_for('admin_payments'))
    username, password, expires = result
    flash(f"Approved! User: {username} Pass: {password} - Customer can now connect", 'success')
    return redirect(url_for('admin_payments'))

@app.route('/admin/quick-approve/<int:pid>')
@login_required
def quick_approve(pid):
    result = auto_approve_payment(pid)
    if not result:
        return "<h1>Already approved or not found</h1><br><a href='/admin/payments'>Back to Payments</a>"
    username, password, expires = result
    return f"<h1>✅ APPROVED!</h1><h2>Username: {username}<br>Password: {password}<br>Expires: {expires}</h2><br><a href='/admin/payments'>Back to Payments</a> | <a href='/dashboard'>Dashboard</a>"

@app.route('/admin/vouchers', methods=['GET','POST'])
@login_required
def admin_vouchers():
    db = get_db()
    if request.method == 'POST':
        plan = request.form.get('plan','1hour')
        try: price = float(request.form.get('price', 0))
        except: price = 0
        try: count = int(request.form.get('count', 10))
        except: count = 10
        for _ in range(count):
            code = ''.join(random.choices(string.ascii_uppercase + string.digits, k=8))
            db.execute("INSERT INTO vouchers (code,plan,price,created_at) VALUES (?,?,?,?)", (code, plan, price, datetime.now().isoformat(timespec='seconds')))
        db.commit()
        flash(f'{count} vouchers created for {plan}', 'success')
        return redirect(url_for('admin_vouchers'))
    rows = db.execute('SELECT * FROM vouchers ORDER BY id DESC LIMIT 200').fetchall()
    return render_template('admin_vouchers.html', vouchers=rows)

@app.route('/api/health')
def health():
    return jsonify({'status': 'success', 'app': 'SignalMax', 'auto_approve': AUTO_APPROVE})

@app.route('/settings')
@login_required
def settings():
    return render_template('settings.html', host=MIKROTIK_HOST, user=MIKROTIK_USER, mpesa=MPESA_NUMBER, till=DARAJA_SHORTCODE)

@app.errorhandler(404)
def not_found(e):
    return jsonify({'error': 'Not found'}), 404

if __name__ == '__main__':
    port = int(os.environ.get("PORT", 5000))
    app.run(host='0.0.0.0', port=port)