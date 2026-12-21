// Visaly's helper, page side. The helper's loader puts this file (after fill.js) into a page
// when it has loaded; the browser reads it from disk each time, so a change here needs no
// reload. It asks Visaly on this Mac, through the loader, whether this page is a form Visaly
// has just opened. If it is, fill.js fills it in and this reports what was filled. After the
// candidate has submitted the form themselves, it reports the employer's confirmation.
// Nothing here presses Submit.
(async () => {
  if (globalThis.visalyAgent) { return; }  // one at a time for a page
  globalThis.visalyAgent = true;
  const ask = (message) => new Promise((resolve) => {
    try {
      chrome.runtime.sendMessage(message, (reply) => resolve(chrome.runtime.lastError ? null : reply));
    } catch (error) { resolve(null); }
  });
  const call = (path, body) => ask({op: 'call', path: path, body: body});
  // whether this tab shows the posting Visaly opened (the site may add or drop a last part)
  const same = (tab, posting) => {
    try {
      const a = new URL(tab), b = new URL(posting);
      const p = a.pathname.replace(/\/+$/, ''), q = b.pathname.replace(/\/+$/, '');
      return a.origin === b.origin && (p === q || p.startsWith(q + '/') ||
        (q.startsWith(p + '/') && p.split('/').length > 2));
    } catch (error) { return false; }
  };
  const open = await call('/pending');
  if (!open || open.status !== 200 || !open.json) { globalThis.visalyAgent = false; return; }
  const forms = open.json.forms || [];
  const receipts = (open.json.receipts || []).map((pattern) => new RegExp(pattern, 'i'));
  // After the candidate has pressed Submit themselves, the employer's page says the
  // application arrived. Seeing that, tell Visaly, so the job is marked as sent without
  // another click. Only when the form has gone and the words were not on the page before.
  // The candidate's own answers in the fields Visaly left empty. Told to Visaly as they
  // change (held there, unsaved, until the employer confirms), so a Submit that moves to
  // another page loses nothing.
  let told = '';
  const note = (app) => {
    const typed = {}, kinds = {};
    const plain = (text) => String(text || '').replace(/\s+/g, ' ').trim();
    [].slice.call(document.querySelectorAll('[data-visaly-left]')).forEach((el) => {
      const label = el.getAttribute('data-visaly-left');
      let value = '';
      if (el.tagName === 'SELECT') {
        value = el.selectedIndex > 0 ? el.options[el.selectedIndex].text : '';
      } else if (el.type === 'radio' || el.type === 'checkbox') {  // the choice made in a group
        if (!el.checked) { return; }
        value = plain((el.labels && el.labels[0] && el.labels[0].innerText) ||
                      el.getAttribute('aria-label') || el.value);
        if (el.type === 'checkbox' && typed[label]) { value = typed[label] + '; ' + value; }  // all ticked
      } else if (el.hasAttribute('data-visaly-was')) {  // a list that opens shows its choice
        const holder = el.tagName === 'INPUT' && el.closest('[class*=control], [class*=container]');
        const chosen = holder && holder.parentElement &&
          holder.parentElement.querySelector('[class*=single-value], [class*=singleValue]');
        const now = chosen ? plain(chosen.innerText)
          : plain(el.innerText || el.getAttribute('aria-label') || el.value);
        value = now !== plain(el.getAttribute('data-visaly-was')) ? now : '';
      } else {
        value = String(el.value || '');
      }
      if (label && value.trim()) {
        typed[label] = value.trim().slice(0, 600);
        let options = [];
        try { options = JSON.parse(el.getAttribute('data-visaly-options') || '[]'); } catch (e) { options = []; }
        kinds[label] = {kind: el.getAttribute('data-visaly-kind') || el.type || el.tagName.toLowerCase(), options};
      }
    });
    const now = JSON.stringify(typed);
    if (now !== told && now !== '{}') { told = now; call('/typed', {app: app, typed: typed, kinds: kinds}); }
  };
  const watch = (app, before) => {
    // a Submit that leaves the page takes the fields with it: note them as they change
    document.addEventListener('input', () => note(app), true);  // as it is typed
    document.addEventListener('change', () => note(app), true);
    document.addEventListener('submit', () => note(app), true);
    const timer = setInterval(async () => {  // for as long as the page is open
      note(app);
      // the form still open (its fields showing) is not a confirmation yet; one box on the
      // thank-you page (an email for job alerts, a search) does not count as the form
      const showing = [].slice.call(document.querySelectorAll('input, textarea')).filter((el) =>
        ['text', 'email', 'tel', 'textarea', 'url'].indexOf(el.type) >= 0 &&
        el.getBoundingClientRect().width > 0 && !el.closest('header, nav, footer, [role=search]'));
      if (showing.length > 1) { return; }
      const text = (document.body.innerText || '').slice(0, 20000);
      const hit = receipts.map((test) => test.exec(text))
        .find((found) => found && before.indexOf(found[0]) < 0);
      if (!hit) { return; }
      clearInterval(timer);
      const said = text.slice(Math.max(0, hit.index - 60), hit.index + 200).replace(/\s+/g, ' ').trim();
      await call('/sent', {app: app, receipt: said, url: location.href});
    }, 2000);
  };
  // a tab that showed the posting keeps the application, so a form on another page or
  // another site that the posting leads to is filled too
  const mine = await ask({op: 'claim'});
  // A posting may move on as it loads (databricks.com/…/job?gh_jid=8910840002 becomes
  // www.databricks.com/…/strategic-enterprise-account-executive-8910840002): the same job is
  // known by its number in the new address (another page of the site is left alone).
  const site = (h) => h.replace(/^www\./, '').split('.').slice(-2).join('.');
  const moved = (f) => {
    try {
      const was = new URL(f.url);
      if (site(was.hostname) !== site(location.hostname)) { return false; }
      const ids = (was.pathname + was.search).match(/\d{5,}/g) || [];
      return ids.some((id) => location.href.indexOf(id) >= 0);
    } catch (error) { return false; }
  };
  // A posting that has closed may be sent on at once to the site's list of openings or an
  // error page (Greenhouse: the board with ?error=true), before this tab ever showed it: the
  // form opened last on this site is that page's (it was sent on as it opened), so it can
  // say the job has closed
  const strayed = /[?&](error|expired|closed|not_?found|job_?not_?found)=/i.test(location.search) ||
    /\/(expired|closed|not-?found|job-?not-?found)\b/i.test(location.pathname);
  const onSite = forms.filter((f) => { try { return site(new URL(f.url).hostname) === site(location.hostname); } catch (e) { return false; } });
  // a later page of a form Visaly filled and handed over (a CV upload that loads afresh, in
  // this tab or a new one): by this tab's application, or the only one on this site; only a
  // page that asks for something
  const later = open.json.later || [];
  const asks = () => [].slice.call(document.querySelectorAll('input, select, textarea, [contenteditable=true]')).some((el) =>
    el.type === 'file' || (el.type !== 'hidden' && el.getBoundingClientRect().width > 0 &&
      !el.closest('header, nav, footer, [role=search]')));
  // the employer's thank-you page (perhaps with a job-alert box) is not another page to fill
  const thanked = () => receipts.some((test) => test.test((document.body.innerText || '').slice(0, 20000)));
  const here = later.filter((f) => f.hosts.some((h) => site(h) === site(location.hostname)));
  const next = later.find((f) => f.app === mine) || (here.length === 1 ? here[0] : null);
  const form = forms.find((f) => same(location.href, f.url)) || forms.find((f) => f.app === mine) ||
    forms.find(moved) || (strayed && onSite.length ? onSite.slice().sort((a, b) => (b.at || 0) - (a.at || 0))[0] : null) ||
    (next && asks() && !thanked() ? {app: next.app, url: '', later: true} : null);
  if (!form) {
    if (mine && receipts.length) { watch(mine, ''); } else { globalThis.visalyAgent = false; }
    return;
  }
  await ask({op: 'claim', app: form.app});
  const answer = await call('/pending/' + form.app);
  if (!answer || answer.status !== 200 || !answer.json) { globalThis.visalyAgent = false; return; }
  const data = answer.json;
  data.followed = form.later || !same(location.href, form.url);
  let result;
  try {
    result = await globalThis.visalyFill(data);
  } catch (error) {
    result = {ok: false, why: 'Visaly could not fill in this page (' +
      String((error && error.message) || error).slice(0, 120) + ').'};
  }
  if (result && !result.again) {
    // watching starts before Visaly hears back, so nothing typed in the meantime is missed
    if (result.ok && receipts.length) { watch(form.app, (document.body.innerText || '').slice(0, 20000)); }
    await call('/done', {app: form.app, result: result});
  }
})();
