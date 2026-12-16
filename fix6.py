import glob
for f in glob.glob('templates/*.html'):
    t = open(f, encoding='utf-8', errors='ignore').read()
    orig = t
    t = t.replace('href="/payments"', 'href="/transactions"')
    if t != orig:
        open(f,'w', encoding='utf-8').write(t)
        print(f"FIXED {f} - bottom Transactions was pointing to /payments")
    else:
        print(f"OK {f}")