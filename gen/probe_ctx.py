"""Dev helper for probe-url.yml: print the context around regex matches in page.txt (JSON escapes undone)."""
import os, re, sys
t = open('page.txt', encoding='utf-8', errors='replace').read()
t = t.replace('\\\\"', '"').replace('\\"', '"')
ms = list(re.finditer(os.environ.get('WORD', 'carb'), t, re.I))
print(len(ms), 'matches')
for m in ms[:int(os.environ.get('N', '25'))]:
    print('...', t[max(0, m.start() - int(os.environ.get('B', '200'))):m.end() + int(os.environ.get('A', '300'))].replace('\n', ' '))
