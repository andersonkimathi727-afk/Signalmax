import hmac
import os
import re
import sqlite3
import random
import string
import base64
import requests
import threading
from pathlib import Path
from datetime import datetime, timedelta, timezone
from flask import Flask, render_template, request, redirect, url_for, session, flash, g, jsonify
from flask_login import LoginManager, UserMixin, login_user, logout_user, login_required, current_user
from collections import defaultdict

# ===== KENYA TIME - ALL TIMES IN EAT =====
EAT = timezone(timedelta(hours=3))
def now_ke():
    return datetime.now(EAT).replace(tzinfo=None)
def fmt_ke(s):
    if not s: return '-'
    try:
        dt = datetime.fromisoformat(str(s).replace('Z',''))
        return dt.strftime('%d %b %Y, %I:%M %p') + ' EAT'
    except:
        try:
            dt = datetime.strptime(str(s), '%Y-%m-%d %H:%M')
            return dt.strftime('%d %b %Y, %I:%M %p') + ' EAT'
        except:
            return str(s)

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
HAS_MIKROTIK = os.environ.get("HAS_MIKROTIK", "false").lower() == "true"

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'
login_manager.login_message_category = 'warning'

class User(UserMixin):
    def __init__(self, id, username):
        self.id = str(id); self.username = username
    def get_id(self): return str(self.id)

@login_manager.user_loader
def load_user(user_id):
    if str(user_id) == '1': return User(id='1', username=app.config['ADMIN_USERNAME'])
    return None

def get_db():
    if 'db' not in g:
        g.db = sqlite3.connect(app.config['DATABASE']); g.db.row_factory = sqlite3.Row; g.db.execute('PRAGMA foreign_keys = ON')
    return g.db

@app.teardown_appcontext
def close_db(e=None):
    db = g.pop('db', None)
    if db is not None: db.close()

def has_table(name):
    try:
        return get_db().execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None
    except:
        return False

def init_db():
    db = get_db()
    db.execute('CREATE TABLE IF NOT EXISTS customers (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, phone TEXT DEFAULT "", email TEXT DEFAULT "", location TEXT DEFAULT "", package TEXT DEFAULT "", status TEXT DEFAULT "Active", expiry TEXT DEFAULT "", created_at TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS routers (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, host TEXT DEFAULT "", username TEXT DEFAULT "", status TEXT DEFAULT "Saved", created_at TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS transactions (id INTEGER PRIMARY KEY AUTOINCREMENT, customer_id INTEGER, amount REAL DEFAULT 0, reference TEXT DEFAULT "", description TEXT DEFAULT "", status TEXT DEFAULT "Pending", created_at TEXT NOT NULL, FOREIGN KEY(customer_id) REFERENCES customers(id) ON DELETE SET NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS packages (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, speed TEXT DEFAULT "", price REAL DEFAULT 0, description TEXT DEFAULT "", status TEXT DEFAULT "Active", created_at TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS invoices (id INTEGER PRIMARY KEY AUTOINCREMENT, customer_id INTEGER NOT NULL, amount REAL DEFAULT 0, due_date TEXT DEFAULT "", status TEXT DEFAULT "Unpaid", created_at TEXT NOT NULL, FOREIGN KEY(customer_id) REFERENCES customers(id) ON DELETE CASCADE)')
    db.execute('CREATE TABLE IF NOT EXISTS payments (id INTEGER PRIMARY KEY AUTOINCREMENT, phone TEXT NOT NULL, amount REAL DEFAULT 0, plan TEXT DEFAULT "", status TEXT DEFAULT "PENDING", username TEXT DEFAULT "", password TEXT DEFAULT "", expires TEXT DEFAULT "", created_at TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS vouchers (id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT UNIQUE NOT NULL, plan TEXT DEFAULT "", price REAL DEFAULT 0, used INTEGER DEFAULT 0, created_at TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS tickets (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT DEFAULT "", phone TEXT DEFAULT "", issue TEXT NOT NULL, status TEXT DEFAULT "Open", created_at TEXT NOT NULL)')
    # Add mpesa_code column for reconnect by M-Pesa code, if missing
    try:
        cols = [r[1] for r in db.execute("PRAGMA table_info(payments)").fetchall()]
        if 'mpesa_code' not in cols:
            db.execute('ALTER TABLE payments ADD COLUMN mpesa_code TEXT DEFAULT ""')
    except: pass
    db.commit()
    if db.execute('SELECT COUNT(*) FROM packages').fetchone()[0] == 0:
        now = now_ke().isoformat(timespec='seconds')
        packs = [('1hour','MAX 7mbps',5,'1 Hour'),('2hours','MAX 7mbps',10,'2 Hours'),('4hours','MAX 7mbps',20,'4 Hours'),('12hours','MAX 7mbps',30,'12 Hours'),('24hours','MAX 10mbps',40,'24 Hours'),('Weekly','MAX 10mbps',300,'Weekly'),('Monthly','MAX 10mbps',900,'Monthly')]
        for n,s,p,d in packs: db.execute('INSERT INTO packages (name,speed,price,description,status,created_at) VALUES (?,?,?,?,?,?)', (n,s,p,d,'Active',now))
        db.commit()

with app.app_context(): init_db()

def get_plan_duration(plan): return {'1hour':'1h','2hours':'2h','4hours':'4h','12hours':'12h','24hours':'1d','Weekly':'7d','Monthly':'30d'}.get(plan, '1d')

def create_mikrotik_user(username, password, plan):
    if not HAS_MIKROTIK:
        print(f"[NO MIKROTIK MODE] Approved {username} - No router yet")
        return True
    try:
        from routeros_api import RouterOsApiPool
        pool = RouterOsApiPool(MIKROTIK_HOST, username=MIKROTIK_USER, password=MIKROTIK_PASS, plaintext_login=True); api = pool.get_api()
        try: api.get_resource('/ip/hotspot/user').add(name=username, password=password, profile=plan, limit_uptime=get_plan_duration(plan))
        except Exception: api.get_resource('/ip/hotspot/user').add(name=username, password=password, profile='default', limit_uptime=get_plan_duration(plan))
        pool.disconnect(); print(f"[MikroTik] Created {username} plan {plan}"); return True
    except Exception as e: print(f"[MikroTik] OFF / Error: {e}"); return False

