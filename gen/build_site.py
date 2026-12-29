#!/usr/bin/env python3
"""Restaurant carb pages for carbcrowd.com, built from the same public menus the CarbCrowd app downloads.

    python3 gen/build_site.py                      # fetch published menus (read-only publishable key)
    python3 gen/build_site.py --from-json FILE     # or a saved published_menus.json (testing)
    python3 gen/build_site.py --check              # print whether menus changed since the last build; build nothing

Writes (all generated, never committed):
    /<chain>-carbs/                  chain page: every item with carbs, fiber, net carbs, sodium; lowest-carb picks
    /<chain>-carbs/under-30g/        meals at that chain with 30 g of carbs or less (when there are at least 5)
    /<chain>/<item>/                 item page: carbs by size, customization effects, full nutrition, allergens
    /carbs/                          hub;  /carbs/lowest-carb-breakfast/;  /carbs/compare/<topic>/;  /carbs/changes/
    /carbs/<old id>/...              redirects from the first version of these pages
    sitemap.xml, robots.txt, ads.txt (only when AdSense is configured)
Keeps state in gen/state/ (committed by the workflow): what was published last time, and the menu-change log.

Plain HTML and CSS. No scripts, cookies or trackers unless ADSENSE_CLIENT below is set.
"""
import json, sys, shutil, html, re, urllib.request
from pathlib import Path
from datetime import date, datetime, timezone, timedelta

sys.path.insert(0, str(Path(__file__).resolve().parent))
from clean import prepare, slugify, clean_name

SITE = Path(__file__).resolve().parent.parent
STATE = SITE / 'gen' / 'state'
BASE = 'https://carbcrowd.com'
API = 'https://fgjxoqhltghoymlcpccz.supabase.co'
KEY = 'sb_publishable_Tlmxtnw0OyxfH5_7t3X99Q_BujlJf8M'   # publishable: public by design, read-only (the app ships it)

# ---- settings ----
# App store links: leave None until the apps are live; pages then say "coming soon".
APP_IOS = None        # e.g. 'https://apps.apple.com/app/id0000000000'
APP_ANDROID = None    # e.g. 'https://play.google.com/store/apps/details?id=com.carbcrowd.app'
# Google AdSense publisher ID (ca-pub-...). None = no ads, no scripts. Turning this on needs a privacy policy update
# and a Google-certified consent banner for visitors from the EEA, UK and Switzerland.
ADSENSE_CLIENT = None
ADSENSE_SLOT = None

AL = [('W', 'Wheat'), ('M', 'Milk'), ('E', 'Egg'), ('S', 'Soy'), ('P', 'Peanut'), ('T', 'Tree nuts'), ('F', 'Fish'),
      ('C', 'Shellfish'), ('Z', 'Sesame')]
NOT_MEAL = re.compile(r'drink|beverage|coffee|espresso|tea\b|teas\b|latte|frapp|refresher|lemonade|smoothie|shake|juice|soda|'
                      r'sauce|dressing|condiment|dip|topping|syrup|spread|add|extra|side|kids|child|dessert|sweet|treat|bakery|'
                      r'donut|doughnut|munchkin|pastr|cookie|pie|cake|ice cream|blizzard|sundae|cone|catering|party|platter|'
                      r'family|bulk|gallon|bundle|cereal|fruit|snack|bread|condiments|portion|individual', re.I)
BREAKFAST = re.compile(r'breakfast|morning|sunrise|before 11|biscuit|griddle|pancake|waffle|omelet|skillet|eggs?\b|bagel|'
                       r'croissant|wake-?up|hash', re.I)
# Catering trays and party packs feed a group; never compare them with a single serving.
GROUP = re.compile(r'catering|party|family|platter|tray|bulk|serves \d|for \d+\b|\(\d+ (?:pieces|count|slices|strips|links)\)', re.I)
COMPARE = [
    ('fries', 'French fries', r'\bfries\b', r'loaded|chili|cheese|poutine|sauce|season|topping|bacon|gravy|dip|platter|kids|chicken|mozzarella|pickle|sampler|serves|basket|family|bundle|meal|combo|bucket|no fries|sandwich|wing', None),
    ('chicken-nuggets-and-tenders', 'Chicken nuggets and tenders', r'\b(nuggets?|tenders?|strips?|crispers|fingers|bites)\b',
     r'salad|wrap|sandwich|sauce|bowl|pasta|quesadilla|platter|catering|dip|kids meal|biscuit|melt|taco|burrito|pizza|sub\b', r'chicken|tender|nugget|crisper'),
    ('chicken-sandwiches', 'Chicken sandwiches', r'\bchicken\b.*\b(sandwich|burger)\b|\b(sandwich)\b.*\bchicken\b',
     r'biscuit|breakfast|salad|wrap|kids|combo|meal|platter', None),
    ('cheeseburgers', 'Cheeseburgers', r'cheeseburger', r'kids|happy meal|combo|meal|platter|slider', None),
    ('breakfast-sandwiches', 'Breakfast sandwiches', r'biscuit|muffin|croissant|bagel|mcgriddle|sandwich|griddle',
     r'kids|platter|gravy|honey butter|biscuit, |plain|catering|box', r'egg|sausage|bacon|ham'),
    ('pancakes', 'Pancakes', r'pancake|hotcake', r'syrup|kids|topping|platter|add', None),
    ('milkshakes', 'Milkshakes', r'\b(shake|milkshake)\b', r"shakin|kids|float|add|topping", None),
    ('burritos', 'Burritos', r'\bburrito\b', r'bowl|kids|sauce|platter|box', None),
]


