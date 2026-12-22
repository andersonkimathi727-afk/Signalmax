import hmac
import os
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
    db.commit()
    if db.execute('SELECT COUNT(*) FROM packages').fetchone()[0] == 0:
        now = now_ke().isoformat(timespec='seconds')
        packs = [('1hour','MAX 7mbps',5,'1 Hour'),('2hours','MAX 7mbps',10,'2 Hours'),('4hours','MAX 7mbps',20,'4 Hours'),('12hours','MAX 7mbps',30,'12 Hours'),('24hours','MAX 10mbps',40,'24 Hours'),('Weekly','MAX 10mbps',300,'Weekly'),('Monthly','MAX 10mbps',900,'Monthly')]
        for n,s,p,d in packs: db.execute('INSERT INTO packages (name,speed,price,description,status,created_at) VALUES (?,?,?,?,?,?)', (n,s,p,d,'Active',now))
        db.commit()

with app.app_context(): init_db()

def get_plan_duration(plan): return {'1hour':'1h','2hours':'2h','4hours':'4h','12hours':'12h','24hours':'1d','Weekly':'7d','Monthly':'30d'}.get(plan, '1d')

def create_mikrotik_user(username, password, plan):
    try:
        from routeros_api import RouterOsApiPool
        pool = RouterOsApiPool(MIKROTIK_HOST, username=MIKROTIK_USER, password=MIKROTIK_PASS, plaintext_login=True); api = pool.get_api()
        try: api.get_resource('/ip/hotspot/user').add(name=username, password=password, profile=plan, limit_uptime=get_plan_duration(plan))
        except Exception: api.get_resource('/ip/hotspot/user').add(name=username, password=password, profile='default', limit_uptime=get_plan_duration(plan))
        pool.disconnect(); print(f"[MikroTik] Created {username} plan {plan}"); return True
    except Exception as e: print(f"[MikroTik] OFF / Error: {e}"); return False

def make_user_pass(phone): return "SIG" + str(random.randint(1000,9999)), ''.join(random.choices(string.digits, k=4))

# ===== FULLY AUTO HELPDESK =====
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

# ===== AUTO FIX + AUTO RECONNECT - RUNS EVERY 60 SECONDS =====
def auto_fix_tickets():
    while True:
        try:
            import time
            time.sleep(60)
            with app.app_context():
                db = get_db()
                # 1. Auto-create ticket for any PENDING payment stuck > 2 minutes
                for p in db.execute("SELECT * FROM payments WHERE status='PENDING'").fetchall():
                    try:
                        paid_at = datetime.fromisoformat(str(p['created_at']))
                        if (now_ke() - paid_at).total_seconds() > 120:
                            auto_ticket(p['phone'], f"Paid KSH {p['amount']} for {p['plan']} but still PENDING after 2 mins - auto reconnecting")
                    except: pass
                # 2. Fix all Open tickets
                tickets = db.execute("SELECT * FROM tickets WHERE status='Open'").fetchall()
                for t in tickets:
                    phone = t['phone']
                    print(f"[AUTO-FIX] Trying {phone} - {t['issue']}")
                    pay = db.execute("SELECT * FROM payments WHERE phone=? ORDER BY id DESC LIMIT 1", (phone,)).fetchone()
                    if not pay:
                        continue
                    if pay['status'] != 'PAID':
                        r = auto_approve_payment(pay['id'])
                        if r:
                            db.execute("UPDATE tickets SET status='Closed' WHERE id=?", (t['id'],)); db.commit()
                            print(f"[AUTO-FIX] Fixed {phone} - approved {r[0]}")
                            continue
                    if pay['status'] == 'PAID' and pay['username']:
                        ok = create_mikrotik_user(pay['username'], pay['password'], pay['plan'])
                        if ok:
                            db.execute("UPDATE tickets SET status='Closed' WHERE id=?", (t['id'],)); db.commit()
                            print(f"[AUTO-FIX] Fixed {phone} - recreated MikroTik user {pay['username']}")
                            continue
                    try:
                        exp = datetime.strptime(pay['expires'], '%Y-%m-%d %H:%M')
                        if exp < now_ke():
                            new_exp = (now_ke() + timedelta(hours=2)).strftime('%Y-%m-%d %H:%M')
                            db.execute("UPDATE payments SET expires=? WHERE id=?", (new_exp, pay['id']))
                            db.execute("UPDATE customers SET expiry=? WHERE phone=?", (new_exp, phone))
                            create_mikrotik_user(pay['username'], pay['password'], pay['plan'])
                            db.execute("UPDATE tickets SET status='Closed' WHERE id=?", (t['id'],)); db.commit()
                            print(f"[AUTO-FIX] Fixed {phone} - extended to {new_exp}")
                    except: pass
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
def packages(): return render_template('packages.html',packages=get_db().execute('SELECT * FROM packages ORDER BY id DESC').fetchall())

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
            phone=""
            for item in stk.get('CallbackMetadata',{}).get('Item',[]):
                if item['Name']=='PhoneNumber': phone=str(item['Value'])
            if phone.startswith('254'): phone='0'+phone[3:]
            row=get_db().execute("SELECT * FROM payments WHERE phone=? AND status='PENDING' ORDER BY id DESC LIMIT 1",(phone,)).fetchone()
            if row: auto_approve_payment(row['id'])
    except Exception as e: print(e)
    return jsonify({"ResultCode":0,"ResultDesc":"Accepted"})

@app.route('/api/check')
def api_check():
    row=get_db().execute("SELECT * FROM payments WHERE phone=? AND amount=? ORDER BY id DESC LIMIT 1",(request.args.get('phone',''),float(request.args.get('amount',0) or 0))).fetchone()
    if row and row['status']=='PAID': return jsonify({"status":"PAID","username":row['username'],"password":row['password'],"expires":row['expires'],"plan":row['plan'],"hotspot_url":MIKROTIK_HOTSPOT_URL})
    # If still PENDING and customer is checking, auto-create ticket so auto-fix will handle it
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
    issue = str(data.get('issue','')).strip()
    if not phone or not issue:
        return jsonify({"ok": False, "message": "Phone and issue needed"})
    auto_ticket(phone, issue)
    return jsonify({"ok": True, "message": "Report received, auto-fixing in 60 seconds. Just reconnect your WiFi."})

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

@app.route('/api/health')
def health(): return jsonify({'status':'success','app':'SignalMax','auto_approve':AUTO_APPROVE})

@app.route('/settings')
@login_required
def settings(): return render_template('settings.html',host=MIKROTIK_HOST,user=MIKROTIK_USER,mpesa=MPESA_NUMBER,till=DARAJA_SHORTCODE)

@app.errorhandler(404)
def not_found(e): return jsonify({'error':'Not found'}),404

if __name__=='__main__':
    app.run(host='0.0.0.0',port=int(os.environ.get("PORT",5000)))