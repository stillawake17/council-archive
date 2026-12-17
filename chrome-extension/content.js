// Injected into the page you are looking at, only when you click the button: a meeting page, an officer decision
// notice, the officer decisions register, the forward plans or the forthcoming decisions list. It reads the page, then what it links to (agenda items' full lists of
// documents, notices, PDFs), one at a time with a pause,
// using your own browser session, and hands them to Council Archive on this computer.
(() => {
  if (window.__councilArchiveBusy) return;
  window.__councilArchiveBusy = true;
  const PAUSE = 1200;          // milliseconds between requests to the council website, about the pace of clicking
  const MAX_BYTES = 45e6;      // larger files cannot be passed to the app this way
  let stop = false;

  // ---- a small panel, kept apart from the page's own styles ----
  const host = document.createElement('div');
  host.style.cssText = 'position:fixed;right:16px;bottom:16px;z-index:2147483647';
  const root = host.attachShadow({mode: 'open'});
  root.innerHTML = `<style>
    .box{font:14px/1.45 "Segoe UI",system-ui,sans-serif;color:#1d2433;background:#fff;border:1px solid #d3d8d0;border-radius:12px;
      box-shadow:0 12px 32px rgba(29,36,51,.18);padding:14px 16px;width:340px;max-height:60vh;overflow:auto}
    h2{font-size:15px;margin:0 0 6px}p{margin:6px 0}.muted{color:#6b7282;font-size:13px}
    .ok{color:#23704a}.warn{color:#8a5a00}progress{width:100%}
    ul{margin:4px 0;padding-left:18px;font-size:13px}
    button{font:inherit;padding:6px 12px;border-radius:8px;border:1px solid #d3d8d0;background:#fff;cursor:pointer;margin-top:8px}
  </style><div class="box"><h2>Council Archive</h2><p id="text">Reading this page…</p>
  <progress id="bar" hidden></progress><div id="more"></div><button id="btn">Stop</button></div>`;
  document.documentElement.append(host);
  const $ = (id) => root.getElementById(id);
  const say = (t, cls) => { $('text').textContent = t; $('text').className = cls || ''; };
  const finish = () => { window.__councilArchiveBusy = false; $('btn').textContent = 'Close'; $('btn').onclick = () => host.remove(); $('bar').hidden = true; };
  $('btn').onclick = () => { stop = true; $('btn').disabled = true; $('btn').textContent = 'Stopping…'; };

  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  function app(step, body) {
    return new Promise((resolve, reject) => {
      chrome.runtime.sendMessage({type: 'council-archive', step, body}, (r) => {
        if (chrome.runtime.lastError) return reject(new Error(chrome.runtime.lastError.message));
        r && r.ok ? resolve(r.data) : reject(new Error((r && r.error) || 'No answer from the button.'));
      });
    });
  }
  function base64(blob) {
    return new Promise((resolve, reject) => {
      const f = new FileReader();
      f.onload = () => resolve(String(f.result).split(',')[1] || '');
      f.onerror = () => reject(f.error);
      f.readAsDataURL(blob);
    });
  }
  function list(title, rows) {
    const d = document.createElement('div'), p = document.createElement('p'), ul = document.createElement('ul');
    p.className = 'muted'; p.textContent = title;
    for (const r of rows) { const li = document.createElement('li'); li.textContent = r; ul.append(li); }
    d.append(p, ul); $('more').append(d);
  }

  const plural = (n, w) => `${n} ${w}${n === 1 ? '' : 's'}`;
  const clock = () => new Date().toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'});

  // Fetch each PDF from the council website in this browser and hand it to the app. extra says where it belongs.
  async function savePapers(todo, heading, extra, saved, problems) {
    for (const [i, p] of todo.entries()) {
      if (stop) break;
      say(heading(i, p));
      try {
        const r = await fetch(p.url, {credentials: 'include'});
        if (!r.ok) throw new Error('the website answered ' + r.status);
        const blob = await r.blob();
        const head = new Uint8Array(await blob.slice(0, 5).arrayBuffer());
        if (String.fromCharCode(...head) !== '%PDF-') throw new Error('the website sent a page, not the PDF (open one paper yourself, then try again)');
        if (blob.size > MAX_BYTES) throw new Error('too large to pass to the app; save it into the inbox instead');
        const s = await app('paper', {...extra, url: p.url, title: p.title, data: await base64(blob)});
        if (!s.existing) saved.push(s.path);
      } catch (e) { problems.push(p.title + ': ' + e.message); }
      await wait(PAUSE);
    }
  }
  const searchLine = (done, saved) => saved.length ? (done.indexing ? 'Adding them to search now.' : 'They will be added to search when the app finishes its current task.') : '';

  async function meetingPage(look, url, html) {
    const m = look.meeting;
    // Papers beyond the first few for an agenda item are only on the item's own page.
    const items = {}; let failed = 0;
    for (const [i, u] of look.item_pages.entries()) {
      if (stop) break;
      say(`${m.committee} · ${m.label}\nReading agenda item lists (${i + 1} of ${look.item_pages.length})…`);
      try {
        const r = await fetch(u, {credentials: 'include'});
        if (!r.ok) throw new Error('HTTP ' + r.status);
        items[u] = await r.text();
      } catch { failed++; }
      await wait(PAUSE);
    }
    if (stop) failed = failed || 1;   // stopped part way: the list is incomplete, so nothing is taken as removed
    const rec = await app('record', {url, html, items, failed});
    const todo = stop ? [] : rec.todo, saved = [], problems = [];
    $('bar').hidden = !todo.length; $('bar').max = Math.max(1, todo.length); $('bar').value = 0;
    await savePapers(todo, (i, p) => { $('bar').value = i; return `${m.committee} · ${m.label}\nSaving paper ${i + 1} of ${todo.length}: ${p.title}`; },
      {meeting_url: m.url}, saved, problems);
    const done = await app('done', {meeting_url: m.url, paths: saved});
    const lines = [`${m.committee} · ${m.label}`, `${plural(rec.listed, 'paper')} listed on the page, recorded at ${clock()}.`];
    if (rec.cancelled) lines.push(`The page says the meeting was ${rec.cancelled}; the Meetings page now shows that.`);
    lines.push(`Saved ${plural(saved.length, 'new paper')}` + (rec.already ? `; ${rec.already} already in the archive.` : '.'));
    if (!rec.first && rec.new) lines.push(`${plural(rec.new, 'paper')} appeared since the archive last read this page.`);
    if (rec.removed) lines.push(`${plural(rec.removed, 'paper')} no longer on the page (see Papers › Late and removed).`);
    if (failed && !stop) lines.push(`${plural(failed, 'agenda item list')} could not be read, so some papers may be missing.`);
    if (stop) lines.push('Stopped. Click the button again to carry on; papers already saved are skipped.');
    lines.push(searchLine(done, saved));
    say(lines.filter(Boolean).join('\n'), problems.length || stop ? 'warn' : 'ok');
    if (problems.length) list(`${problems.length} could not be saved:`, problems);
  }

  async function noticePage(look, url) {
    const n = look.notice, saved = [], problems = [];
    await savePapers(look.todo, (i, p) => `${n.title}\nSaving attachment ${i + 1} of ${look.todo.length}: ${p.title}`, {notice_url: n.url}, saved, problems);
    const done = await app('done', {url, paths: saved});
    const lines = [n.title, look.result === 'new' ? `Notice recorded at ${clock()}.` : look.result === 'changed' ? `Notice recorded at ${clock()}: it has CHANGED since the archive last read it (see Officer decisions).` : `Already in the archive and unchanged (checked ${clock()}).`];
    if (look.todo.length || look.already) lines.push(`Saved ${plural(saved.length, 'new attachment')}` + (look.already ? `; ${look.already} already in the archive.` : '.'));
    lines.push(searchLine(done, saved));
    say(lines.filter(Boolean).join('\n'), problems.length ? 'warn' : 'ok');
    if (problems.length) list(`${problems.length} could not be saved:`, problems);
  }

  async function registerPage(look, url) {
    const saved = [], problems = [], changed = [], readNow = new Set();
    let read = 0;
    $('bar').hidden = !look.notices.length; $('bar').max = Math.max(1, look.notices.length); $('bar').value = 0;
    for (const [i, n] of look.notices.entries()) {
      if (stop) break;
      say(`Officer decisions\nReading notice ${i + 1} of ${look.notices.length}: ${n.title}`);
      try {
        const r = await fetch(n.url, {credentials: 'include'});
        if (!r.ok) throw new Error('the website answered ' + r.status);
        const got = await app('notice', {url: n.url, html: await r.text()});
        read++; readNow.add(n.url); if (got.result === 'changed') changed.push(n.title);
        await wait(PAUSE);
        await savePapers(got.todo, (j, p) => `Officer decisions\nNotice ${i + 1} of ${look.notices.length}: saving ${p.title}`, {notice_url: got.notice.url}, saved, problems);
      } catch (e) { problems.push(n.title + ': ' + e.message); await wait(PAUSE); }
      $('bar').value = i + 1;
    }
    const done = await app('done', {url, paths: saved});
    const lines = ['Officer decisions register', `${plural(look.listed, 'notice')} listed on the page, recorded at ${clock()}` + (look.new ? `; ${look.new} not seen before.` : '.')];
    if (look.missing) lines.push(`${plural(look.missing, 'notice')} seen before ${look.missing === 1 ? 'is' : 'are'} no longer listed (named below).`);
    lines.push(`Read ${plural(read, 'notice')} and saved ${plural(saved.length, 'attachment')}.`);
    if (changed.length) lines.push(`${plural(changed.length, 'notice')} changed since last read: ${changed.join('; ')}.`);
    const left = look.remaining + (look.notices.length - read);
    lines.push(left > 0 ? `${plural(left, 'notice')} still to read: click the button again for the next ${Math.min(left, 20)}.` : 'No more notices to read for now.');
    if (stop) lines.push('Stopped. Click the button again to carry on.');
    lines.push(searchLine(done, saved));
    say(lines.filter(Boolean).join('\n'), problems.length || stop ? 'warn' : 'ok');
    if (problems.length) list(`${problems.length} could not be saved:`, problems);
    if (look.gone && look.gone.length) list('No longer listed on the register. To see these again, open Decisions › No longer listed in the app:',
      look.gone.map(n => `${n.number}: ${n.title || 'untitled'}${n.read ? '' : readNow.has(n.url) ? ' (its page still opened, and is now saved)' : ' (text not saved)'}`));
  }

  // Forward plans. From the page of all committees: read each committee's page, then its latest plan, then older ones.
  async function forwardPlans(look, url) {
    const saved = [], problems = [], added = [], removed = [], changed = [];
    let read = 0, todo = [], remaining = 0;
    const get = async (u) => { const r = await fetch(u, {credentials: 'include'}); if (!r.ok) throw new Error('the website answered ' + r.status); return r.text(); };
    const note = async (p) => {
      read++; added.push(...p.added.map((t) => `${t} (${p.plan})`)); removed.push(...p.removed.map((t) => `${t} (${p.plan})`)); changed.push(...p.changed);
      await savePapers(p.todo, () => `Forward plans\nSaving the printed copy: ${p.plan}`, {plan_url: p.url}, saved, problems);
    };
    if (look.scope === 'plan') await note({...look, url});
    else {
      const committees = look.committees || [];
      $('bar').hidden = false; $('bar').max = Math.max(1, committees.length); $('bar').value = 0;
      for (const [i, c] of committees.entries()) {
        if (stop) break;
        say(`Forward plans\nFinding plans (${i + 1} of ${committees.length}): ${c.title}`);
        try { await app('forwardplans', {url: c.url, html: await get(c.url)}); } catch (e) { problems.push(c.title + ': ' + e.message); }
        $('bar').value = i + 1; await wait(PAUSE);
      }
      if (!stop) ({plans: todo, remaining} = await app('plansnext', {url, committee: look.committee || ''}));
      $('bar').max = Math.max(1, todo.length); $('bar').value = 0;
      for (const [i, p] of todo.entries()) {
        if (stop) break;
        say(`Forward plans\nReading plan ${i + 1} of ${todo.length}: ${p.title}`);
        try { const r = await app('forwardplans', {url: p.url, html: await get(p.url)}); await wait(PAUSE); await note({...r, url: p.url}); }
        catch (e) { problems.push(p.title + ': ' + e.message); await wait(PAUSE); }
        $('bar').value = i + 1;
      }
    }
    const done = await app('done', {url, paths: saved});
    const lines = ['Forward plans' + (look.committee ? ' · ' + look.committee : ''), `Read ${plural(read, 'plan')} at ${clock()} and saved ${plural(saved.length, 'printed copy').replace('copys', 'copies')}.`];
    if (look.scope === 'plan' && !look.whole) lines.push('The page is filtered, so items missing from it were not counted as removed.');
    const left = remaining + (todo.length - read);
    if (look.scope !== 'plan') lines.push(left > 0 ? `${plural(left, 'older plan')} still to read: click the button again for the next ${Math.min(left, 20)}.` : 'No more plans to read for now.');
    if (stop) lines.push('Stopped. Click the button again to carry on.');
    lines.push(searchLine(done, saved));
    say(lines.filter(Boolean).join('\n'), problems.length || stop ? 'warn' : 'ok');
    if (added.length) list('Added to a plan since you last read it:', added);
    if (removed.length) list('Removed from a plan since you last read it:', removed);
    if (changed.length) list('Changed since you last read them:', changed);
    if (problems.length) list(`${problems.length} could not be read or saved:`, problems);
  }

  async function planPage(look, url) {
    const n = look.item, saved = [], problems = [];
    await savePapers(look.todo, (i, p) => `${n.title}\nSaving document ${i + 1} of ${look.todo.length}: ${p.title}`, {plan_url: n.url}, saved, problems);
    const done = await app('done', {url, paths: saved});
    const lines = [n.title, look.result === 'same' ? 'Already in the archive and unchanged.' : look.result === 'changed' ? `Recorded at ${clock()}: it has CHANGED since the archive last read it.` : `Forthcoming decision recorded at ${clock()}.`];
    if (look.todo.length || look.already) lines.push(`Saved ${plural(saved.length, 'new document')}` + (look.already ? `; ${look.already} already in the archive.` : '.'));
    lines.push(searchLine(done, saved));
    say(lines.filter(Boolean).join('\n'), problems.length ? 'warn' : 'ok');
    if (problems.length) list(`${problems.length} could not be saved:`, problems);
  }

  async function plansPage(look, url) {
    const saved = [], problems = [];
    let read = 0;
    $('bar').hidden = !look.items.length; $('bar').max = Math.max(1, look.items.length); $('bar').value = 0;
    for (const [i, n] of look.items.entries()) {
      if (stop) break;
      say(`Forthcoming decisions\nReading item ${i + 1} of ${look.items.length}: ${n.title}`);
      try {
        const r = await fetch(n.url, {credentials: 'include'});
        if (!r.ok) throw new Error('the website answered ' + r.status);
        const got = await app('planitem', {url: n.url, html: await r.text()});
        read++;
        await wait(PAUSE);
        await savePapers(got.todo, (j, p) => `Forthcoming decisions\nItem ${i + 1} of ${look.items.length}: saving ${p.title}`, {plan_url: got.item.url}, saved, problems);
      } catch (e) { problems.push(n.title + ': ' + e.message); await wait(PAUSE); }
      $('bar').value = i + 1;
    }
    const done = await app('done', {url, paths: saved});
    const lines = ['Forthcoming decisions', `${plural(look.listed, 'item')} listed on the page, recorded at ${clock()}.`];
    lines.push(`Read ${plural(read, 'item page')} and saved ${plural(saved.length, 'document')}.`);
    lines.push('This list only covers recently updated plans. For everything planned, open the forward plans from Decisions › Forthcoming in the app.');
    const left = look.remaining + (look.items.length - read);
    if (left > 0) lines.push(`${plural(left, 'item page')} still to read: click the button again.`);
    lines.push(searchLine(done, saved));
    say(lines.filter(Boolean).join('\n'), problems.length || stop ? 'warn' : 'ok');
    if (look.changed.length) list('Changed since the last read:', look.changed);
    if (problems.length) list(`${problems.length} could not be read or saved:`, problems);
  }

  (async () => {
    try {
      const url = location.href, html = '<!DOCTYPE html>\n' + document.documentElement.outerHTML.replace(host.outerHTML, '');
      const look = await app('look', {url, html});
      if (look.kind === 'notice') await noticePage(look, url);
      else if (look.kind === 'register') await registerPage(look, url);
      else if (look.kind === 'forwardplans') await forwardPlans(look, url);
      else if (look.kind === 'plans') await plansPage(look, url);
      else if (look.kind === 'plan') await planPage(look, url);
      else await meetingPage(look, url, html);
    } catch (e) {
      say(e.message, 'warn');
    }
    $('text').style.whiteSpace = 'pre-line';
    finish();
  })();
  $('text').style.whiteSpace = 'pre-line';
})();
