t = open('templates/dashboard.html', encoding='utf-8', errors='ignore').read()
print("ALL BUTTONS IN DASHBOARD:")
for line in t.splitlines():
    if 'href=' in line:
        print(line.strip())