def make_user_pass(phone): return "SIG" + str(random.randint(1000,9999)), ''.join(random.choices(string.digits, k=4))

def auto_ticket(phone, issue):
    try:
        db = get_db()
        exists = db.execute("SELECT id FROM tickets WHERE phone=? AND issue=? AND created_at > ?", (phone, issue, (now_ke() - timedelta(hours=1)).isoformat(timespec='seconds'))).fetchone()
        if not exists:
            db.execute("INSERT INTO tickets (name,phone,issue,status,created_at) VALUES (?,?,?,?,?)", (phone, phone, issue, 'Open', now_ke().isoformat(timespec='seconds')))
            db.commit()
            print(f"[AUTO TICKET] {phone} - {issue}")
    except Exception as e:
        print("ticket error", e)

def auto_approve_payment(payment_id):
    db = get_db(); row = db.execute("SELECT * FROM payments WHERE id=?", (payment_id,)).fetchone()
    if not row or row['status'] == 'PAID': return None
    username, password = make_user_pass(row['phone']); hrs = {'1hour':1,'2hours':2,'4hours':4,'12hours':12,'24hours':24,'Weekly':24*7,'Monthly':24*30}.get(row['plan'], 24)
    expires = (now_ke() + timedelta(hours=hrs)).strftime('%Y-%m-%d %H:%M')
    ok = create_mikrotik_user(username, password, row['plan'])
    if not ok:
        auto_ticket(row['phone'], f"Paid KSH {row['amount']} for {row['plan']} but MikroTik failed to create user {username}")
    db.execute("UPDATE payments SET status='PAID', username=?, password=?, expires=? WHERE id=?", (username, password, expires, payment_id))
    db.execute("INSERT INTO transactions (customer_id,amount,reference,description,status,created_at) VALUES (NULL,?,?,?,'Completed',?)", (row['amount'], f"TILL {row['phone']}", f"SIGNALMAX {row['plan']} - {username}", now_ke().isoformat(timespec='seconds')))
    exists = db.execute("SELECT id FROM customers WHERE phone=?", (row['phone'],)).fetchone()
    if not exists: db.execute("INSERT INTO customers (name,phone,package,status,expiry,created_at) VALUES (?,?,?,?,?,?)", (row['phone'], row['phone'], row['plan'], 'Active', expires, now_ke().isoformat(timespec='seconds')))
    else: db.execute("UPDATE customers SET package=?, status='Active', expiry=? WHERE id=?", (row['plan'], expires, exists['id']))
    db.commit(); print(f"[AUTO] PAID {row['phone']} KSH {row['amount']} {row['plan']} -> {username}"); return (username, password, expires)

def delayed_auto_approve(payment_id, delay=10):
    def run():
        import time; time.sleep(delay)
        with app.app_context(): print(f"[AUTO TIMER] {auto_approve_payment(payment_id)}")
    threading.Thread(target=run, daemon=True).start()

def auto_fix_tickets():
    while True:
        try:
            import time
            time.sleep(60)
            with app.app_context():
                db = get_db()
                tickets = db.execute("SELECT * FROM tickets WHERE status='Open'").fetchall()
                for t in tickets:
                    phone = t['phone']
                    pay = db.execute("SELECT * FROM payments WHERE phone=? ORDER BY id DESC LIMIT 1", (phone,)).fetchone()
                    if not pay: continue
                    if pay['status'] == 'PAID':
                        db.execute("UPDATE tickets SET status='Closed' WHERE id=?", (t['id'],)); db.commit()
                        print(f"[AUTO-FIX] Closed old ticket for {phone} - payment already PAID")
                        continue
                    if pay['status'] != 'PAID':
                        r = auto_approve_payment(pay['id'])
                        if r:
                            db.execute("UPDATE tickets SET status='Closed' WHERE id=?", (t['id'],)); db.commit()
                            print(f"[AUTO-FIX] Fixed {phone} - approved {r[0]}")
        except Exception as e:
            print("auto-fix error", e)

threading.Thread(target=auto_fix_tickets, daemon=True).start()

def get_dashboard_real_data():
    db = get_db(); now = now_ke()
    labels, data = [], []
    sums = defaultdict(float)
    for r in db.execute("SELECT amount, created_at FROM transactions WHERE status='Completed'").fetchall():
        try:
            d = str(r['created_at'])[:10]
            sums[d] += float(r['amount'] or 0)
        except: pass
    for i in range(6, -1, -1):
        day = (now - timedelta(days=i)).date(); labels.append(day.strftime('%a'))
        data.append(float(sums.get(str(day), 0)))
    expiring, online_now = [], 0
    for r in db.execute("SELECT phone, plan, expires FROM payments WHERE status='PAID' AND expires != ''").fetchall():
        try:
            exp = datetime.strptime(r['expires'], '%Y-%m-%d %H:%M')
            if exp > now: online_now += 1
            if now <= exp <= now + timedelta(days=3): expiring.append({'name':r['phone'],'username':r['phone'],'phone':r['phone'],'expiry':r['expires'],'package':r['plan']})
        except: pass
    if not HAS_MIKROTIK:
        router_status = "No MikroTik Yet - Manual WiFi Mode ✅"
    else:
        try:
            import socket; s=socket.socket(); s.settimeout(1); s.connect((MIKROTIK_HOST,8728)); s.close(); router_status="MikroTik: Online ✅"
        except: router_status="MikroTik: Offline / Unreachable ⚠️"
    return labels, data, expiring, online_now, router_status

def daraja_token():
    if not DARAJA_CONSUMER_KEY or not DARAJA_CONSUMER_SECRET: raise ValueError("Daraja keys not set")
    return requests.get(f"{DARAJA_BASE_URL}/oauth/v1/generate?grant_type=client_credentials", auth=(DARAJA_CONSUMER_KEY,DARAJA_CONSUMER_SECRET), timeout=15).json().get('access_token')

