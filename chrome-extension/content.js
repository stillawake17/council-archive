// Injected into the meeting page you are looking at, only when you click the button.
// It reads the page, each agenda item's full list of documents, and the papers, one at a time with a pause,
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

  (async () => {
    try {
      const url = location.href, html = '<!DOCTYPE html>\n' + document.documentElement.outerHTML.replace(host.outerHTML, '');
      const look = await app('look', {url, html});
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
      const todo = stop ? [] : rec.todo;
      const saved = [], problems = [];
      $('bar').hidden = !todo.length; $('bar').max = Math.max(1, todo.length); $('bar').value = 0;
      for (const [i, p] of todo.entries()) {
        if (stop) break;
        say(`${m.committee} · ${m.label}\nSaving paper ${i + 1} of ${todo.length}: ${p.title}`);
        try {
          const r = await fetch(p.url, {credentials: 'include'});
          if (!r.ok) throw new Error('the website answered ' + r.status);
          const blob = await r.blob();
          const head = new Uint8Array(await blob.slice(0, 5).arrayBuffer());
          if (String.fromCharCode(...head) !== '%PDF-') throw new Error('the website sent a page, not the PDF (open one paper yourself, then try again)');
          if (blob.size > MAX_BYTES) throw new Error('too large to pass to the app; save it into the inbox instead');
          const s = await app('paper', {meeting_url: m.url, url: p.url, title: p.title, data: await base64(blob)});
          if (!s.existing) saved.push(s.path);
        } catch (e) { problems.push(p.title + ': ' + e.message); }
        $('bar').value = i + 1;
        if (i < todo.length - 1) await wait(PAUSE);
      }
      const done = await app('done', {meeting_url: m.url, paths: saved});
      const lines = [`${m.committee} · ${m.label}`];
      lines.push(`${rec.listed} paper${rec.listed === 1 ? '' : 's'} listed on the page, recorded at ${new Date().toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'})}.`);
      if (rec.cancelled) lines.push(`The page says the meeting was ${rec.cancelled}; the Coverage tab now shows that.`);
      lines.push(`Saved ${saved.length} new paper${saved.length === 1 ? '' : 's'}` + (rec.already ? `; ${rec.already} were already in the archive.` : '.'));
      if (!rec.first && rec.new) lines.push(`${rec.new} paper${rec.new === 1 ? '' : 's'} appeared since the archive last read this page.`);
      if (rec.removed) lines.push(`${rec.removed} paper${rec.removed === 1 ? ' is' : 's are'} no longer on the page (see Late & removed).`);
      if (failed && !stop) lines.push(`${failed} agenda item list${failed === 1 ? '' : 's'} could not be read, so some papers may be missing.`);
      if (stop) lines.push('Stopped. Click the button again to carry on; papers already saved are skipped.');
      if (saved.length) lines.push(done.indexing ? 'Adding them to search now.' : 'They will be added to search when the app finishes its current task.');
      say(lines.join('\n'), problems.length || stop ? 'warn' : 'ok');
      if (problems.length) list(`${problems.length} could not be saved:`, problems);
    } catch (e) {
      say(e.message, 'warn');
    }
    $('text').style.whiteSpace = 'pre-line';
    finish();
  })();
  $('text').style.whiteSpace = 'pre-line';
})();
