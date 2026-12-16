# MikroTik Router Service - DEMO MODE ON by default
# When you get client's router, set DEMO_MODE = False

DEMO_MODE = True

# Fake online users for demo - so dashboard doesn't look empty
DEMO_ONLINE = [
    {"user": "0712345678", "ip": "192.168.88.10", "uptime": "2h 14m", "download": "1.2 GB"},
    {"user": "0722334455", "ip": "192.168.88.11", "uptime": "45m", "download": "340 MB"},
    {"user": "0700112233", "ip": "192.168.88.12", "uptime": "5h 02m", "download": "2.8 GB"},
]

def _connect(router):
    """Real connection - only used when DEMO_MODE = False"""
    # We use routeros_api if installed, else fallback
    try:
        import routeros_api
        conn = routeros_api.RouterOsApiPool(
            router.host,
            username=router.username,
            password=router.password,
            port=router.api_port,
            plaintext_login=True
        )
        return conn.get_api()
    except ImportError:
        raise Exception("routeros_api not installed. Run: pip install routeros-api")
    except Exception as e:
        raise Exception(f"Cannot connect to {router.host}: {str(e)}")

def test_connection(router):
    """Check if router is reachable. In DEMO, always True."""
    if DEMO_MODE:
        print(f"[DEMO ROUTER] Pretending connected to {router.name} ({router.host})")
        return True
    try:
        api = _connect(router)
        # Try to list interfaces - if it works, we are connected
        api.get_resource('/interface').get()
        return True
    except Exception as e:
        print(f"Router test failed: {e}")
        return False

def enable_user(router, username):
    """Un-suspend / Activate user on MikroTik (PPP Secret / Hotspot)"""
    if DEMO_MODE:
        print(f"[DEMO ROUTER] Would ENABLE user {username} on {router.name}")
        return True
    try:
        api = _connect(router)
        # Try PPP Secrets first - most ISPs use PPPoE
        secrets = api.get_resource('/ppp/secret')
        users = secrets.get(name=username)
        if users:
            secrets.set(id=users[0]['id'], disabled='false')
            return True
        # Try Hotspot users if not PPPoE
        hotspot = api.get_resource('/ip/hotspot/user')
        h_users = hotspot.get(name=username)
        if h_users:
            hotspot.set(id=h_users[0]['id'], disabled='false')
            return True
        print(f"User {username} not found on router")
        return False
    except Exception as e:
        print(f"enable_user error: {e}")
        return False

def disable_user(router, username):
    """Suspend user - cuts internet immediately"""
    if DEMO_MODE:
        print(f"[DEMO ROUTER] Would DISABLE user {username} on {router.name}")
        return True
    try:
        api = _connect(router)
        secrets = api.get_resource('/ppp/secret')
        users = secrets.get(name=username)
        if users:
            secrets.set(id=users[0]['id'], disabled='true')
            return True
        hotspot = api.get_resource('/ip/hotspot/user')
        h_users = hotspot.get(name=username)
        if h_users:
            hotspot.set(id=h_users[0]['id'], disabled='true')
            return True
        print(f"User {username} not found on router")
        return False
    except Exception as e:
        print(f"disable_user error: {e}")
        return False

def create_user(router, username, password, profile="default"):
    """Create new PPPoE user on router when customer is added"""
    if DEMO_MODE:
        print(f"[DEMO ROUTER] Would CREATE user {username} profile {profile}")
        return True
    try:
        api = _connect(router)
        secrets = api.get_resource('/ppp/secret')
        secrets.add(name=username, password=password, profile=profile, service='pppoe')
        return True
    except Exception as e:
        print(f"create_user error: {e}")
        return False

def get_online_users(router):
    """Who is online RIGHT NOW - for dashboard"""
    if DEMO_MODE:
        return DEMO_ONLINE
    try:
        api = _connect(router)
        active = api.get_resource('/ppp/active').get()
        out = []
        for u in active:
            out.append({
                "user": u.get("name", ""),
                "ip": u.get("address", ""),
                "uptime": u.get("uptime", ""),
                "download": "N/A"
            })
        return out
    except Exception as e:
        print(f"get_online_users error: {e}")
        return []