def e(s): return html.escape(str(s), quote=True)
def poss(n): return n if n.endswith("'s") else n + "'" if n.endswith('s') else n + "'s"


def num(v, unit=''):
    if v is None or v == '': return '–'
    if isinstance(v, (int, float)): return f'{round(v, 1):g}{unit}'
    return e(v)


def nice_date(d):
    try:
        y, m, dd = map(int, str(d)[:10].split('-'))
        return date(y, m, dd).strftime('%B %-d, %Y')
    except Exception:
        return e(d or '')


# ---- data ----
def get(path):
    req = urllib.request.Request(f'{API}/rest/v1/{path}', headers={'apikey': KEY, 'Authorization': f'Bearer {KEY}',
                                                                    'User-Agent': 'carbcrowd-site-builder'})
    return json.load(urllib.request.urlopen(req, timeout=90))


def fetch():
    return get('published_menus?select=chain_id,version,published_at,data')


def fingerprint(rows):
    return {r['chain_id']: r.get('version') for r in rows}


def chain_name(C, cid): return C.get('company') or C.get('rest') or cid


def chain_slug(C, cid): return slugify(chain_name(C, cid))


def dsize(x):
    sz = x['sz']; d = x.get('d') or 0
    return sz[d] if d < len(sz) else sz[0]


def nx_of(x, i):
    nx = x.get('nx') or []
    return nx[i] if i < len(nx) and nx[i] else None


def net(z):
    if z[1] is None: return None
    return round(z[1] - (z[2] or 0), 1) if z[2] is not None else None


def is_meal(x, min_cal=250):
    z = dsize(x)
    if x.get('opt'): return False                      # build-your-own base: carbs depend on fillings
    return (z[5] or 0) >= min_cal and z[1] is not None and not NOT_MEAL.search(x['cat'] + ' ' + x['name']) and not GROUP.search(x['cat'] + ' ' + x['name'])


# ---- page frame ----
CSS = """.bc{font-size:13px;color:var(--muted);margin:0 0 12px}.bc a{color:var(--muted)}
.big{font-size:44px;font-weight:800;color:var(--brand);line-height:1.1;margin:8px 0 2px}.big small{font-size:18px;color:var(--muted);font-weight:600}
.meta{color:var(--muted);font-size:14px}.al{display:flex;flex-wrap:wrap;gap:6px;margin:6px 0}
.pill{border-radius:999px;padding:3px 10px;font-size:13px;font-weight:600;background:#fee2e2;color:#991b1b}.pill.may{background:#fef3c7;color:#92400e}
.warn{background:#fef3c7;color:#78350f;border-radius:10px;padding:10px 12px;font-size:14px}
.cta{margin:28px 0;background:#ccfbf1;border-radius:14px;padding:16px 18px;font-size:15px}.cta b{display:block;font-size:17px;margin-bottom:2px}
.cta .btn{display:inline-block;margin:10px 8px 0 0;background:var(--brand);color:#fff;border-radius:10px;padding:8px 14px;text-decoration:none}
.grid{columns:2 220px;column-gap:24px}.grid a{display:block;padding:3px 0;font-weight:600}
.picks{display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:10px;margin:10px 0}
.pick{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:10px 12px;text-decoration:none;color:var(--ink);font-weight:400}
.pick b{display:block;font-size:22px;color:var(--brand)}.pick span{font-weight:600}
td.n,th.n{text-align:right;white-space:nowrap}.toc a{margin-right:12px;white-space:nowrap}
.ad{margin:24px 0;min-height:90px}header nav a{white-space:nowrap}.chg-up{color:#b91c1c}.chg-down{color:#047857}
@media(max-width:520px){main table{font-size:13px}main th,main td{padding:6px 5px}.big{font-size:38px}}
"""


def cta(item=None):
    links = ''.join(f'<a class="btn" href="{e(u)}">{t}</a>' for u, t in [(APP_IOS, 'Get it for iPhone'), (APP_ANDROID, 'Get it on Android')] if u)
    soon = '' if links else '<p class="meta" style="margin:6px 0 0">Coming soon to iPhone and Android.</p>'
    lead = (f'Add {e(item)} to a meal in the CarbCrowd app and see the total for everything you order.' if item
            else 'Every chain here in your pocket, plus carb estimates people share for local spots that don\'t publish nutrition.')
    return (f'<div class="cta"><b>Count the whole meal in CarbCrowd</b>{lead} Free, no account, works offline.'
            f'<span class="meta" style="display:block;margin-top:6px">CarbCrowd Plus saves your usual orders and alerts you when a restaurant changes the carbs.</span>'
            f'{links}{soon}</div>')


def ad_slot():
    if not ADSENSE_CLIENT: return ''
    return (f'<div class="ad"><ins class="adsbygoogle" style="display:block" data-ad-client="{e(ADSENSE_CLIENT)}"'
            + (f' data-ad-slot="{e(ADSENSE_SLOT)}"' if ADSENSE_SLOT else '') +
            ' data-ad-format="auto" data-full-width-responsive="true"></ins><script>(adsbygoogle=window.adsbygoogle||[]).push({});</script></div>')


