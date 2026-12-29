"""Dev helper for probe-url.yml: print the context around regex matches in page.txt (JSON escapes undone)."""
import os, re, sys
t = open('page.txt', encoding='utf-8', errors='replace').read()
t = t.replace('\\\\"', '"').replace('\\"', '"')
ms = list(re.finditer(os.environ.get('WORD', 'carb'), t, re.I))
print(len(ms), 'matches')
for m in ms[:int(os.environ.get('N', '25'))]:
    print('...', t[max(0, m.start() - int(os.environ.get('B', '200'))):m.end() + int(os.environ.get('A', '300'))].replace('\n', ' '))

if os.environ.get('SCRIPTS'):
    import urllib.request, urllib.parse
    base = os.environ['URL']
    srcs = sorted(set(re.findall(r'<script[^>]*src="([^"]+)"', open('page.txt', encoding='utf-8', errors='replace').read())))
    pat = re.compile(os.environ['SCRIPTS'], re.I)
    for s in srcs:
        u = urllib.parse.urljoin(base, s)
        try: js = urllib.request.urlopen(urllib.request.Request(u, headers={'User-Agent': 'CarbCrowdBot/1.0 (+https://carbcrowd.com)'}), timeout=20).read().decode('utf-8', 'replace')
        except Exception as e: print('fail', u, e); continue
        hits = list(pat.finditer(js))
        if hits: print('##', s, len(hits))
        for m in hits[:6]: print('   ', js[max(0, m.start() - 150):m.end() + 220].replace('\n', ' '))