def send_stk_push(phone, amount, plan):
    if phone.startswith('0'): phone='254'+phone[1:]
    elif phone.startswith('+'): phone=phone[1:]
    ts=now_ke().strftime('%Y%m%d%H%M%S'); pwd=base64.b64encode(f"{DARAJA_SHORTCODE}{DARAJA_PASSKEY}{ts}".encode()).decode()
    payload={"BusinessShortCode":DARAJA_SHORTCODE,"Password":pwd,"Timestamp":ts,"TransactionType":"CustomerPayBillOnline","Amount":int(amount),"PartyA":phone,"PartyB":DARAJA_SHORTCODE,"PhoneNumber":phone,"CallBackURL":DARAJA_CALLBACK_URL,"AccountReference":f"SIGNALMAX-{plan}","TransactionDesc":"WIFI PAYMENT"}
    r=requests.post(f"{DARAJA_BASE_URL}/mpesa/stkpush/v1/processrequest",json=payload,headers={"Authorization":f"Bearer {daraja_token()}","Content-Type":"application/json"},timeout=20); print(r.text); return r.json()

@app.route('/login', methods=['GET','POST'])
def login():
    if current_user.is_authenticated: return redirect(url_for('dashboard'))
    if request.method=='POST':
        u,p=request.form.get('username',''),request.form.get('password','')
        if hmac.compare_digest(u,app.config['ADMIN_USERNAME']) and hmac.compare_digest(p,app.config['ADMIN_PASSWORD']):
            login_user(User(id='1',username=u),remember=True); session.permanent=True; flash('Welcome back!','success'); return redirect(url_for('dashboard'))
        flash('Invalid username or password.','danger')
    return render_template('login.html')

@app.route('/logout')
@login_required
def logout(): logout_user(); session.clear(); flash('Logged out.','success'); return redirect(url_for('login'))

@app.route('/')
def index(): return redirect(url_for('dashboard'))

@app.route('/dashboard')
@login_required
def dashboard():
    db=get_db(); labels,data,expiring,online,status=get_dashboard_real_data()
    today_str = now_ke().date().isoformat()
    today_rev = 0
    for r in db.execute("SELECT amount, created_at FROM transactions WHERE status='Completed'").fetchall():
        if str(r['created_at'])[:10]==today_str: today_rev += float(r['amount'] or 0)
    return render_template('dashboard.html',total_customers=db.execute('SELECT COUNT(*) FROM customers').fetchone()[0],active_customers=db.execute("SELECT COUNT(*) FROM customers WHERE status='Active'").fetchone()[0],total_routers=db.execute('SELECT COUNT(*) FROM routers').fetchone()[0],total_revenue=db.execute("SELECT COALESCE(SUM(amount),0) FROM transactions WHERE status='Completed'").fetchone()[0],today_revenue=today_rev,pending_invoices=db.execute("SELECT COUNT(*) FROM invoices WHERE status='Unpaid'").fetchone()[0],recent_transactions=db.execute('SELECT transactions.*,customers.name AS customer_name FROM transactions LEFT JOIN customers ON transactions.customer_id=customers.id ORDER BY transactions.id DESC LIMIT 10').fetchall(),pending_payments=db.execute("SELECT COUNT(*) FROM payments WHERE status='PENDING'").fetchone()[0],chart_labels=labels,chart_data=data,expiring_customers=expiring,online_now=online,router_status=status)

@app.route('/api/revenue-chart')
@login_required
def revenue_chart():
    labels, data, _, _, _ = get_dashboard_real_data()
    return jsonify({"labels": labels, "values": data, "data": data})

@app.route('/api/live-stats')
@login_required
def live_stats():
    db=get_db(); labels,data,_,online,status=get_dashboard_real_data()
    today_str = now_ke().date().isoformat()
    today_rev = 0
    for r in db.execute("SELECT amount, created_at FROM transactions WHERE status='Completed'").fetchall():
        if str(r['created_at'])[:10]==today_str: today_rev += float(r['amount'] or 0)
    return jsonify({'total_customers':db.execute('SELECT COUNT(*) FROM customers').fetchone()[0],'active_customers':db.execute("SELECT COUNT(*) FROM customers WHERE status='Active'").fetchone()[0],'total_revenue':float(db.execute("SELECT COALESCE(SUM(amount),0) FROM transactions WHERE status='Completed'").fetchone()[0] or 0),'today_revenue':float(today_rev),'pending_payments':db.execute("SELECT COUNT(*) FROM payments WHERE status='PENDING'").fetchone()[0],'pending_invoices':db.execute("SELECT COUNT(*) FROM invoices WHERE status='Unpaid'").fetchone()[0],'online_now':online,'router_status':status,'chart_labels':labels,'chart_data':data,'recent':[dict(r) for r in db.execute("SELECT phone,amount,plan,status,created_at FROM payments ORDER BY id DESC LIMIT 5").fetchall()]})

@app.route('/api/admin-stats')
@login_required
def admin_stats():
    db=get_db(); _,_,_,online,_=get_dashboard_real_data()
    today_str = now_ke().date().isoformat()
    today_rev = 0
    for r in db.execute("SELECT amount, created_at FROM transactions WHERE status='Completed'").fetchall():
        if str(r['created_at'])[:10]==today_str: today_rev += float(r['amount'] or 0)
    return jsonify({"ok":True,"total_customers":db.execute('SELECT COUNT(*) FROM customers').fetchone()[0],"total_revenue":float(db.execute("SELECT COALESCE(SUM(amount),0) FROM transactions WHERE status='Completed'").fetchone()[0] or 0),"today_revenue":float(today_rev),"online_now":online,"total_routers":db.execute('SELECT COUNT(*) FROM routers').fetchone()[0],"pending":db.execute("SELECT COUNT(*) FROM payments WHERE status='PENDING'").fetchone()[0],"pending_invoices":db.execute("SELECT COUNT(*) FROM invoices WHERE status='Unpaid'").fetchone()[0],"payments":[dict(p) for p in db.execute("SELECT * FROM payments ORDER BY id DESC LIMIT 10").fetchall()]})

@app.route('/api/admin-payments')
@login_required
def api_admin_payments(): return jsonify({"ok":True,"payments":[dict(r) for r in get_db().execute("SELECT * FROM payments ORDER BY id DESC LIMIT 20").fetchall()]})

@app.route('/api/account-status')
def api_account_status(): return jsonify({"user":{"name":"-","plan":"-","expires":"-","timeLeft":"-","data":"-"},"points":0,"worth":"0.00"})