def layout(title, desc, canon, body, crumbs=(), noindex=False):
    trail = [('/carbs/', 'Restaurant carbs')] + list(crumbs)
    bc = ' › '.join(f'<a href="{h}">{e(t)}</a>' for h, t in trail)
    ld = json.dumps({'@context': 'https://schema.org', '@type': 'BreadcrumbList', 'itemListElement': [
        {'@type': 'ListItem', 'position': i + 1, 'name': t, 'item': BASE + h} for i, (h, t) in enumerate(trail)]})
    # Non-personalized only (Kirby, Dec 14): contextual ads, no profiling of visitors.
    head_ads = (f'<script>(adsbygoogle=window.adsbygoogle||[]).requestNonPersonalizedAds=1;</script>'
                f'<script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client={e(ADSENSE_CLIENT)}" crossorigin="anonymous"></script>'
                if ADSENSE_CLIENT else '')
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(title)}</title><meta name="description" content="{e(desc)}"><link rel="canonical" href="{BASE}{canon}">
{'<meta name="robots" content="noindex">' if noindex else ''}<link rel="stylesheet" href="/style.css"><link rel="stylesheet" href="/carbs/carbs.css">
<script type="application/ld+json">{ld}</script>{head_ads}</head>
<body><header><div class="in"><a class="logo" href="/">CarbCrowd</a><nav><a href="/carbs/">Restaurant carbs</a><a href="/carbs/changes/">Menu changes</a></nav></div></header>
<main><p class="bc">{bc}</p>{body}</main>
<footer><div class="in"><a href="/carbs/">Restaurant carbs</a><a href="/privacy/">Privacy</a><a href="/terms/">Terms</a><a href="mailto:support@carbcrowd.com">Contact</a>
<p>CarbCrowd isn't affiliated with or endorsed by any restaurant. Restaurant and menu-item names are trademarks of their owners, used only to identify their food. Numbers come from each restaurant's published nutrition information; actual servings vary. This is information, not medical or dosing advice.</p></div></footer>
</body></html>
"""


def write(path, text):
    p = SITE / path.strip('/') / 'index.html'
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


def redirect(old, new):
    return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Moved</title>'
            f'<link rel="canonical" href="{BASE}{new}">'
            f'<meta http-equiv="refresh" content="0; url={new}"></head><body><p>This page moved to <a href="{new}">{BASE}{new}</a>.</p></body></html>')


# ---- pieces ----
def source_url(C, x):
    if x.get('src'): return x['src']
    if C.get('urlBase') is None: return ''
    return C['urlBase'] + (x.get('url') or '') + (C.get('urlSuffix') if C.get('urlSuffix') is not None else '.html')


def allergens_html(C, x):
    company = chain_name(C, '')
    al = x.get('al')
    if not isinstance(al, str): return f'<p class="meta">Allergens: not listed by {e(company)}.</p>'
    cov = (C.get('alCovers') or 'WMESPTFCZ').upper()
    has = [n for c, n in AL if c in al]; may = [n for c, n in AL if c.lower() in al]
    pills = ''.join(f'<span class="pill">{n}</span>' for n in has) + ''.join(f'<span class="pill may">May contain {n.lower()}</span>' for n in may)
    out = f'<div class="al">{pills}</div>' if pills else f'<p>None of the {len(cov)} major allergens {e(company)} tracks are listed.</p>'
    miss = [n for c, n in AL if c not in cov]
    if miss: out += f'<p class="meta">{e(company)} doesn\'t list: {", ".join(miss).lower()}.</p>'
    return out + f'<p class="meta">Allergens as of {nice_date(C.get("allergenDate") or C.get("checked"))}. Kitchens share equipment; ask the restaurant if you have an allergy.</p>'


def size_carbs(sz):
    if len(sz) == 1: return f'{num(sz[0][1])} g'
    return ', '.join(f'{e(z[0] or "Regular")} {num(z[1])} g' for z in sz)


def customization_html(x):
    out = []
    if x.get('opts'):
        groups = {}
        for o in x['opts']: groups.setdefault(o['group'], []).append(o)
        inc = groups.pop('Includes', [])
        if groups:
            rows = ''.join(f'<tr><td>{e(g)}</td><td>{e(o["label"])}</td><td class="n">+{size_carbs(o["sz"])}</td></tr>'
                           for g, os in groups.items() for o in os)
            out.append(f'<p>Choices change the total. Add these to the {num(dsize(x)[1])} g above:</p>'
                       f'<table><tr><th>Choice</th><th>Option</th><th class="n">Carbs</th></tr>{rows}</table>')
        if inc:
            out.append('<p>What\'s in it (already counted in the total):</p><table><tr><th>Part</th><th class="n">Carbs</th></tr>'
                       + ''.join(f'<tr><td>{e(o["label"])}</td><td class="n">{size_carbs(o["sz"])}</td></tr>' for o in inc) + '</table>')
    for o in x.get('opt') or []:                        # build-your-own items (e.g. bowls)
        ch = o.get('choices') or []
        if not ch: continue
        rows = ''.join(f'<tr><td>{e(c.get("label"))}{" (default)" if c.get("default") else ""}</td><td class="n">{num(c.get("carbs"))} g</td></tr>' for c in ch)
        note = f'<p class="meta">{e(o["note"])}</p>' if o.get('note') else ''
        out.append(f'<h3>{e(o.get("label") or "Options")}</h3><table><tr><th>Option</th><th class="n">Carbs</th></tr>{rows}</table>{note}')
    parts = [p for p in (x.get('parts') or []) if isinstance(p, str)]
    if parts:
        out.append(f'<p>Comes with: {", ".join(e(p) for p in parts)}. In the app you can remove parts and the carbs update.</p>')
    return ''.join(out)


def nutrition_html(x):
    sz = x['sz']
    head = '<tr><th>Size</th><th class="n">Carbs</th><th class="n">Fiber</th><th class="n">Net carbs</th><th class="n">Sugars</th><th class="n">Fat</th><th class="n">Sat. fat</th><th class="n">Protein</th><th class="n">Sodium</th><th class="n">Calories</th></tr>'
    rows = ''
    for i, z in enumerate(sz):
        n = nx_of(x, i) or [None] * 5
        rows += (f'<tr><td>{e(z[0] or "Regular")}</td><td class="n"><b>{num(z[1], " g")}</b></td><td class="n">{num(z[2], " g")}</td>'
                 f'<td class="n">{num(net(z), " g")}</td><td class="n">{num(n[1], " g")}</td><td class="n">{num(z[3], " g")}</td>'
                 f'<td class="n">{num(n[3], " g")}</td><td class="n">{num(z[4], " g")}</td><td class="n">{num(n[0], " mg")}</td><td class="n">{num(z[5])}</td></tr>')
    extra = ''
    if any((nx_of(x, i) or [None] * 5)[2] is not None or (nx_of(x, i) or [None] * 5)[4] is not None for i in range(len(sz))):
        extra = '<p class="meta">' + '; '.join(
            f'{e(z[0] or "Regular")}: added sugars {num((nx_of(x, i) or [None]*5)[2], " g")}, cholesterol {num((nx_of(x, i) or [None]*5)[4], " mg")}'
            for i, z in enumerate(sz)) + '.</p>'
    return f'<table>{head}{rows}</table>{extra}<p class="meta">Net carbs = carbs minus fiber. Many diabetes care teams count total carbs.</p>'


# ---- builders ----
def chain_pages(cid, C, P, urls, redirects):
    company = chain_name(C, cid); cs = chain_slug(C, cid); items = P['items']
    checked = nice_date(C.get('checked'))
    cats = {}
    order = [clean_name(c) for c in (C.get('catOrder') or [])]
    for x in items: cats.setdefault(x['cat'], []).append(x)
    cat_list = sorted(cats, key=lambda c: (order.index(c) if c in order else 999))
    meals = sorted([x for x in items if is_meal(x, 300)], key=lambda x: (dsize(x)[1], -(dsize(x)[5] or 0)))[:8]
    under = sorted([x for x in items if is_meal(x) and dsize(x)[1] <= 30], key=lambda x: dsize(x)[1])
    src = C.get('urlBase') or ''
    body = [f'<h1>{e(company)} carbs</h1>',
            f'<p class="lead">Carbs, fiber, net carbs and sodium for every {e(company)} menu item, from {e(poss(company))} own published nutrition information.</p>',
            f'<p class="meta">Last checked {checked}. CarbCrowd checks every chain weekly'
            + (f'. <a href="{e(src)}" rel="nofollow noopener">Official source</a>' if src.startswith('https://') else '') + '.</p>']
    if meals:
        body.append('<h2>Lowest-carb meals</h2><div class="picks">' + ''.join(
            f'<a class="pick" href="/{cs}/{x["slug"]}/"><b>{num(dsize(x)[1])} g</b><span>{e(x["name"])}</span>'
            f'<br><small class="meta">{num(dsize(x)[5])} cal{" · " + e(dsize(x)[0]) if dsize(x)[0] else ""}</small></a>' for x in meals) + '</div>')
        if len(under) >= 5: body.append(f'<p><a href="/{cs}-carbs/under-30g/">All {len(under)} {e(company)} meals with 30 g of carbs or less →</a></p>')
    body.append(cta())
    body.append('<p class="toc">' + ''.join(f'<a href="#{slugify(c)}">{e(c)}</a>' for c in cat_list) + '</p>')
    for c in cat_list:
        body.append(f'<h2 id="{slugify(c)}">{e(c)}</h2><table><tr><th>Item</th><th class="n">Carbs</th><th class="n">Fiber</th><th class="n">Net</th><th class="n">Sodium</th></tr>')
        for x in cats[c]:
            z = dsize(x); n = nx_of(x, x.get('d') or 0) or [None] * 5
            lab = f' <span class="meta">({e(z[0])})</span>' if z[0] and len(x['sz']) > 1 else ''
            body.append(f'<tr><td><a href="/{cs}/{x["slug"]}/">{e(x["name"])}</a>{lab}</td><td class="n">{num(z[1], " g")}</td>'
                        f'<td class="n">{num(z[2], " g")}</td><td class="n">{num(net(z), " g")}</td><td class="n">{num(n[0], " mg")}</td></tr>')
        body.append('</table>')
        if c == cat_list[min(1, len(cat_list) - 1)]: body.append(ad_slot())
    if P['addons']:
        body.append('<h2 id="add-ons">Add-ons and extras</h2><table><tr><th>Add-on</th><th class="n">Carbs</th></tr>' + ''.join(
            f'<tr><td>{e(a["label"] if a["group"] in ("Add-on",) else a["group"] + ": " + a["label"])}</td><td class="n">{size_carbs(a["sz"])}</td></tr>'
            for a in P['addons']) + '</table>')
    write(f'/{cs}-carbs/', layout(f'{company} carbs and nutrition for every menu item · CarbCrowd',
        f'How many carbs are in {company} food? Carbs, fiber, net carbs and sodium for every {company} menu item, plus the lowest-carb meals. Checked weekly.',
        f'/{cs}-carbs/', ''.join(body), [(f'/{cs}-carbs/', company)]))
    urls.append(f'/{cs}-carbs/')
    write(f'/{cs}/', redirect(f'/{cs}/', f'/{cs}-carbs/'))
    redirects[f'/carbs/{cid}/'] = f'/{cs}-carbs/'
    # under 30 g
    if len(under) >= 5:
        rows = ''.join(f'<tr><td><a href="/{cs}/{x["slug"]}/">{e(x["name"])}</a>{" <span class=meta>(" + e(dsize(x)[0]) + ")</span>" if dsize(x)[0] and len(x["sz"]) > 1 else ""}</td>'
                       f'<td class="n">{num(dsize(x)[1], " g")}</td><td class="n">{num(net(dsize(x)), " g")}</td><td class="n">{num(dsize(x)[5])}</td></tr>' for x in under)
        b = (f'<h1>{e(company)} meals under 30 g of carbs</h1><p class="lead">{len(under)} {e(company)} meals with 30 grams of carbs or less, lowest first. '
             f'Meals here have at least 250 calories; drinks, sides, sauces and desserts are left out.</p><p class="meta">From {e(poss(company))} published nutrition information, checked {checked}.</p>'
             f'<table><tr><th>Meal</th><th class="n">Carbs</th><th class="n">Net</th><th class="n">Calories</th></tr>{rows}</table>'
             + ad_slot() + cta() + f'<p><a href="/{cs}-carbs/">All {e(company)} carbs</a></p>')
        write(f'/{cs}-carbs/under-30g/', layout(f'{company} meals under 30 g of carbs · CarbCrowd',
            f'{len(under)} {company} meals with 30 g of carbs or less, from {poss(company)} official nutrition information. Lowest-carb first.',
            f'/{cs}-carbs/under-30g/', b, [(f'/{cs}-carbs/', company), (f'/{cs}-carbs/under-30g/', 'Under 30 g')]))
        urls.append(f'/{cs}-carbs/under-30g/')
    # items
    by_cat_addons = {}
    for a in P['addons']: by_cat_addons.setdefault(a['cat'], []).append(a)
    for x in items:
        z0 = dsize(x); n0 = nx_of(x, x.get('d') or 0) or [None] * 5
        sibs = [y for y in cats[x['cat']] if y is not x][:6]
        cat_addons = by_cat_addons.get(x['cat'], [])
        cust = customization_html(x)
        if cat_addons:
            cust += (f'<p>Add-ons for {e(x["cat"])}:</p><table><tr><th>Add-on</th><th class="n">Carbs</th></tr>'
                     + ''.join(f'<tr><td>{e(a["label"])}</td><td class="n">+{size_carbs(a["sz"])}</td></tr>' for a in cat_addons) + '</table>')
        src_u = source_url(C, x)
        body = (f'<h1>Carbs in {e(company)} {e(x["name"])}</h1>'
                f'<p class="big">{num(z0[1])} g <small>carbs{" · " + e(z0[0]) if z0[0] else ""}</small></p>'
                + (f'<p class="warn">This is the {"base before fillings" if z0[1] else "starting point: every filling is chosen"}. Add the carbs for what you pick from the tables below.</p>' if x.get('opt') else '')
                + f'<p class="meta">{num(z0[2], " g")} fiber · {num(net(z0), " g")} net carbs · {num(n0[0], " mg")} sodium · {num(z0[5])} calories'
                f'{" · Limited time" if x.get("seas") else ""}</p>'
                + (f'<p class="warn">⚠️ {e(x["note"])}</p>' if x.get('note') else '')
                + (f'<h2>Carbs by size</h2><table><tr><th>Size</th><th class="n">Carbs</th></tr>' + ''.join(
                    f'<tr><td>{e(z[0])}</td><td class="n"><b>{num(z[1], " g")}</b></td></tr>' for z in x['sz']) + '</table>' if len(x['sz']) > 1 else '')
                + (f'<h2>Customize it</h2>{cust}' if cust else '')
                + cta(x['name'])
                + f'<h2>Full nutrition</h2>{nutrition_html(x)}'
                + ad_slot()
                + f'<h2>Allergens</h2>{allergens_html(C, x)}'
                f'<h2>Where this comes from</h2><p>{e(poss(company))} published nutrition information, checked {checked}. CarbCrowd checks every chain weekly and notes when a number changes.'
                + (f' <a href="{e(src_u)}" rel="nofollow noopener">Official source</a>.' if src_u.startswith('https://') else '') + '</p>'
                + (f'<h2>More {e(x["cat"])} at {e(company)}</h2><p>' + ' · '.join(
                    f'<a href="/{cs}/{y["slug"]}/">{e(y["name"])}</a> ({num(dsize(y)[1], " g")})' for y in sibs) + '</p>' if sibs else '')
                + f'<p><a href="/{cs}-carbs/">All {e(company)} carbs</a></p>')
        desc = (f'{company} {x["name"]} has {num(z0[1])} g of carbs{" (" + z0[0] + ")" if z0[0] else ""}, {num(z0[2])} g fiber and '
                f'{num(net(z0))} g net carbs' + (f', with {num(n0[0])} mg sodium' if n0[0] is not None else '') + '. Every size, customizations and full nutrition.')
        write(f'/{cs}/{x["slug"]}/', layout(f'Carbs in {company} {x["name"]}: {num(z0[1])} g · CarbCrowd', desc,
              f'/{cs}/{x["slug"]}/', body, [(f'/{cs}-carbs/', company), (f'/{cs}/{x["slug"]}/', x['name'])]))
        urls.append(f'/{cs}/{x["slug"]}/')
        redirects[f'/carbs/{cid}/{x["id"]}/'] = f'/{cs}/{x["slug"]}/'
    for x in C['items']:                                 # folded add-on rows: old pages point to the chain page
        old = f'/carbs/{cid}/{x.get("id")}/'
        if x.get('id') and old not in redirects: redirects[old] = f'/{cs}-carbs/'
    return under


def roundup_table(rows):
    return ('<table><tr><th>Item</th><th>Restaurant</th><th class="n">Carbs</th><th class="n">Net</th><th class="n">Calories</th></tr>' + ''.join(
        f'<tr><td><a href="/{cs}/{x["slug"]}/">{e(x["name"])}</a>{" <span class=meta>(" + e(z[0]) + ")</span>" if z[0] and len(x["sz"]) > 1 else ""}</td>'
        f'<td><a href="/{cs}-carbs/">{e(co)}</a></td><td class="n">{num(z[1], " g")}</td><td class="n">{num(net(z), " g")}</td><td class="n">{num(z[5])}</td></tr>'
        for co, cs, x, z in rows) + '</table>')


def roundups(all_items, urls):
    pages = []
    # lowest-carb breakfasts
    MEALWORD = re.compile(r'omelet|sandwich|burrito|biscuit|muffin|platter|breakfast|skillet|scramble|bowl|wrap|croissant|bagel|'
                          r'griddle|combo|pancake|hotcake|waffle|french toast|hash|plate|slam|benedict|bites|crepe|toast|taco', re.I)
    rows = [(co, cs, x, dsize(x)) for co, cs, x in all_items if BREAKFAST.search(x['cat'] + ' ' + x['name']) and is_meal(x, 300)
            and MEALWORD.search(x['name']) and not re.search(r'\bside\b|a la carte|includes', x['name'] + ' ' + x['cat'], re.I)]
    rows.sort(key=lambda r: (r[3][1], -(r[3][5] or 0)))
    rows = rows[:60]
    if rows:
        b = ('<h1>Lowest-carb fast food breakfasts</h1><p class="lead">The breakfast meals with the fewest carbs at major restaurant chains, '
             'lowest first. Only meals with at least 250 calories are included, so sides, drinks and sauces are left out.</p>'
             + roundup_table(rows) + ad_slot() + cta())
        write('/carbs/lowest-carb-breakfast/', layout('Lowest-carb fast food breakfasts · CarbCrowd',
              'The fast food and restaurant breakfasts with the fewest carbs, from each chain\'s official nutrition information. Updated weekly.',
              '/carbs/lowest-carb-breakfast/', b, [('/carbs/lowest-carb-breakfast/', 'Lowest-carb breakfasts')]))
        urls.append('/carbs/lowest-carb-breakfast/'); pages.append(('/carbs/lowest-carb-breakfast/', 'Lowest-carb breakfasts'))
    # comparisons
    for slug, title, inc, exc, need in COMPARE:
        I = re.compile(inc, re.I); X = re.compile(exc, re.I) if exc else None; N = re.compile(need, re.I) if need else None
        rows = [(co, cs, x, dsize(x)) for co, cs, x in all_items
                if I.search(x['name']) and not GROUP.search(x['name'] + ' ' + x['cat']) and not (X and X.search(x['name'] + ' ' + x['cat'])) and (not N or N.search(x['name']))
                and dsize(x)[1] is not None and (dsize(x)[5] or 0) >= 100]
        if len({r[0] for r in rows}) < 4: continue
        rows.sort(key=lambda r: (r[0].lower(), r[3][1]))
        chains = sorted({r[0] for r in rows})
        lows = sorted(rows, key=lambda r: r[3][1])[:3]
        b = (f'<h1>{e(title)} carbs compared</h1><p class="lead">{e(title)} at {len(chains)} restaurant chains, side by side. '
             f'Lowest-carb: ' + ', '.join(f'{e(co)} {e(x["name"])} ({num(z[1])} g)' for co, cs, x, z in lows) + '.</p>'
             '<p class="meta">Every size is listed; numbers come from each chain\'s published nutrition information.</p>'
             + '<table><tr><th>Restaurant</th><th>Item</th><th>Carbs by size</th></tr>' + ''.join(
                 f'<tr><td><a href="/{cs}-carbs/">{e(co)}</a></td><td><a href="/{cs}/{x["slug"]}/">{e(x["name"])}</a></td><td>{size_carbs(x["sz"])}</td></tr>'
                 for co, cs, x, z in rows) + '</table>' + ad_slot() + cta())
        write(f'/carbs/compare/{slug}/', layout(f'{title} carbs compared across restaurants · CarbCrowd',
              f'How many carbs are in {title.lower()} at {len(chains)} chains? Every size side by side, from official nutrition information.',
              f'/carbs/compare/{slug}/', b, [(f'/carbs/compare/{slug}/', f'{title} compared')]))
        urls.append(f'/carbs/compare/{slug}/'); pages.append((f'/carbs/compare/{slug}/', f'{title} compared'))
    return pages


# ---- change log ----
def load_state(name, default):
    p = STATE / name
    try: return json.loads(p.read_text())
    except Exception: return default


def update_changes(menus, prepared):
    """Compare with the last build's carbs per item; append changes to the log (kept 12 weeks)."""
    last = load_state('last.json', None)
    log = load_state('changes.json', [])
    today = datetime.now(timezone.utc).date().isoformat()
    now = {}
    for cid, C in menus.items():
        P = prepared[cid]
        now[cid] = {x['id']: {'n': x['name'], 'c': [z[1] for z in x['sz']], 's': [z[0] for z in x['sz']], 'u': f'/{chain_slug(C, cid)}/{x["slug"]}/'}
                    for x in P['items']}
    if last is not None:
        for cid, items in now.items():
            before = last.get(cid)
            if before is None: continue
            co = chain_name(menus[cid], cid)
            raw = {x['id']: x for x in menus[cid].get('items', [])}
            folded = {old for x in raw.values() for old, _ in (x.get('aka') or [])}
            for iid, it in items.items():
                b = before.get(iid)
                x = raw.get(iid) or {}
                if b is not None and x.get('aka') and len(b['c']) == 1 and len(it['c']) > 1:
                    # sizes that used to be separate rows were merged into this dish: compare its own size only
                    if b['c'][0] != it['c'][x.get('d', 0)]:
                        log.append({'d': today, 'chain': co, 'kind': 'carbs', 'n': it['n'], 'u': it['u'], 'before': b['c'], 'after': [it['c'][x.get('d', 0)]], 's': [it['s'][x.get('d', 0)]]})
                    continue
                if b is None: log.append({'d': today, 'chain': co, 'kind': 'added', 'n': it['n'], 'u': it['u'], 'after': it['c'], 's': it['s']})
                elif b['c'] != it['c']: log.append({'d': today, 'chain': co, 'kind': 'carbs', 'n': it['n'], 'u': it['u'], 'before': b['c'], 'after': it['c'], 's': it['s']})
            for iid, b in before.items():
                if iid not in items and iid not in folded: log.append({'d': today, 'chain': co, 'kind': 'removed', 'n': b['n'], 'before': b['c'], 's': b['s']})
    cutoff = (datetime.now(timezone.utc).date() - timedelta(weeks=12)).isoformat()
    log = [c for c in log if c['d'] >= cutoff]
    return now, log


