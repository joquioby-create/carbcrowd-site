#!/usr/bin/env python3
"""carbcrowd.com/carbs/: one page per chain and per dish, built from the same public menus the app downloads.

    python3 gen/build_carbs.py                    # fetch published menus from CarbCrowd's database (read-only key)
    python3 gen/build_carbs.py --from-dir DIR     # or read chain_*.json files (for testing)

Plain HTML, no scripts, cookies or trackers. Writes carbs/, sitemap.xml and robots.txt; touches nothing else.
"""
import json, sys, shutil, html, re, urllib.request
from pathlib import Path
from datetime import date

SITE = Path(__file__).resolve().parent.parent
BASE = 'https://carbcrowd.com'
API = 'https://fgjxoqhltghoymlcpccz.supabase.co'
KEY = 'sb_publishable_Tlmxtnw0OyxfH5_7t3X99Q_BujlJf8M'   # publishable: public by design, read-only (the app ships it)
AL = [('W', 'Wheat'), ('M', 'Milk'), ('E', 'Egg'), ('S', 'Soy'), ('P', 'Peanut'), ('T', 'Tree nuts'), ('F', 'Fish'),
      ('C', 'Shellfish'), ('Z', 'Sesame')]
e = lambda s: html.escape(str(s), quote=True)
poss = lambda n: n if n.endswith("'s") else n + "'" if n.endswith('s') else n + "'s"

def fetch():
    req = urllib.request.Request(f'{API}/rest/v1/published_menus?select=chain_id,data',
                                 headers={'apikey': KEY, 'Authorization': f'Bearer {KEY}', 'User-Agent': 'carbcrowd-site-builder'})
    rows = json.load(urllib.request.urlopen(req, timeout=60))
    return {r['chain_id']: r['data'] for r in rows if r.get('data') and r['data'].get('items')}

def from_dir(d):
    return {p.stem.removeprefix('chain_'): json.loads(p.read_text()) for p in sorted(Path(d).glob('chain_*.json'))}

def num(v):
    if v is None or v == '': return '–'
    return f'{v:g}' if isinstance(v, (int, float)) else e(v)

def nice_date(d):
    try: y, m, dd = map(int, str(d)[:10].split('-')); return date(y, m, dd).strftime('%B %-d, %Y')
    except Exception: return e(d)

