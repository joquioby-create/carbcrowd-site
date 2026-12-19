"""Menu-name cleanup and add-on folding for the website.

Some nutrition sources list a dish's add-ons and side choices as their own rows, with names like
"Buttermilk Biscuit Sandwich, Served With, Hashbrowns" or "Bowl of Oatmeal, Choice of Add--Ins, Diced Cranberries".
On the website those rows become options on the parent dish's page (or a chain-level "Add-ons and extras" list),
never pages of their own.

    prepare(chain_data) -> {'items': [Item...], 'addons': [Option...]}

Item:   the menu row plus 'name' (clean), 'slug', 'opts' (folded options: {'group','label','sz'}),
        'cat' (clean category)
Option: {'group', 'label', 'sz', 'cat'}
"""
import re, unicodedata

# Windows-1252 characters that arrive as C1 control codes, and stray mojibake
CP1252 = {'\x91': "'", '\x92': "'", '\x93': '"', '\x94': '"', '\x96': '–', '\x97': '—', '\x85': '…', '\xa0': ' '}
MOJIBAKE = {'â€™': "'", 'â€œ': '"', 'â€\x9d': '"', 'â€“': '–', 'Ã©': 'é', 'Ã¨': 'è', 'Â®': '®', 'Â': ''}
SMALL = {'a', 'an', 'and', 'or', 'of', 'the', 'with', 'in', 'on', 'to', 'for', 'n'}
UNIT = r'(?:oz|fl oz|each|ea|pc|pcs|piece|pieces|count|ct|slices?|cups?|lbs?|g)'


def fix_text(s):
    s = str(s or '')
    for a, b in MOJIBAKE.items(): s = s.replace(a, b)
    s = ''.join(CP1252.get(c, c) for c in s)
    s = s.replace('’', "'").replace('‘', "'").replace('“', '"').replace('”', '"')
    return re.sub(r'\s+', ' ', s).strip()


def title_caps(s):
    """MOUNTAIN DEW -> Mountain Dew; leaves mixed case and single-word brands (LIFEWTR) alone."""
    if ' ' not in s or s.upper() != s or not re.search('[A-Z]{3}', s): return s
    words = s.lower().split(' ')
    return ' '.join(w if (i and w in SMALL) else w[:1].upper() + w[1:] for i, w in enumerate(words))


def clean_name(n):
    s = fix_text(n)
    s = re.sub(r'^Add on:\s*', 'Add ', s, flags=re.I)
    # "Kookaburra Wings Mild--10 count" -> "Kookaburra Wings Mild (10 count)"; other "--" -> en dash
    s = re.sub(r'\b([A-Za-z]{1,4})--([A-Za-z]{1,4})\b', r'\1-\2', s)   # "Add--Ins" -> "Add-Ins"
    s = re.sub(r'\s*--\s*((?:\d|Serves\b)[^-]*)$', r' (\1)', s)
    s = re.sub(r'\s*-{2,}\s*', ' – ', s)
    # "Sawmill Gravy: 6 oz." -> "Sawmill Gravy (6 oz)"
    s = re.sub(rf'^(.+?):\s*([\d.½¼¾/ ]+\s*{UNIT})\.?$', r'\1 (\2)', s, flags=re.I)
    # "(1oz.)" -> "(1 oz)"
    s = re.sub(rf'\((\d+(?:\.\d+)?)\s*({UNIT})\.?\)', r'(\1 \2)', s, flags=re.I)
    s = re.sub(r'\s+,', ',', s).strip(' ,;:')
    s = re.sub(r'\s{2,}', ' ', s)
    return title_caps(s)


def clean_cat(c):
    s = clean_name(c or 'Menu')
    return s or 'Menu'


def slugify(s):
    s = unicodedata.normalize('NFKD', fix_text(s)).encode('ascii', 'ignore').decode()
    s = s.lower().replace('&', ' and ').replace("'", '')
    return re.sub(r'[^a-z0-9]+', '-', s).strip('-') or 'item'


# "Dish, Served With, Side" / "Dish, Choice of Group, Option" / "Dish, Choose Group, Option"
FOLD = re.compile(r'^(?P<dish>.+?),\s*(?P<grp>Served With|Includes(?: [^,]+)?|Choice of [^,]+|Choose [^,]+),\s*(?P<opt>.+)$', re.I)
# Earlier renames: "Group: Option (with Dish)"
WITH = re.compile(r'^(?:(?P<grp>[^:]+):\s*)?(?P<opt>.+?)\s*\(with (?P<dish>[^)]+)\)$', re.I)
ADDON_CAT = re.compile(r'add-?ons?\b|^extras?$|^add to any|^toppings?$', re.I)