@app.route('/customers')
@login_required
def customers():
    search=request.args.get('search','').strip(); db=get_db()
    rows=db.execute('SELECT * FROM customers WHERE name LIKE ? OR phone LIKE ? OR package LIKE ? ORDER BY id DESC',(f"%{search}%",f"%{search}%",f"%{search}%")).fetchall() if search else db.execute('SELECT * FROM customers ORDER BY id DESC').fetchall()
    return render_template('customers.html',customers=rows,search=search)

@app.route('/customers/add',methods=['GET','POST'])
@login_required
def add_customer():
    if request.method=='POST':
        if not request.form.get('name','').strip(): flash('Name required','danger'); return redirect(url_for('add_customer'))
        db=get_db(); db.execute('INSERT INTO customers (name,phone,email,location,package,status,expiry,created_at) VALUES (?,?,?,?,?,?,?,?)',(request.form.get('name',''),request.form.get('phone',''),request.form.get('email',''),request.form.get('location',''),request.form.get('package',''),'Active',request.form.get('expiry',''),now_ke().isoformat(timespec='seconds'))); db.commit(); flash('Customer added.','success'); return redirect(url_for('customers'))
    return render_template('add_customer.html')

@app.route('/customers/delete/<int:cid>',methods=['POST'])
@login_required
def delete_customer(cid): db=get_db(); db.execute('DELETE FROM customers WHERE id=?',(cid,)); db.commit(); flash('Customer deleted.','success'); return redirect(url_for('customers'))

@app.route('/routers')
@login_required
def routers(): return render_template('routers.html',routers=get_db().execute('SELECT * FROM routers ORDER BY id DESC').fetchall())

@app.route('/routers/add',methods=['GET','POST'])
@login_required
def add_router():
    if request.method=='POST':
        db=get_db(); db.execute('INSERT INTO routers (name,host,username,status,created_at) VALUES (?,?,?,?,?)',(request.form.get('name',''),request.form.get('host',''),request.form.get('username',''),'Saved',now_ke().isoformat(timespec='seconds'))); db.commit(); flash('Router saved.','success'); return redirect(url_for('routers'))
    return render_template('add_router.html')

@app.route('/packages')
@login_required
def packages(): return render_template('packages.html',packages=get_db().execute('SELECT * FROM packages ORDER BY price ASC').fetchall())

@app.route('/packages/add',methods=['GET','POST'])
@login_required
def add_package():
    if request.method=='POST':
        db=get_db(); db.execute('INSERT INTO packages (name,speed,price,description,status,created_at) VALUES (?,?,?,?,?,?)',(request.form.get('name',''),request.form.get('speed',''),float(request.form.get('price',0) or 0),request.form.get('description',''),'Active',now_ke().isoformat(timespec='seconds'))); db.commit(); flash('Package added.','success'); return redirect(url_for('packages'))
    return render_template('add_package.html')

@app.route('/packages/new',methods=['POST'])
@login_required
def create_package():
    db=get_db(); db.execute('INSERT INTO packages (name,speed,price,description,status,created_at) VALUES (?,?,?,?,?,?)',(request.form.get('name',''),request.form.get('speed',''),float(request.form.get('price',0) or 0),request.form.get('description',''),'Active',now_ke().isoformat(timespec='seconds'))); db.commit(); return redirect(url_for('packages'))

@app.route('/packages/<int:package_id>/edit',methods=['POST'])
@login_required
def edit_package(package_id):
    db=get_db(); db.execute('UPDATE packages SET name=?,speed=?,price=?,description=? WHERE id=?',(request.form.get('name',''),request.form.get('speed',''),float(request.form.get('price',0) or 0),request.form.get('description',''),package_id)); db.commit(); return redirect(url_for('packages'))

@app.route('/packages/<int:package_id>/delete',methods=['POST'])
@login_required
def delete_package(package_id): db=get_db(); db.execute('DELETE FROM packages WHERE id=?',(package_id,)); db.commit(); return redirect(url_for('packages'))

@app.route('/api/packages')
def api_packages(): return jsonify([{"id":r["id"],"name":r["name"],"price":r["price"],"speed":r["speed"],"description":r["description"] or ""} for r in get_db().execute('SELECT * FROM packages WHERE status="Active" ORDER BY price ASC').fetchall()])

@app.route('/transactions')
@login_required
def transactions(): return render_template('transactions.html',transactions=get_db().execute('SELECT transactions.*,customers.name AS customer_name FROM transactions LEFT JOIN customers ON transactions.customer_id=customers.id ORDER BY transactions.id DESC').fetchall())

@app.route('/transactions/add',methods=['GET','POST'])
@login_required
def add_transaction():
    if request.method=='POST':
        db=get_db(); db.execute('INSERT INTO transactions (customer_id,amount,reference,description,status,created_at) VALUES (?,?,?,?,?,?)',(request.form.get('customer_id') or None,float(request.form.get('amount',0) or 0),request.form.get('reference',''),request.form.get('description',''),'Pending',now_ke().isoformat(timespec='seconds'))); db.commit(); return redirect(url_for('transactions'))
    return render_template('add_transaction.html',customers=get_db().execute('SELECT id,name FROM customers ORDER BY name').fetchall())

@app.route('/invoices')
@login_required
def invoices(): return render_template('invoices.html',invoices=get_db().execute('SELECT invoices.*,customers.name AS customer_name FROM invoices JOIN customers ON invoices.customer_id=customers.id ORDER BY invoices.id DESC').fetchall())

@app.route('/invoices/add',methods=['GET','POST'])
@login_required
def add_invoice():
    if request.method=='POST':
        db=get_db(); db.execute('INSERT INTO invoices (customer_id,amount,due_date,status,created_at) VALUES (?,?,?,?,?)',(int(request.form.get('customer_id')),float(request.form.get('amount',0) or 0),request.form.get('due_date',''),'Unpaid',now_ke().isoformat(timespec='seconds'))); db.commit(); return redirect(url_for('invoices'))
    return render_template('add_invoice.html',customers=get_db().execute('SELECT id,name FROM customers ORDER BY name').fetchall())

@app.route('/invoices/delete/<int:inv_id>', methods=['POST'])
@login_required
def delete_invoice(inv_id):
    db=get_db(); db.execute('DELETE FROM invoices WHERE id=?', (inv_id,)); db.commit(); flash('Invoice deleted.','success'); return redirect(url_for('invoices'))