def layout(title, desc, canon, body, crumbs=()):
    bc = ' › '.join([f'<a href="/carbs/">Restaurant carbs</a>'] + [f'<a href="{h}">{e(t)}</a>' for h, t in crumbs])
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(title)}</title><meta name="description" content="{e(desc)}"><link rel="canonical" href="{BASE}{canon}">
<link rel="stylesheet" href="/style.css"><link rel="stylesheet" href="/carbs/carbs.css"></head>
<body><header><div class="in"><a class="logo" href="/">CarbCrowd</a><nav><a href="/carbs/">Restaurant carbs</a><a href="/privacy/">Privacy</a></nav></div></header>
<main><p class="bc">{bc}</p>{body}
<div class="app"><b>Get CarbCrowd</b>Free restaurant carb counts in your pocket: every chain here, plus estimates people share for local spots. No account, no tracking.</div></main>
<footer><div class="in"><a href="/privacy/">Privacy</a><a href="/terms/">Terms</a><a href="mailto:support@carbcrowd.com">Contact</a>
<p>CarbCrowd isn't affiliated with or endorsed by any restaurant. Restaurant and menu-item names are trademarks of their owners, used only to identify their food. Numbers come from each restaurant's published nutrition information; actual servings vary. This is information, not medical or dosing advice.</p></div></footer>
</body></html>
"""

CSS = """.bc{font-size:13px;color:var(--muted);margin:0 0 12px}.bc a{color:var(--muted)}
.big{font-size:44px;font-weight:800;color:var(--brand);line-height:1.1;margin:8px 0 2px}.big small{font-size:18px;color:var(--muted);font-weight:600}
.meta{color:var(--muted);font-size:14px}.al{display:flex;flex-wrap:wrap;gap:6px;margin:6px 0}
.pill{border-radius:999px;padding:3px 10px;font-size:13px;font-weight:600;background:#fee2e2;color:#991b1b}.pill.may{background:#fef3c7;color:#92400e}
.warn{background:#fef3c7;color:#78350f;border-radius:10px;padding:10px 12px;font-size:14px}
.app{margin-top:36px;background:#ccfbf1;border-radius:14px;padding:14px 16px;font-size:15px}.app b{display:block}
.grid{columns:2 220px;column-gap:24px}.grid a{display:block;padding:3px 0;font-weight:600}
td.n,th.n{text-align:right;white-space:nowrap}
@media(max-width:520px){main table{font-size:13px}main th,main td{padding:6px 5px}.big{font-size:38px}}h2 a{text-decoration:none}
"""

def source_url(C, x):
    if x.get('src'): return x['src']
    if C.get('urlBase') is None: return ''
    return C['urlBase'] + (x.get('url') or '') + (C.get('urlSuffix') if C.get('urlSuffix') is not None else '.html')

def allergens_html(C, x):
    company = C.get('company') or C.get('rest')
    al = x.get('al')
    if not isinstance(al, str): return f'<p class="meta">Allergens: not listed by {e(company)}.</p>'
    cov = (C.get('alCovers') or 'WMESPTFCZ').upper()
    has = [n for c, n in AL if c in al]; may = [n for c, n in AL if c.lower() in al]
    pills = ''.join(f'<span class="pill">{n}</span>' for n in has) + ''.join(f'<span class="pill may">May contain {n.lower()}</span>' for n in may)
    out = f'<div class="al">{pills}</div>' if pills else f'<p>None of the {len(cov)} major allergens {e(company)} tracks are listed.</p>'
    miss = [n for c, n in AL if c not in cov]
    if miss: out += f'<p class="meta">{e(company)} doesn\'t list: {", ".join(miss).lower()}.</p>'
    return out + f'<p class="meta">Allergens as of {nice_date(C.get("allergenDate") or C.get("checked"))}. Kitchens share equipment; ask the restaurant if you have an allergy.</p>'

def build(menus):
    out = SITE / 'carbs'
    if out.exists(): shutil.rmtree(out)
    out.mkdir(); (out / 'carbs.css').write_text(CSS)
    urls, chains = [], []
    def sort_key(kv):
        n = (kv[1].get('company') or kv[1].get('rest') or kv[0]).lower()
        return n[4:] if n.startswith('the ') else n
    for cid, C in sorted(menus.items(), key=sort_key):
        company = C.get('company') or C.get('rest') or cid
        items = [x for x in C['items'] if x.get('n') and x.get('sz') and not x.get('gone')]
        if not items: continue
        chains.append((cid, company, len(items)))
        checked = nice_date(C.get('checked'))
        cats = {}
        for x in items: cats.setdefault(x.get('cat') or 'Menu', []).append(x)
        # chain page
        body = [f'<h1>{e(company)} carbs</h1><p class="lead">Carbs, fiber, fat, protein and calories for {len(items)} {e(company)} menu items, from {e(poss(company))} published nutrition information (checked {checked}).</p>']
        for cat, xs in cats.items():
            body.append(f'<h2>{e(cat)}</h2><table><tr><th>Item</th><th class="n">Carbs</th><th class="n">Calories</th></tr>')
            for x in xs:
                z = x['sz'][x.get('d') or 0] if (x.get('d') or 0) < len(x['sz']) else x['sz'][0]
                lab = f' <span class="meta">({e(z[0])})</span>' if z[0] and len(x['sz']) > 1 else ''
                body.append(f'<tr><td><a href="/carbs/{cid}/{e(x["id"])}/">{e(x["n"])}</a>{lab}</td><td class="n">{num(z[1])} g</td><td class="n">{num(z[5])}</td></tr>')
            body.append('</table>')
        d = out / cid; d.mkdir()
        (d / 'index.html').write_text(layout(f'{company} carbs: nutrition for {len(items)} menu items · CarbCrowd',
            f'How many carbs are in {company} food? Carb counts for {len(items)} {company} menu items, plus fiber, fat, protein, calories and allergens.',
            f'/carbs/{cid}/', ''.join(body), [(f'/carbs/{cid}/', company)]))
        urls.append(f'/carbs/{cid}/')
        # dish pages
        for x in items:
            sz = x['sz']; d0 = x.get('d') or 0; z0 = sz[d0] if d0 < len(sz) else sz[0]
            rows = ''.join(f'<tr><td>{e(z[0] or "Regular")}</td><td class="n"><b>{num(z[1])} g</b></td><td class="n">{num(z[2])} g</td><td class="n">{num(z[3])} g</td><td class="n">{num(z[4])} g</td><td class="n">{num(z[5])}</td></tr>' for z in sz)
            nx = x.get('nx') or []
            more = ''
            if any(v is not None for r in nx for v in (r or [])):
                F = [('Sodium', 0, ' mg'), ('Sugars', 1, ' g'), ('Added sugars', 2, ' g'), ('Saturated fat', 3, ' g'), ('Cholesterol', 4, ' mg')]
                F = [f for f in F if any((r or [None] * 5)[f[1]] is not None for r in nx)]
                cell = lambda r, i, u: '–' if not r or r[i] is None else f'{num(r[i])}{u}'
                heads = ''.join(f'<th class="n">{e(z[0] or "Regular")}</th>' for z in sz) if len(sz) > 1 else '<th class="n">Amount</th>'
                more = ('<h2>More nutrition</h2><table><tr><th></th>' + heads + '</tr>'
                        + ''.join(f'<tr><td>{k}</td>' + ''.join(f'<td class="n">{cell(nx[j] if j < len(nx) else None, i, u)}</td>' for j in range(len(sz))) + '</tr>' for k, i, u in F)
                        + '</table>')
            net = '' if z0[2] is None else f'<p class="meta">Net carbs (carbs minus fiber): {num(round(z0[1] - z0[2], 1))} g. Many diabetes care teams count total carbs.</p>'
            src = source_url(C, x)
            parts = ', '.join(e(p) for p in (x.get('parts') or []))
            body = (f'<h1>Carbs in {e(company)} {e(x["n"])}</h1>'
                    f'<p class="big">{num(z0[1])} g <small>carbs{" · " + e(z0[0]) if z0[0] else ""}</small></p>'
                    f'<p class="meta">{e(x.get("cat") or "")}{" · Limited time" if x.get("seas") else ""}</p>'
                    + (f'<p class="warn">⚠️ {e(x["note"])}</p>' if x.get('note') else '')
                    + f'<h2>Nutrition{" by size" if len(sz) > 1 else ""}</h2><table><tr><th>Size</th><th class="n">Carbs</th><th class="n">Fiber</th><th class="n">Fat</th><th class="n">Protein</th><th class="n">Cal</th></tr>{rows}</table>' + net + more
                    + (f'<p class="meta">Includes: {parts}. In the app you can remove parts and the carbs update.</p>' if parts else '')
                    + f'<h2>Allergens</h2>{allergens_html(C, x)}'
                    f'<h2>Where this comes from</h2><p>{e(poss(company))} published nutrition information, checked {checked}. CarbCrowd checks every chain weekly and notes when a number changes.'
                    + (f' <a href="{e(src)}" rel="nofollow noopener">Source</a>.' if src.startswith('https://') else '') + '</p>'
                    f'<p><a href="/carbs/{cid}/">All {e(company)} items</a></p>')
            dd = d / x['id']; dd.mkdir(exist_ok=True)
            (dd / 'index.html').write_text(layout(f'Carbs in {company} {x["n"]}: {num(z0[1])} g · CarbCrowd',
                f'{company} {x["n"]} has {num(z0[1])} g of carbs{" (" + z0[0] + ")" if z0[0] else ""}' + (f' and {num(nx[d0][0])} mg of sodium' if nx and d0 < len(nx) and nx[d0] and nx[d0][0] is not None else '') + '. Full nutrition by size and allergens.',
                f'/carbs/{cid}/{x["id"]}/', body, [(f'/carbs/{cid}/', company), (f'/carbs/{cid}/{x["id"]}/', x['n'])]))
            urls.append(f'/carbs/{cid}/{x["id"]}/')
    total = sum(n for _, _, n in chains)
    idx = (f'<h1>Restaurant carbs</h1><p class="lead">Carb counts for {total:,} menu items at {len(chains)} restaurant chains, '
           'from each chain\'s own published nutrition information and checked every week.</p><div class="grid">'
           + ''.join(f'<a href="/carbs/{cid}/">{e(co)}</a>' for cid, co, n in chains) + '</div>')
    (out / 'index.html').write_text(layout('Restaurant carb counts for 49 chains · CarbCrowd'.replace('49', str(len(chains))),
        f'Free carb counts for {total:,} menu items at {len(chains)} restaurant chains, checked weekly. Fiber, fat, protein, calories and allergens too.',
        '/carbs/', idx))
    urls = ['/', '/carbs/', '/privacy/', '/terms/', '/health-data/'] + urls
    (SITE / 'sitemap.xml').write_text('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
                                      + ''.join(f'<url><loc>{BASE}{u}</loc></url>\n' for u in urls) + '</urlset>\n')
    (SITE / 'robots.txt').write_text(f'User-agent: *\nAllow: /\nSitemap: {BASE}/sitemap.xml\n')
    print(f'{len(chains)} chains, {total} dish pages')
    if len(chains) < 40 or total < 5000: raise SystemExit('too few chains or items; refusing to publish a partial site')

if __name__ == '__main__':
    menus = from_dir(sys.argv[sys.argv.index('--from-dir') + 1]) if '--from-dir' in sys.argv else fetch()
    build(menus)