def changes_page(log, urls):
    def carbs(c, k):
        v = c.get(k) or []
        if len(v) == 1: return f'{num(v[0])} g'
        return ', '.join(f'{e(s or "Regular")} {num(x)} g' for s, x in zip(c.get('s') or [''] * len(v), v))
    week_ago = (datetime.now(timezone.utc).date() - timedelta(days=7)).isoformat()
    recent = [c for c in log if c['d'] >= week_ago]; older = [c for c in log if c['d'] < week_ago]
    def section(cs):
        if not cs: return '<p class="meta">No changes.</p>'
        out = []
        for kind, title in [('carbs', 'Carb counts changed'), ('added', 'New items'), ('removed', 'Removed from the menu')]:
            rows = [c for c in cs if c['kind'] == kind]
            if not rows: continue
            rows.sort(key=lambda c: (c['chain'].lower(), c['n'].lower()))
            out.append(f'<h3>{title} ({len(rows)})</h3><table><tr><th>Date</th><th>Restaurant</th><th>Item</th>'
                       + ('<th>Before</th><th>Now</th>' if kind == 'carbs' else '<th>Carbs</th>') + '</tr>' + ''.join(
                f'<tr><td>{nice_date(c["d"])}</td><td>{e(c["chain"])}</td><td>' + (f'<a href="{c["u"]}">{e(c["n"])}</a>' if c.get('u') and kind != 'removed' else e(c['n'])) + '</td>'
                + (f'<td>{carbs(c, "before")}</td><td><b>{carbs(c, "after")}</b></td>' if kind == 'carbs' else f'<td>{carbs(c, "after" if kind == "added" else "before")}</td>')
                + '</tr>' for c in rows) + '</table>')
        return ''.join(out)
    b = ('<h1>Restaurant menu changes this week</h1><p class="lead">CarbCrowd checks every chain\'s published nutrition information weekly. '
         'Here\'s what changed: new items, items taken off the menu, and carb counts that went up or down.</p>'
         + section(recent) + cta()
         + ('<h2>Earlier changes</h2>' + section(older) if older else ''))
    write('/carbs/changes/', layout('Restaurant menu and carb changes this week · CarbCrowd',
          'New menu items, removed items and carb count changes at major restaurant chains, updated weekly from official nutrition information.',
          '/carbs/changes/', b, [('/carbs/changes/', 'Menu changes')]))
    urls.append('/carbs/changes/')