def group_label(g):
    g = clean_name(g)
    if re.match(r'served with', g, re.I): return 'Served with'
    if re.match(r'includes', g, re.I): return 'Includes'
    g = re.sub(r'^(choice of|choose)\s+', '', g, flags=re.I)
    return g[:1].upper() + g[1:]


def prepare(C):
    rows = [x for x in C.get('items', []) if x.get('n') and x.get('sz') and not x.get('gone')]
    by_name = {}
    for x in rows: by_name.setdefault(clean_name(x['n']).lower(), x)
    items, addons, folded = [], [], set()
    # build-your-own lists: "Build Your Own Omelette, Bacon" in category "Build Your Own Omelette"
    byo = {}
    for x in rows:
        c = fix_text(x.get('cat'))
        if c and fix_text(x['n']).lower().startswith(c.lower() + ', '): byo[c] = byo.get(c, 0) + 1
    for x in rows:
        c = fix_text(x.get('cat'))
        if byo.get(c, 0) >= 3 and fix_text(x['n']).lower().startswith(c.lower() + ', '):
            addons.append({'group': clean_name(c), 'label': fix_text(x['n'])[len(c) + 2:].strip(), 'sz': x['sz'], 'cat': clean_cat(c)})
            folded.add(id(x))
    for x in rows:
        if id(x) in folded: continue
        raw = fix_text(x['n'])
        cat = clean_cat(x.get('cat'))
        m = FOLD.match(raw)
        if m:
            parent = by_name.get(clean_name(m['dish']).lower())
            opt = {'group': group_label(m['grp']), 'label': fix_text(m['opt']).strip(), 'sz': x['sz'], 'cat': cat}
            if parent is not None and parent is not x:
                parent.setdefault('_opts', []).append(opt)
            else:
                opt['label'] = f"{clean_name(m['dish'])}: {opt['label']}"
                addons.append(opt)
            folded.add(id(x)); continue
        m = WITH.match(raw)
        if m and ADDON_CAT.search(cat):
            parent = by_name.get(clean_name(m['dish']).lower())
            opt = {'group': group_label(m['grp']) if m['grp'] else 'Add-on', 'label': fix_text(m['opt']).strip(), 'sz': x['sz'], 'cat': cat}
            if parent is not None:
                parent.setdefault('_opts', []).append(opt); folded.add(id(x)); continue
        name = clean_name(raw)
        m = re.match(r'^(?:Choice of|Choose)\s+([^,]+),\s*(.+)$', name, re.I)
        if m:
            addons.append({'group': group_label(m[1]), 'label': m[2], 'sz': x['sz'], 'cat': cat})
            folded.add(id(x)); continue
        if re.match(r'^(Add|Extra|Sub|Substitute)\b', name):
            g, _, rest = name.partition(': ')
            addons.append({'group': g if rest else 'Add-on', 'label': rest or name, 'sz': x['sz'], 'cat': cat})
            folded.add(id(x)); continue
        if re.match(r'^add to any', cat, re.I):
            addons.append({'group': 'Add to any entrée', 'label': name, 'sz': x['sz'], 'cat': cat})
            folded.add(id(x)); continue
    for x in rows:
        if id(x) in folded: continue
        it = dict(x)
        it['name'] = fix_text(x['n']).strip()   # shown exactly as the restaurant lists it (only broken characters repaired)
        it['_slugname'] = clean_name(x['n'])     # page addresses stay as they were
        it['cat'] = clean_cat(x.get('cat'))
        it.pop('_opts', None); it['opts'] = x.pop('_opts', [])
        items.append(it)
    for x in rows: x.pop('_opts', None)
    # unique slugs within the chain
    seen = {}
    for it in items:
        base = slugify(it.pop('_slugname', it['name'])); s = base
        if s in seen: s = f"{base}-{slugify(it['cat'])}"
        k = 2
        while s in seen: s = f'{base}-{k}'; k += 1
        seen[s] = it; it['slug'] = s
    return {'items': items, 'addons': addons}
