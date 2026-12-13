// Runs only when you click the button: it reads the page you have open, nothing else.
chrome.action.onClicked.addListener(async (tab) => {
  try {
    await chrome.scripting.executeScript({target: {tabId: tab.id}, files: ['content.js']});
  } catch (e) {
    console.warn('Council Archive button could not run on this page:', e);
  }
});

async function config() {
  try {
    return await (await fetch(chrome.runtime.getURL('config.json'))).json();
  } catch {
    throw new Error('This copy of the button has no key. In Council Archive, open Tools, choose “Open the Chrome button folder”, and load that folder in Chrome.');
  }
}

async function callApp(step, body) {
  const cfg = await config();
  let r;
  try {
    r = await fetch(cfg.app + '/api/browser/' + step, {
      method: 'POST',
      headers: {'Content-Type': 'application/json', 'X-Button-Key': cfg.key},
      body: JSON.stringify(body),
    });
  } catch {
    throw new Error('Council Archive is not running. Open it, then click the button again.');
  }
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.error || 'Council Archive refused the request.');
  return d;
}

chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  if (msg && msg.type === 'council-archive') {
    callApp(msg.step, msg.body).then(
      (data) => reply({ok: true, data}),
      (e) => reply({ok: false, error: String((e && e.message) || e)}));
    return true;   // reply comes later
  }
});