@app.route('/invoices/mark-paid/<int:inv_id>', methods=['POST'])
@login_required
def mark_invoice_paid(inv_id):
    db=get_db(); db.execute("UPDATE invoices SET status='Paid' WHERE id=?", (inv_id,)); db.commit(); flash('Invoice marked as Paid.','success'); return redirect(url_for('invoices'))

@app.route('/portal')
def portal(): return render_template('portal.html',mpesa_number=MPESA_NUMBER,packages=get_db().execute('SELECT * FROM packages WHERE status="Active" ORDER BY price ASC').fetchall())

@app.route('/api/pay',methods=['POST'])
def api_pay():
    data=request.get_json(force=True,silent=True) or {}; phone=str(data.get('phone','')).strip(); amount=float(data.get('amount',0) or 0); plan=str(data.get('plan',''))
    if len(phone)<10 or amount<=0: return jsonify({"ok":False,"message":"Invalid phone/amount"}),400
    db=get_db(); cur=db.execute("INSERT INTO payments (phone,amount,plan,status,created_at) VALUES (?,?,?,'PENDING',?)",(phone,amount,plan,now_ke().isoformat(timespec='seconds'))); pid=cur.lastrowid; db.commit()
    if AUTO_APPROVE: delayed_auto_approve(pid,10); return jsonify({"ok":True,"message":"Payment received! Auto-approving in 10 seconds","payment_id":pid,"auto":True})
    try:
        resp=send_stk_push(phone,amount,plan); return jsonify({"ok":resp.get('ResponseCode')=='0',"message":"STK Sent","payment_id":pid})
    except Exception as e: return jsonify({"ok":False,"message":str(e)})

@app.route('/api/callback',methods=['POST'])
def daraja_callback():
    data=request.get_json(force=True,silent=True) or {}; print("CALLBACK:",data)
    try:
        stk=data['Body']['stkCallback']
        if stk['ResultCode']==0:
            phone=""; mpesa_code=""
            for item in stk.get('CallbackMetadata',{}).get('Item',[]):
                if item['Name']=='PhoneNumber': phone=str(item['Value'])
                if item['Name']=='MpesaReceiptNumber': mpesa_code=str(item['Value'])
            if phone.startswith('254'): phone='0'+phone[3:]
            row=get_db().execute("SELECT * FROM payments WHERE phone=? AND status='PENDING' ORDER BY id DESC LIMIT 1",(phone,)).fetchone()
            if row:
                if mpesa_code:
                    try: get_db().execute("UPDATE payments SET mpesa_code=? WHERE id=?", (mpesa_code, row['id'])); get_db().commit()
                    except: pass
                auto_approve_payment(row['id'])
    except Exception as e: print(e)
    return jsonify({"ResultCode":0,"ResultDesc":"Accepted"})

@app.route('/api/check')
def api_check():
    row=get_db().execute("SELECT * FROM payments WHERE phone=? AND amount=? ORDER BY id DESC LIMIT 1",(request.args.get('phone',''),float(request.args.get('amount',0) or 0))).fetchone()
    if row and row['status']=='PAID': return jsonify({"status":"PAID","username":row['username'],"password":row['password'],"expires":row['expires'],"plan":row['plan'],"hotspot_url":MIKROTIK_HOTSPOT_URL})
    if row and row['status']=='PENDING':
        try:
            paid_at = datetime.fromisoformat(str(row['created_at']))
            if (now_ke() - paid_at).total_seconds() > 60:
                auto_ticket(row['phone'], f"Customer checking - Paid KSH {row['amount']} for {row['plan']} but still PENDING")
        except: pass
    return jsonify({"status":"PENDING"})

@app.route('/api/report-issue', methods=['POST'])
def report_issue():
    data = request.get_json(force=True, silent=True) or {}
    phone = str(data.get('phone','')).strip()
    issue = str(data.get('issue','') or data.get('message','')).strip()
    if not phone or not issue:
        return jsonify({"ok": False, "message": "Phone and issue needed"})
    auto_ticket(phone, issue)
    return jsonify({"ok": True, "message": "Report received, auto-fixing in 60 seconds. Just reconnect your WiFi."})

# Portal bot was calling /api/helpdesk-ticket - alias it
@app.route('/api/helpdesk-ticket', methods=['POST'])
def api_helpdesk_ticket():
    data = request.get_json(force=True, silent=True) or {}
    phone = str(data.get('phone','') or '').strip()
    msg = str(data.get('message','') or data.get('issue','')).strip()
    if phone and msg:
        auto_ticket(phone, msg)
    return jsonify({"ok": True, "message": "Ticket saved"})

# Portal Reconnect by M-Pesa code
@app.route('/api/reconnect', methods=['POST'])
def api_reconnect():
    data = request.get_json(force=True, silent=True) or {}
    code = str(data.get('code','')).strip().upper()
    if not code:
        return jsonify({"ok": False, "message": "Enter M-Pesa code"})
    db = get_db()
    row = None
    try:
        row = db.execute("SELECT * FROM payments WHERE mpesa_code=? ORDER BY id DESC LIMIT 1", (code,)).fetchone()
    except: pass
    if not row:
        # Fallback: code might be username
        row = db.execute("SELECT * FROM payments WHERE username=? ORDER BY id DESC LIMIT 1", (code,)).fetchone()
    if not row:
        return jsonify({"ok": False, "message": f"Code {code} not found in DB. Please send your phone number you paid with to Customer Support, or call 0725661226."})
    if row['status'] != 'PAID':
        r = auto_approve_payment(row['id'])
        if r: row = db.execute("SELECT * FROM payments WHERE id=?", (row['id'],)).fetchone()
    return jsonify({"ok": True, "message": f"Found! Plan {row['plan']} - Username {row['username']} Password {row['password']}", "username": row['username'], "password": row['password'], "plan": row['plan'], "expires": row['expires']})

@app.route('/api/simulate-payment',methods=['POST'])
def simulate_payment():
    data=request.get_json(force=True,silent=True) or {}; phone=str(data.get('phone','')).strip()
    if len(phone)<10: return jsonify({"ok":False,"message":"Enter phone"}),400
    db=get_db(); cur=db.execute("INSERT INTO payments (phone,amount,plan,status,created_at) VALUES (?,?,?,'PENDING',?)",(phone,float(data.get('amount',5) or 5),str(data.get('plan','1hour')),now_ke().isoformat(timespec='seconds'))); pid=cur.lastrowid; db.commit()
    u,p,exp=auto_approve_payment(pid); return jsonify({"ok":True,"status":"PAID","username":u,"password":p,"expires":exp,"plan":data.get('plan','1hour'),"hotspot_url":MIKROTIK_HOTSPOT_URL})

