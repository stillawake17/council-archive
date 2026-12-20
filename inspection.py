"""Things to ask for when the council's accounts are open for inspection.

Local Audit and Accountability Act 2014, section 26: any person interested, or any journalist, may inspect the accounting records
for the year being audited, with the contracts, bills, vouchers and receipts behind them. Accounts and Audit Regulations 2015,
regulations 14 and 15: the right lasts for one period of 30 working days. For larger councils the period must start on or before the
first working day of July for the accounts of 2024/25 to 2027/28; three earlier years had their own
dates; for other years it must include the first 10 working days of June."""
import re
from datetime import date, datetime, timedelta

STATES = ('wanted', 'asked', 'received', 'refused', 'dropped')
FIELDS = ('title', 'ask', 'supplier', 'amount', 'day', 'year', 'why', 'source', 'url', 'status', 'answer')


def initialise(db):
    db.executescript('''CREATE TABLE IF NOT EXISTS inspection_items(id INTEGER PRIMARY KEY, council TEXT, title TEXT, ask TEXT, supplier TEXT, amount TEXT,
        day TEXT, year TEXT, why TEXT, source TEXT, url TEXT, status TEXT, answer TEXT, created TEXT, updated TEXT);
        CREATE TABLE IF NOT EXISTS inspection_dates(council TEXT, year TEXT, opens TEXT, closes TEXT, source TEXT, PRIMARY KEY(council,year));''')


def year_of(day):
    d = date.fromisoformat(day); y = d.year - (d.month < 4); return f'{y}/{(y + 1) % 100:02d}'


def _start(year):
    if not re.fullmatch(r'20\d\d/\d\d', year or '') or int(year[5:]) != (int(year[:4]) + 1) % 100: raise ValueError('Give the financial year like 2026/27.')
    return int(year[:4])


def _working(d):
    while d.weekday() > 4: d += timedelta(days=1)
    return d


def window(year, today=None, known=None):
    """The latest the inspection can open by law, or the dates the user has found in the council's notice."""
    today = today or date.today(); y = _start(year); month = {2019: 9, 2020: 8, 2021: 8, 2024: 7, 2025: 7, 2026: 7, 2027: 7}.get(y, 6); opens = _working(date(y + 1, month, 1)); closes = opens
    for _ in range(29): closes = _working(closes + timedelta(days=1))
    if known and known['opens']: opens = date.fromisoformat(known['opens']); closes = date.fromisoformat(known['closes'])
    ended = today > date(y + 1, 3, 31)
    state = 'closed' if today > closes else 'open' if known and known['opens'] and opens <= today else 'due' if ended else 'ahead'
    return dict(year=year, opens=opens.isoformat(), closes=closes.isoformat(), known=bool(known and known['opens']), source=known['source'] if known else '', state=state)


def show(store, council, today=None):
    today = today or date.today()
    with store.connect() as db:
        items = [dict(r) for r in db.execute('SELECT * FROM inspection_items WHERE council=? ORDER BY year DESC,id DESC', (council,))]
        known = {r['year']: dict(r) for r in db.execute('SELECT * FROM inspection_dates WHERE council=?', (council,))}
    current = year_of(today.isoformat()); years = sorted({i['year'] for i in items} | {current, f'{int(current[:4]) - 1}/{current[2:4]}'}, reverse=True)
    return dict(items=items, years=[window(y, today, known.get(y)) for y in years], current=current)


def _clean(data):
    out = {k: str(data.get(k) or '').strip()[:4000] for k in FIELDS}
    if not out['title']: raise ValueError('Give the item a name.')
    if out['day']:
        date.fromisoformat(out['day']); out['year'] = out['year'] or year_of(out['day'])
    _start(out['year']); out['status'] = out['status'] or 'wanted'
    if out['status'] not in STATES: raise ValueError('Choose a status from the list.')
    if out['url'] and not re.match(r'https?://', out['url']): out['url'] = ''
    return out


def change(store, council, data):
    what = data.get('what'); now = datetime.now().isoformat(timespec='seconds')
    with store.connect() as db:
        if what == 'save':
            x = _clean(data)
            if data.get('id'):
                if not db.execute(f"UPDATE inspection_items SET {','.join(k + '=?' for k in FIELDS)},updated=? WHERE id=? AND council=?", (*[x[k] for k in FIELDS], now, int(data['id']), council)).rowcount: raise ValueError('That item is no longer on the list.')
                return dict(id=int(data['id']), added=False)
            same = db.execute("SELECT id FROM inspection_items WHERE council=? AND title=? AND year=? AND source=? AND day=? AND amount=?", (council, x['title'], x['year'], x['source'], x['day'], x['amount'])).fetchone()
            if same: return dict(id=same[0], added=False)
            return dict(id=db.execute(f"INSERT INTO inspection_items(council,{','.join(FIELDS)},created,updated) VALUES(?,{','.join('?' * len(FIELDS))},?,?)", (council, *[x[k] for k in FIELDS], now, now)).lastrowid, added=True)
        if what == 'delete': db.execute('DELETE FROM inspection_items WHERE id=? AND council=?', (int(data.get('id') or 0), council)); return dict(ok=True)
        if what == 'dates':
            year = str(data.get('year') or ''); _start(year); a, b = str(data.get('opens') or ''), str(data.get('closes') or '')
            if not a and not b: db.execute('DELETE FROM inspection_dates WHERE council=? AND year=?', (council, year)); return dict(ok=True)
            if not a or not b: raise ValueError('Give both dates from the council’s notice.')
            if date.fromisoformat(a) > date.fromisoformat(b): raise ValueError('The first date is after the last date.')
            db.execute('INSERT OR REPLACE INTO inspection_dates VALUES(?,?,?,?,?)', (council, year, a, b, str(data.get('source') or '')[:1000])); return dict(ok=True)
    raise ValueError('Choose what to change.')


def letter(store, council, name, year):
    """A request the user can edit and send. It covers items still to ask for."""
    _start(year)
    with store.connect() as db: items = [dict(r) for r in db.execute("SELECT * FROM inspection_items WHERE council=? AND year=? AND status='wanted' ORDER BY id", (council, year))]
    if not items: raise ValueError(f'Nothing is waiting to be asked for in {year}.')
    uk = lambda d: f'{int(d[8:])} {date.fromisoformat(d):%B %Y}'; lines = []
    for n, i in enumerate(items, 1):
        facts = '; '.join(x for x in (i['supplier'], i['amount'], uk(i['day']) if i['day'] else '', i['source']) if x)
        lines.append(f"{n}. {i['title']}" + (f" ({facts})" if facts else '') + '\n   Please provide: ' + (i['ask'] or 'the invoices, contract and any other documents behind this entry').rstrip('.') + '.')
    return f'''Subject: Inspection of accounts {year}: request to inspect documents

Dear Finance team,

I am writing to use my right to inspect the accounting records of {name} for the financial year {year}, under section 26 of the Local Audit and Accountability Act 2014.

I make this request as [a person interested / a local government elector for the area / a journalist, as section 26(1A) defines it].

Please let me inspect, and have copies of, these documents:

''' + '\n\n'.join(lines) + '''

Electronic copies by email would suit me. If you would rather I came in, please suggest times within the inspection period.

If you believe any information is protected as personal information or on grounds of commercial confidentiality, please send the rest, say what has been left out, and explain which part of section 26 applies. For commercial confidentiality, please also explain how you weighed the public interest.

The inspection period is short, so please confirm receipt and tell me when I can expect the documents.

Yours faithfully,
[your name]
[your address, if you are writing as a local elector]
'''