def hub(chains, rounds, total, urls):
    b = ('<h1>Restaurant carbs</h1><p class="lead">Carb counts for '
         f'{total:,} menu items at major restaurant chains, from each chain\'s own published nutrition information and checked every week.</p>'
         '<h2>Chains</h2><div class="grid">' + ''.join(f'<a href="/{cs}-carbs/">{e(co)}</a>' for co, cs in chains) + '</div>'
         '<h2>Guides</h2><p>' + ' · '.join(f'<a href="{u}">{e(t)}</a>' for u, t in rounds) + '</p>'
         '<p><a href="/carbs/changes/">Menu changes this week →</a></p>' + cta())
    write('/carbs/', layout('Restaurant carb counts, checked weekly · CarbCrowd',
          f'Free carb counts for {total:,} menu items at major restaurant chains, checked weekly. Fiber, net carbs, sodium and allergens too.',
          '/carbs/', b))
    urls.insert(0, '/carbs/')


GENERATED = STATE / 'generated.txt'


def clean_old_output():
    """Remove what the previous local build generated (CI always starts from a clean checkout)."""
    if GENERATED.exists():
        for d in GENERATED.read_text().split():
            p = SITE / d
            if p.is_dir() and p.resolve() != SITE and p.name not in ('gen', '.github', 'fonts', 'privacy', 'terms', 'health-data'):
                shutil.rmtree(p, ignore_errors=True)
    shutil.rmtree(SITE / 'carbs', ignore_errors=True)