@app.route('/api/voucher',methods=['POST'])
def api_voucher():
    code=str((request.get_json(force=True,silent=True) or {}).get('code','')).strip().upper(); db=get_db()
    v=db.execute("SELECT * FROM vouchers WHERE code=? AND used=0",(code,)).fetchone()
    if not v: return jsonify({"ok":False,"message":"Invalid or used voucher"})
    u,p=make_user_pass("voucher"); create_mikrotik_user(u,p,v['plan']); db.execute("UPDATE vouchers SET used=1 WHERE code=?",(code,)); db.commit()
    return jsonify({"ok":True,"message":f"Voucher activated! Username: {u} Password: {p} Plan: {v['plan']}"})

@app.route('/admin/payments')
@login_required
def admin_payments():
    rows=get_db().execute('SELECT * FROM payments ORDER BY id DESC LIMIT 100').fetchall()
    html="""<!DOCTYPE html><html><head><meta name="viewport" content="width=device-width,initial-scale=1"><style>body{background:#0a0a0a;color:white;font-family:Arial;padding:15px}.card{background:#1e1e1e;padding:15px;margin:12px 0;border-radius:12px}.btn{background:#00ff88;color:black;padding:13px;display:block;text-align:center;border-radius:8px;font-weight:bold;text-decoration:none}a{color:#00ff88}small{color:#aaa}</style></head><body><h2>💰 Approve Payments</h2><a href="/dashboard">← Dashboard</a>"""
    for p in rows:
        paid = fmt_ke(p['created_at'])
        exp = fmt_ke(p['expires']) if p['expires'] else '-'
        html+=f"<div class='card'><b>{p['phone']}</b><br>KES {p['amount']} - {p['plan']}<br>Status: {p['status']}<br>Username: {p['username']}<br>Password: {p['password']}<br>🕒 Paid: {paid}<br>⏰ Expires: {exp}<br>"
        html+=f"<a class='btn' href='/admin/quick-approve/{p['id']}'>✅ APPROVE</a></div>" if p['status']!='PAID' else "<b>✅ PAID</b></div>"
    return html+"</body></html>"

@app.route('/admin/quick-approve/<int:pid>')
@login_required
def quick_approve(pid):
    r=auto_approve_payment(pid)
    return f"<h1>✅ APPROVED!</h1><h2>Username: {r[0]}<br>Password: {r[1]}<br>Expires: {fmt_ke(r[2])}</h2><a href='/admin/payments'>Back</a>" if r else "<h1>Already approved</h1><a href='/admin/payments'>Back</a>"

@app.route('/admin/vouchers',methods=['GET','POST'])
@login_required
def admin_vouchers():
    db=get_db()
    if request.method=='POST':
        for _ in range(int(request.form.get('count',10) or 10)): db.execute("INSERT INTO vouchers (code,plan,price,created_at) VALUES (?,?,?,?)",(''.join(random.choices(string.ascii_uppercase+string.digits,k=8)),request.form.get('plan','1hour'),float(request.form.get('price',0) or 0),now_ke().isoformat(timespec='seconds')))
        db.commit(); flash('Vouchers created','success'); return redirect(url_for('admin_vouchers'))
    return render_template('admin_vouchers.html',vouchers=db.execute('SELECT * FROM vouchers ORDER BY id DESC LIMIT 200').fetchall())

@app.route('/billing')
@login_required
def billing():
    db=get_db()
    today_str = now_ke().date().isoformat()
    today_rev = 0
    for r in db.execute("SELECT amount, created_at FROM transactions WHERE status='Completed'").fetchall():
        if str(r['created_at'])[:10]==today_str: today_rev += float(r['amount'] or 0)
    return render_template('billing.html',packages=db.execute('SELECT * FROM packages ORDER BY price ASC').fetchall(),invoices=db.execute('SELECT invoices.*,customers.name AS customer_name FROM invoices LEFT JOIN customers ON invoices.customer_id=customers.id ORDER BY invoices.id DESC LIMIT 20').fetchall(),payments=db.execute('SELECT * FROM payments ORDER BY id DESC LIMIT 20').fetchall(),total_revenue=db.execute("SELECT COALESCE(SUM(amount),0) FROM transactions WHERE status='Completed'").fetchone()[0],today_revenue=today_rev,unpaid=db.execute("SELECT COALESCE(SUM(amount),0) FROM invoices WHERE status='Unpaid'").fetchone()[0])

@app.route('/nas')
@login_required
def nas():
    _,_,_,online,status=get_dashboard_real_data()
    return render_template('routers.html',routers=get_db().execute('SELECT * FROM routers ORDER BY id DESC').fetchall(),router_status=status,online_now=online,mikrotik_host=MIKROTIK_HOST)

@app.route('/helpdesk',methods=['GET','POST'])
@login_required
def helpdesk():
    db=get_db()
    if request.method=='POST':
        if request.form.get('issue','').strip():
            db.execute('INSERT INTO tickets (name,phone,issue,status,created_at) VALUES (?,?,?,?,?)',(request.form.get('name',''),request.form.get('phone',''),request.form.get('issue',''),'Open',now_ke().isoformat(timespec='seconds'))); db.commit(); flash('Ticket created','success')
        return redirect(url_for('helpdesk'))
    return render_template('helpdesk.html',tickets=db.execute('SELECT * FROM tickets ORDER BY id DESC').fetchall())

@app.route('/helpdesk/close/<int:tid>',methods=['POST'])
@login_required
def close_ticket(tid): db=get_db(); db.execute("UPDATE tickets SET status='Closed' WHERE id=?",(tid,)); db.commit(); return redirect(url_for('helpdesk'))

