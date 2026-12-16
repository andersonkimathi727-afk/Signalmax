t = open('app.py').read()
if 'def settings' not in t:
    route = "@app.route('/settings')\n@login_required\ndef settings():\n    return render_template('settings.html', host=MIKROTIK_HOST, user=MIKROTIK_USER, mpesa=MPESA_NUMBER, till=DARAJA_SHORTCODE)\n\n"
    t = t.replace('@app.errorhandler(404)', route + '@app.errorhandler(404)')
    open('app.py','w').write(t)
    print('ADDED SETTINGS')
else:
    print('ALREADY THERE')