def build(rows):
    menus = {r['chain_id']: r['data'] for r in rows if r.get('data') and r['data'].get('items')}
    clean_old_output()
    (SITE / 'carbs').mkdir(); (SITE / 'carbs' / 'carbs.css').write_text(CSS)
    urls, redirects, chains, all_items = [], {}, [], []
    prepared = {cid: prepare(C) for cid, C in menus.items()}
    def sort_key(kv):
        n = chain_name(kv[1], kv[0]).lower()
        return n[4:] if n.startswith('the ') else n
    for cid, C in sorted(menus.items(), key=sort_key):
        P = prepared[cid]
        if not P['items']: continue
        co, cs = chain_name(C, cid), chain_slug(C, cid)
        chains.append((co, cs))
        chain_pages(cid, C, P, urls, redirects)
        all_items += [(co, cs, x) for x in P['items']]
    rounds = roundups(all_items, urls)
    now, log = update_changes(menus, prepared)
    last_urls = load_state('last.json', {}) or {}
    moved = load_state('moved.json', {})
    for cid, C in menus.items():
        for x in C.get('items', []):
            nu = (now.get(cid, {}).get(x['id']) or {}).get('u')
            for old, _ in (x.get('aka') or []):
                ou = (last_urls.get(cid, {}).get(old) or {}).get('u')
                if ou and nu and ou != nu: moved[ou] = nu
    live = {it['u'] for items in now.values() for it in items.values()}
    for ou, nu in moved.items():
        if ou not in live and ou not in redirects: redirects[ou] = nu
    (STATE / 'moved.json').write_text(json.dumps(moved, indent=0, sort_keys=True))
    changes_page(log, urls)
    total = len(all_items)
    hub(chains, rounds, total, urls)
    for old, new in redirects.items(): write(old, redirect(old, new))
    lastmod = max((r.get('published_at') or '')[:10] for r in rows) or None
    (SITE / 'sitemap.xml').write_text('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + ''.join(f'<url><loc>{BASE}{u}</loc>' + (f'<lastmod>{lastmod}</lastmod>' if lastmod and u != '/' else '') + '</url>\n'
                  for u in ['/', '/privacy/', '/terms/', '/health-data/'] + urls) + '</urlset>\n')
    (SITE / 'robots.txt').write_text(f'User-agent: *\nAllow: /\nSitemap: {BASE}/sitemap.xml\n')
    if ADSENSE_CLIENT: (SITE / 'ads.txt').write_text(f'google.com, {ADSENSE_CLIENT.replace("ca-", "")}, DIRECT, f08c47fec0942fa0\n')
    STATE.mkdir(parents=True, exist_ok=True)
    tops = sorted({u.strip('/').split('/')[0] for u in urls + list(redirects)} - {'carbs'})
    GENERATED.write_text('\n'.join(tops) + '\n')
    gi = SITE / '.gitignore'
    txt = gi.read_text() if gi.exists() else ''
    txt = re.sub(r'\n?# generated pages \(gen/build_site.py\) start.*# generated pages end\n?', '\n', txt, flags=re.S).rstrip('\n') + '\n'
    gi.write_text(txt)   # generated pages are committed, so the site works whichever way Pages deploys
    print(f'{len(chains)} chains, {total} item pages, {len(rounds)} guides, {len(redirects)} redirects, {len(log)} logged changes')
    if len(chains) < 40 or total < 5000: raise SystemExit('too few chains or items; refusing to publish a partial site')
    # state is saved only after a successful build
    (STATE / 'last.json').write_text(json.dumps(now, separators=(',', ':')))
    (STATE / 'changes.json').write_text(json.dumps(log, indent=0))
    (STATE / 'versions.json').write_text(json.dumps(fingerprint(rows), sort_keys=True))


if __name__ == '__main__':
    if '--check' in sys.argv:
        old = load_state('versions.json', {})
        now = fingerprint(get('menu_versions?select=chain_id,version'))
        print('changed' if now != old else 'unchanged')
        sys.exit(0)
    rows = json.loads(Path(sys.argv[sys.argv.index('--from-json') + 1]).read_text()) if '--from-json' in sys.argv else fetch()
    build(rows)