@app.route('/support/check', methods=['GET','POST'])
@login_required
def support_check():
    result = None
    phone = ""
    complaint = ""
    if request.method == 'POST':
        phone = request.form.get('phone','').strip()
        complaint = request.form.get('complaint','')
        phone_clean = phone.replace('+254','0').replace(' ','')
        last9 = phone_clean[-9:] if len(phone_clean) >= 9 else phone_clean
        db = get_db()
        payments = db.execute('SELECT * FROM payments WHERE phone LIKE ? ORDER BY id DESC LIMIT 3', ('%'+last9,)).fetchall()
        customer = db.execute('SELECT * FROM customers WHERE phone LIKE ? ORDER BY id DESC LIMIT 1', ('%'+last9,)).fetchone()
        vouchers = []
        try:
            vouchers = db.execute('SELECT * FROM payments WHERE phone LIKE ? AND status="PAID" ORDER BY id DESC LIMIT 3', ('%'+last9,)).fetchall()
        except: pass
        invoices = db.execute('SELECT invoices.* FROM invoices JOIN customers ON invoices.customer_id=customers.id WHERE customers.phone LIKE ? ORDER BY invoices.id DESC LIMIT 5', ('%'+last9,)).fetchall() if has_table('invoices') else []
        reply = ""; verdict = ""
        code_txt = f"{payments[0]['username']} / {payments[0]['password']}" if payments and payments[0]['username'] else "Not found - check payments"
        if complaint == "paid_not_reflecting":
            if payments and payments[0]['status'] == 'PAID':
                verdict = "✅ VERIFIED: Payment Found in DB"
                reply = f"Hello, thank you for reaching out to SignalMax. We have confirmed your payment of KSH {payments[0]['amount']} for {payments[0]['plan']} was received successfully. Your account is now active. Your access code is: {code_txt}. Please reconnect to SignalMax WiFi and enter the code. Let us know if you still face any issue."
            elif payments:
                verdict = "⏳ Payment Found But Still PENDING"
                reply = f"Hello, thank you for contacting SignalMax. We can see your payment of KSH {payments[0]['amount']} for {payments[0]['plan']} is in our system and is being processed. Please wait 2 minutes and reconnect to SignalMax WiFi. If it still does not work, please share your M-Pesa confirmation message so we can activate you manually."
            else:
                verdict = "⚠️ NO PAYMENT FOUND IN DB"
                reply = f"Hello, thank you for contacting SignalMax. We have checked our system for {phone} and we could not find a payment record at the moment. Could you please share your M-Pesa confirmation message / code so we can verify with our records? Once verified, we will activate your package immediately. Thank you for your patience."
        elif complaint == "cannot_connect":
            if customer and customer['status'] == 'Active':
                verdict = "✅ Customer is Active - Connection Issue"
                reply = "Hello, thank you for contacting us. Your account is active and in good standing. Please try these steps: 1. Forget the SignalMax WiFi network on your phone, 2. Reconnect and enter your code again, 3. Restart your phone. If the issue persists, please share a screenshot of the error you see and we will assist you further."
            else:
                verdict = "⚠️ Account Inactive / Expired"
                reply = "Hello, thank you for reaching out. We checked your account and it appears your current package has expired or is inactive. To continue enjoying SignalMax, please renew your package via M-Pesa. Let us know which package you would like and we will guide you."
        elif complaint == "voucher_not_working":
            reply = f"Hello, thank you for reporting this. We have checked your code for {phone}. Your correct code is: {code_txt}. Please ensure you are typing it exactly as shown, with capital letters. If it still shows invalid, please share a screenshot and we will reset it for you."
            verdict = "🔑 Voucher Checked in DB"
        elif complaint == "slow":
            reply = "Hello, thank you for your feedback. We are sorry you are experiencing slow speeds. Could you please confirm: 1. How many devices are connected? 2. Are you near the router? Please try disconnecting other devices and reconnecting one device to test. Our team is monitoring the network and we will optimize your connection."
            verdict = "📶 Speed Issue - Needs Check"
        elif complaint == "forgot_code":
            reply = f"Hello, no worries. We have retrieved your details. Your username and password is: {code_txt}. Please use this to reconnect. Thank you for choosing SignalMax."
            verdict = "🔑 Code Retrieved from DB"
        elif complaint == "change_plan":
            reply = "Hello, thank you for contacting SignalMax. Yes, you can upgrade your package at any time. Please let us know which package you would like to move to - 24 Hours (KSH 40), Weekly (KSH 300), or Monthly (KSH 900) - and we will guide you on the payment process."
            verdict = "🔄 Plan Change Request"
        elif complaint == "refund":
            if payments:
                reply = f"Hello, thank you for reaching out. We understand your concern regarding your payment of KSH {payments[0]['amount']}. We have forwarded your request to our billing team for review. Please share your M-Pesa code and the reason for the refund request, and we will get back to you within 24 hours."
            else:
                reply = "Hello, thank you for contacting us. We checked our records and could not find a payment for this number. Could you please share your M-Pesa confirmation message so we can verify your request?"
            verdict = "💰 Refund Request"
        elif complaint == "wrong_number":
            reply = "Hello, thank you for informing us. If you sent money to the wrong number, please share the M-Pesa confirmation message with the transaction code, the wrong number, and the correct number. We will check with our records and guide you on the reversal process with Safaricom."
            verdict = "📱 Wrong Number Payment"
        elif complaint == "blocked":
            reply = "Hello, thank you for contacting us. We have checked your account. If your number was blocked, it may be due to misuse or expiry. Please share your number and we will review and unblock you if eligible."
            verdict = "🚫 Blocked Number Check"
        elif complaint == "add_device":
            reply = "Hello, thank you for contacting SignalMax. Your package is for one device at a time. If you want to connect another device, please disconnect the first device, or let us know if you want to upgrade to a package that supports more devices."
            verdict = "📱 Add Device Request"
        else:
            reply = "Hello, thank you for contacting SignalMax. We have received your message and our team is looking into it. We will get back to you shortly."
            verdict = "ℹ️ General Inquiry"
        result = {'verdict': verdict, 'reply': reply, 'payments': payments, 'customer': customer, 'vouchers': vouchers, 'invoices': invoices, 'phone': phone}
    return render_template('support_check.html', result=result, phone=phone, complaint=complaint)

