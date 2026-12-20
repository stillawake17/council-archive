"""Search every council in the app at once. Each result says which council it came from, and each council says how much it holds,
so that finding nothing is not mistaken for there being nothing."""


def _each(profiles, archives, held, run):
    """[(council id, result)] and a summary of every council. One archive that cannot be opened does not stop the others."""
    out = []; summary = []; errors = []
    for key, profile in list(profiles.items()):
        line = dict(id=key, name=profile['name'], held=0, total=0, problem=''); summary.append(line); a = archives.get(key)
        if not a: line['problem'] = 'archive folder not available'; continue
        try:
            with a.connect() as db: line['held'] = db.execute(held).fetchone()[0]
            r = run(a, profile); line['total'] = r['total']; out.append((key, r))
        except ValueError as e: errors.append(e); line['problem'] = str(e)
        except Exception as e: line['problem'] = 'could not be searched: ' + str(e)
    if errors and not out: raise errors[0]       # the search itself was wrong, such as an impossible date
    return out, summary


def _label(rows, key, profiles): return [dict(r, council=key, council_name=profiles[key]['name']) for r in rows]


def papers(profiles, archives, query='', offset=0, issues=False, date_from='', date_to='', sort='relevance'):
    from planning import meeting_date
    found, summary = _each(profiles, archives, 'SELECT count(*) FROM docs', lambda a, p: a.search(query, [], 0, issues, date_from, date_to, sort, limit=offset + 30, body=True))
    lists = [_label(r['results'], key, profiles) for key, r in found]
    if sort in ('newest', 'oldest'):
        rows = [r for rows in lists for r in rows]; days = {r['meeting']: meeting_date(r['meeting'] or '') for r in rows}
        rows.sort(key=lambda r: days[r['meeting']], reverse=sort == 'newest')
        rows.sort(key=lambda r: not days[r['meeting']])
    elif query.strip():
        # Match scores from separate archives cannot be compared, so take the best from each council in turn.
        rows = [r[i] for i in range(max(map(len, lists), default=0)) for r in lists if i < len(r)]
    else: rows = sorted((r for rows in lists for r in rows), key=lambda r: (r['title'] or '').casefold())
    return dict(results=rows[offset:offset + 30], total=sum(s['total'] for s in summary), councils=summary)


def _listed(profiles, archives, held, run, name, order, limit):
    found, summary = _each(profiles, archives, held, run)
    rows = sorted((r for key, d in found for r in _label(d[name], key, profiles)), key=order, reverse=True)
    return {name: rows[:limit], 'total': sum(s['total'] for s in summary), 'councils': summary}


def _moderngov(profiles): return {k: p for k, p in profiles.items() if p.get('system', 'moderngov') == 'moderngov'}


def decisions(profiles, archives, query, limit):
    import decisions as d
    return _listed(_moderngov(profiles), archives, 'SELECT count(*) FROM decisions', lambda a, p: d.listing(a, 'all', query, p.get('watch', []), limit=limit),
                   'decisions', lambda r: r['published'] or r['listed_date'] or '', limit)


def plans(profiles, archives, query, limit):
    import plans as d
    return _listed(_moderngov(profiles), archives, 'SELECT count(*) FROM plan_items', lambda a, p: d.listing(a, 'all', query, p.get('watch', []), limit=limit),
                   'items', lambda r: r['published'] or r['first_seen'][:10], limit)


def contracts(profiles, archives, query, limit):
    import contracts as d
    return _listed(profiles, archives, 'SELECT count(DISTINCT process) FROM contract_notices', lambda a, p: d.listing(a, 'all', query, p.get('watch', []), limit=limit),
                   'contracts', lambda r: r['published'], limit)