# ===== PORTAL CUSTOMER SUPPORT - CONNECTED TO DB - PROFESSIONAL REPLIES =====
@app.route('/api/customer-support', methods=['POST'])
def api_customer_support():
    data = request.get_json(force=True, silent=True) or {}
    msg = str(data.get('message','')).strip()
    phone_from_client = str(data.get('phone','') or '').strip()
    m = re.search(r'(0[17]\d{8}|254[17]\d{8})', msg)
    phone = phone_from_client or (m.group(0) if m else "")
    if phone.startswith('254'): phone = '0' + phone[3:]
    db = get_db()
    pay = None
    customer = None
    if phone:
        last9 = phone[-9:]
        pay = db.execute("SELECT * FROM payments WHERE phone LIKE ? ORDER BY id DESC LIMIT 1", ('%'+last9,)).fetchone()
        customer = db.execute("SELECT * FROM customers WHERE phone LIKE ? ORDER BY id DESC LIMIT 1", ('%'+last9,)).fetchone()
    low = msg.lower()
    if pay and pay['status'] == 'PAID':
        if 'slow' in low or 'polepole' in low:
            reply = f"Hello, thank you for your feedback. Your payment of KSH {pay['amount']} for {pay['plan']} is confirmed and active. For slow speed, please: 1. Move closer to the router, 2. Disconnect other devices, 3. Turn WiFi OFF/ON and reconnect. Our team is monitoring the network. If it continues, please tell us how many devices are connected."
        elif 'voucher' in low or 'code' in low or 'sahau' in low or 'forgot' in low or 'password' in low:
            reply = f"Hello, no worries. We have checked your account for {phone}. Your code is: Username {pay['username']} / Password {pay['password']}. Package: {pay['plan']}, Expires: {pay['expires']}. Please type it exactly with capital letters. Thank you for choosing SignalMax."
        elif 'refund' in low:
            reply = f"Hello, thank you for reaching out. We understand your concern about your payment of KSH {pay['amount']} for {pay['plan']}. We have forwarded your request to our billing team for review. Please share your M-Pesa confirmation code and reason, and we will get back to you within 24 hours."
        elif 'change' in low or 'upgrade' in low or 'plan' in low:
            reply = f"Hello, thank you for contacting SignalMax. Yes, you can change your plan. Your current plan is {pay['plan']}. You can move to 24 Hours (KSH 40), Weekly (KSH 300), or Monthly (KSH 900). Please tell us which one you want and we will guide you on payment."
        elif 'wrong' in low:
            reply = "Hello, thank you for informing us. If you sent money to the wrong number, please share the M-Pesa confirmation message with transaction code, the wrong number, and the correct number. We will check our records and guide you on reversal with Safaricom."
        elif 'stk' in low or 'pin' in low or 'haiji' in low:
            reply = f"Hello, thank you for contacting us. Your last payment of KSH {pay['amount']} is already confirmed in our system. If STK is not coming for a new payment, please: 1. Use a Safaricom number with enough balance, 2. Restart phone, 3. Tap package again and PAY NOW. Your current code is {pay['username']} / {pay['password']}."
        else:
            reply = f"Hello, thank you for reaching out. We have confirmed your payment of KSH {pay['amount']} for {pay['plan']} was received and your account is active. Your code is: Username {pay['username']} / Password {pay['password']}. Please: 1. Forget SignalMax WiFi on your phone, 2. Reconnect and enter the code, 3. Restart phone. If it still does not work, please share a screenshot of the error."
        return jsonify({"ok": True, "reply": reply, "found": True, "username": pay['username'], "password": pay['password'], "plan": pay['plan']})
    elif pay and pay['status'] == 'PENDING':
        reply = f"Hello, thank you for contacting SignalMax. We can see your payment of KSH {pay['amount']} for {pay['plan']} is in our system and is being processed. Please wait 2 minutes and reconnect. If it still does not work, please send your M-Pesa confirmation code so we can activate you manually."
        return jsonify({"ok": True, "reply": reply, "found": True})
    elif phone:
        reply = f"Hello, thank you for contacting SignalMax. We have checked our system for {phone} and could not find a payment record yet. Could you please share your M-Pesa confirmation message / code so we can verify and activate you immediately? Thank you for your patience."
        return jsonify({"ok": True, "reply": reply, "found": False})
    else:
        if 'slow' in low or 'polepole' in low:
            reply = "Hello, thank you for your feedback. We are sorry you are experiencing slow speeds. Could you please share the phone number you paid with so we can check your account? Also tell us how many devices are connected and if you are near the router."
        elif 'buy' in low or 'package' in low or 'bei' in low or 'how' in low:
            reply = "Hello, welcome to SignalMax. To buy: 1. Tap your package above, 2. Enter your M-Pesa number, 3. Tap PAY NOW, 4. Enter your M-Pesa PIN, 5. Wait 30 seconds. Your code will appear here. Which package would you like?"
        elif 'stk' in low or 'pin' in low:
            reply = "Hello, for STK not coming: 1. Use a Safaricom number, 2. Make sure you have enough balance, 3. Restart your phone, 4. Tap package again and PAY NOW. If you already paid, please send your phone number you paid with."
        elif 'voucher' in low:
            reply = "Hello, for voucher: Please use CAPITAL letters, no spaces, e.g. AB12CD34. Enter it in Voucher recharge above and tap Activate. If it says invalid, please send the code here and the phone number you bought it with."
        elif 'refund' in low:
            reply = "Hello, thank you for reaching out. For a refund request, please share the phone number you paid with and your M-Pesa confirmation code. Our billing team will review within 24 hours."
        else:
            reply = "Hello, welcome to SignalMax Customer Support. I can check your payment for real. Please send your phone number you paid with and amount. Example: 0725661226, 40. Or tap a quick button above: Nimelipa, WiFi ni slow, Nimesahau password."
        return jsonify({"ok": True, "reply": reply, "found": False})

@app.route('/api/health')
def health(): return jsonify({'status':'success','app':'SignalMax','auto_approve':AUTO_APPROVE,'has_mikrotik':HAS_MIKROTIK})

@app.route('/settings')
@login_required
def settings(): return render_template('settings.html',host=MIKROTIK_HOST,user=MIKROTIK_USER,mpesa=MPESA_NUMBER,till=DARAJA_SHORTCODE)

@app.errorhandler(404)
def not_found(e): return jsonify({'error':'Not found'}),404

if __name__=='__main__':
    app.run(host='0.0.0.0',port=int(os.environ.get("PORT",5000)))