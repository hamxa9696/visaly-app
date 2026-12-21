// Fills an application form that is open in a browser: the answers Visaly worked out, and
// the CV. Visaly's helper in that browser runs it (handoff.py); the browser reads this file
// from disk each time, so a change here needs no reload. It never presses Submit and never
// touches a robot check: the candidate checks the form and sends it themselves. It returns
// what it did.
//
// The field reader below is the form walker's own, so labels match what Visaly answered.
//
// What it does, and never does:
// - presses only the posting's own "Apply now" (which opens the form), "Apply manually" where
//   a page offers to read the CV instead (Visaly fills the form itself; "Autofill with resume"
//   and "Apply with LinkedIn" are never pressed), and a cookie banner's button: its decline
//   button, or, when the banner offers no way to decline and stays in the way, its accept
//   button; never Submit, Send or any button that sends a form, never a robot check;
// - never fills a sign-in page or a password field;
// - asks Visaly for any question the saved answers do not cover (the answer bank, the
//   candidate's standing answers, the AI when needed) and fills the answer;
// - checks each value stayed in place, and fills questions that appear later (a follow-up
//   question, the next step the candidate moves to) without touching what was filled or typed.
async (data) => {
  var key = function (s) {
    return String(s || '').toLowerCase().normalize('NFKD').replace(/[̀-ͯ]/g, '')
      .replace(/[^\p{L}\p{N}_ ]/gu, ' ').replace(/\brequired\b/g, ' ').split(/\s+/).filter(Boolean).join(' ');
  };
  // The card in the corner that tells the candidate what Visaly did and what is left:
  //   note(lines, tone, more): lines[0] is the headline, the rest short sentences;
  //   tone 'ok' (done, or working when the headline ends in an ellipsis), 'warn' (needs you),
  //   'wait' (waiting for the AI); more = {stats: ['14 fields filled', ...],
  //   left: [{name, why}], extra: n more left, wait: {doing, left: seconds}, next: 'sentence'}.
  // Inline styles only, each reset, so the employer's page cannot restyle it.
  var noteTimer = null;
  var note = function (lines, tone, more) {
    more = more || {};
    var old = document.getElementById('visaly-note');
    if (old) { old.remove(); }
    if (noteTimer) { clearInterval(noteTimer); noteTimer = null; }
    var working = tone === 'ok' && /…$|\.\.\.$/.test(String(lines[0] || ''));
    var look = working ? {ring: '#10b981', soft: '#ecfdf5', mark: ''}
      : tone === 'warn' ? {ring: '#d97706', soft: '#fffbeb', mark: '!'}
      : tone === 'wait' ? {ring: '#2563eb', soft: '#eff6ff', mark: ''}
      : {ring: '#059669', soft: '#ecfdf5', mark: '✓'};
    var FONT = '-apple-system,BlinkMacSystemFont,"Segoe UI",system-ui,sans-serif';
    var el = function (tag, style, text) {
      var made = document.createElement(tag);
      made.setAttribute('style', 'all:initial;box-sizing:border-box;display:block;font-family:' + FONT +
        ';color:#0f2a37;' + (style || ''));
      if (text !== undefined) { made.textContent = text; }
      return made;
    };
    var box = el('div', 'position:fixed;bottom:16px;right:16px;z-index:2147483647;width:360px;' +
      'max-width:calc(100% - 32px);max-height:calc(100% - 32px);overflow:auto;background:#fff;' +
      'border-radius:16px;border:1px solid #dbe4e8;box-shadow:0 18px 50px rgba(6,40,58,.22);' +
      'font-size:14px;line-height:1.45;text-align:left;');
    box.id = 'visaly-note';
    box.setAttribute('role', 'status');
    box.setAttribute('aria-live', 'polite');

    // the headline, with a sign of where things stand
    var head = el('div', 'display:flex;align-items:flex-start;gap:10px;padding:14px 40px 10px 14px;');
    var sign = el('div', 'flex:none;width:26px;height:26px;border-radius:50%;display:flex;align-items:center;' +
      'justify-content:center;font-size:14px;font-weight:700;color:#fff;background:' + look.ring + ';');
    if (working || tone === 'wait') {
      sign.setAttribute('style', sign.getAttribute('style') + 'background:' + look.soft + ';border:3px solid ' +
        look.soft + ';border-top-color:' + look.ring + ';animation:visaly-spin 0.9s linear infinite;');
    } else {
      sign.textContent = look.mark;
    }
    head.appendChild(sign);
    var words = el('div', 'flex:1;min-width:0;');
    words.appendChild(el('div', 'font-size:15px;font-weight:650;line-height:1.3;', lines[0]));
    lines.slice(1).forEach(function (text) {
      words.appendChild(el('div', 'margin-top:3px;color:#475569;font-size:13px;', text));
    });
    head.appendChild(words);
    box.appendChild(head);
    var spin = el('style', '');
    spin.setAttribute('style', 'display:none');
    spin.textContent = '@keyframes visaly-spin{to{transform:rotate(360deg)}}';
    box.appendChild(spin);

    // the AI cannot work now: said at once, with what to do about it
    if (trouble) {
      var bad = el('div', 'margin:0 14px 10px;padding:10px 12px;border-radius:12px;background:#fef2f2;border:1px solid #fecaca;');
      bad.appendChild(el('div', 'font-size:12px;font-weight:700;color:#b91c1c;', 'The AI is not working'));
      bad.appendChild(el('div', 'margin-top:2px;font-size:13px;color:#7f1d1d;', trouble.say));
      (trouble.do || []).forEach(function (line) {
        bad.appendChild(el('div', 'margin-top:4px;font-size:12.5px;color:#991b1b;', '\u2022 ' + line));
      });
      box.appendChild(bad);
    }

    // what was done, as small chips
    if ((more.stats || []).length) {
      var chips = el('div', 'display:flex;flex-wrap:wrap;gap:6px;padding:0 14px 10px 50px;');
      more.stats.forEach(function (text) {
        chips.appendChild(el('span', 'display:inline-block;padding:2px 9px;border-radius:999px;background:#ecfdf5;' +
          'color:#047857;font-size:12px;font-weight:600;', '✓ ' + text));
      });
      box.appendChild(chips);
    }

    // waiting for the AI: what it is doing, and a bar that fills as the wait passes
    if (more.wait) {
      var panel = el('div', 'margin:0 14px 10px;padding:10px 12px;border-radius:12px;background:#eff6ff;');
      panel.appendChild(el('div', 'font-size:12px;font-weight:700;color:#1d4ed8;', 'Waiting for the AI'));
      panel.appendChild(el('div', 'margin-top:2px;font-size:13px;color:#1e3a8a;',
        'It is ' + (more.wait.doing || 'busy with another Visaly task') + '. Your form goes next.'));
      var track = el('div', 'margin-top:8px;height:6px;border-radius:999px;background:#dbeafe;overflow:hidden;');
      var bar = el('div', 'height:6px;width:4%;border-radius:999px;background:#2563eb;transition:width .8s ease;');
      track.appendChild(bar);
      panel.appendChild(track);
      var eta = el('div', 'margin-top:5px;font-size:12px;color:#1e40af;');
      panel.appendChild(eta);
      box.appendChild(panel);
      var total = Math.max(15, more.wait.left || 60), began = Date.now();
      var tick = function () {
        var gone = (Date.now() - began) / 1000, rest = Math.max(0, total - gone);
        bar.style.width = Math.min(96, 4 + 92 * gone / total) + '%';
        eta.textContent = rest > 50 ? 'Free in about ' + Math.round(rest / 60 || 1) + ' min'
          : rest > 5 ? 'Free in under a minute' : 'Almost free: asking again…';
      };
      tick();
      noteTimer = setInterval(function () {
        if (!document.body.contains(box)) { clearInterval(noteTimer); noteTimer = null; return; }
        tick();
      }, 1000);
    }

    // what is left for the candidate: one line each, the reason under it; a click goes there
    if ((more.left || []).length) {
      var list = el('div', 'margin:0 14px 10px;border:1px solid #fde68a;border-radius:12px;overflow:hidden;');
      list.appendChild(el('div', 'padding:7px 12px;background:#fffbeb;font-size:12px;font-weight:700;color:#92400e;',
        'You need to fill these (outlined in orange) \u00b7 click one to go there'));
      more.left.forEach(function (item, i) {
        var row = el('button', 'display:block;width:100%;padding:7px 12px;background:#fff;cursor:pointer;' +
          'border-top:' + (i ? '1px solid #fef3c7' : '0') + ';text-align:left;');
        row.type = 'button';
        row.appendChild(el('span', 'display:block;font-size:13px;font-weight:600;', item.name + '  \u2192'));
        if (item.why) { row.appendChild(el('span', 'display:block;font-size:12px;color:#64748b;', item.why)); }
        if (item.suggest) {  // the AI's best answer from what Visaly knows: used only when pressed
          var idea = el('span', 'display:flex;align-items:flex-start;gap:8px;margin-top:5px;padding:6px 8px;' +
            'border-radius:8px;background:#eff6ff;');
          var said = el('span', 'display:block;flex:1;min-width:0;font-size:12.5px;color:#1e3a8a;');
          said.appendChild(el('span', 'display:block;font-weight:600;color:#1e3a8a;',
            'Suggested: ' + String(item.suggest.value).slice(0, 160) + (String(item.suggest.value).length > 160 ? '\u2026' : '')));
          if (item.suggest.why) { said.appendChild(el('span', 'display:block;font-size:11.5px;color:#475569;', item.suggest.why)); }
          idea.appendChild(said);
          var use = el('span', 'flex:none;padding:3px 10px;border-radius:999px;background:#2563eb;color:#fff;' +
            'font-size:12px;font-weight:700;cursor:pointer;', 'Use');
          use.setAttribute('role', 'button');
          use.onclick = function (e) { e.stopPropagation(); useSuggestion(item.name, item.suggest.value); };
          idea.appendChild(use);
          row.appendChild(idea);
        } else if (item.thinking) {
          row.appendChild(el('span', 'display:block;margin-top:3px;font-size:11.5px;color:#2563eb;',
            'Working out a suggested answer\u2026'));
        }
        row.onclick = function () {
          var target = goTo(item.name, 'data-visaly-goto') || [].slice.call(document.querySelectorAll('[data-visaly-left]')).filter(function (x) {
            return String(x.getAttribute('data-visaly-left')).indexOf(item.name.replace(/\s*\(.*$/, '')) === 0;
          })[0] || [].slice.call(document.querySelectorAll('*')).filter(function (x) {
            return x.style && /f59e0b/i.test(x.style.outline || '') ;
          })[0];
          if (target) {
            target.scrollIntoView({block: 'center', behavior: 'smooth'});
            try { target.focus({preventScroll: true}); } catch (e) { /* not focusable */ }
          }
        };
        list.appendChild(row);
      });
      if (more.extra) {
        list.appendChild(el('div', 'padding:6px 12px;border-top:1px solid #fef3c7;font-size:12px;color:#92400e;',
          'and ' + more.extra + ' more, outlined on the page'));
      }
      if (more.rest) {  // the AI fills what is left from what Visaly knows about the candidate
        var rest = el('button', 'display:block;width:100%;padding:9px 12px;border-top:1px solid #fde68a;' +
          'background:#1d4ed8;color:#fff;font-size:13px;font-weight:650;cursor:pointer;text-align:center;',
          'Fill the rest with the AI');
        rest.type = 'button';
        rest.setAttribute('data-visaly-rest', '1');
        rest.onclick = function () { more.rest(); };
        list.appendChild(rest);
      }
      box.appendChild(list);
    }

    // answers the AI wrote (outlined in blue dashes on the page): the candidate checks them
    if ((more.ai || []).length) {
      var mine = el('div', 'margin:0 14px 10px;border:1px dashed #93c5fd;border-radius:12px;overflow:hidden;');
      mine.appendChild(el('div', 'padding:7px 12px;background:#eff6ff;font-size:12px;font-weight:700;color:#1d4ed8;',
        'Written by the AI: check these before you submit'));
      more.ai.slice(0, 6).forEach(function (name, i) {
        var row = el('button', 'display:block;width:100%;padding:6px 12px;background:#fff;cursor:pointer;' +
          'border-top:' + (i ? '1px solid #dbeafe' : '0') + ';text-align:left;');
        row.type = 'button';
        row.appendChild(el('span', 'display:block;font-size:13px;font-weight:600;', name + '  →'));
        row.onclick = function () {
          var target = goTo(name, 'data-visaly-ai');
          if (target) {
            target.scrollIntoView({block: 'center', behavior: 'smooth'});
            try { target.focus({preventScroll: true}); } catch (e) { /* not focusable */ }
          }
        };
        mine.appendChild(row);
      });
      if (more.ai.length > 6) {
        mine.appendChild(el('div', 'padding:6px 12px;border-top:1px solid #dbeafe;font-size:12px;color:#1d4ed8;',
          'and ' + (more.ai.length - 6) + ' more, outlined in blue on the page'));
      }
      box.appendChild(mine);
    }

    // the next step, and the panel beside the page
    var foot = el('div', 'display:flex;align-items:center;justify-content:space-between;gap:10px;' +
      'padding:10px 14px;border-top:1px solid #eef2f4;background:#f8fafb;');
    foot.appendChild(el('div', 'font-size:13px;font-weight:600;color:#0f2a37;', more.next || ''));
    if (data.app && !more.noAI) {
      var redo = el('button', 'flex:none;cursor:pointer;padding:6px 11px;border-radius:999px;background:#2563eb;' +
        'color:#fff;font-size:12.5px;font-weight:700;', forcing ? 'Filling\u2026' : 'Fill with AI');
      redo.type = 'button';
      redo.id = 'visaly-fill-ai';
      redo.title = 'Other Visaly work waits; the AI fills every empty box from what Visaly knows about you';
      redo.onclick = function () { fillWithAI(); };
      foot.appendChild(redo);
    }
    var show = el('button', 'flex:none;cursor:pointer;color:#2563eb;font-size:12.5px;font-weight:600;' +
      'text-decoration:underline;background:none;', 'Show the Visaly panel');
    show.type = 'button';
    show.id = 'visaly-show-panel';
    show.onclick = function () {
      try { chrome.runtime.sendMessage({op: 'panel'}, function () { void chrome.runtime.lastError; }); }
      catch (e) { /* Visaly's browser is updating */ }
    };
    foot.appendChild(show);
    box.appendChild(foot);

    var close = el('button', 'position:absolute;top:10px;right:10px;width:24px;height:24px;border-radius:8px;' +
      'cursor:pointer;font-size:18px;line-height:24px;text-align:center;color:#64748b;background:none;', '×');
    close.type = 'button';
    close.setAttribute('aria-label', 'Close');
    close.onclick = function () { box.remove(); if (noteTimer) { clearInterval(noteTimer); noteTimer = null; } };
    box.appendChild(close);
    document.body.appendChild(box);
  };

  if (globalThis.visalyFilled) { return {again: true}; }  // once for a page: edits are kept
  var host = location.hostname;
  if (!data.followed && data.site && host !== data.site && host.slice(-data.site.length - 1) !== '.' + data.site) {
    note(['Nothing was filled in.', 'These answers are for ' + (data.company || 'another employer') +
      ', not for this page.'], 'warn');
    return {ok: false, why: 'This page is not the employer\'s form.'};
  }

  var inspectAll = __INSPECT__;
  // a box the reader marked, also inside a web component's shadow root
  // a frame of the same site (a text editor drawn in one); another site's frame stays closed
  var frameDoc = function (el) {
    if (el.tagName !== 'IFRAME') { return null; }
    try { return el.contentDocument && el.contentDocument.body ? el.contentDocument : null; } catch (e) { return null; }
  };
  var deepOne = function (selector, root) {
    root = root || document;
    var hit = root.querySelector(selector);
    if (hit) { return hit; }
    var all = root.querySelectorAll('*');
    for (var i = 0; i < all.length; i += 1) {
      if (all[i].shadowRoot) { hit = deepOne(selector, all[i].shadowRoot); if (hit) { return hit; } }
      var inner = frameDoc(all[i]);
      if (inner) { hit = deepOne(selector, inner); if (hit) { return hit; } }
    }
    return null;
  };
  // the box an id names, wherever it is: a list drawn by another web component than its
  // typing box (SmartRecruiters: the city box's suggestions live in spl-autocomplete)
  var byIdDeep = function (id) {
    if (!id) { return null; }
    return document.getElementById(id) || deepOne('[id="' + String(id).replace(/["\\]/g, '') + '"]');
  };
  // a choice whose words are put in from outside its web component (its slot): the
  // component itself is the choice to read and press
  var outer = function (items) {
    var said = function (x) { return String(x.innerText || '').trim(); };  // shown words only
    return items.map(function (o) {
      // up through each component whose slot shows its words (spl-dropdown-item inside
      // spl-select-option): the first one that has them
      for (var x = o, i = 0; i < 4 && !said(x); i += 1) {
        var root = x.getRootNode && x.getRootNode();
        if (!(root instanceof ShadowRoot)) { break; }
        x = root.host;
      }
      return said(x) ? x : o;
    }).filter(function (x, i, all) { return all.indexOf(x) === i; });
  };
  var deepAll = function (selector, root, out) {
    root = root || document;
    out = out || [];
    [].push.apply(out, [].slice.call(root.querySelectorAll(selector)));
    [].slice.call(root.querySelectorAll('*')).forEach(function (el) {
      if (el.shadowRoot) { deepAll(selector, el.shadowRoot, out); }
      var inner = frameDoc(el);
      if (inner) { deepAll(selector, inner, out); }
    });
    return out;
  };
  // What the shared reader of forms sees, made fit for the forms a person fills in a browser
  // (Greenhouse's new boards): a typing box that opens a list is a list; the hidden twin a
  // list keeps for the browser's own checks is no question; tick boxes that share a name and
  // a question (pick the ones that apply) are one question with choices.
  // The words shown just above a box, as a person reads the page: for a box whose question
  // the page's structure does not give (SmartRecruiters draws a question's words inside a
  // component of their own, beside the one that holds the box). The text on the line nearest
  // above the box and overlapping it, within a few lines; never Visaly's own card, a box's
  // value, a button or a list's choices.
  var shownText = null;
  // what is drawn at points just above the box, read from the element there (also one whose
  // words a closed component draws: its own label attribute or its shown text)
  var probeAbove = function (el, box) {
    var mine = function (x) { return x === el || (x.contains && x.contains(el)); };
    for (var dy = 6; dy <= 72; dy += 6) {
      var y = box.top - dy, x = box.left + Math.min(40, box.width / 4);
      if (y < 0) { break; }
      var hits = document.elementsFromPoint(x, y);
      for (var i = 0; i < hits.length && i < 6; i += 1) {
        var hit = hits[i];
        for (var d = 0; d < 4 && hit && hit.shadowRoot; d += 1) {  // into open components
          var inner = hit.shadowRoot.elementFromPoint(x, y);
          if (!inner || inner === hit) { break; }
          hit = inner;
        }
        if (!hit || mine(hit) || hit.closest('#visaly-note, button, [role=option], [role=listbox], input, textarea, select')) { continue; }
        var r = hit.getBoundingClientRect();  // one line or two above the box, not a whole section
        if (r.height > 60 || r.bottom > box.top + 2 || r.width > Math.max(box.width * 1.6, 700)) { continue; }
        var said = String(hit.getAttribute('label') || hit.getAttribute('aria-label') || hit.innerText || hit.textContent || '')
          .replace(/\s+/g, ' ').replace(/\s*\*\s*$/, '').trim();
        if (said.length > 3 && said.length < 300 && !/^(gbp|usd|eur|search)$/i.test(said)) { return said; }
      }
    }
    return '';
  };
  var textAbove = function (el) {
    if (!shownText) {
      shownText = [];
      var roots = [document];
      deepAll('*').forEach(function (n) { if (n.shadowRoot) { roots.push(n.shadowRoot); } });
      roots.forEach(function (root) {
        var walk = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
        for (var t = walk.nextNode(); t; t = walk.nextNode()) {
          var said = String(t.nodeValue || '').replace(/\s+/g, ' ').trim();
          var host = t.parentElement;
          if (!said || !host || host.closest('#visaly-note, button, option, [role=option], [role=listbox], script, style, noscript, [aria-hidden=true]')) { continue; }
          var range = document.createRange();
          range.selectNodeContents(t);
          var r = range.getBoundingClientRect();
          if (r.width > 0 && r.height > 0) { shownText.push({said: said, r: r}); }
        }
      });
    }
    var box = el.getBoundingClientRect();
    if (!box.width || !box.height) { return ''; }
    var near = shownText.filter(function (t) {
      return t.r.bottom <= box.top + 2 && box.top - t.r.bottom < 90 && t.r.left < box.right && t.r.right > box.left - 40;
    });
    if (!near.length) { return probeAbove(el, box); }
    var line = Math.max.apply(null, near.map(function (t) { return t.r.bottom; }));
    var words = near.filter(function (t) { return Math.abs(t.r.bottom - line) < 6; })
      .sort(function (a, b) { return a.r.left - b.r.left; }).map(function (t) { return t.said; }).join(' ');
    words = words.replace(/\s*\*\s*$/, '').trim();
    return words.length > 3 && words.length < 300 ? words : probeAbove(el, box);
  };
  // how a box with no question sits in the page, for Visaly's log (tags and the page's own
  // words only): where a form keeps its questions that Visaly does not read yet
  var traceShape = function (el) {
    var lines = [];
    for (var x = el, i = 0; x && i < 12; i += 1) {
      var root = x.getRootNode && x.getRootNode();
      var own = x.shadowRoot ? String(x.shadowRoot.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 50) : '';
      lines.push([x.tagName, String(x.className && x.className.baseVal === undefined ? x.className : '').slice(0, 30),
        x.getAttribute && (x.getAttribute('label') || x.getAttribute('aria-labelledby') || x.getAttribute('aria-label') || ''),
        String(x.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 50), own ? 'shadow:' + own : ''].join('~'));
      x = x.parentElement || (root instanceof ShadowRoot ? root.host : null);
    }
    var attrs = function (x) {
      return x && x.attributes ? [].slice.call(x.attributes).filter(function (a) { return a.name !== 'style'; })
        .map(function (a) { return a.name + '=' + String(a.value).slice(0, 40); }).join(',') : '';
    };
    var root0 = el.getRootNode && el.getRootNode();
    trace('shape-box', attrs(el).slice(0, 400));
    trace('shape-host', (root0 instanceof ShadowRoot ? root0.host.tagName + ' ' + attrs(root0.host) +
      ' | own: ' + String(root0.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 120) : 'none').slice(0, 600));
    trace('shape-above', textAbove(el) || '(nothing shown above)');
    trace('shape', lines.join(' > ').slice(0, 1500));
  };
  var shapesTraced = 0;
  var inspect = function () {
    var out = [], boxes = {};
    shownText = null;
    inspectAll().forEach(function (f) {
      var el = f.id >= 0 && deepOne('[data-rc="' + f.id + '"]');
      if (!el) { out.push(f); return; }
      // no question in the page's structure (none, or only its "*" for required, as on
      // SmartRecruiters' questions): the words shown above the box
      if (!/[0-9a-z\u00c0-\u024f\u0400-\u04ff\u0600-\u06ff\u4e00-\u9fff]/i.test(String(f.label || '')) && f.type !== 'radio') {
        if (/^\s*\*\s*$/.test(String(f.label || ''))) { f.required = true; }
        var frame = el.ownerDocument !== document && el.ownerDocument.defaultView && el.ownerDocument.defaultView.frameElement;
        f.label = textAbove(frame || el);  // an editor in a frame: what is shown above the frame
        if (shapesTraced < 3 && typeof trace === 'function') { shapesTraced += 1; try { traceShape(el); } catch (e) { trace('shape-failed', String(e).slice(0, 100)); } }
      }
      if (!f.label && !f.rich && (el.tabIndex < 0 || el.getAttribute('aria-hidden') === 'true')) { return; }
      if (trap(el, f)) { el.setAttribute('data-visaly-trap', '1'); return; }  // a honeypot: never a question
      if (el.tagName === 'INPUT' && el.getAttribute('role') === 'combobox' && f.type !== 'listbox') {
        var holder = el.closest('[class*=control], [class*=container]');
        var shownValue = holder && holder.parentElement &&
          holder.parentElement.querySelector('[class*=single-value], [class*=singleValue]');
        f.type = 'listbox';
        f.label = String(f.label).replace(/\*\s*$/, '').trim();
        f.value = shownValue ? String(shownValue.innerText || '').trim() : '';
        out.push(f);
        return;
      }
      var box = f.type === 'checkbox' && /\[\]$/.test(el.name || '') && el.closest('fieldset');
      var legend = box && box.querySelector('legend');
      if (legend) {
        var group = boxes[el.name];
        if (!group) {
          group = boxes[el.name] = {id: 'g' + f.id, type: 'radio', many: true, options: [], value: '',
            label: String(legend.innerText || '').replace(/\s+/g, ' ').replace(/\*\s*$/, '').trim(),
            required: f.required || /\*\s*$/.test(legend.innerText || ''), accepts: ''};
          out.push(group);
        }
        el.setAttribute('data-rc', group.id + ':' + group.options.length);
        group.options.push(f.label);
        if (el.checked) { group.value = f.label; }
        return;
      }
      out.push(f);
    });
    // a date asked as day, month and year lists: one question, named by its box
    var parts = {};
    out.forEach(function (f) {
      var part = f.type === 'select' && (key(f.label).match(/^(day|month|year)$/) || [])[1];
      // (inspect runs before the helpers further down are set: the page is asked directly)
      var el = part && deepOne('[data-rc="' + f.id + '"]');
      var box = el && el.closest('fieldset, [role=group]');
      if (!box) { return; }
      var name = box.tagName === 'FIELDSET' && box.querySelector('legend') ? String(box.querySelector('legend').innerText || '').replace(/\s+/g, ' ').trim()
        : String(box.getAttribute('aria-label') || '').trim();
      if (!name) { return; }
      var date = parts[name] = parts[name] || {id: 'd' + f.id, type: 'dateparts', label: name.replace(/\*\s*$/, '').trim(),
        parts: {}, required: false, options: [], accepts: '', value: '', members: []};
      date.parts[part] = f.id;
      date.required = date.required || f.required;
      date.members.push(f);
    });
    Object.keys(parts).forEach(function (name) {
      var date = parts[name];
      if (date.parts.month === undefined || date.parts.year === undefined) { return; }
      var at = out.indexOf(date.members[0]);
      out = out.filter(function (f) { return date.members.indexOf(f) < 0; });
      date.value = date.members.every(function (f) { return f.value; }) ? 'set' : '';
      delete date.members;
      out.splice(at, 0, date);
    });
    return out;
  };
  // A box a person cannot see or reach is a trap for programs (a "honeypot"): filling it marks
  // the application as a robot's. Never filled, never listed for the candidate. Only boxes
  // typed into count, and only when nothing on the page stands for them: an upload, a tick
  // box, or a native box drawn over by the page's own control (a styled list, a component in
  // a shadow root) is hidden on purpose.
  var TRAP_WORDS = /honey ?pot|leave (this|it)? ?(field |box )?(empty|blank)|keep (this )?(field |box )?(empty|blank)|do not fill|don'?t fill|if you are (a )?human/i;
  var TRAP_NAMES = /(^|[\s_\-])(hp|url|website|website_?url|homepage|home_?page|fax)([\s_\-]|$)|^hp_|_hp$/i;
  var TRAP_TYPES = /^(text|email|tel|url|number|textarea)$/;
  var faded = function (n) {  // drawn where nobody sees it, or not at all
    var r = n.getBoundingClientRect(), s = getComputedStyle(n);
    var x = r.left + window.scrollX, wide = Math.max(innerWidth, document.documentElement.clientWidth);
    return r.width < 2 || r.height < 2 || r.right + window.scrollX <= 0 || r.bottom + window.scrollY <= 0 ||
      x > wide + 3000 || s.opacity === '0' || s.visibility === 'hidden';
  };
  var upOne = function (n) {
    var root = n.getRootNode && n.getRootNode();
    return n.parentElement || (root instanceof ShadowRoot ? root.host : null);
  };
  var boxCount = function (n) {
    return n.querySelectorAll ? n.querySelectorAll('input:not([type=hidden]), select, textarea').length : 0;
  };
  var trap = function (el, f) {
    var type = el.tagName === 'TEXTAREA' ? 'textarea' : el.tagName === 'INPUT' ? (el.type || 'text') : '';
    if (!TRAP_TYPES.test(type) || el.isContentEditable) { return false; }
    var said = [el.name, el.id, f && f.label, el.getAttribute('placeholder'), el.getAttribute('aria-label'),
      typeof el.className === 'string' ? el.className : ''].join(' ');
    if (TRAP_WORDS.test(said)) { return true; }
    // what hides it: the box itself, or a small box around it (never a whole step of the form)
    var hider = null;
    for (var n = el, i = 0; n && n !== document.body && i < 8; n = upOne(n), i += 1) {
      if (n !== el && boxCount(n) > 2) { break; }
      if (faded(n) || n.getAttribute('aria-hidden') === 'true') { hider = n; }
    }
    if (!hider) { return false; }
    if (TRAP_NAMES.test([el.name, el.id].join(' '))) { return true; }
    // something the candidate sees stands for it: its label, the component it lives in, a
    // control that names it, or a control beside it in its own small box
    var seen = function (x) { return x && x !== el && x.nodeType === 1 && !x.contains(el) && !faded(x); };
    if ([].slice.call(el.labels || []).some(function (l) { return !faded(l); })) { return false; }
    var root = el.getRootNode && el.getRootNode();
    if (root instanceof ShadowRoot && !faded(root.host)) { return false; }
    if (el.id && [].slice.call(document.querySelectorAll('[aria-controls], [aria-owns], [aria-labelledby]')).some(function (x) {
      return seen(x) && [x.getAttribute('aria-controls'), x.getAttribute('aria-owns'), x.getAttribute('aria-labelledby')]
        .join(' ').split(/\s+/).indexOf(el.id) >= 0;
    })) { return false; }
    var near = upOne(hider);
    if (near && boxCount(near) <= 2) {
      var faces = near.querySelectorAll('button, [role], [contenteditable], [tabindex]:not([tabindex="-1"]), input, select, textarea, label');
      if ([].slice.call(faces).some(seen)) { return false; }
    }
    return true;
  };
  // A page in a window the candidate is not looking at (on another desktop, minimised) has
  // its timers held back by the browser, up to a minute each: a step with dozens of short
  // waits would take half an hour. There the wait is kept by messages, which are not held back.
  var wait = function (ms) {
    if (document.visibilityState !== 'hidden') {
      return new Promise(function (resolve) { setTimeout(resolve, ms); });
    }
    var until = Date.now() + ms;
    return new Promise(function (resolve) {
      var channel = new MessageChannel();
      channel.port1.onmessage = function () {
        if (Date.now() >= until) { channel.port1.close(); resolve(); return; }
        channel.port2.postMessage(0);
      };
      channel.port2.postMessage(0);
    });
  };
  // Visaly on this Mac, reached through the helper's loader
  var ask = function (path, body, seconds) {
    return new Promise(function (resolve) {
      var timer = setTimeout(function () { resolve(null); }, (seconds || 20) * 1000);
      try {
        chrome.runtime.sendMessage({op: 'call', path: path, body: body}, function (reply) {
          clearTimeout(timer);
          resolve(chrome.runtime.lastError || !reply || reply.status !== 200 ? null : reply.json);
        });
      } catch (error) { clearTimeout(timer); resolve(null); }
    });
  };
  // A question to the AI through Visaly: answered within a few seconds, or "still working",
  // and then asked again (the same questions: the same job, never a second one) every few
  // seconds, until it answers or `most` seconds have passed. No request is left waiting
  // minutes and given up on while the AI is still at work.
  // how far the helper got on this page, for Visaly's log (stage names and counts only)
  var trace = function (stage, more) {
    try { ask('/trace', {app: data.app || '', host: location.hostname, stage: stage, more: String(more == null ? '' : more)}, 5); } catch (e) { /* no log */ }
  };
  var askAI = async function (path, body, most) {
    var began = Date.now(), until = began + (most || 330) * 1000, reply = await ask(path, body, 30);
    while (reply && reply.pending && Date.now() < until) {
      slowAI(reply, Date.now() - began);
      await wait(2500);
      reply = await ask(path, body, 30);
    }
    if (trouble && trouble.slow && reply && !reply.pending) {  // it answered after all
      trouble = null;
      if (lastReport) { again(); }
    }
    return reply && reply.pending ? null : reply;
  };
  // The AI has not started on this form within 30 seconds, or runs 30 seconds past its usual
  // time: said on the card at once, with what else is using it and what to do
  var SLOW = (data.slow_after || 30) * 1000, slowSeen = false;
  var slowAI = function (reply, waited) {
    if (trouble || waited < SLOW) { return; }
    var doing = (reply.doing || []).filter(Boolean);
    var also = doing.length ? ' Visaly is also ' + doing[0] + '.' : '';
    if (!reply.started) {
      trouble = {slow: true, say: 'The AI has not started on your form after ' + Math.round(waited / 1000) + ' seconds.' + also,
                 do: [doing.length ? 'Stop the other work (Today) or press Fill with AI to put this form first.'
                        : 'Your AI writer may be stuck: restart Visaly, or check Settings, Writer.',
                      'Visaly keeps waiting meanwhile, and fills the form if the AI answers.']};
    } else if (waited > ((reply.expected || 60) * 1000 + SLOW)) {
      trouble = {slow: true, say: 'The AI is taking much longer than usual on your form.' + also,
                 do: ['Wait a little, or fill the boxes yourself.', 'If it never answers, restart Visaly.']};
    }
    if (!trouble) { return; }
    slowSeen = true;
    if (lastReport) { again(); } else { note(['Visaly is waiting for the AI\u2026'], 'warn'); }
  };
  var shown = function (el) {
    var box = el.getBoundingClientRect();
    return box.width > 0 && box.height > 0;
  };
  var words = function (el) { return String(el.innerText || el.value || '').replace(/\s+/g, ' ').trim(); };
  // a button that sends a form is never pressed by Visaly
  var NEVER = /submit|\bsend\b|absenden|senden|verzenden|envoyer|enviar|invia/i;
  var sends = function (el) {
    return NEVER.test(words(el)) || NEVER.test(String(el.getAttribute('aria-label') || '')) ||
      (el.type === 'submit' && el.form &&
      !!el.form.querySelector('input:not([type=hidden]):not([type=submit]), textarea, select'));
  };
  // Cookie banners, and only inside the banner itself: declined where the banner lets you.
  // A banner with no way to decline ("OK", "Accept") that stays over the page blocks the form
  // until it is answered: then, and only then, it is accepted.
  var DECLINE = ['reject all', 'reject', 'decline', 'decline all', 'deny', 'deny all', 'refuse all',
    'only necessary', 'necessary only', 'only essential', 'essential only',
    'use necessary cookies only', 'reject optional cookies', 'reject non-essential',
    'decline optional cookies', 'decline non-essential', 'reject all cookies', 'decline all cookies',
    'accept only essential cookies', 'accept only necessary cookies', 'accept essential cookies',
    'accept necessary cookies', 'allow necessary cookies only', 'allow essential cookies only',
    'only accept necessary cookies', 'only allow essential cookies', 'necessary cookies only',
    'essential cookies only', 'continue without accepting', 'refuse', 'refuse non-essential',
    'alle ablehnen', 'ablehnen', 'nur notwendige', 'nur notwendige cookies', 'nur essenzielle cookies',
    'nur erforderliche cookies', 'tout refuser', 'refuser', 'refuser tout', 'continuer sans accepter',
    'alles weigeren', 'weigeren', 'alleen noodzakelijke cookies', 'alleen noodzakelijk',
    'rifiuta', 'rifiuta tutti', 'rechazar', 'rechazar todo', 'rechazar todas', 'recusar', 'rejeitar',
    'vain v\u00e4ltt\u00e4m\u00e4tt\u00f6m\u00e4t', 'hylk\u00e4\u00e4 kaikki', 'hylk\u00e4\u00e4', 'endast n\u00f6dv\u00e4ndiga', 'avvisa alla', 'avvisa',
    'kun n\u00f8dvendige', 'kun n\u00f8dvendige cookies', 'afvis alle', 'afvis', 'avvis alle', 'avvis', 'bare n\u00f8dvendige'];
  var ACCEPT = ['accept', 'accept all', 'accept all cookies', 'accept cookies', 'allow all',
    'allow all cookies', 'allow cookies', 'i accept', 'agree', 'i agree', 'agree and close',
    'accept and close', 'accept & close', 'ok', 'okay', 'got it', 'i understand', 'understood',
    'alle akzeptieren', 'akzeptieren', 'zustimmen', 'alle zulassen', 'einverstanden',
    'tout accepter', 'accepter', "j'accepte", 'accepter et fermer', 'alles accepteren',
    'accepteren', 'akkoord', 'accetta', 'accetta tutti', 'accetto', 'aceptar', 'aceptar todo',
    'aceptar todas', 'aceitar', 'aceitar todos'];
  var BANNER = '[id*=cookie i], [class*=cookie i], [id*=consent i], [class*=consent i], ' +
    '[aria-label*=cookie i], [aria-label*=consent i], [id*=onetrust i], [id*=didomi i], ' +
    '[id*=usercentrics i], [id*=cookiebot i], [id*=truste i], [class*=cmp i], [id*=cmp i], ' +
    '[id*=gdpr i], [class*=gdpr i], [class*=privacy-banner i]';
  // the same wordings, and others like them, by pattern ("Reject non-essential cookies",
  // "Essential cookies only", "Continue without accepting", "Nur notwendige")
  var DECLINES = /^(reject|decline|deny|refuse|disagree)\b|\b(reject|decline|refuse|deny)\b.*\b(all|cookies|optional|non[ -]?essential|additional|tracking|marketing)\b|\b(only|just)\b.*\b(necessary|essential|required|functional)\b|\b(strictly )?(necessary|essential|required|functional)( cookies)? only$|continue without (accepting|agreeing|cookies|consent)|^(accept|allow|use) (only )?(the )?(strictly )?(necessary|essential|required|functional)( cookies)?( only)?$|ablehnen|\bnur (die )?(technisch )?(notwendige|essenzielle|erforderliche)|\brefuser\b|tout refuser|continuer sans accepter|weigeren|alleen (noodzakelijke?|functionele)|rifiuta|solo (necessari|essenziali)|rechazar|solo (necesarias|esenciales)|recusar|rejeitar|apenas (necessarios|essenciais)|hylkaa|vain valttamattomat|endast nodvandiga|avvisa|kun n[oø]dvendige|afvis|avvis|bare n[oø]dvendige/;
  // a banner's own way to its choices, where the decline often waits
  var MANAGE = /^(manage|customi[sz]e|personali[sz]e|adjust|change|more|show|view|set)?\s*(cookie |my |your )?(settings|preferences|options|choices|purposes|cookies)$|^(cookie )?(settings|preferences)$|^(manage|customi[sz]e)\b|einstellungen|anpassen|personnaliser|parametres|\bgerer\b|instellingen|aanpassen|personalizza|preferenze|configurar|personalizar|gestionar|ajustes|asetukset|installningar|indstillinger|innstillinger/;
  // once the banner's choices are open: keeping them as they are declines what is optional
  var KEEP = /^(save|confirm|accept|allow)( my| the)? (choices|selection|settings|preferences|current settings)$|^(save|confirm)( and (close|exit|continue))?$|auswahl (speichern|bestatigen)|einstellungen speichern|enregistrer|confirmer (mes|la) (choix|selection)|opslaan|keuze (opslaan|bevestigen)/;
  // up through a component's shadow root to the page around it
  var upOf = function (n) {
    var root = n.getRootNode && n.getRootNode();
    return n.parentElement || (root instanceof ShadowRoot ? root.host : null);
  };
  var closestDeep = function (el, selector) {
    for (var x = el; x; ) {
      var hit = x.closest && x.closest(selector);
      if (hit) { return hit; }
      var root = x.getRootNode && x.getRootNode();
      x = root instanceof ShadowRoot ? root.host : null;
    }
    return null;
  };
  var textOf = function (n) {
    return String(n.innerText || '') + (n.shadowRoot ? ' ' + String(n.shadowRoot.textContent || '') : '');
  };
  // in the banner: a cookie container, or within a few levels of text that talks of cookies
  // (accepting needs the word "cookie" itself: an "I agree" on a privacy step of the
  // application form is the candidate's to press)
  var inBanner = function (el, strict) {
    var about = strict ? /cookie/i : /cookie|consent|datenschutz|privacy|privacidad|confidentialit/i;
    var box = closestDeep(el, BANNER);
    if (box && (!strict || about.test(textOf(box) + box.id + box.className))) { return true; }
    for (var n = upOf(el), i = 0; n && i < 6; n = upOf(n), i += 1) {
      var text = textOf(n);
      if (text.length > 3000) { return false; }
      if (about.test(text)) { return true; }
    }
    return false;
  };
  // the page's buttons, and those inside open shadow roots (some banners draw there)
  var controls = function (root, out) {
    out = out || [];
    [].push.apply(out, [].slice.call(root.querySelectorAll('button, [role=button], a, input[type=button]')));
    [].slice.call(root.querySelectorAll('*')).forEach(function (node) {
      if (node.shadowRoot) { controls(node.shadowRoot, out); }
    });
    return out;
  };
  // Declined at once where the banner lets you. A banner that shows only an accept is
  // looked at once more a moment later (a decline may still be drawing) and opened at its
  // own "Manage preferences" once, for a decline behind it; only then is it accepted.
  var declined = 0, bannerWait = false, managed = false;
  var declineCookies = function (last) {
    if (declined >= 3 || (bannerWait && !last)) { return; }
    var said = function (el) { return fold(nameOf(el)).replace(/[.!]+$/, ''); };
    var buttons = controls(document).filter(function (el) {
      var t = said(el);
      return t && t.length <= 60 && shown(el) && !sends(el);
    });
    var no = buttons.filter(function (el) {
      var t = said(el);
      return (DECLINE.indexOf(t) >= 0 || DECLINES.test(t)) && inBanner(el, false);
    })[0] || (managed && buttons.filter(function (el) { return KEEP.test(said(el)) && inBanner(el, true); })[0]);
    if (no) { declined += 1; bannerWait = false; no.click(); return; }
    var yes = buttons.filter(function (el) { return ACCEPT.indexOf(said(el)) >= 0 && inBanner(el, true); })[0];
    if (!yes) { bannerWait = false; return; }
    var manage = !managed && buttons.filter(function (el) {
      return MANAGE.test(said(el)) && inBanner(el, true);
    })[0];
    if (manage) {
      managed = true;
      bannerWait = true;
      manage.click();
      setTimeout(function () { bannerWait = false; declineCookies(); }, 250);
      return;
    }
    if (!last) {  // a second look before accepting
      bannerWait = true;
      setTimeout(function () { declineCookies(true); }, 250);
      return;
    }
    bannerWait = false;
    declined += 1;
    yes.click();
  };
  // What kind of page this is, before anything is filled or called filled:
  //   'form'  an application form: something to upload, or at least two of name, email, phone
  //   'gate'  a sign-up or "your email first" step (JOIN): the candidate's to answer
  //   'other' a job search box, a newsletter or a posting's own small box: never filled as the form
  var ROLE = function (f) {
    var t = key([f.label, f.auto, f.code].join(' '));
    if (f.type === 'email' || /\b(e ?mail|email address|e mail adresse)\b/.test(t) || /\bemail\b/.test(f.auto || '')) { return 'email'; }
    if (f.type === 'tel' || /\b(phone|mobile|telefon|telephone|tel)\b/.test(t)) { return 'phone'; }
    if (/\b(first|last|full|given|family|sur|vor|nach)? ?name\b|\bnom\b|\bprenom\b|\bnaam\b/.test(t) && !/\b(company|user)\b/.test(t)) { return 'name'; }
    if (/\b(search|keyword|keywords|suche|suchbegriff|zoek|zoeken|recherche|rechercher|buscar|cerca|job title or|what where)\b/.test(t)) { return 'search'; }
    return 'other';
  };
  var pageKind = function (fields) {
    var visibleTyped = fields.filter(function (f) {
      return ['text', 'email', 'tel', 'textarea', 'url', 'number'].indexOf(f.type) >= 0;
    });
    var roles = visibleTyped.map(ROLE);
    var has = function (r) { return roles.indexOf(r) >= 0; };
    var file = fields.some(function (f) { return f.type === 'file'; });
    var personal = ['name', 'email', 'phone'].filter(has).length;
    if (file || personal >= 2 || (visibleTyped.length >= 3 && !has('search'))) { return 'form'; }
    if (has('email') && visibleTyped.length <= 2 && !has('search')) {
      // an email box with a "continue" or "sign up" button is a step towards an account; one
      // with "subscribe" (job alerts, a newsletter) is not the application at all
      var mail = visibleTyped[roles.indexOf('email')];
      var el = mail && byIdEarly(mail.id), box = el;
      for (var i = 0; box && box.parentElement && box.parentElement !== document.documentElement && i < 5; i += 1) {
        box = box.parentElement;
      }
      var said = box ? String(box.innerText || '').toLowerCase() : '';
      if (/subscribe|newsletter|job alert|abonn|benachrichtig|alert/.test(said)) { return 'other'; }
      if (/continue|weiter|next|sign up|sign in|log in|register|create|verify|suivant|continuer|doorgaan|volgende|apply|bewerben|postuler/.test(said)) { return 'gate'; }
    }
    return 'other';
  };
  var byIdEarly = function (id) { return deepOne('[data-rc="' + id + '"]'); };
  // A robot check (a slider, "verify you are human", a blocked request): Visaly never gets
  // past one; the candidate does, and Visaly waits. A data-consent step before the form
  // (Jobvite): consent is the candidate's to give.
  var ROBOT = /verification required|verify (that )?you are (a )?human|are you a robot|i'?m not a robot|checking your browser|just a moment|press (and|&) hold|slide (right|to) |bot detection|captcha/i;
  // A site that refuses this browser outright ("Access is temporarily restricted", SmartRecruiters):
  // nothing for the candidate to complete here, and Visaly never tries to get past it
  // a site's firewall turning the browser away (Cloudflare, Imperva, CV-Library: "You triggered a
  // security action"): stopped at once, never got past
  var BLOCKED = /access (is )?(temporarily )?(restricted|denied|blocked)|you have been blocked|request (was )?blocked|(triggered|tripped) a security (action|rule|solution|check)|security service to protect itself|your ip( address)? (has been |was )?blocked|\bblocked by (the )?(website|site|firewall|security)/i;
  var blockedPage = function () {
    var text = document.title + ' ' + String((document.body && document.body.innerText) || '').slice(0, 2000);
    return BLOCKED.test(text) && !robotCheck() && document.querySelectorAll('input:not([type=hidden]), textarea').length <= 2;
  };
  // the job is no longer open: its page says so and shows no form
  var CLOSED = /(job|position|vacancy|role|posting|advert|opportunity|requisition)( advert| posting)? (you are looking for |you('| a)re looking for )?(has |is |was )?(now )?(expired|closed|been filled|been removed|no longer (available|active|open|accepting|exists?))|no longer (accepting|taking) applications|applications? (are |is )?(now )?closed|(this|the) (job|vacancy|position|advert) (is )?(not|no longer) (available|found)|job not found|vacancy not found|this job has ended|(the )?closing date (for (this|the) (job|vacancy|post|position|role) )?has (now )?passed|(this|the) (job|vacancy|post|position|role) (has )?closed (on|at) /i;
  // A closed posting that sends you on to the employer's list of every opening instead of
  // saying so (Greenhouse: the board with ?error=true): the address says it went wrong, or
  // the posting's number is gone from it, and the page is a list of jobs
  var LISTING = /\b(current|open|all) (openings|positions|vacancies|roles|jobs|opportunities)\b|\b\d+ (jobs|open positions|openings|vacancies|roles)\b|search (all )?(jobs|vacancies|openings)|create a job alert/i;
  var sentToList = function (text) {
    var flagged = /[?&](error|expired|closed|not_?found|job_?not_?found)=/i.test(location.search) ||
      /\/(expired|closed|not-?found|job-?not-?found)\b/i.test(location.pathname);
    var lost = false;
    try {
      var was = new URL(String(data.url || ''), location.href), id = (was.pathname.match(/\d{4,}/) || [''])[0];
      lost = !!id && was.host === location.host && location.href.indexOf(id) < 0;
    } catch (error) { /* no posting address to compare */ }
    return (flagged || lost) && LISTING.test(text);
  };
  var closedJob = function () {
    var text = document.title + ' ' + String((document.body && document.body.innerText) || '').slice(0, 3000);
    return (CLOSED.test(text) || sentToList(text)) && !robotCheck() &&
      document.querySelectorAll('input[type=file], textarea, input[type=email], input[type=tel]').length === 0;
  };
  var robotCheck = function () {
    var text = document.title + ' ' + String((document.body && document.body.innerText) || '').slice(0, 1500);
    var frame = [].slice.call(document.querySelectorAll('iframe[src]')).some(function (f) {
      var box = f.getBoundingClientRect();
      return /captcha-delivery|datadome|hcaptcha|challenges\.cloudflare|recaptcha\/api2\/bframe|geo\.captcha/i.test(f.src) &&
        box.width > 200 && box.height > 150;
    });
    return frame || (ROBOT.test(text) && document.querySelectorAll('input:not([type=hidden]), textarea').length <= 2);
  };
  var CONSENT = /data consent|consent to (the )?(processing|collection|use)|privacy consent|einwilligung|datenschutzerkl\u00e4rung zustimmen|consentement|toestemming/i;
  var consentStep = function (fields) {
    var typedNow = fields.filter(function (f) { return ['text', 'email', 'tel', 'textarea'].indexOf(f.type) >= 0; });
    return typedNow.length <= 1 && fields.length <= 4 && CONSENT.test(String((document.body && document.body.innerText) || '').slice(0, 3000));
  };
  var typed = function (fields) {
    return fields.some(function (f) {
      return ['text', 'email', 'tel', 'textarea', 'url'].indexOf(f.type) >= 0;
    });
  };
  // The employer's page may still be drawing, so look until the form is there and has
  // stopped growing. On a posting whose form opens after its own "Apply now", press that
  // (it only opens the form, nothing is sent). It is never pressed once a form is showing.
  var plainName = function (s) {
    return String(s || '').toLowerCase().replace(/[\u2018\u2019]/g, "'").replace(/\s+/g, ' ').replace(/^[^\p{L}\p{N}]+|[^\p{L}\p{N}]+$/gu, '').trim();
  };
  // the posting's own buttons, then those of the platform this page belongs to (a job board's
  // posting leads to the employer's system, which names its button differently)
  var here = location.hostname.toLowerCase();
  var names = [].concat.apply((data.start || []).slice(), (data.starts_by_site || []).filter(function (p) {
    return (p.hosts || []).some(function (h) { return here === h || here.slice(-h.length - 1) === '.' + h; });
  }).map(function (p) { return p.start || []; })).map(plainName);
  // Where a page offers to read the CV for you or to fill the form yourself, Visaly takes the
  // form: it fills it from the candidate's own answers. The CV is attached on the form.
  var MANUAL = /^(apply manually|apply manual|manual(ly)? apply|fill (in|out) (the )?(application|form)( manually| yourself)?|enter (your )?(details|information) manually|fill (in|out) manually|continue manually|apply without (a )?(resume|cv)|continue without (a )?(resume|cv)|skip( resume| cv)?( upload)?|manuell bewerben|manuell ausfüllen|ohne lebenslauf (fortfahren|bewerben)|postuler manuellement|remplir (le formulaire )?manuellement|handmatig (solliciteren|invullen)|candidatura manuale|compila manualmente|aplicar manualmente|candidatar-se manualmente)$/i;
  var SHORTCUT = /autofill|auto-fill|parse|import (from|your)|upload (your )?(resume|cv) to|with linkedin|with indeed|with xing|with seek|use my last application/i;
  // A control's name as a screen reader says it: what aria-labelledby or aria-label name,
  // else its words on screen, its value, its title
  var nameOf = function (el) {
    var by = String(el.getAttribute('aria-labelledby') || '').split(/\s+/).filter(Boolean).map(function (id) {
      var root = el.getRootNode && el.getRootNode().getElementById ? el.getRootNode() : document;
      var n = root.getElementById(id) || document.getElementById(id);
      return n ? String(n.innerText || n.textContent || '') : '';
    }).join(' ');
    return [by, el.getAttribute('aria-label'), el.innerText, el.tagName === 'INPUT' ? el.value : '',
      el.getAttribute('title')].map(function (t) { return String(t || '').replace(/\s+/g, ' ').trim(); })
      .filter(Boolean)[0] || '';
  };
  // every name a control goes by: its accessible name and its words on screen
  var namesOf = function (el) {
    return [nameOf(el), String(el.innerText || '').replace(/\s+/g, ' ').trim(), el.getAttribute('title') || '']
      .map(plainName).filter(function (t, i, all) { return t && all.indexOf(t) === i; });
  };
  // the other words a posting's own button is written in ("Apply for the Data Analyst role",
  // "Start application", and the languages of the boards in form-types.yaml)
  var fold = function (s) { return plainName(s).normalize('NFKD').replace(/[̀-ͯ]/g, ''); };
  var STARTS = /^(apply|apply (now|today|online|here)|apply for (this|the) (job|role|position|vacancy|opening)( online)?|apply for (the )?[^,;:]{2,80} (role|job|position|vacancy)|apply to (this|the) (job|role|position)|apply (for|to) position|(start|begin|continue)( your| an| the| my)? application|apply on (the )?(company|employer'?s?) (website|site)|i'?m interested|(jetzt |online )*bewerben|jetzt online bewerben|bewerbung (starten|beginnen)|auf diese stelle bewerben|bewerbungsformular ausfullen|ich bin interessiert|postuler( maintenant| en ligne)?|je postule|je suis interesse|solliciteer( nu)?|solliciteren|ik ben geinteresseerd|candidati( ora)?|candidatarsi|inscribete|aplicar( ahora)?|postularme|candidatar-me|hae (nyt|paikkaa)|ansok( nu)?|ans[oø]g|s[oø]k (na|n[aå]|her)|sok tjansten)$/;
  // a known ATS's own address: the link goes to the application itself
  var ATS = /(greenhouse\.io|lever\.co|ashbyhq\.com|workable\.com|smartrecruiters\.com|recruitee\.com|teamtailor\.com|personio\.(de|com)|bamboohr\.com|jobvite\.com|breezy\.hr|myworkdayjobs\.com|workday\.com|icims\.com)\b/i;
  var AWAY = /log-?in|sign-?in|sign-?up|register|share|save|bookmark|refer|alert|subscribe|mailto:|linkedin\.com|facebook\.com|twitter\.com|x\.com\/intent/i;
  // a list of other jobs beside the posting ("Similar jobs", "Recommended for you"): its
  // Apply buttons are for another job, never this one
  var SIMILAR = /similar|related|recommend|more[ _-]?jobs|other[ _-]?(jobs|roles|openings)|you (may|might) (also )?like|people also/i;
  var elsewhere = function (el) {
    for (var n = el.parentElement, i = 0; n && n !== document.body && i < 12; n = n.parentElement, i += 1) {
      var said = (n.id || '') + ' ' + (typeof n.className === 'string' ? n.className : '') + ' ' +
        (n.getAttribute('aria-label') || '');
      if (SIMILAR.test(said)) { return true; }
      var heads = [].slice.call(n.children).filter(function (c) { return /^H[1-4]$/.test(c.tagName); });
      if (heads.some(function (h) {
        return SIMILAR.test(words(h)) && (h.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING);
      })) { return true; }
    }
    return false;
  };
  var pressedEls = [];  // openers already pressed: the next-best is tried before one again
  var opener = function () {
    var visible = controls(document).filter(function (el) {
      if (el.tagName === 'A' && !el.getAttribute('href') && el.getAttribute('role') !== 'button') { return false; }
      var box = el.getBoundingClientRect();
      return box.width > 0 && box.height > 0 && !sends(el) && !namesOf(el).some(function (t) { return SHORTCUT.test(t); });
    });
    var inDialog = function (el) { return !!el.closest('[role=dialog], dialog, [aria-modal=true]'); };
    var manual = visible.filter(function (el) { return namesOf(el).some(function (t) { return MANUAL.test(t); }); });
    if (manual.length) {
      return manual.filter(inDialog)[0] || manual[0];
    }
    var scored = [];
    visible.forEach(function (el) {
      var all = namesOf(el);
      var known = all.some(function (t) { return names.indexOf(t) >= 0; }) ||
        (guidedLabel && (words(el) === guidedLabel || nameOf(el) === guidedLabel));
      var variant = !known && all.some(function (t) { return STARTS.test(fold(t)); });
      if (!known && !variant) { return; }
      var score = known ? 100 : 60, href = el.tagName === 'A' ? String(el.href || '') : '';
      if (/\/apply\b|[?&]apply\b/i.test(href)) { score += 15; }
      if (ATS.test(href)) { score += 15; }
      if (AWAY.test(href)) { score -= 80; }
      if (inDialog(el)) { score += 30; }
      if (el.closest('main, article, [role=main]')) { score += 10; }
      if (el.closest('footer, nav, aside, [role=navigation], [role=contentinfo], [role=complementary]')) { score -= 60; }
      if (elsewhere(el)) { score -= 300; }
      if (score > 0) { scored.push({el: el, score: score, again: pressedEls.indexOf(el) >= 0 || tried.indexOf(nameOf(el).slice(0, 120)) >= 0}); }
    });
    // the best one not pressed yet; when every one was, the best again (the page was not ready)
    scored.sort(function (x, y) { return (x.again - y.again) || (y.score - x.score); });
    return scored.length ? scored[0].el : null;
  };
  // job boards whose form an employer's site shows in a frame
  var BOARDS = /^https:\/\/([a-z0-9-]+\.)*(greenhouse\.io|lever\.co|ashbyhq\.com|workable\.com|smartrecruiters\.com|recruitee\.com|teamtailor\.com|personio\.(de|com)|bamboohr\.com|jobvite\.com|breezy\.hr|pinpointhq\.com|myworkdayjobs\.com|icims\.com)\//i;
  var embedded = function () {
    var frame = [].slice.call(document.querySelectorAll('iframe[src]')).filter(function (el) {
      var box = el.getBoundingClientRect();
      return BOARDS.test(el.src) && box.width > 200 && box.height >= 100;  // 150: before it grows
    })[0];
    return frame ? frame.src : '';
  };
  globalThis.visalyFilled = true;
  var started = Date.now(), seen = false, presses = 0;
  // when no known name opens the form, the AI picks one of the page's own buttons (never one
  // that sends, signs in or applies elsewhere: Visaly refuses those whatever it says)
  var guidedLabel = '', guideAsks = 0, guiding = false, tried = [], lastPress = null, openedWith = null;
  var pressable = function () {
    return controls(document).filter(function (el) {
      if (el.tagName === 'A' && !el.getAttribute('href') && el.getAttribute('role') !== 'button') { return false; }
      var box = el.getBoundingClientRect(), t = nameOf(el);
      return box.width > 0 && box.height > 0 && t && t.length <= 120 && !sends(el) && !SHORTCUT.test(t) &&
        !inBanner(el, false);
    });
  };
  var patience = (data.patience || 130) * 1000;  // how long to wait for the form
  var findForm = function () { return new Promise(function (resolve) {
    var tries = 0, last = -1, pressedAt = -15, asked = false;
    var look = function () {
      if (document.visibilityState === 'hidden' && Date.now() - started < patience) {
        setTimeout(look, 1000);  // a page nobody can see draws slowly or not at all: wait
        return;
      }
      seen = seen || document.visibilityState !== 'hidden';
      tries += 1;
      declineCookies();
      var now = inspect();
      if (now.some(function (f) { return f.type === 'password'; })) { resolve('signin'); return; }
      var kind = typed(now) ? pageKind(now) : '';
      if (kind === 'gate' && tries >= 4) { resolve('gate'); return; }
      if (kind !== 'form' && tries >= 3 && robotCheck()) { resolve('robot'); return; }
      if (kind !== 'form' && tries >= 3 && blockedPage()) { resolve('blocked'); return; }
      // (a list of every opening has a search box, which is no application form)
      if (tries >= 3 && (kind !== 'form' || sentToList(document.title + ' ' +
          String((document.body && document.body.innerText) || '').slice(0, 3000))) && closedJob()) { resolve('closed'); return; }
      if (kind !== 'form' && tries >= 6 && now.length && consentStep(now)) { resolve('consent'); return; }
      if (kind === 'form') {
        // a banner that can only be accepted is answered first: it would cover the form
        if (now.length === last && !bannerWait) { openedWith = lastPress; resolve(now); return; }
        last = now.length;
      } else if (!kind && embedded()) {
        // the form sits in a frame from the employer's job board (Greenhouse on Databricks'
        // own site): open it as the page itself, where Visaly can fill it
        note(['Opening the application form\u2026'], 'ok');
        location.assign(embedded());
        return;
      } else {
        last = -1;
        var button = presses < (guidedLabel ? 5 : 3) && tries - pressedAt > (presses ? 5 : 14) && opener();
        if (!button && !guiding && guideAsks < 2 && data.app && tries >= 12 && tries - pressedAt > 8) {
          var offer = pressable().map(nameOf).filter(function (t, i, all) {
            return all.indexOf(t) === i && tried.indexOf(t) < 0;
          }).slice(0, 80);
          if (offer.length) {
            guiding = true;
            guideAsks += 1;
            note(['Asking the AI which button opens the application form\u2026'], 'ok');
            askAI('/guide/' + data.app, {controls: offer, title: document.title, site: location.hostname}, 200)
              .then(function (reply) {
                guiding = false;
                if (reply && reply.label) { guidedLabel = reply.label; pressedAt = -15; }
              });
          }
        }
        if (button) {
          presses += 1;
          pressedAt = tries;
          lastPress = {label: nameOf(button).slice(0, 120), ai: !!guidedLabel && nameOf(button) === guidedLabel};
          if (tried.indexOf(lastPress.label) < 0) { tried.push(lastPress.label); }
          if (pressedEls.indexOf(button) < 0) { pressedEls.push(button); }
          note(['Opening the application form\u2026'], 'ok');
          if (button.tagName === 'A' && button.target === '_blank' && /^https?:/.test(button.href)) {
            location.assign(button.href);  // a browser blocks a new tab nobody clicked for
            return;
          }
          button.click();
        } else if (!presses && !guiding && tries >= 10 && now.some(function (f) {
          // a form that takes only a file: its upload area is on screen (a hidden one is a
          // form that has not opened yet)
          var input = f.type === 'file' && byIdEarly(f.id);
          var area = input && (input.labels && input.labels[0] || input.parentElement);
          return area && area.getBoundingClientRect().width > 0 && area.getBoundingClientRect().height > 0;
        })) {
          resolve(now);
          return;
        }
      }
      if (Date.now() - started > patience && !guiding) { resolve(null); return; }
      if (tries > 60 && !asked) {  // it did not open by itself: the candidate may open it
        asked = true;
        note(['Visaly could not open the application form by itself.',
          'Open it yourself (press the Apply button on this page) and Visaly fills it in.'], 'warn');
      }
      setTimeout(look, tries > 60 ? 1000 : 600);
    };
    look();
  }); };
  var fields = await findForm();
  // A sign-in first (Workday), or a step that asks for an email to make an account (JOIN): the
  // candidate answers it themselves; Visaly waits on the page and then fills the form, also
  // when the site moves to it without loading the page again.
  var signins = 0;
  var STOPS = {signin: 1, gate: 1, robot: 1, consent: 1};
  var gated = function () {
    var now = inspect();
    if (fields === 'robot') { return robotCheck(); }
    if (fields === 'consent') { return !(typed(now) && pageKind(now) === 'form') && consentStep(now); }
    return now.some(function (f) { return f.type === 'password'; }) || (typed(now) && pageKind(now) === 'gate');
  };
  var SAY = {
    gate: ['This site asks for your email first, to make you an account.',
      'Enter it and continue yourself: Visaly fills in the form once it opens.'],
    robot: ['This site shows a robot check.', 'Complete it yourself: Visaly fills in the form once it opens.'],
    consent: ['This site asks for your consent before the form.',
      'Give it yourself if you agree: Visaly fills in the form once it opens.'],
    signin: ['Sign in with your own account.', 'Visaly fills in the form by itself once you have.']
  };
  while (STOPS[fields] && signins < 3) {
    signins += 1;
    note(SAY[fields], 'warn');
    await ask('/done', {app: data.app, result: {ok: false, signin: true, gate: fields === 'signin' ? false : fields, host: location.hostname}});
    var until = Date.now() + (data.signin_wait || 30 * 60) * 1000;  // seconds; tests set it short
    while (Date.now() < until && gated()) {
      await wait(1500);
    }
    if (Date.now() >= until) { return {ok: false, signin: true, again: true, gate: fields === 'signin' ? false : fields}; }
    note([fields === 'signin' ? 'Signed in. Visaly is filling in the form\u2026' : 'Visaly is filling in the form\u2026'], 'ok');
    started = Date.now();
    presses = 0;
    fields = await findForm();
  }
  if (STOPS[fields]) { return {ok: false, signin: true, again: true, gate: fields === 'signin' ? false : fields}; }
  if (fields === 'blocked') {
    globalThis.visalyFilled = false;
    note(['This site has refused Visaly\u2019s browser.',
      'Open the job in your own browser and apply there yourself. Visaly does not try to get past a block.'], 'warn');
    return {ok: false, blocked: true, host: location.hostname,
      why: 'The employer\u2019s job site (' + location.hostname + ') refused Visaly\u2019s browser as automated. ' +
        'Open the job in your own browser and apply there yourself: Visaly does not try to get past a block.'};
  }
  if (fields === 'closed') {
    globalThis.visalyFilled = false;
    note(['This job has closed.', 'Visaly has declined it for you (job expired or closed), so it will not try it again.'], 'warn');
    return {ok: false, closed: true, host: location.hostname,
      why: 'This job has closed: the employer\u2019s page says it is no longer open. Visaly declined it ' +
        '(job expired or closed), so it will not be tried again.'};
  }
  if (!fields) {
    globalThis.visalyFilled = false;
    note(['Visaly could not find the application form on this page.',
      'Open the form yourself, then press "Open the filled form" on the Application desk again.'], 'warn');
    return {ok: false, pressed: presses > 0, hidden: !seen,
      why: seen ? 'The application form did not open on the employer\'s page.'
        : 'The browser window with the form was never in front, so the page did not finish drawing.'};
  }

  var answers = {};
  var learn = function (given) {
    Object.keys(given || {}).forEach(function (label) {
      var value = String(given[label] == null ? '' : given[label]).trim();
      if (value) { answers[key(label)] = value; }
    });
  };
  learn(data.answers);
  var wrong = {};  // Visaly's own earlier wrong answers: cleared where the page still has them
  Object.keys(data.withdrawn || {}).forEach(function (label) { wrong[key(label)] = key(data.withdrawn[label]); });
  var files = {};
  (data.files || []).forEach(function (file) { files[file.kind] = file; });
  var byId = function (id) { return deepOne('[data-rc="' + id + '"]'); };
  var changed = function (el) {
    el.dispatchEvent(new Event('input', {bubbles: true}));
    el.dispatchEvent(new Event('change', {bubbles: true}));
  };
  // a box took what was written when it reads the same letters and digits (a mask may add
  // spaces, brackets or dashes: "+44 (7700) 900-123")
  var holds = function (el, value) {
    var fold = function (s) { return String(s).toLowerCase().replace(/[^0-9a-z\u00c0-\u024f]/g, ''); };
    return fold(el.value) === fold(value);
  };
  // boxes the browser edits as text: typed through its own editing (as a person's keys are),
  // so a page that builds its value from what is typed (masks, React, Vue) takes it
  var TYPED = /^(text|email|tel|url|search|number|textarea)$/;
  var insert = function (el, value) {
    if (!TYPED.test(el.tagName === 'TEXTAREA' ? 'textarea' : el.type) || value === '') { return false; }
    try {
      el.select();
      return document.execCommand('insertText', false, value) && holds(el, value);
    } catch (error) { return false; }
  };
  var put = function (el, value) {
    var proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype
      : el.tagName === 'SELECT' ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
    el.focus();
    if (insert(el, String(value))) {
      el.dispatchEvent(new Event('change', {bubbles: true}));
    } else {  // set as the page's own framework would see a change (React reads the setter)
      Object.getOwnPropertyDescriptor(proto, 'value').set.call(el, value);
      changed(el);
    }
    el.blur();
  };
  // a box with a length limit gets whole paragraphs (or sentences) that fit, never a cut word
  // the first figure in an answer, as a plain number ("£42,000 to £48,000" -> "42000")
  var oneNumber = function (text) {
    var m = String(text).match(/\d{1,3}(?:[,\s]\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?/);
    if (!m) { return ''; }
    var n = m[0].replace(/[,\s]/g, '');
    var k = String(text).slice(m.index + m[0].length).match(/^\s*k\b/i);  // "42k"
    return k ? String(Math.round(parseFloat(n) * 1000)) : n;
  };
  var fit = function (el, value) {
    var most = el.maxLength > 0 ? el.maxLength : 0;
    value = String(value);
    if (!most || value.length <= most) { return value; }
    var cut = value.slice(0, most);
    var end = Math.max(cut.lastIndexOf('\n\n'), cut.lastIndexOf('. ') + 1);
    return (end > most / 3 ? cut.slice(0, end) : cut).trim();
  };
  // an upload that takes only pictures is for a photo, never for the CV
  // the words around an upload whose own label says only "Attach" (Greenhouse: "Resume/CV")
  // a list you type into (react-select on Greenhouse) opens only on a whole press on its box:
  // a key or a press on the frame around it is ignored
  var openTyping = function (el) {
    el.focus();
    el.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true}));
    el.dispatchEvent(new MouseEvent('mousedown', {bubbles: true, cancelable: true, button: 0}));
    el.dispatchEvent(new MouseEvent('mouseup', {bubbles: true, cancelable: true, button: 0}));
    el.click();
    if (el.getAttribute('aria-expanded') !== 'true') {
      el.dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowDown', keyCode: 40, bubbles: true}));
    }
  };
  var typeInto = function (el, text) {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(el, text);
    el.dispatchEvent(new Event('input', {bubbles: true}));
  };
  // the choices of the list this box opens, not those of another list left open on the page
  var optionsOf = function (el) {
    var id = el && (el.getAttribute('aria-controls') || el.getAttribute('aria-owns'));
    var root = el && el.getRootNode && el.getRootNode().getElementById ? el.getRootNode() : document;
    var box = id && (root.getElementById(id) || byIdDeep(id));
    var inside = outer(deepAll(box
      ? '[role=option], [role=menuitemradio], [role=menuitemcheckbox], [role=menuitem]' : '[role=option]', box || root)).filter(shown);
    return inside.length || box ? inside
      : [].slice.call(document.querySelectorAll('[role=option]')).filter(shown);
  };
  // a list that fills from the employer's server as you type (Greenhouse's schools): wait
  // until its choices stop changing (and, after a search, differ from those shown before it,
  // or a second has passed: the old ones stay up while the search is on its way), or until
  // the choice wanted is there (`ready`)
  var settled = async function (el, most, before, ready) {
    var last = null, same = 0, from = Date.now(), until = from + most;
    while (Date.now() < until) {
      await wait(150);
      var items = optionsOf(el), now = items.map(words).join('|');
      var fresh = before === undefined || now !== before || Date.now() - from > 1000;
      if (ready && now && fresh && !/^loading/i.test(now) && ready(items)) { return items; }
      if (now && fresh && !/^loading/i.test(now) && now === last) { same += 1; if (same >= 2) { break; } } else { same = 0; }
      last = now;
    }
    return optionsOf(el);
  };
  // what a list you type into shows as chosen (react-select keeps it beside the box)
  var shownValue = function (el) {
    if (el && el.tagName === 'BUTTON') {  // a menu button keeps its prompt beside the choice (Teamtailor)
      return words(el).replace(/^(select (an|one or more) options?|choose (an )?options?|please (select|choose)|select\.{0,3})\s*/i, '');
    }
    if (!el || el.tagName !== 'INPUT') { return el ? words(el) : ''; }
    var holder = el.closest('[class*=control], [class*=container]');
    var v = holder && holder.parentElement &&
      holder.parentElement.querySelector('[class*=single-value], [class*=singleValue]');
    return v ? words(v) : '';
  };
  // Education lists that offer "Other" for a school or subject they do not know; their
  // search works on the distinctive words ("Education", not "University of Education").
  var EDU_OTHER = /\b(school|university|institution|college|discipline|field of study|major)\b/;
  var searchesFor = function (label, want) {
    var out = [want];
    if (EDU_OTHER.test(key(label))) {
      var core = key(want).split(' ').filter(function (w) {
        return ['university', 'college', 'institute', 'of', 'the', 'and', 'for', 'school'].indexOf(w) < 0;
      }).join(' ');
      if (core && core !== key(want)) { out.push(core); }
    }
    out.push('');  // every choice
    return out.filter(function (s, i) { return out.indexOf(s) === i; });
  };
  // The choice that answers a question without asking the AI (forms.py option_match keeps the
  // same rules and lists: change both together). In order: the same words; a synonym (Yes and
  // "Yes, I do", UK and United Kingdom, the ways of preferring not to say); a choice that
  // begins with the answer ("Yes" -> "Yes, I will require sponsorship") or that the answer
  // begins with; most words in common. A one-word answer other than yes or no is never found
  // inside a longer choice ("Male" never becomes "Female"), a choice that says the opposite
  // is never taken, and a tie is left to the AI. Returns the index in `options`, or -1.
  var SAME = [
    ['yes', 'y', 'yes i do', 'yes i am', 'yes i will', 'yes i have', 'yes i can', 'i do', 'i am', 'true'],
    ['no', 'n', 'no i do not', 'no i don t', 'no i am not', 'no i will not', 'no i won t', 'no i have not',
      'no i cannot', 'i do not', 'i don t', 'i am not', 'false'],
    ['uk', 'u k', 'united kingdom', 'great britain', 'gb'],
    ['us', 'u s', 'usa', 'u s a', 'united states', 'united states of america'],
    ['uae', 'u a e', 'united arab emirates'],
    ['prefer not to say', 'prefer not to answer', 'i prefer not to say', 'i prefer not to answer',
      'decline to self identify', 'i decline to self identify', 'i don t wish to answer',
      'i do not wish to answer', 'rather not say', 'i d rather not say', 'i would rather not say',
      'prefer not to disclose', 'decline to answer', 'i choose not to disclose']
  ];
  var PLACEHOLDER = /^(please )?(select|choose|pick)\b|^no answer$|^none selected$|^bitte (wahlen|auswahlen)$|^selectionnez|^choisissez|^selecciona|^seleziona|^kies\b/;
  var NEGATION = ['not', 'no', 'never', 'don', 'doesn', 'didn', 'won', 'wont', 'cannot', 'isn', 'aren',
    'haven', 'without', 'nicht', 'kein', 'keine', 'pas'];
  var LITTLE = ['the', 'a', 'an', 'of', 'and', 'or', 'to', 'in', 'i', 'my', 'for', 'with', 'is', 'am', 'are', 'be', 's'];
  var placeholder = function (text) {
    var raw = String(text || '').trim();
    return !key(raw) || /^(--|—)/.test(raw) || PLACEHOLDER.test(key(raw));
  };
  var sameGroup = function (k) { return SAME.filter(function (g) { return g.indexOf(k) >= 0; })[0] || null; };
  var polarity = function (k) {
    var g = sameGroup(k);
    if (g === SAME[0] || g === SAME[1]) { return g[0]; }
    var first = k.split(' ')[0];
    return first === 'yes' || first === 'y' ? 'yes' : first === 'no' || first === 'n' ? 'no' : '';
  };
  var negated = function (k) {
    return k.split(' ').some(function (t) { return NEGATION.indexOf(t) >= 0; }) || (' ' + k).indexOf(' can t') >= 0;
  };
  var agree = function (a, o) {
    var pa = polarity(a), po = polarity(o);
    return (!pa || !po || pa === po) && negated(a) === negated(o);
  };
  var bestOption = function (options, answer) {
    var want = key(answer);
    if (!want) { return -1; }
    var choices = (options || []).map(function (o, i) { return {i: i, k: key(o), skip: placeholder(o)}; })
      .filter(function (c) { return !c.skip; });
    var one = function (hits) {
      hits = hits.filter(function (h, n) { return hits.indexOf(h) === n; });
      return hits.length === 1 ? hits[0] : -1;
    };
    var exact = choices.filter(function (c) { return c.k === want; })[0];
    if (exact) { return exact.i; }
    var group = sameGroup(want);
    var same = group && choices.filter(function (c) { return group.indexOf(c.k) >= 0; })[0];
    if (same) { return same.i; }
    var variants = [want].concat(group && group !== SAME[0] && group !== SAME[1]
      ? group.filter(function (v) { return v !== want; }) : []);
    var starts = [];
    choices.forEach(function (c) {
      variants.forEach(function (v) { if (c.k.indexOf(v + ' ') === 0 && agree(want, c.k)) { starts.push(c.i); } });
    });
    if (starts.length) { return one(starts); }
    var within = choices.filter(function (c) {
      return c.k.split(' ').length <= 3 && want.indexOf(c.k + ' ') === 0 && agree(want, c.k);
    }).map(function (c) { return c.i; });
    if (within.length) { return one(within); }
    if (want.split(' ').length < 2) { return -1; }
    var content = function (k) {
      return k.split(' ').filter(function (t, n, all) { return LITTLE.indexOf(t) < 0 && all.indexOf(t) === n; });
    };
    var mine = content(want);
    if (!mine.length) { return -1; }
    var scored = [];
    choices.forEach(function (c) {
      var theirs = content(c.k);
      var common = mine.filter(function (t) { return theirs.indexOf(t) >= 0; }).length;
      if (!common || !agree(want, c.k)) { return; }
      var score = common / (mine.length + theirs.length - common);
      if (common === mine.length || score >= 0.6) { scored.push({i: c.i, score: score}); }
    });
    if (!scored.length) { return -1; }
    scored.sort(function (a, b) { return b.score - a.score; });
    return scored.length > 1 && scored[0].score === scored[1].score ? -1 : scored[0].i;
  };
  // which choice answers this question: the same words, a choice the answer starts with, the
  // same degree level, or (a short choice) the first words of a sentence answer
  var fitsFor = function (label, want) {
    var w = key(want), degree = /\bdegree\b/.test(key(label)), edu = EDU_OTHER.test(key(label));
    var fits = function (choice) {
      var k = key(choice);
      if (!k || !w) { return false; }
      if (k === w || (k.indexOf(w + ' ') === 0 && agree(w, k))) { return true; }
      if (bestOption([choice], want) === 0) { return true; }
      if (degree && degreeFits(choice, want)) { return true; }
      if (edu && w.length > 5 && k.indexOf(w) >= 0) { return true; }
      return want.length > 12 && k.split(' ').length <= 3 && (w + ' ').indexOf(k + ' ') === 0 && agree(w, k);
    };
    fits.want = want;  // choose() takes the best of the choices shown (bestOption) first
    return fits;
  };
  // Picks a choice in a list you type into or press open: each search in turn, the choice
  // that fits, and "Other" (when the list offers it and other is set) once nothing fits.
  // the choices a list or a type-and-pick box showed: offered to the AI when none fitted
  var seenIn = function (el, items) {
    var had = el.__visalySeen || [];
    items.forEach(function (o) { var t = words(o).slice(0, 200); if (t && had.indexOf(t) < 0) { had.push(t); } });
    el.__visalySeen = had.slice(0, 80);
  };
  var choose = async function (el, searches, fits, other) {
    var typing = el.tagName === 'INPUT';
    var tries = typing ? searches.concat(other ? ['Other'] : []) : [''];
    var offered = false;  // whether the box ever showed a choice
    for (var i = 0; i < tries.length; i += 1) {
      var before;
      if (typing) {
        // a press on a list that is already open closes it, and a closed list does not search
        if (el.getAttribute('aria-expanded') !== 'true') { openTyping(el); } else { el.focus(); }
        await wait(120);
        before = optionsOf(el).map(words).join('|');
        typeInto(el, tries[i]);
      } else { el.click(); }
      var choices = await settled(el, typing && tries[i] ? 3000 : 1200, before, function (items) {
        var said = items.map(words);
        return (fits.want !== undefined && bestOption(said, fits.want) >= 0) || said.some(fits);
      });
      seenIn(el, choices);
      if (choices.length) { offered = true; }
      if (!choices.some(function (o) { return fits(words(o)) || (fits.want !== undefined && bestOption([words(o)], fits.want) >= 0); })) {
        trace('pick-none', String(tries[i]).slice(0, 60) + ' | ' + choices.length + ' choices: ' + choices.slice(0, 12).map(words).join(' / ').slice(0, 600));
      }
      var best = fits.want === undefined ? -1 : bestOption(choices.map(words), fits.want);
      var pick = best >= 0 ? choices[best] : choices.filter(function (o) { return fits(words(o)); })[0];
      if (!pick && other && (!typing || i === tries.length - 1)) {
        pick = choices.filter(function (o) { return /^other\b/.test(key(words(o))); })[0];
      }
      if (pick) {
        var said = words(pick), at = choices.indexOf(pick);
        var holding = function () {
          var now = key(shownValue(el) || (typing ? el.value : words(el)));
          return !!now && (now === key(said) || fits(now) || now.indexOf(key(said)) >= 0);
        };
        pick.click();
        await wait(150);
        // a choice drawn inside a component (SmartRecruiters' spl lists) may take only a
        // pointer's press on the words themselves, or the keys a person uses
        if (typing && !holding()) {
          var inner = pick;
          for (var d = 0; d < 4 && inner.shadowRoot && inner.shadowRoot.firstElementChild; d += 1) { inner = inner.shadowRoot.firstElementChild; }
          [inner, pick].forEach(function (x) {
            ['pointerdown', 'mousedown', 'pointerup', 'mouseup', 'click'].forEach(function (type) {
              x.dispatchEvent(new (type.indexOf('pointer') === 0 ? PointerEvent : MouseEvent)(type, {bubbles: true, composed: true, cancelable: true, button: 0}));
            });
          });
          await wait(200);
        }
        if (typing && !holding() && at >= 0) {
          el.focus();
          for (var k2 = 0; k2 <= at; k2 += 1) {
            el.dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowDown', keyCode: 40, bubbles: true, composed: true}));
            await wait(30);
          }
          el.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', keyCode: 13, bubbles: true, composed: true}));
          await wait(200);
        }
        trace('pick', [String(tries[i]).slice(0, 60), 'chose "' + said.slice(0, 60) + '"', choices.length + ' choices',
          holding() ? 'held' : 'not held: box shows "' + String(shownValue(el) || el.value || words(el)).slice(0, 60) + '"'].join(' | '));
        return true;
      }
      if (!typing) { break; }
    }
    // a box that calls itself a list but never shows a choice, whatever is typed
    // (SmartRecruiters marks its plain boxes, "current salary", as lists): a text box, so the
    // answer is written and kept
    if (typing && !offered && searches[0] && !el.getAttribute('aria-controls') && !el.getAttribute('aria-owns')) {
      el.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', keyCode: 27, bubbles: true}));
      if (!insert(el, searches[0])) { put(el, searches[0]); }
      changed(el);
      el.blur();
      return holds(el, searches[0]);
    }
    if (typing) { typeInto(el, ''); }  // what was typed goes again
    el.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', keyCode: 27, bubbles: true}));
    el.blur();
    return false;
  };
  // a tick box or radio button drawn over a hidden one (Workable): when a press on the
  // hidden one does not hold, press what the candidate sees
  var isOn = function (el) {
    if (!el) { return false; }
    if (el.tagName === 'INPUT') { return el.checked; }
    return el.getAttribute('aria-checked') === 'true' || el.getAttribute('aria-pressed') === 'true';
  };
  var tick = async function (el) {
    if (!isOn(el)) { el.click(); }
    for (var i = 0; i < 4 && !isOn(el); i += 1) { await wait(150); }  // the page redraws it
    if (!isOn(el) && el.tagName === 'INPUT') {
      var face = el.closest('[role=checkbox], [role=radio]') || (el.labels && el.labels[0]);
      if (face) { face.click(); }
      for (var j = 0; j < 4 && !isOn(el); j += 1) { await wait(150); }
    }
    return isOn(el);
  };
  // A date: from Visaly's 2027-03-01 (or 1 March 2027, 01/03/2027) to its parts
  var MONTHS = ['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'];
  var dateOf = function (text) {
    var s = String(text || '').trim(), m;
    if ((m = s.match(/^(\d{4})-(\d{1,2})(?:-(\d{1,2}))?/))) { return {year: +m[1], month: +m[2], day: +(m[3] || 1)}; }
    if ((m = s.match(/^(\d{1,2})[\/.\-](\d{1,2})[\/.\-](\d{4})$/))) { return {year: +m[3], month: +m[2], day: +m[1]}; }
    var month = MONTHS.map(function (name, i) { return new RegExp('\\b' + name, 'i').test(s) ? i + 1 : 0; }).filter(Boolean)[0];
    var year = s.match(/\b(19|20)\d{2}\b/), day = s.replace(year ? year[0] : '', '').match(/\b(\d{1,2})\b/);
    return month && year ? {year: +year[0], month: month, day: day ? +day[1] : 1} : null;
  };
  // a date typed in the shape the box asks for ("DD/MM/YYYY", "MM-DD-YYYY")
  var shaped = function (want, hint) {
    var d = dateOf(want), shape = String(hint || '').match(/\b(DD|MM|YYYY)([\/.\-])(DD|MM|YYYY)\2(DD|MM|YYYY)\b/i);
    if (!d || !shape) { return want; }
    var pad = function (v) { return ('0' + v).slice(-2); };
    return [shape[1], shape[3], shape[4]].map(function (part) {
      part = part.toUpperCase();
      return part === 'YYYY' ? String(d.year) : part === 'MM' ? pad(d.month) : pad(d.day);
    }).join(shape[2]);
  };
  // the choice of a day, month or year list that is this number
  var partOption = function (sel, part, n) {
    return [].slice.call(sel.options).filter(function (o) {
      if (o.value === '' && !/\d/.test(o.text)) { return false; }
      if (parseInt(o.value, 10) === n || parseInt(o.text, 10) === n) { return true; }
      return part === 'month' && key(o.text).indexOf(MONTHS[n - 1]) === 0;
    })[0];
  };
  // text in a rich text editor, as typing would put it there
  var write = function (el, text) {
    el.focus();
    var doc = el.ownerDocument || document;  // an editor in a frame has its own document
    var range = doc.createRange();
    range.selectNodeContents(el);
    var sel = (doc.defaultView || window).getSelection();
    sel.removeAllRanges(); sel.addRange(range);
    doc.execCommand('insertText', false, text);
    if (words(el) !== String(text).replace(/\s+/g, ' ').trim()) {
      el.innerText = text;
      el.dispatchEvent(new InputEvent('input', {bubbles: true, inputType: 'insertText', data: text}));
    }
    el.blur();
  };
  var around = function (el) {
    var box = el && el.closest('[role=group], fieldset, .field, .file-upload');
    return box ? String(box.innerText || '').slice(0, 80) : '';
  };
  // what the page's own components call an upload, up through the web components around it
  // (SmartRecruiters: spl-dropzone data-test="resume-upload" inside oc-resume-upload)
  var marked = function (el) {
    var out = [];
    for (var x = el, i = 0; x && i < 8; i += 1) {
      if (x.getAttribute) {
        out.push(x.getAttribute('data-test') || '', x.getAttribute('data-testid') || '', x.id || '',
          x.tagName.indexOf('-') > 0 ? x.tagName.toLowerCase() : '');
      }
      var root = x.getRootNode && x.getRootNode();
      x = x.parentElement || (root instanceof ShadowRoot ? root.host : null);
    }
    return out.join(' ').replace(/[-_]/g, ' ');
  };
  // an upload that reads the CV to fill the form for you: Visaly fills the form itself, and
  // a CV put there would write the page's own guesses over its answers
  // ("Import data from my resume", "Autofill from CV", "Apply with resume")
  var READER = /apply with (resume|cv)|autofill|auto fill|parse|resume parser|\bimport\b.{0,30}\b(resume|r\u00e9sum\u00e9|cv)\b|\b(fill|populate|pre-?fill)\b.{0,30}\bfrom\b.{0,15}\b(resume|cv)\b/i;
  // by its ids and by the words shown for it ("Import data from my resume")
  var readsCv = function (el, label) {
    if (!el) { return false; }
    var shownFor = [].map.call(el.labels || [], function (l) { return l.textContent || ''; }).join(' ');
    return READER.test(marked(el) + ' ' + (label || '') + ' ' + shownFor + ' ' + (el.getAttribute('aria-label') || ''));
  };
  // the characters a box's own message says it refuses, read up through its components
  var BANNED = /(?:cannot|can't|can not|must not|may not|should not|is not allowed to) (?:contain|include|use)(?: the)?(?: following)?(?: special)? characters?\s*[:\-]?\s*([^\n]{1,40})/i;
  var bannedIn = function (el) {
    for (var x = el, i = 0; x && i < 6; i += 1) {
      var said = String(x.innerText || '') + ' ' + (x.shadowRoot ? String(x.shadowRoot.textContent || '') : '');
      if (x !== el && x.querySelectorAll && x.querySelectorAll('input, textarea, select').length > 1) { break; }
      var m = said.match(BANNED);
      if (m) {
        return m[1].split(/[\s,]+/).filter(function (t) { return t && t.length <= 3 && !/^[a-z0-9]+$/i.test(t); })
          .map(function (t) { return t.replace(/^["'\u201c\u2018]|["'\u201d\u2019]$/g, '') || t; });
      }
      var root = x.getRootNode && x.getRootNode();
      x = x.parentElement || (root instanceof ShadowRoot ? root.host : null);
    }
    return [];
  };
  // The error a page shows under one box once it has an answer ("This field cannot contain
  // ;", "Must be under 500 characters"), read up through its components; '' when none
  var ERRORISH = '[role=alert], [aria-live=assertive], [class*=error i], [class*=invalid i], [class*=danger i]';
  var errorOf = function (el, label) {
    var said = function (n) { return String(n.innerText || n.textContent || '').replace(/\s+/g, ' ').trim(); };
    var fits = function (t) { return t && t.length < 300 && key(t) !== key(label) && /[a-z]{3}/i.test(t); };
    if (el.getAttribute('aria-invalid') === 'true') {
      var ids = String(el.getAttribute('aria-errormessage') || el.getAttribute('aria-describedby') || '').split(/\s+/);
      for (var d = 0; d < ids.length; d += 1) {
        var note = ids[d] && byIdDeep(ids[d]);
        if (note && fits(said(note))) { return said(note).slice(0, 300); }
      }
    }
    for (var x = el, i = 0; x && i < 6; i += 1) {
      if (x !== el && x.querySelectorAll && x.querySelectorAll('input, textarea, select').length > 1) { break; }
      var places = [x !== el && x.querySelectorAll ? x : null, x.shadowRoot].filter(Boolean);
      for (var p = 0; p < places.length; p += 1) {
        var hits = [].slice.call(places[p].querySelectorAll(ERRORISH)).filter(function (n) {
          return !n.contains(el) && shown(n) && fits(said(n)) && !n.querySelector('input, textarea, select');
        });
        if (hits.length) { return said(hits[hits.length - 1]).slice(0, 300); }
      }
      var root = x.getRootNode && x.getRootNode();
      x = x.parentElement || (root instanceof ShadowRoot ? root.host : null);
    }
    return '';
  };
  var pictures = function (el) {
    var accept = String((el && el.getAttribute('accept')) || '').toLowerCase();
    return !!accept && !/pdf|doc|rtf|odt|text|application|\*\/\*/.test(accept);
  };
  var handled = {};  // questions already filled or left: never touched again
  // a question by its words, its kind and its place among questions with the same words
  var marks = function (list) {
    var count = {};
    list.forEach(function (f) {
      var base = f.type + ':' + key(f.label || f.type) + ':' + (f.accepts || '');
      count[base] = (count[base] || 0) + 1;
      f.mark = base + '#' + count[base];
    });
    return list;
  };
  var mark = function (f) { return f.mark; };
  // Is a question still unanswered on the page (after Visaly and the page had their say)?
  var empty = function (f) {
    if (f.type === 'radio') {
      return !(f.options || []).some(function (o, i) { return isOn(byId(f.id + ':' + i)); });
    }
    if (f.type === 'dateparts') {
      return ['day', 'month', 'year'].some(function (p) { var s = f.parts[p] !== undefined && byId(f.parts[p]); return s && !s.value; });
    }
    var el = byId(f.id);
    if (el && f.rich) { return !words(el); }
    if (!el) { return false; }
    if (f.type === 'checkbox') { return !el.checked; }
    if (el.tagName === 'SELECT') {  // a list on its prompt ("-- No answer --", value or not) is empty
      var on = el.selectedOptions && el.selectedOptions[0];
      return !on || on.value === '' || /no_?selection|^null$|^none$/i.test(on.value) ||
        /^(--|—|-\s|select\b|choose\b|please (select|choose)|no answer\b|bitte (wählen|auswählen)|sélectionnez|choisissez|kies\b|selecciona|seleziona)/i.test(words(on));
    }
    if (f.type === 'listbox') {  // a list showing only its prompt ("Select...") is empty
      // (a box that called itself a list but took typed words, SmartRecruiters: its value)
      var shownNow = shownValue(el) || (el.tagName === 'INPUT' ? String(el.value || '').trim() : '');
      return !shownNow || /^(select|choose|please (select|choose)|-+)\b/i.test(shownNow);
    }
    return !String(el.value || '').trim();
  };
  // What the form says around a question, for the AI: its help text and the part of the form
  // it sits in ("Education", "Work authorisation").
  var context = function (f) {
    var el = byId(f.type === 'radio' ? f.id + ':0' : f.id), out = {};
    if (!el) { return out; }
    var hint = (el.getAttribute('aria-describedby') || '').split(/\s+/).filter(Boolean)
      .map(function (id) {
        var root = el.getRootNode && el.getRootNode().getElementById ? el.getRootNode() : document;
        var d = root.getElementById(id) || document.getElementById(id); return d ? words(d) : '';
      })
      .filter(function (t) { return t && key(t) !== key(f.label); }).join(' ');
    var box = el.parentElement;
    for (var i = 0; !hint && i < 4 && box; i += 1, box = box.parentElement) {
      if (box.querySelectorAll('input:not([type=hidden]):not([type=radio]), select, textarea').length > 1) { break; }
      var help = box.querySelector('[class*=hint i], [class*=help i], [class*=description i]');
      if (help && !help.contains(el) && words(help) && key(words(help)) !== key(f.label)) { hint = words(help); }
    }
    if (hint) { out.hint = hint.slice(0, 300); }
    for (var p = el.parentElement, j = 0; p && j < 10; p = p.parentElement, j += 1) {
      var heads = [].slice.call(p.querySelectorAll('h1, h2, h3, h4, legend')).filter(function (h) {
        return !h.contains(el) && (h.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING) &&
          key(words(h)) !== key(f.label);
      });
      if (heads.length) { out.section = words(heads[heads.length - 1]).slice(0, 120); break; }
    }
    if (el.maxLength > 0) { out.max_chars = el.maxLength; }
    if (f.tried) { out.tried = f.tried; }
    if (f.error) { out.error = f.error; }
    return out;
  };
  // Questions still empty once everything Visaly knew was filled go to Visaly in one request:
  // the answer bank (also the same question in other words), the candidate's standing answers
  // and rules, then the AI for what is left. Every answer is kept, so the AI is asked a
  // question once. It returns the reply, or null when Visaly did not answer in time.
  // `best`: the candidate pressed "Fill the rest with the AI": every empty box is asked,
  // optional ones too, and the AI gives its most reasonable answer
  var more = async function (list, best) {
    var need = list.filter(function (f) {
      var own = f.type === 'radio' ? byId(f.id + ':0') : byId(f.id);
      if (own && own.getAttribute && own.getAttribute('data-visaly-repeat')) { return false; }  // an entry's block
      return f.type !== 'file' && f.type !== 'password' && key(f.label) && empty(f) &&
        !(f.named && !f.required && !f.auto && !(best || againMode)) && (!answers[key(f.label)] || f.tried || best || againMode);
    });
    trace('more', need.length + ' of ' + list.length);
    if (!need.length || !data.app) { return {answers: {}}; }
    // a list you type into shows its choices only when opened: read them first, so the
    // answer is one of them ("Decline to self-identify", not a guess)
    for (var i = 0; i < need.length; i += 1) {
      var box = need[i].type === 'listbox' && !(need[i].options || []).length && byId(need[i].id);
      if (!box || box.tagName !== 'INPUT') { continue; }
      try {
        trace('more-read-list', i);
        openTyping(box);
        need[i].options = (await settled(box, 1500)).map(words).filter(Boolean).slice(0, 400);  // a country list has ~250; at 60 the candidate's was never among them
        trace('more-read-list-done', need[i].options.length);
        box.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}));
        box.blur();
      } catch (error) { /* asked without its choices */ }
    }
    trace('more-ask', need.length);
    var reply = await askAI('/answer/' + data.app, {best: !!(best || againMode), fields: need.map(function (f) {
      return Object.assign({label: f.label, type: f.type === 'listbox' ? 'combobox' : f.type,
              options: f.options || [], required: !!f.required, named: !!f.named,
              auto: f.auto || '', code: f.code || ''}, context(f));
    })}, 330);
    if (!reply || reply.ai_failed) { setTrouble(reply && reply.writer, !reply); }
    else if (Object.keys(reply.sources || {}).some(function (l) { return reply.sources[l] === 'model'; })) { trouble = null; }  // the AI answered: working again
    trace('more-reply', reply ? Object.keys(reply.answers || {}).length + (reply.pending ? ' pending' : '') : 'none');
    Object.keys((reply && reply.answers) || {}).slice(0, 30).forEach(function (l) {  // what Visaly answered, in its log
      trace('answer', String(l).slice(0, 80) + ' = ' + String(reply.answers[l]).slice(0, 100) +
        ((reply.sources || {})[l] ? ' (' + reply.sources[l] + ')' : ''));
    });
    learn(reply && reply.answers);
    heard(reply);  // which answers the AI wrote, and why others are left
    aiBusy = reply && reply.busy && typeof reply.busy === 'object' ? reply.busy : (reply && reply.busy ? {} : null);
    need.forEach(function (f) {
      var got = reply && reply.answers && Object.keys(reply.answers).some(function (l) { return key(l) === key(f.label); });
      if (!got) { aiSaid[key(f.label)] = !reply ? 'failed' : reply.busy ? 'busy' : 'unknown'; }
    });
    return reply;
  };
  var CALLING = /calling code|dial(l?ing)? code|country code|phone (country|prefix)/i;
  // Why a question was left for the candidate, in words they understand.
  var aiSaid = {};
  // What the AI is doing while this form waits for it, and about how long until it is free
  var aiBusy = null;
  var minutes = function (seconds) {
    var m = Math.round((seconds || 60) / 60);
    return m <= 1 ? 'about a minute' : 'about ' + m + ' minutes';
  };
  var waitNote = function (count, left, reasons) {
    report(0, [], left || [], reasons || {}, {waiting: count, more: true});
  };
  var reasonFor = function (f, why) {
    var want = answers[key(f.label)];
    if (!why && aiWhy[key(f.label)]) { return aiWhy[key(f.label)]; }  // Visaly's own word for why
    if (why === 'nomatch') {
      return want ? 'your saved answer "' + String(want).slice(0, 40) + '" is not one of its choices'
        : 'none of its choices fits what Visaly knows';
    }
    if (why === 'page') { return 'the page did not take Visaly\'s answer'; }
    if (why === 'suggest') { return 'this box only takes one of its own suggestions: type and pick one'; }
    if (why === 'unread') { return 'Visaly could not read this box: fill it in yourself'; }
    var said = aiSaid[key(f.label)];
    if (said === 'unknown') { return 'only you know this: it is not in your profile or documents'; }
    if (said === 'busy') { return 'waiting for the AI'; }
    if (said === 'failed') {
      return data.writer && data.writer.ready === false && data.writer.say ? 'the AI could not help: ' + data.writer.say
        : 'the AI did not answer in time';
    }
    return 'Visaly has no saved answer for it yet';
  };
  // The card after filling: what was done, what is left and why, and the next step.
  // `more` true: a later round (a follow-up question, the next step of the form).
  var report = function (filled, attached, left, reasons, opts) {
    opts = opts || {};
    lastReport = [filled, attached, left, reasons, opts];
    var names = left.filter(function (n, i) { return left.indexOf(n) === i; });
    var waiting = opts.waiting && aiBusy;
    var stats = [];
    if (filled) { stats.push(filled + (opts.more ? ' more' : '') + (filled === 1 ? ' field' : ' fields') + ' filled'); }
    (attached || []).forEach(function (a) { stats.push((a === 'CV' ? 'CV' : 'Cover letter') + ' attached'); });
    var title = waiting ? 'Waiting for the AI to answer ' + (opts.waiting === 1 ? '1 question' : opts.waiting + ' questions')
      : names.length ? (names.length === 1 ? '1 question needs you' : names.length + ' questions need you')
      : opts.more ? 'Visaly filled in ' + filled + ' more ' + (filled === 1 ? 'field' : 'fields')
      : 'The form is filled in';
    var lines = [title];
    if (opts.needsCv) { lines.push('Attach your CV yourself: Visaly could not attach it here.'); }
    if (waiting) { lines.push('Visaly fills them in by itself when the AI is free: keep this window open, or fill them yourself now.'); }
    note(lines, waiting ? 'wait' : names.length ? 'warn' : 'ok', {
      stats: stats,
      wait: waiting ? {doing: aiBusy.doing, left: aiBusy.left} : null,
      left: names.slice(0, 8).map(function (n) {
        return {name: n, why: reasons && reasons[n], suggest: suggestions[n], thinking: !!asking[n] && !suggestions[n]};
      }),
      extra: Math.max(0, names.length - 8),
      ai: aiNow(),
      rest: data.app && names.length && !waiting ? function () { return fillWithAI(); } : null,
      next: 'Check everything, then press Submit yourself.'
    });
    suggestFor(names.slice(0, 8), reasons || {});
  };
  // what the card last showed: shown again when suggestions arrive or one is used
  var lastReport = null;
  var again = function () { if (lastReport) { report.apply(null, lastReport); } };
  // The AI's suggested answers for what is left to the candidate, asked once per question
  var suggestions = {}, asking = {}, askedOnce = {};
  var suggestFor = async function (names, reasons) {
    if (!data.app || trouble) { return; }
    var fresh = names.filter(function (n) { return !asking[n] && !suggestions[n] && !askedOnce[n]; });
    if (!fresh.length) { return; }
    var fields = [], byLabel = {};
    fresh.forEach(function (n) {
      asking[n] = true;
      askedOnce[n] = true;  // one suggestion request a question, whatever comes of it
      var f = findField(n);
      var label = f ? f.label : n;
      byLabel[label] = n;
      fields.push({label: label, type: f ? (f.type === 'listbox' ? 'combobox' : f.type) : 'text',
                   options: f ? (f.options || []) : [], why: reasons[n] || ''});
    });
    again();  // "working out a suggested answer…"
    var reply = await askAI('/suggest/' + data.app, {fields: fields}, 240);
    if (!reply || reply.failed) { setTrouble(reply && reply.writer, !reply); }
    if (reply && Object.keys(reply.suggestions || {}).length) { trouble = null; }  // the AI answered
    Object.keys((reply && reply.suggestions) || {}).forEach(function (label) {
      var n = byLabel[label];
      if (n) { suggestions[n] = reply.suggestions[label]; }
    });
    fresh.forEach(function (n) { delete asking[n]; });
    again();
  };
  // a question the card names, on the page as it is now
  var findField = function (name) {
    var now = marks(inspect());
    var hit = now.filter(function (f) { return leftName(f) === name; })[0] ||
      now.filter(function (f) { return key(f.label) === key(name); })[0] ||
      now.filter(function (f) { return key(f.label).indexOf(key(name)) === 0 || key(name).indexOf(key(f.label)) === 0; })[0];
    return hit || null;
  };
  // the candidate pressed Use: the suggestion goes in, marked as the AI's for them to check
  var useSuggestion = async function (name, value) {
    var f = findField(name);
    if (!f) { return; }
    delete handled[mark(f)];
    answers[key(f.label)] = value;
    aiWrote[key(f.label)] = true;
    var out = await step([f], true);
    var box = boxesOf(f)[0];
    if (box && !empty(f)) {  // the AI's answer, outlined in blue for the candidate to check
      box = f.type === 'radio' ? (box.closest('fieldset, [role=radiogroup], [role=group]') || box) : box;
      box.style.outline = '2px dashed #3b82f6';
      box.style.outlineOffset = '2px';
      box.setAttribute('title', AI_TITLE);
      box.setAttribute('data-visaly-ai', leftName(f));
      box.removeAttribute('data-visaly-left');
    }
    if (lastReport && !empty(f)) {
      lastReport[2] = lastReport[2].filter(function (n) { return n !== name; });
      lastReport[0] = (lastReport[0] || 0) + out.filled;
    }
    again();
  };
  // The AI cannot work now (no writer, signed out, used up, no answer): said on the card at
  // once, with what the candidate can do about it
  var trouble = null;
  var troubleSteps = function (said) {
    said = String(said || '').toLowerCase();
    if (/signed out/.test(said)) { return ['Open Visaly, Settings, Writer, and sign in to your AI writer again.', 'Then press Fill with AI here.']; }
    if (/limit/.test(said)) { return ['Your AI writer has used up its allowance for now; it is free again later.', 'Fill the boxes yourself now, or press Fill with AI later.']; }
    if (/set up/.test(said)) { return ['Open Visaly, Settings, Writer, and set up Claude or Codex.', 'Then press Fill with AI here.']; }
    return ['Close other Visaly work that uses the AI (Today: stop writing), or restart Visaly.', 'Then press Fill with AI here.'];
  };
  var setTrouble = function (writer, silent) {
    if (writer && writer.ready === false) {
      var why = String(writer.say || 'the AI cannot work now');
      trouble = {say: why.charAt(0).toUpperCase() + why.slice(1) + '.', do: writer.do || troubleSteps(why)};
    } else if (silent) {
      trouble = {say: 'The AI did not answer. It may be stuck, or busy with other Visaly work.', do: troubleSteps('')};
    }
  };
  // "Fill with AI": other Visaly work that uses the AI waits; every empty box is asked for
  // again (also questions the AI could not answer before, and optional ones) and filled
  var forcing = false, againMode = false;
  var fillWithAI = async function () {
    if (forcing || !data.app) { return; }
    forcing = true;
    note(['Putting your form first\u2026', 'Other Visaly work that uses the AI waits until your form is done.'], 'ok', {noAI: true});
    try {
      var put = await ask('/priority/' + data.app, {}, 30);
      if (!put) {
        trouble = {say: 'Visaly did not answer.', do: ['Check that Visaly is open, then press Fill with AI again.']};
        return;
      }
      if (put.ready === false) { setTrouble(put); return; }
      trouble = null;
      aiSaid = {};
      var now = marks(inspect()).filter(function (f) {
        return f.type !== 'password' && f.type !== 'file' && key(f.label) && empty(f);
      });
      now.forEach(function (f) { delete handled[mark(f)]; delete answers[key(f.label)]; });
      note(['Visaly is filling your form with the AI\u2026', now.length + (now.length === 1 ? ' empty box' : ' empty boxes') + ' to fill.'], 'ok', {noAI: true});
      againMode = true;
      var out = await step(now, false);
      againMode = false;
      var leftNow = out.left.filter(function (n, i) { return out.left.indexOf(n) === i; });
      lastReport = [(lastReport ? lastReport[0] : 0) + out.filled, lastReport ? lastReport[1] : [], leftNow,
                    out.reasons, {waiting: out.waiting}];
    } catch (error) {
      trouble = trouble || {say: 'Something on the page stopped the AI from filling it.', do: ['Fill the boxes left yourself, or press Fill with AI again.']};
    } finally {
      againMode = false;
      forcing = false;
      try { await ask('/priority/' + data.app, {done: true}, 15); } catch (e) { /* the hold ends by itself */ }
      again();
    }
  };
  // The candidate's button: the AI fills every box still empty, with its most reasonable
  // answers from what Visaly knows about them (outlined in blue for them to check)
  var restBusy = false;
  var fillRest = async function () {
    if (restBusy) { return; }
    restBusy = true;
    try {
      note(['Asking the AI to fill the rest\u2026'], 'ok');
      var list = marks(inspect());
      list.forEach(function (f) {  // an answer the box could not take: the AI picks from its choices
        var had = answers[key(f.label)];
        if (had && empty(f) && !f.tried) { f.tried = had; }
      });
      trace('fill-rest', list.filter(function (f) { return empty(f); }).length + ' empty');
      await more(list, true);
      var out = {filled: 0, left: [], reasons: {}};
      await refill(list.filter(function (f) { return empty(f); }), out);
      trace('fill-rest-done', out.filled + ' left ' + out.left.length);
      report(out.filled, [], out.left, out.reasons, {more: true});
    } catch (e) {
      trace('fill-rest-failed', String(e).slice(0, 200));
      note(['The AI could not fill the rest', 'Fill the outlined boxes yourself, or press the button again.'], 'warn');
    } finally {
      restBusy = false;
    }
  };
  var filledEls = [];  // [element, value] to check once the page has had its say
  // An upload the page may drop again when it redraws (seen on Workday's "Autofill with
  // Resume"): attached once more, then dropped onto the page's drop zone, until it holds.
  var uploads = [];
  var asFiles = function (doc) {
    var raw = atob(doc.b64), bytes = new Uint8Array(raw.length);
    for (var i = 0; i < raw.length; i += 1) { bytes[i] = raw.charCodeAt(i); }
    var box = new DataTransfer();
    box.items.add(new File([bytes], doc.name, {type: doc.type}));
    return box;
  };
  var attach = function (el, doc, drop) {
    var box = asFiles(doc);
    el.files = box.files;
    changed(el);
    if (!drop) { return; }
    var zone = el.closest('[data-automation-id*="drop" i], [class*="drop" i], [ondrop]') || el.parentElement;
    if (!zone) { return; }
    ['dragenter', 'dragover', 'drop'].forEach(function (type) {
      zone.dispatchEvent(new DragEvent(type, {bubbles: true, cancelable: true, dataTransfer: asFiles(doc)}));
    });
  };
  var stem = function (name) { return String(name).replace(/\.[a-z0-9]+$/i, '').slice(0, 40); };
  // the page's own upload of a file Visaly attached went wrong (Greenhouse: "Cannot read
  // properties of undefined (reading 'uploadFile')" when its upload slots were not ready yet)
  var UPLOAD_FAILED = /cannot read propert|upload(ing)? failed|failed to upload|could not upload|error uploading|try uploading again/i;
  var uploadFailed = function (el) {
    for (var box = el, up = 0; box && up < 12; box = box.parentElement, up += 1) {
      if (UPLOAD_FAILED.test(box.innerText || '')) { return true; }
      if (box.querySelectorAll('input[type=file]').length > 1) { return false; }  // another field's
    }
    return false;
  };
  // a page that prepares its uploads after it has loaded (Greenhouse asks its server for a
  // place to put each file, once the form has drawn and again when it redraws): a file
  // attached before the last of them has arrived fails. Other pages take files at once.
  var uploadsReady = async function () {
    await learnedWait();  // a site where uploads were learned to need a moment
    var asked = function () {
      return performance.getEntriesByType('resource').filter(function (r) { return /presigned_fields/.test(r.name); });
    };
    if (!/greenhouse\.io$/.test(location.hostname) && !asked().length) { return; }
    var until = Date.now() + 15000;
    while (Date.now() < until) {
      var seen = asked(), last = seen[seen.length - 1];
      if (document.readyState === 'complete' && last && last.responseEnd > 0 &&
          performance.now() - last.responseEnd > 900) { return; }
      await wait(200);
    }
  };
  var lost = [];  // files the page would not take, however often attached
  // all the words the page shows, also inside its web components (SmartRecruiters lists an
  // attached file in its spl-dropzone's own shadow root, and empties the file box)
  var deepText = function () {
    var out = [document.body.innerText || ''];
    deepAll('*').forEach(function (n) { if (n.shadowRoot) { out.push(n.shadowRoot.textContent || ''); } });
    return out.join(' ');
  };
  // the upload a file belongs in, found again when the page has drawn it anew: never a
  // picture box or an upload that reads the CV to fill the form
  var uploadFor = function (doc) {
    var all = deepAll('input[type=file]').filter(function (el) { return !pictures(el) && !readsCv(el); });
    var want = doc.kind === 'cv' ? /\b(resume|cv|lebenslauf|curriculum)\b/ : /\bcover\b/;
    var named = all.filter(function (el) { return want.test(key([el.id, el.name, around(el), marked(el)].join(' '))); });
    return named[0] || (all.length === 1 ? all[0] : null);
  };
  // a file the page would not take: the candidate attaches it, and is told so (never "attached")
  var giveUp = function (u) {
    u.tries = 4;
    lost.push(u.doc.kind === 'cv' ? 'CV' : 'cover letter');
    note([lost.length > 1 ? 'Attach your CV and cover letter yourself' : 'Attach your ' + lost[0] + ' yourself',
      'The page did not take the file Visaly attached. Press Attach beside it and choose the file Visaly made: ' +
        'it is in the application\u2019s folder, open from the Application desk.'], 'warn',
      {next: 'Then check everything and press Submit yourself.'});
  };
  var holdUploads = function () {
    var text = deepText();
    uploads.forEach(function (u) {
      if (u.tries >= 4 || Date.now() - u.at < 2000 * (u.tries + 1)) { return; }
      var el = byId(u.id);
      if (el && uploadFailed(el)) {  // attach it again: the page is ready by now
        if (u.tries >= 3) { giveUp(u); return; }  // it would not take it
        u.tries += 1;
        u.at = Date.now();
        attach(el, u.doc, false);
        return;
      }
      if (el && el.files && el.files.length) { return; }   // it holds
      if (text.indexOf(stem(u.doc.name)) >= 0) { u.tries = 4; return; }  // the page shows it
      if (u.tries >= 3) { giveUp(u); return; }  // attached three times, and the page shows nothing
      u.tries += 1;
      u.at = Date.now();
      var now = (el && el.isConnected ? el : null) || uploadFor(u.doc);
      if (now) { attach(now, u.doc, u.tries > 1); }
    });
  };
  // a question's name as the candidate is told it is left
  var leftName = function (f) {
    var name = String(f.label || f.type).replace(/^\*|\*\s*$/g, '').trim().slice(0, 70);
    return /^[0-9a-f_-]{16,}$/i.test(name) ? 'a field without a name' : name;
  };
  // a question Visaly fills after all (the AI answered it): no longer outlined or left
  var unmark = function (el) {
    if (el && el.getAttribute('data-visaly-left')) {
      el.removeAttribute('data-visaly-left');
      el.style.outline = '';
    }
  };
  var fillAll = async function (list, first) {
    var done = {filled: 0, attached: [], left: [], seen: [], missed: [], reasons: {}};
    var papers = list.filter(function (f) { return f.type === 'file' && !pictures(byId(f.id)) && !readsCv(byId(f.id), f.label); });
    var pageText = (document.body.innerText || '').slice(0, 20000);
    // A question Visaly had no answer for: what the candidate types or chooses there (a
    // box, a list, a radio choice, a list that opens) is kept for later forms once the
    // application is sent. Required ones are also outlined and told to the candidate.
    // a question left empty: with no answer, or with one the form could not take (tried)
    var missing = function (f) {
      var want = answers[key(f.label)];
      if (want) { f.tried = want; } else { delete f.tried; }
      if (done.missed.indexOf(f) < 0) { done.missed.push(f); }
    };
    var keepAsked = function (f, el) {
      missing(f);
      if (f.type === 'file' || f.type === 'password' || f.type === 'checkbox') { return; }
      var label = String(f.label || '').replace(/^\*|\*\s*$/g, '').trim().slice(0, 300);
      if (!label || f.named) { return; }
      var marked = f.type === 'radio'
        ? (f.options || []).map(function (o, i) { return byId(f.id + ':' + i); }) : [el];
      marked.forEach(function (one) {
        if (!one) { return; }
        one.setAttribute('data-visaly-left', label);
        one.setAttribute('data-visaly-kind', f.many ? 'ticks' : f.type);
        if ((f.options || []).length) { one.setAttribute('data-visaly-options', JSON.stringify(f.options.slice(0, 40))); }
        if (f.type === 'listbox') { one.setAttribute('data-visaly-was', words(one)); }
      });
    };
    var leave = function (f, el, why) {
      // a list and its hidden twin box share one question: it is listed once
      if (done.left.indexOf(leftName(f)) < 0) { done.left.push(leftName(f)); }
      done.reasons[leftName(f)] = reasonFor(f, why);
      if (el) { el.style.outline = '2px solid #f59e0b'; el.style.outlineOffset = '2px'; }
      keepAsked(f, el);
    };
    var gone = 0;  // boxes the page replaced since they were read: looked for again later
    var retry = [];  // a list or suggestions where no choice fitted the answer as written
    for (var n = 0; n < list.length; n += 1) {
      var f = list[n], k = key(f.label), want = answers[k], el = byId(f.id);
      if (f.type === 'password' || handled[mark(f)]) { continue; }
      // a page that drew its boxes again since they were read (SmartRecruiters' questions
      // step): the box is gone, so the question is not counted as dealt with; the next look
      // finds it anew and fills it
      var there = f.type === 'radio' ? byId(f.id + ':0') : f.type === 'dateparts' ? true : f.id < 0 || el;
      if (!there) { gone += 1; continue; }
      handled[mark(f)] = true;
      // the country-code menu of a phone box: the number, written with its +code, sets it
      // (choosing a country there wipes the number already typed)
      if (CALLING.test(String(f.label || '')) && f.type !== 'tel' &&
          list.some(function (o) { return o.type === 'tel'; })) { continue; }
      if (f.label && f.type !== 'file') {  // for Visaly's record of the questions forms ask
        done.seen.push({label: String(f.label).slice(0, 300), type: f.many ? 'ticks' : f.type,
          options: (f.options || []).slice(0, 40), required: !!f.required});
      }
      if (el && el.getAttribute && el.getAttribute('data-visaly-repeat')) { continue; }  // one entry's block, done above
      if (otherPerson(f, el, done)) { continue; }  // a referee's details: never the candidate's
      try {
        if (f.type === 'file') {
          var near = key([el && el.id, el && el.name, el && el.getAttribute('data-ui'), around(el), marked(el)].join(' '));
          var kind = readsCv(el, f.label) ? null
            : k.indexOf('cover') >= 0 ? 'letter'
            : /\b(resume|cv|lebenslauf|curriculum)\b/.test(k) ? 'cv'
            : /\bcover\b/.test(near) ? 'letter'
            : /\b(resume|cv|lebenslauf|curriculum)\b/.test(near) ? 'cv'
            : pictures(el) ? null
            : (papers.length === 1 && /resume|\bcv\b|lebenslauf/i.test(pageText)) ? 'cv' : null;
          var doc = kind && files[kind];
          trace('upload', [String(f.label || '').slice(0, 60), 'kind ' + (kind || 'none'),
            readsCv(el, f.label) ? 'reads the CV to fill the form: left alone' : '',
            pictures(el) ? 'pictures only' : '', 'accept ' + String((el && el.getAttribute('accept')) || '').slice(0, 60),
            !el ? 'no box' : el.files && el.files.length ? 'has a file already' : doc ? 'attaching "' + doc.name + '"' : 'no file of that kind'
          ].filter(Boolean).join(' | '));
          if (!doc || !el || (el.files && el.files.length)) { continue; }
          await uploadsReady();
          attach(el, doc, false);
          uploads.push({mark: mark(f), id: f.id, doc: doc, tries: 0, at: Date.now()});
          done.attached.push(kind === 'cv' ? 'CV' : 'cover letter');
          continue;
        }
        if (f.named && !f.required) { continue; }
        if (f.value && el && wrong[k] && key(f.value).length >= 12 && (wrong[k].indexOf(key(f.value)) === 0 || key(f.value).indexOf(wrong[k]) === 0)) {  // written by Visaly, wrongly
          put(el, ''); unmark(el); f.value = ''; aiSaid[k] = 'unknown';
        }
        // a later question that already has an answer was answered by the candidate: kept.
        // On the first pass Visaly's answer is written (a saved draft may be stale).
        if (f.value && (!first || !want)) { continue; }
        if (!want) {
          if (f.required) { leave(f, f.type === 'radio' ? null : el); } else { keepAsked(f, el); }
          continue;
        }
        if (f.type === 'radio') {
          var at = bestOption(f.options, want);
          if (at < 0) { if (f.required) { leave(f, null, 'nomatch'); } else { keepAsked(f, null); } continue; }
          el = byId(f.id + ':' + at);
          if (f.many) {  // tick boxes: only the chosen one ticked
            f.options.forEach(function (_, i) { var other = byId(f.id + ':' + i); if (i !== at && isOn(other)) { other.click(); } });
          }
          if (!(await tick(el))) { leave(f, null, 'page'); continue; }
          f.options.forEach(function (_, i) { unmark(byId(f.id + ':' + i)); });
          done.filled += 1;
          continue;
        }
        if (f.type === 'dateparts') {  // a date as day, month and year lists
          var when = dateOf(want), allSet = !!when;
          ['day', 'month', 'year'].forEach(function (part) {
            var sel = f.parts[part] !== undefined && byId(f.parts[part]);
            if (!sel || !when) { return; }
            var o = partOption(sel, part, when[part]);
            if (o) { put(sel, o.value); filledEls.push([sel, o.value]); } else { allSet = false; }
          });
          if (!allSet) { leave(f, null, 'nomatch'); continue; }
          done.filled += 1;
          continue;
        }
        if (!el) { continue; }
        if (f.type === 'checkbox') {
          if (['yes', 'true', 'checked'].indexOf(want.toLowerCase()) >= 0) {
            if (!(await tick(el))) { leave(f, el, 'page'); continue; }
            unmark(el);
            done.filled += 1;
          }
          continue;
        }
        if (f.type === 'select') {
          var option = el.options[bestOption([].slice.call(el.options).map(function (o) { return o.text; }), want)];
          if (!option) { leave(f, el, 'nomatch'); continue; }
          put(el, option.value);
          unmark(el);
          filledEls.push([el, option.value]);
          done.filled += 1;
          continue;
        }
        if (f.type === 'listbox') {  // a list that opens: open it (typing to narrow it) and pick
          var fits = fitsFor(f.label, want);
          if (fits(shownValue(el))) { done.filled += 1; continue; }
          if (await choose(el, searchesFor(f.label, want), fits, EDU_OTHER.test(k))) {
            unmark(el);
            done.filled += 1;
            continue;
          }
          retry.push({f: f, el: el, want: want, kind: 'listbox'});
          continue;
        }
        if (f.rich) {  // a rich text editor
          write(el, want);
          unmark(el);
          done.filled += 1;
          continue;
        }
        if (['text', 'email', 'tel', 'url', 'number', 'date', 'textarea'].indexOf(f.type) >= 0) {
          if (f.type === 'text') {  // a date box with a shape of its own
            want = shaped(want, [el.getAttribute('placeholder'), f.hint, f.label].join(' '));
          }
          want = fit(el, want);
          // a box for a number only (a salary) gets one number, never a sentence's figures run
          // together ("£42,000 to £48,000" read as 4,200,048,000)
          var sentence = (String(want).match(/\d[\d,.]*/g) || []).length > 1 || /[a-z]{3,}/i.test(want);
          var numberBox = el.tagName === 'INPUT' && (el.type === 'number' || /^(numeric|decimal)$/.test(el.inputMode || '') ||
            /^\[?\\?d|\[0-9/.test(el.getAttribute('pattern') || ''));
          if (sentence && numberBox && oneNumber(want)) { want = oneNumber(want); }
          var suggests = f.type === 'text' && suggestBox(el);
          if (suggests) {
            if (await pickSuggestion(el, want, suggests)) { unmark(el); done.filled += 1; }
            else { retry.push({f: f, el: el, want: want, kind: 'suggest', list: suggests}); }
            continue;
          }
          if (el.value !== want) { put(el, want); }
          if (sentence && el.value !== want && oneNumber(want) && el.value.replace(/\D/g, '') === String(want).replace(/\D/g, '')) {
            want = oneNumber(want);  // the page kept only the digits: it takes a number only
            put(el, want);
          }
          unmark(el);
          filledEls.push([el, want]);
          done.filled += 1;
        }
      } catch (error) { leave(f, f.type === 'radio' ? null : el, 'page'); }
    }
    // No choice was written the way the answer is: the AI picks the one that says the same,
    // from the choices the page showed ("Manchester" -> "Manchester, England, United Kingdom")
    var picks = {};
    var withChoices = retry.filter(function (r) { return (r.el.__visalySeen || []).length; });
    if (withChoices.length && data.app) {
      note(['Matching ' + withChoices.length + (withChoices.length === 1 ? ' answer' : ' answers') +
        ' to the form\u2019s own choices with the AI\u2026'], 'ok');
      var chosen = await askAI('/choose/' + data.app, {fields: withChoices.map(function (r) {
        return {label: String(r.f.label || '').slice(0, 300), answer: r.want, options: r.el.__visalySeen, kind: r.kind};
      })}, 200);
      picks = (chosen && chosen.choices) || {};
    }
    for (var r = 0; r < retry.length; r += 1) {
      var item = retry[r], pick = picks[String(item.f.label || '').slice(0, 300)], took = false;
      try {
        if (pick && item.kind === 'listbox') {
          took = await choose(item.el, [pick], function (t) { return key(t) === key(pick); }, false);
        } else if (pick) {
          took = await pickSuggestion(item.el, item.want, item.list, pick) ||
            await pickSuggestion(item.el, pick, item.list, pick);
        }
      } catch (error) { took = false; }
      if (took) { unmark(item.el); done.filled += 1; continue; }
      if (item.kind === 'suggest' && !item.f.required && !keptPick(item.el)) {
        put(item.el, item.want); unmark(item.el); filledEls.push([item.el, item.want]); done.filled += 1;
      } else if (item.f.required || item.kind === 'suggest') {
        leave(item.f, item.el, item.kind === 'suggest' ? 'suggest' : 'nomatch');
      } else { keepAsked(item.f, item.el); }
    }
    // a page that redraws may wipe what was just written: put back what it wiped
    await wait(first ? 350 : 200);
    var written = filledEls.splice(0);
    written.forEach(function (pair) {
      if (!pair[0].isConnected || pair[1] === '') { return; }
      var digits = function (s) { return String(s).replace(/\D/g, ''); };
      if (pair[0].value === '' || (pair[0].type === 'tel' && digits(pair[0].value).length < 7 &&
          digits(pair[1]).length >= 7)) { put(pair[0], pair[1]); }
    });
    // a box that refuses some characters ("This field cannot contain following characters: ;"):
    // written again without them
    written.forEach(function (pair) {
      var el = pair[0];
      if (!el.isConnected || typeof el.value !== 'string' || !el.value) { return; }
      var banned = bannedIn(el);
      if (!banned.length) { return; }
      var clean = el.value;
      banned.forEach(function (c) { clean = clean.split(c).join(c === ';' ? ',' : ''); });
      clean = clean.replace(/[ \t]{2,}/g, ' ');
      if (clean !== el.value) { put(el, clean); }
    });
    written.forEach(function (pair) { meant(pair[0], pair[1]); });  // for the final check
    done.needsCv = papers.length > 0 && done.attached.indexOf('CV') < 0;
    if (first && !list.some(function (f) { return f.type === 'file'; }) && /upload (your )?(resume|cv)|choose cv|attach (your )?(resume|cv)/i.test(pageText)) {
      // the page asks for a CV but shows no file box yet (one made only when its button is pressed)
      trace('upload-none', 'the page asks for a CV, no file box found; ' + deepAll('input[type=file]').length + ' file boxes in all');
    }
    if (done.seen.length && data.app) {  // what this step asked, and what was left
      var leftNow = done.left.slice();
      done.seen.forEach(function (s) {
        s.left = leftNow.indexOf(String(s.label).replace(/^\*|\*\s*$/g, '').trim().slice(0, 70)) >= 0;
      });
      ask('/seen', {app: data.app, url: location.href, fields: episode(done.seen, list, done)});
    }
    done.gone = gone;
    return done;
  };

  // Work history and education the site guessed from the CV (Workday reads it and often
  // puts a company or a degree in the wrong place): set to what the CV says, entry by entry,
  // unless the candidate has changed that field themselves.
  var touched = new WeakSet();
  ['input', 'change', 'keydown'].forEach(function (type) {
    document.addEventListener(type, function (e) { if (e.isTrusted && e.target) { touched.add(e.target); } }, true);
  });
  var PROFILE = [
    [/^(job )?title$|^position( title)?$|^job title$/, 'history', 'title'],
    [/^company( name)?$|^employer( name)?$|^organi[sz]ation$/, 'history', 'company'],
    [/^location$/, 'history', 'city'],
    [/^(role |job )?description$|^responsibilities$/, 'history', 'description'],
    [/^school( or university)?$|^university$|^institution$|^school name$/, 'education', 'school'],
    [/^field of study$|^major$|^discipline$/, 'education', 'field'],
    [/^degree$/, 'education', 'degree'],
    // years only inside the page's education block, never a job's dates
    [/^start (date )?year$|^from year$/, 'education', 'from', true],
    [/^end (date )?year$|^to year$|^graduation year$/, 'education', 'to', true]
  ];
  var inEducation = function (el) {
    for (var p = el; p && p !== document.body; p = p.parentElement) {
      var s = (p.id || '') + ' ' + (typeof p.className === 'string' ? p.className : '') + ' ' +
        (p.getAttribute('data-automation-id') || '');
      if (/education/i.test(s)) { return true; }
      if (/employment|experience|work.?history/i.test(s)) { return false; }
    }
    return false;
  };
  var mended = new WeakSet();
  var mendProfile = async function (list) {
    var groups = {};
    list.forEach(function (f) {
      var k = key(f.label);
      PROFILE.forEach(function (p) {
        if (p[0].test(k) && (!p[3] || inEducation(byId(f.id)))) { (groups[p[1] + ':' + p[2]] = groups[p[1] + ':' + p[2]] || []).push(f); }
      });
    });
    var titles = (groups['history:title'] || []).length;
    for (var g in groups) {
      var part = g.split(':'), entries = data[part[0]] || [], found = groups[g];
      // only where the page lists one block per entry: never a lone "Location" elsewhere
      if (!entries.length || found.length > entries.length) { continue; }
      if (part[0] === 'history' && part[1] !== 'title' && found.length !== titles) { continue; }
      for (var i = 0; i < found.length; i += 1) {
        var f = found[i], el = byId(f.id), want = entries[i][part[1]];
        if (!el || !want || touched.has(el) || mended.has(el)) { continue; }
        mended.add(el);
        try {
          if (f.type === 'select') {
            var o = [].slice.call(el.options).filter(function (x) { return degreeFits(x.text, want); })[0];
            if (o && el.value !== o.value) { put(el, o.value); }
          } else if (f.type === 'listbox') {
            var fits = fitsFor(f.label, want), now = shownValue(el);
            var other = EDU_OTHER.test(key(f.label));
            if (fits(now) || degreeFits(now, want) || (other && /^other\b/.test(key(now)))) { continue; }
            await choose(el, searchesFor(f.label, want), function (t) {
              return fits(t) || degreeFits(t, want);
            }, other);
          } else if (['text', 'textarea', 'number'].indexOf(f.type) >= 0 && el.value !== want) {
            put(el, fit(el, want));
          }
        } catch (error) { /* left as the site had it */ }
      }
    }
  };
  // FIELD TYPE "typeahead" (field-types.yaml): a text box that only counts a suggestion picked
  // from the list it shows as you type (Lever's "Current location", place and school boxes).
  // Seen as a list of results beside the box, or the box saying it completes (aria-autocomplete).
  var SUGGESTIONS = '[class*=dropdown-results], [class*=autocomplete-results], [class*=suggestions], ' +
    '[class*=pac-container], [role=listbox]';
  var suggestBox = function (el) {
    if (el.tagName !== 'INPUT' || ['text', 'search', ''].indexOf(el.type) < 0) { return null; }
    var auto = el.getAttribute('aria-autocomplete');
    for (var n = el.parentElement, i = 0; n && i < 3; n = n.parentElement, i += 1) {
      if (n.querySelectorAll('input:not([type=hidden]), select, textarea').length > 1) { break; }
      var list = n.querySelector(SUGGESTIONS);
      if (list) { return list; }
    }
    var owned = el.getAttribute('aria-controls') || el.getAttribute('aria-owns');
    if (owned && byIdDeep(owned)) { return byIdDeep(owned); }
    return auto === 'list' || auto === 'both' ? document.body : null;
  };
  // the hidden box beside it that keeps the picked suggestion (Lever: selectedLocation)
  var keptPick = function (el) {
    var box = el.parentElement;
    return box ? box.querySelector('input[type=hidden][name^=selected i], input[type=hidden][name*=place i], ' +
      'input[type=hidden][name*=location i]') : null;
  };
  var suggestionsIn = function (list) {
    var items = outer(deepAll('[role=option], li, [class*=result] > div, [class*=item]', list))
      .filter(function (x) { return shown(x) && words(x) && x.children.length < 6; });
    return items.length ? items : [].slice.call(list.children).filter(function (x) { return shown(x) && words(x); });
  };
  // type the answer, wait for the list, pick the suggestion that fits, and check it held
  var pickSuggestion = async function (el, want, list, exact) {
    var tries = [want, String(want).split(',')[0]];
    for (var t = 0; t < tries.length; t += 1) {
      put(el, '');
      el.focus();
      typeInto(el, tries[t]);
      // some lists search on the key being let go, not on the input event
      var last = String(tries[t]).slice(-1);
      el.dispatchEvent(new KeyboardEvent('keydown', {bubbles: true, key: last}));
      el.dispatchEvent(new KeyboardEvent('keyup', {bubbles: true, key: last}));
      var items = [];
      for (var w = 0; w < 64 && !items.length; w += 1) { await wait(75); items = suggestionsIn(list); }
      if (!items.length) { continue; }
      seenIn(el, items);
      var first = key(tries[t]).split(' ')[0];
      var best = exact ? items.filter(function (x) { return key(words(x)) === key(exact); })[0]
        : items.filter(function (x) { return key(words(x)).indexOf(key(tries[t])) === 0; })[0] ||
          items.filter(function (x) { return key(words(x)).indexOf(first) >= 0; })[0];
      if (!best) { continue; }
      best.dispatchEvent(new MouseEvent('mousedown', {bubbles: true}));
      best.click();
      // the pick holds when the list has closed on a value, or the hidden box keeps it
      var kept = keptPick(el);
      for (var v = 0; v < 8; v += 1) {
        await wait(50);
        kept = keptPick(el);
        if (kept && kept.value) { return true; }
        if ((kept ? kept.value : el.value) && !suggestionsIn(list).length) { return true; }
      }
    }
    return false;
  };
  // a degree choice that matches the CV: the level for a list (Bachelor's), the words otherwise
  var degreeFits = function (option, want) {
    var o = key(option), w = key(want);
    if (!o || !w) { return false; }
    if (o === w) { return true; }
    var level = function (s) {
      return /\b(phd|doctor)/.test(s) ? 'doctor' : /\b(mba|msc|ma|master|mphil)/.test(s) ? 'master'
        : /\b(bba|bsc|ba|bs|bachelor|bcom|beng)/.test(s) ? 'bachelor'
        : /\b(certificate|fellowship|course|diploma)/.test(s) ? 'certificate' : '';
    };
    return !!level(w) && level(o) === level(w);
  };

  // Questions the AI could not be asked yet (it was busy with another Visaly task, or slow):
  // asked again in the background until answered.
  var waiting = [];
  // Fill again the questions that now have an answer, and fold the outcome into `out`.
  // A box the page refused once Visaly wrote in it (its own error under it): the AI is given
  // the question, the answer the page refused and the page's words, and writes one that
  // meets them. Once per box; the first answer is put back when the AI gives none.
  var corrected = {};
  var limitIn = function (error) {
    var m = String(error || '').match(/(?:longer than|more than|exceed|maximum(?: of)?|max\.?|up to|at most|limit(?:ed)? to)\s*(\d[\d,.]*)\s*(?:characters|chars|letters)|(\d[\d,.]*)\s*(?:characters|chars)\s*(?:max(?:imum)?|or (?:less|fewer))/i);
    if (!m) { return 0; }
    var n = parseInt(String(m[1] || m[2]).replace(/[,.]/g, ''), 10) || 0;
    return n ? n - Math.max(20, Math.floor(n / 50)) : 0;
  };
  var shorten = function (text, most) {
    var parts = String(text).split(/\n\s*\n/);
    var keep = /relocat|sponsor|visa|work permit|right to work|yours (faithfully|sincerely)|kind regards|best regards|thank you/i;
    var joined = function () { return parts.join('\n\n'); };
    while (joined().length > most && parts.length > 3) {
      var at = -1;
      for (var i = 1; i < parts.length - 2; i += 1) {
        if (!keep.test(parts[i]) && (at < 0 || parts[i].length > parts[at].length)) { at = i; }
      }
      if (at < 0) { break; }
      parts.splice(at, 1);
    }
    var out = joined();
    if (out.length <= most) { return out; }
    var cut = out.slice(0, most), end = cut.lastIndexOf('. ');
    return end > most / 2 ? cut.slice(0, end + 1) : cut;
  };
  var mendRefused = async function (list, out) {
    if (!data.app) { return; }
    // many pages check a box only when it is left (blur): each written box is left once
    list.forEach(function (f) {
      var el = ['text', 'textarea', 'email', 'tel', 'number', 'url'].indexOf(f.type) >= 0 && byId(f.id);
      if (el && el.isConnected && el.value) {
        el.dispatchEvent(new FocusEvent('blur', {bubbles: false}));
        el.dispatchEvent(new FocusEvent('focusout', {bubbles: true, composed: true}));
      }
    });
    await wait(500);
    var refused = list.filter(function (f) {
      if (['text', 'textarea', 'email', 'tel', 'number', 'url'].indexOf(f.type) < 0 || corrected[mark(f)] || f.other) { return false; }
      var el = byId(f.id);
      if (!el || !el.isConnected || !el.value || !answers[key(f.label)]) { return false; }
      f.error = errorOf(el, f.label);
      return !!f.error;
    });
    if (!refused.length) { return; }
    note(['The form refused ' + (refused.length === 1 ? '1 answer' : refused.length + ' answers') +
      '. Asking the AI to correct ' + (refused.length === 1 ? 'it' : 'them') + '\u2026'], 'ok');
    var was = refused.map(function (f) {
      var el = byId(f.id), value = el.value;
      corrected[mark(f)] = true;
      f.tried = value;
      put(el, ''); f.value = '';
      return value;
    });
    var errors = refused.map(function (f) { return f.error; });
    var reply = await more(refused);
    await refill(refused, out);
    await wait(300);
    refused.forEach(function (f, i) {
      var el = byId(f.id);
      delete f.error;
      if (!el || !el.isConnected) { return; }
      if (!el.value) { put(el, was[i]); }
      // still too long for the limit the page gave (no AI, or its answer did not fit):
      // whole paragraphs out of the middle, never the greeting, the visa or the sign-off
      var most = limitIn(errorOf(el, f.label) || errors[i]);
      if (most && el.value.length > most) { put(el, shorten(el.value, most)); }
      meant(el, el.value);  // what Visaly settled on is what the final check expects
    });
    return reply;
  };
  var refill = async function (list, out) {
    var names = {};
    list.forEach(function (f) { delete handled[mark(f)]; names[leftName(f)] = true; });
    var again = await fillAll(list, true);
    var kept = out.left.filter(function (n) { return !names[n]; });
    again.left.forEach(function (n) { if (kept.indexOf(n) < 0) { kept.push(n); } });
    out.left = kept;
    out.reasons = Object.assign({}, out.reasons || {}, again.reasons);
    out.filled += again.filled;
    return again;
  };
  // One step of the form: everything Visaly knows first (saved answers, the CV, the rules),
  // then one request for what is still empty, then once more, with the form's real choices,
  // for an answer the form could not take.
  // Required boxes the reader could not make out (drawn in a way it does not know): never a
  // silent gap behind "the form is filled in". Outlined, and listed for the candidate.
  var unread = function (out) {
    deepAll('input, select, textarea').forEach(function (el) {
      if (el.getAttribute('data-visaly-trap') || trap(el)) { return; }  // a honeypot is no question
      var type = (el.type || '').toLowerCase();
      if (el.getAttribute('data-rc') || el.getAttribute('data-visaly-unread') || el.value ||
          ['hidden', 'submit', 'button', 'reset', 'image', 'file', 'password', 'checkbox', 'radio'].indexOf(type) >= 0 ||
          !(el.required || el.getAttribute('aria-required') === 'true') || !shown(el) || el.disabled) { return; }
      var name = String((el.labels && el.labels[0] && words(el.labels[0])) || el.getAttribute('aria-label') ||
        el.getAttribute('placeholder') || el.name || 'a required box').replace(/\s*\*\s*$/, '').trim().slice(0, 70);
      el.setAttribute('data-visaly-unread', '1');
      el.style.outline = '2px solid #f59e0b';
      el.style.outlineOffset = '2px';
      out.left.push(name);
      out.reasons[name] = reasonFor({label: name}, 'unread');
    });
  };
  // REPEATING SECTIONS: a form that asks for each job, qualification or course in its own
  // block, with an "Add another" button for the next. Each block gets one entry from the
  // candidate's confirmed profile (data.entries); a job's box for what the role was gets the
  // role's own description, never the achievements list. A date only where the profile has
  // it (a month and year fill dd/mm/yyyy as the 1st of that month; a year alone does not).
  // Blocks the candidate or the site already filled are kept; nothing is ever removed.
  var ADD_MORE = /^\s*\+?\s*(add|new)\b|\badd (another|more|a new|new|an?)\b|\banother (course|job|role|employ|position|qualification|membership|education|entry)/i;
  var NOT_ADD = /submit|save|remove|delete|upload|attach|cancel|next|previous|\bback\b|referee/i;
  var REPEATS = [
    {kind: 'jobs', words: /employ|job|work|position|role|experience|history|career/,
      anchor: /^(job title|position( held| title)?|post( title| held)?|role( title)?|job role|your job title)$/,
      needs: /^(employer|company|organi[sz]ation)( name)?$|^name of (employer|company|organi[sz]ation)$/,
      parts: [[/^(job title|position( held| title)?|post( title| held)?|role( title)?|job role|your job title)$/, 'title'],
        [/^(employer|company|organi[sz]ation)( name)?$|^name of (employer|company|organi[sz]ation)$/, 'company'],
        [/^(city|town|location|place of work|work location)$/, 'city'],
        [/responsibilit|duties|^(role |job )?description|main tasks|what you did/, 'duties'],
        [/(start|from)\b.*\b(end|to)\b/, 'span'],
        [/^(start|from|date started|started|date from|employed from)( date)?$/, 'from'],
        [/^(end|to|date left|finished|date to|employed to|left)( date)?$/, 'to'],
        [/currently|current (job|role|employ|position)|still (work|employ)|i work here|to present/, 'current']]},
    {kind: 'education', words: /education|qualification|degree|school|stud/,
      anchor: /^(qualification|degree|award)( type| title| obtained| gained| level)?$|^(school|university|college|institution|establishment)( name)?$/,
      parts: [[/^(qualification|degree|award)( type| title| obtained| gained| level)?$/, 'qualification'],
        [/^subject and (result|grade)$/, 'subjectresult'],
        [/^(subject|field of study|major|discipline|course of study|course studied)s?$/, 'subject'],
        [/^(result|grade|classification|gpa|cgpa|result obtained)s?$/, 'result'],
        [/^(school|university|college|institution|establishment|organi[sz]ation|place of study|awarding body)( name)?$/, 'school'],
        [/(start|from)\b.*\b(end|to)\b/, 'span'],
        [/^(start|from)( date| year)?$/, 'from'],
        [/^(end|to|completion|graduation)( date| year)?$|^date (achieved|awarded|obtained|completed)$|^year (achieved|awarded|obtained|completed)$/, 'to']]},
    {kind: 'courses', words: /course|training|certific|development/,
      anchor: /^(course|training( course)?)( name| title)?$|^name of (the )?course$/,
      parts: [[/^(course|training( course)?)( name| title)?$|^name of (the )?course$/, 'name'],
        [/^(result|grade|outcome)$/, 'result'],
        [/provider|awarding body|^(organi[sz]ation|institution)( name)?$/, 'provider'],
        [/date|^year$|^when$/, 'date']]}
  ];
  var repeatDone = {};
  var plainLabel = function (f) { return key(f.label).replace(/\b(optional|if applicable)\b/g, ' ').replace(/\s+/g, ' ').trim(); };
  var elOf = function (f) {
    return f.type === 'dateparts' ? byId(f.parts.year !== undefined ? f.parts.year : f.parts.month)
      : f.type === 'radio' ? byId(f.id + ':0') : byId(f.id);
  };
  // the block of one entry: the largest box around its anchor that holds no other anchor and
  // no more boxes than the section's questions (never the whole form)
  var unitOf = function (el, anchors, spec) {
    var best = null;
    for (var n = upOne(el), i = 0; n && n !== document.body && i < 10; n = upOne(n), i += 1) {
      if (anchors.some(function (a) { return a !== el && n.contains(a); })) { break; }
      if (boxCount(n) > spec.parts.length + 4) { break; }
      best = n;
    }
    return best;
  };
  var unitsOf = function (list, spec) {
    var heads = list.filter(function (f) { return spec.anchor.test(plainLabel(f)) && elOf(f); });
    var els = heads.map(elOf);
    var units = [];
    heads.forEach(function (f, i) {
      // one entry's other boxes are not other entries: only the same question again is
      var same = els.filter(function (e, j) { return plainLabel(heads[j]) === plainLabel(f); });
      var unit = unitOf(els[i], same, spec);
      if (!unit || units.some(function (u) { return u.box === unit || u.box.contains(unit) || unit.contains(u.box); })) { return; }
      var inside = list.filter(function (g) { var e = elOf(g); return e && unit.contains(e); });
      if (spec.needs && !inside.some(function (g) { return spec.needs.test(plainLabel(g)); })) { return; }
      units.push({box: unit, head: f, fields: inside});
    });
    return units;
  };
  var addFor = function (unit, spec) {
    for (var n = unit, i = 0; n && n !== document && i < 7; n = upOne(n), i += 1) {
      if (!n.querySelectorAll) { continue; }
      var found = [].slice.call(n.querySelectorAll('button, a, [role=button], input[type=button]')).filter(function (b) {
        var said = words(b) || b.value || b.getAttribute('aria-label') || '';
        return shown(b) && !b.disabled && ADD_MORE.test(said) && !NOT_ADD.test(said) && said.length < 60;
      });
      if (!found.length) { continue; }
      var named = found.filter(function (b) { return spec.words.test(key(words(b) || b.value || b.getAttribute('aria-label'))); });
      if (named.length) { return named[named.length - 1]; }
      var after = found.filter(function (b) { return unit.contains(b) || (unit.compareDocumentPosition(b) & 4); });
      if (after.length && i <= 2) { return after[0]; }
    }
    return null;
  };
  var dateFor = function (el, label, d) {
    if (!d) { return ''; }
    var said = String(el.getAttribute('placeholder') || '') + ' ' + label + ' ' + String(el.getAttribute('aria-label') || '');
    if (el.type === 'date') { return d.m ? d.y + '-' + d.m + '-01' : ''; }
    if (el.type === 'month') { return d.m ? d.y + '-' + d.m : ''; }
    if (/\byyyy\b|\byear\b/i.test(said) && !/\bdd\b|\bmm\b|month|day/i.test(said)) { return d.y; }
    if (/\bmm\W{0,3}yy/i.test(said) && !/\bdd\b/i.test(said)) { return d.m ? d.m + '/' + d.y : ''; }
    return d.m ? '01/' + d.m + '/' + d.y : '';
  };
  var putEntry = async function (f, value, label) {
    var el = elOf(f);
    if (!el || value === undefined || value === null || value === '') { return false; }
    if (f.type === 'dateparts') {
      var ok = false;
      [['year', value.y], ['month', value.m], ['day', value.m ? '1' : '']].forEach(function (p) {
        var sel = f.parts[p[0]] !== undefined && byId(f.parts[p[0]]);
        if (!sel || !p[1] || sel.value) { return; }
        var o = partOption(sel, p[0], p[0] === 'year' ? Number(p[1]) : Number(p[1]));
        if (o) { put(sel, o.value); ok = true; }
      });
      return ok;
    }
    if (f.type === 'checkbox') { if (value === true && !el.checked) { el.click(); } return value === true; }
    if (String(el.value || '').trim()) { return false; }  // never over what is there
    if (typeof value === 'object') { value = dateFor(el, label, value); if (!value) { return false; } }
    if (f.type === 'select') {
      var want = key(value);
      var o = [].slice.call(el.options).filter(function (x) {
        var t = key(x.text);
        return t && (t === want || (t.length > 2 && (t.indexOf(want) === 0 || want.indexOf(t) === 0)));
      })[0];
      if (!o) { return false; }
      put(el, o.value);
      return true;
    }
    if (['text', 'textarea', 'number', 'email', 'tel', 'url', ''].indexOf(f.type) < 0) { return false; }
    put(el, fit(el, String(value)));
    return true;
  };
  var fillUnit = async function (spec, unit, row) {
    var spans = 0, put0 = 0, missed = [];
    for (var i = 0; i < unit.fields.length; i += 1) {
      var f = unit.fields[i], k = plainLabel(f), el = elOf(f);
      if (el) { el.setAttribute('data-visaly-repeat', '1'); mended.add(el); }
      var part = (spec.parts.filter(function (p) { return p[0].test(k); })[0] || [])[1];
      if (!part) { continue; }
      var value = part === 'span' ? (spans++ === 0 ? row.from : (row.current ? null : row.to))
        : part === 'subjectresult' ? [row.subject, row.result].filter(Boolean).join(', ')
        : part === 'current' ? !!row.current
        : part === 'to' && row.current ? null
        : part === 'date' ? row.date
        : row[part];
      if (await putEntry(f, value, f.label)) { put0 += 1; }
      else if (value && el && !String(el.value || '').trim() && f.type !== 'checkbox') { missed.push(f.label); }
    }
    return {filled: put0, missed: missed};
  };
  var fillRepeats = async function () {
    var out = {filled: 0, left: [], reasons: {}, read: false};
    var all = data.entries || {};
    for (var s = 0; s < REPEATS.length; s += 1) {
      var spec = REPEATS[s], rows = all[spec.kind] || [];
      if (!rows.length || repeatDone[spec.kind + location.pathname]) { continue; }
      var units = unitsOf(inspect(), spec);
      out.read = true;  // the page was read again: its boxes are numbered anew
      if (!units.length) { continue; }
      repeatDone[spec.kind + location.pathname] = true;
      var used = [], placed = 0, headPart = spec.parts[0][1];
      for (var r = 0; r < rows.length; r += 1) {
        units = unitsOf(inspect(), spec);
        var mine = function (u) { return used.indexOf(u.box) < 0; };
        var given = units.filter(function (u) {
          var v = elOf(u.head) && elOf(u.head).value;
          return mine(u) && v && key(v) === key(rows[r][headPart]);
        })[0];
        if (given) { used.push(given.box); placed += 1; continue; }  // already there
        var unit = units.filter(function (u) { return mine(u) && !String((elOf(u.head) || {}).value || '').trim(); })[0];
        if (!unit) {
          var last = units[units.length - 1], button = last && addFor(last.box, spec), before = units.length;
          if (!button) { break; }
          trace('repeat-add', spec.kind + ' ' + (r + 1) + ' | ' + String(words(button) || button.value || '').slice(0, 40));
          button.click();
          for (var w = 0; w < 24 && units.length <= before; w += 1) { await wait(250); units = unitsOf(inspect(), spec); }
          unit = units.filter(function (u) { return mine(u) && !String((elOf(u.head) || {}).value || '').trim(); })[0];
          if (!unit) { break; }
        }
        used.push(unit.box);
        var got = await fillUnit(spec, unit, rows[r]);
        out.filled += got.filled;
        placed += 1;
        got.missed.forEach(function (label) {
          var name = label + ' (' + String(rows[r][headPart]).slice(0, 40) + ')';
          out.left.push(name);
          out.reasons[name] = 'your profile has only the year, or this box does not take it: fill it in yourself';
        });
        trace('repeat', spec.kind + ' ' + (r + 1) + ' filled ' + got.filled + ' missed ' + got.missed.length);
      }
      if (placed < rows.length) {
        var more = 'More ' + spec.kind + ' (' + (rows.length - placed) + ')';
        out.left.push(more);
        out.reasons[more] = 'Visaly could not add another block here: add the rest yourself';
      }
      if (spec.kind === 'jobs') {
        (all.gaps || []).forEach(function (gap) {
          var name = 'Work history gap ' + gap;
          out.left.push(name);
          out.reasons[name] = 'your profile has nothing for these dates: add education, a career break or other work yourself';
        });
      }
    }
    return out;
  };
  var step = async function (list, first) {
    trace('step', list.length + (first ? ' first' : ''));
    var repeated = await fillRepeats();
    if (repeated.read) {  // numbered anew, with any blocks added: the same questions, new numbers
      list = marks(inspect()).filter(function (f) { return !handled[mark(f)]; });
    }
    var out = await fillAll(list, first);
    out.filled += repeated.filled;
    repeated.left.forEach(function (name) {
      if (out.left.indexOf(name) < 0) { out.left.push(name); out.reasons[name] = repeated.reasons[name]; }
    });
    trace('filled', out.filled + ' missed ' + out.missed.length + ' gone ' + (out.gone || 0));
    out.missed.slice(0, 14).forEach(function (f) {
      var el = f.id >= 0 && byId(f.id), host = el && el.getRootNode && el.getRootNode().host;
      trace('miss', [f.type, String(f.label || '').slice(0, 48), answers[key(f.label)] ? 'has-answer' : 'no-answer',
        f.tried ? 'tried' : '', (f.options || []).length + ' opts',
        el ? el.tagName + '/' + (el.type || '') + '/' + (el.getAttribute('role') || '') + '/len' + String(el.value || '').length +
          '/' + (shown(el) ? 'shown' : 'hidden') + '/' + (el.disabled ? 'disabled' : '') + '/' + (el.readOnly ? 'ro' : '') : 'no-el',
        host ? 'in ' + host.tagName : ''].join('|'));
    });
    unread(out);
    await operate(out);  // a box unread() found, when its question has an answer
    trace('operated');
    await mendProfile(list);
    var open = out.missed.filter(empty);
    // a list the page set itself from the phone number once it was typed (Greenhouse's
    // "Country" beside the phone box then shows "+44"): done, not left for the candidate
    out.missed.forEach(function (f) {
      var el = f.type === 'listbox' && f.id >= 0 && byId(f.id);
      if (el && !empty(f) && /(^|\s)\+\d{1,4}$/.test(String(shownValue(el) || '').trim())) {
        out.left = out.left.filter(function (n) { return n !== leftName(f); });
        delete out.reasons[leftName(f)];
      }
    });
    trace('open', open.length);
    // each question still open after the first pass, and whether it still looks empty: a box
    // the page set itself (a phone's country list showing "+44") is not empty, nor asked
    out.missed.slice(0, 30).forEach(function (f) {
      var el = f.id >= 0 && byId(f.id);
      trace('open-check', [String(f.label || '').slice(0, 60), f.type, 'empty=' + empty(f),
        el ? 'shown=' + String(shownValue(el) || '').slice(0, 40) : 'no-el'].join('|'));
    });
    if (!open.length || !data.app) {
      // every box took an answer: a page that refuses one only says so now (its own error
      // under the box, "cannot be longer than 4000 characters"), so it is put right here too
      trace('mend-refused');
      await mendRefused(list, out);
      await finalCheck(list, out);
      trace('done', out.filled + ' left ' + out.left.length);
      return out;
    }
    note(['Visaly filled in ' + out.filled + (out.filled === 1 ? ' field' : ' fields') + '.',
      'Finding answers for ' + open.length + ' more ' + (open.length === 1 ? 'question' : 'questions') + '\u2026'], 'ok');
    // short questions first, and the ones that need a written answer after them: a slow
    // essay never holds up a yes or no, and one that fails does not take the others with it
    var long = function (f) { return f.type === 'textarea' || !!f.rich; };
    var groups = [open.filter(function (f) { return !long(f); }), open.filter(long)];
    var busyNow = false;
    for (var g = 0; g < groups.length; g += 1) {
      var group = groups[g];
      if (!group.length) { continue; }
      var reply = await more(group);
      trace('refill', group.length);
      var again = await refill(group, out);
      trace('refilled', again.missed.length);
      var misfits = again.missed.filter(function (f) { return f.tried && empty(f); });
      if (misfits.length && reply && !reply.busy) {
        await more(misfits);
        again = await refill(misfits, out);
      }
      if (!reply || reply.busy) {  // asked again later for what is still open
        waiting = waiting.concat(again.missed.filter(function (f) { return !f.tried; }));
      }
      busyNow = busyNow || !!(reply && reply.busy);
    }
    trace('mend-refused');
    await mendRefused(list, out);
    out.waiting = busyNow ? waiting.length : 0;
    trace('final-check');
    await finalCheck(list, out);  // lists required boxes still empty, after putting back
    trace('done', out.filled + ' left ' + out.left.length);
    out.left.slice(0, 20).forEach(function (name) {  // each question left, the answer Visaly had and why
      var f = list.filter(function (x) { return leftName(x) === name; })[0];
      var had = f ? answers[key(f.label)] : '';
      trace('left', [name.slice(0, 80), had ? 'answer "' + String(had).slice(0, 80) + '"' : 'no answer',
        String((out.reasons || {})[name] || '').slice(0, 120)].join(' | '));
    });
    return out;
  };
  // A required box that is still empty once Visaly is done (its answer was not kept, or a
  // date picker or menu took nothing): listed for the candidate, never behind "filled"
  var unkept = function (list, out) {
    var waits = waiting.map(mark);
    list.forEach(function (f) {
      var name = leftName(f);
      var needed = f.required || /\*\s*$|\(required\)|\brequired\b|\brequis\b|pflichtfeld|verplicht|obligatori/i.test(String(f.label));
      if (f.other || !needed || ['file', 'password', 'checkbox'].indexOf(f.type) >= 0 || !key(f.label) ||
          out.left.indexOf(name) >= 0 || waits.indexOf(mark(f)) >= 0 || !empty(f)) { return; }
      var el = byId(f.type === 'radio' ? f.id + ':0' : f.id);
      if (!el || !shown(el)) { return; }
      el.style.outline = '2px solid #f59e0b';
      el.style.outlineOffset = '2px';
      out.left.push(name);
      out.reasons[name] = reasonFor(f, answers[key(f.label)] ? 'page' : '');
    });
  };

  // ---- What forms teach Visaly (formlearn.py) --------------------------------------------
  // The step-by-step record: for each question its source and outcome, never its answer.
  // Where each answer came from: 'saved' (prepared with the application) or 'asked' (answered
  // while the form was open); Visaly's own writes are told apart from the candidate's.
  var origin = {};
  Object.keys(answers).forEach(function (k) { origin[k] = 'saved'; });
  var learnFirst = learn;
  learn = function (given) {
    Object.keys(given || {}).forEach(function (l) {
      if (String(given[l] == null ? '' : given[l]).trim()) { origin[key(l)] = 'asked'; }
    });
    learnFirst(given);
  };
  var writing = false;
  var putFirst = put, writeFirst = write;
  put = function (el, value) { writing = true; try { putFirst(el, value); } finally { writing = false; } };
  write = function (el, text) { writing = true; try { writeFirst(el, text); } finally { writing = false; } };
  var REASONS = [[/not one of its choices|none of its choices/, 'nomatch'], [/did not take/, 'page'],
    [/suggestions/, 'suggest'], [/could not read/, 'unread'], [/only you know/, 'unknown'],
    [/waiting for the AI/, 'busy'], [/AI could not help|did not answer in time/, 'ai_failed'],
    [/no saved answer/, 'no_answer']];
  var reasonCode = function (text) {
    var hit = REASONS.filter(function (r) { return r[0].test(String(text || '')); })[0];
    return hit ? hit[1] : (text ? 'other' : 'no_answer');
  };
  // a box Visaly filled that the candidate then changes: told once, as "changed"
  var watched = new WeakSet();
  var watchChange = function (el, label, type) {
    if (!el || watched.has(el)) { return; }
    watched.add(el);
    var told = function (e) {
      if (!e.isTrusted || writing) { return; }
      el.removeEventListener('change', told, true);
      ask('/seen', {app: data.app, url: location.href,
        fields: [{label: label, type: type, outcome: 'changed', source: 'candidate'}]});
    };
    el.addEventListener('change', told, true);
  };
  var episode = function (seenNow, list, done) {
    return seenNow.map(function (s) {
      var k = key(s.label), out = Object.assign({}, s);
      var f = list.filter(function (x) { return String(x.label || '').slice(0, 300) === s.label; })[0];
      var name = String(s.label).replace(/^\*|\*\s*$/g, '').trim().slice(0, 70);
      var refused = Object.keys(corrected).some(function (m) { return m.split(':')[1] === k; });
      if (s.left) {
        out.outcome = 'left'; out.source = 'none'; out.reason = reasonCode(done.reasons[name]);
      } else if (answers[k]) {
        out.outcome = refused ? 'refused' : 'filled'; out.source = origin[k] || 'saved';
        if (refused) { out.reason = 'page_error'; }
        if (f && f.type !== 'radio' && f.type !== 'dateparts') { watchChange(byId(f.id), s.label, s.type); }
      } else {
        out.outcome = f && f.value ? 'kept' : 'skip';  // an optional question nobody answered
        out.source = 'none';
      }
      return out;
    });
  };
  // A site where the CV did not go in on earlier forms (trait upload_wait): a little longer
  // before the first file goes in.
  var uploadWaited = false;
  var learnedWait = async function () {
    if (data.upload_wait && !uploadWaited) { uploadWaited = true; await wait(4000); }
  };
  // The operator: a required box the reader could not read (unread above) whose question has
  // an answer. A recipe kept for its kit is tried first; else the AI gets a numbered snapshot
  // of the nodes around it (no values, no scripts) and answers with at most six steps of a
  // fixed language, checked by Visaly. Each step needs its node there and drawn; the box is
  // read back at the end. Anything that does not hold leaves the box to the candidate.
  // Never a password, code, robot check or file.
  var OP_NEVER = /password|passcode|pass code|\bpin\b|\botp\b|one.time|verification code|security code|captcha|robot|human|\bbot\b|sign.?in|log.?in|upload|attach|\bfile\b|resume|\bcv\b/i;
  var opName = function (el) {  // as unread() names it
    return String((el.labels && el.labels[0] && words(el.labels[0])) || el.getAttribute('aria-label') ||
      el.getAttribute('placeholder') || el.name || 'a required box').replace(/\s*\*\s*$/, '').trim().slice(0, 70);
  };
  var opShown = function (el) {
    if (!el.getBoundingClientRect) { return false; }
    var box = el.getBoundingClientRect(), style = getComputedStyle(el);
    return box.width > 0 && box.height > 0 && style.visibility !== 'hidden' && style.display !== 'none';
  };
  var opNodes = function (el) {
    var root = el;
    for (var i = 0; i < 5 && root.parentElement && root.parentElement !== document.body; i += 1) {
      var up = root.parentElement;
      var others = [].slice.call(up.querySelectorAll('input:not([type=hidden]), select, textarea'))
        .filter(function (x) { return x !== el; });
      if (others.length || up.querySelectorAll('*').length > 60) { break; }
      root = up;
    }
    var all = [root].concat([].slice.call(root.querySelectorAll('*'))).filter(function (n) {
      return !n.ownerSVGElement && !/^(script|style|noscript|template|iframe|object|embed)$/i.test(n.tagName);
    }).slice(0, 40);
    return all.indexOf(el) >= 0 ? all : null;
  };
  var opPrefix = function (c) {
    return String(c || '').toLowerCase().replace(/[0-9].*$/, '').replace(/[^a-z_-]/g, '').replace(/[-_]+$/, '').slice(0, 20);
  };
  var opSnap = function (nodes, el) {
    return nodes.map(function (n) {
      var tag = n.tagName.toLowerCase().replace(/[^a-z0-9-]/g, '').slice(0, 30), aria = {};
      [].slice.call(n.attributes).forEach(function (a) {
        if (/^aria-[a-z]{2,20}$/.test(a.name) && a.name !== 'aria-valuenow' && a.name !== 'aria-valuetext') {
          aria[a.name] = String(a.value).replace(/\s+/g, ' ').trim().slice(0, 60);
        }
      });
      var own = [].slice.call(n.childNodes).filter(function (c) { return c.nodeType === 3; })
        .map(function (c) { return c.textContent; }).join(' ').replace(/\s+/g, ' ').trim();
      var boxy = /^(input|textarea|select)$/.test(tag);
      return {tag: tag, role: String(n.getAttribute('role') || '').toLowerCase().replace(/[^a-z]/g, '').slice(0, 20),
        type: (boxy || tag === 'button') ? String(n.type || '').toLowerCase().replace(/[^a-z]/g, '').slice(0, 20) : '',
        aria: aria, text: boxy ? '' : own.slice(0, 60),
        cls: String(typeof n.className === 'string' ? n.className : '').split(/\s+/).filter(Boolean).slice(0, 3)
          .map(function (c) { return c.slice(0, 30); }),
        parent: nodes.indexOf(n.parentElement), hidden: !opShown(n), target: n === el,
        readonly: !!(n.readOnly || n.disabled)};
    });
  };
  // the control's kit: its structure, never its words (formlearn.kit_of works it out the same way)
  var opKit = function (snap) {
    var depth = function (i) { var d = 0; while (snap[i].parent >= 0 && d < 40) { i = snap[i].parent; d += 1; } return d; };
    var sig = snap.map(function (n, i) {
      return [n.tag, n.role, n.type, opPrefix(n.cls[0]), depth(i)].join(':');
    }).join(';');
    var fnv = function (seed) {
      var h = seed >>> 0;
      for (var i = 0; i < sig.length; i += 1) { h = Math.imul(h ^ sig.charCodeAt(i), 16777619) >>> 0; }
      return ('0000000' + h.toString(16)).slice(-8);
    };
    return fnv(0x811c9dc5) + fnv(0x9747b28c);
  };
  var opPress = function (n) {
    if (sends(n) || (n.tagName === 'A' && n.getAttribute('href') && n.getAttribute('href') !== '#')) { return false; }
    n.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true}));
    n.dispatchEvent(new MouseEvent('mousedown', {bubbles: true, cancelable: true, button: 0}));
    n.dispatchEvent(new MouseEvent('mouseup', {bubbles: true, cancelable: true, button: 0}));
    n.click();
    return true;
  };
  var opHolds = function (n, want) {
    var w = key(want), said = key(/^(INPUT|TEXTAREA|SELECT)$/.test(n.tagName) ? n.value : words(n));
    return !!w && (said === w || said.indexOf(w) >= 0);
  };
  var opRun = async function (steps, nodes, el, want) {
    for (var s = 0; s < steps.length; s += 1) {
      var st = steps[s] || {}, n = nodes[st.index];
      if (!n || !n.isConnected) { return false; }
      if (st.do === 'wait_for') {
        for (var w = 0; w < 20 && !opShown(n); w += 1) { await wait(150); }
        if (!opShown(n)) { return false; }
        continue;
      }
      if (st.do === 'verify_value') { if (!opHolds(n, want)) { return false; } continue; }
      if (!opShown(n)) { return false; }  // each step's node is there and drawn
      if (st.do === 'click' || st.do === 'toggle') {
        if (!opPress(n)) { return false; }
      } else if (st.do === 'type' && st.text === 'ANSWER') {
        if (n.readOnly || n.disabled || /^(password|file|hidden)$/i.test(n.type || '')) { return false; }
        if (n.tagName === 'INPUT' || n.tagName === 'TEXTAREA') { put(n, want); }
        else if (n.isContentEditable) { write(n, want); } else { return false; }
      } else if (st.do === 'select_option') {
        var text = st.option === 'ANSWER' ? want : st.option;
        var picks = [n].concat([].slice.call(n.querySelectorAll('*'))).filter(function (x) {
          return opShown(x) && key(words(x)) === key(text);
        });
        if (!picks.length || !opPress(picks[picks.length - 1])) { return false; }  // the innermost
      } else { return false; }
      await wait(250);
    }
    await wait(300);
    return opHolds(el, want);
  };
  var operate = async function (out) {
    if (!data.app) { return; }
    var boxes = deepAll('[data-visaly-unread="1"]').filter(function (el) {
      return !el.getAttribute('data-visaly-op');
    }).slice(0, 3);
    var told = [];
    for (var b = 0; b < boxes.length; b += 1) {
      var el = boxes[b];
      el.setAttribute('data-visaly-op', '1');
      var name = opName(el), nodes = opNodes(el);
      if (OP_NEVER.test(name) || /^(password|file|hidden)$/i.test(el.type || '') || !nodes) { continue; }
      var snap = opSnap(nodes, el), kit = opKit(snap);
      var kind = el.readOnly || el.tagName === 'SELECT' || snap.some(function (n) {
        return n.role === 'option' || n.role === 'radio';
      }) ? 'choice' : 'text';
      var want = answers[key(name)];
      if (!want) {  // asked as any other question: the answer bank, the standing answers, the AI
        var choices = snap.filter(function (n) { return n.text && !n.target && key(n.text) !== key(name); })
          .map(function (n) { return n.text; }).slice(0, 40);
        var said = await askAI('/answer/' + data.app, {fields: [{label: name, type: kind === 'choice' ? 'select' : 'text',
          options: kind === 'choice' ? choices : [], required: true}]}, 200);
        learn(said && said.answers);
        want = answers[key(name)];
      }
      var record = {label: name, type: kind === 'choice' ? 'select' : 'text', kit: kit, required: true, attempts: 0};
      var done = false, how = 'none';
      if (want) {
        var recipe = (data.recipes || {})[kit];
        if (recipe && recipe.steps) {
          record.attempts += 1;
          done = await opRun(recipe.steps, nodes, el, want);
          how = 'learned';
          await ask('/operated/' + data.app, {kit: kit, ok: done, used: 'recipe', host: location.hostname});
        }
        if (!done) {
          note(['Working out a box Visaly cannot read, with the AI…'], 'ok');
          var plan = await askAI('/operate/' + data.app, {label: name, kind: kind, answer: want, nodes: snap,
            kit: kit, host: location.hostname}, 200);
          if (plan && plan.steps && plan.steps.length) {
            record.attempts += 1;
            done = await opRun(plan.steps, nodes, el, want);
            how = 'model';
            await ask('/operated/' + data.app, {kit: kit, ok: done, used: 'ai', host: location.hostname});
          }
        }
      }
      if (done) {
        el.style.outline = '';
        out.left = out.left.filter(function (n) { return n !== name; });
        delete out.reasons[name];
        out.filled += 1;
      }
      record.source = done ? how : 'none';
      record.outcome = done ? 'filled' : 'left';
      record.left = !done;
      record.reason = done ? '' : want ? 'operator_failed' : 'unread';
      told.push(record);
    }
    if (told.length) { ask('/seen', {app: data.app, url: location.href, fields: told}); }
  };
  // A box the card names, found again for a click on its name
  var goTo = function (name, attr) {
    return deepAll('[' + attr + ']').filter(function (x) { return x.getAttribute(attr) === name; })[0] || null;
  };
  // Questions about someone else (a referee, an emergency contact, a manager to contact):
  // the candidate's own name, email, phone or address never goes there, whatever the label.
  var OTHER_WHY = 'about another person: only you can give their details';
  var CONTACT = /\b(name|first name|last name|surname|full name|e ?mail|phone|mobile|telephone|tel|address|street|city|town|post ?code|zip( code)?|linkedin)\b/;
  var OTHER_LABEL = /\breferee|\breference s?\b.{0,20}\b(name|e ?mail|phone|mobile|telephone|address|contact)|\bemergency\b|\bnext of kin\b|\bguardian|\bspouse\b|\breferr(er|ing|ed you)\b|\b(manager|supervisor)( s)?\b.{0,20}\b(name|e ?mail|phone|mobile|telephone|address|contact)/;
  var OTHER_SECTION = /\breferee|^references?\b|\b(professional|personal|character|employment|work) references?\b|\breference (\d|one|two|three|details|contact|information)\b|\bemergency contact|\bnext of kin\b|\b(manager|supervisor)( s)? (details|contact|information)\b|\bcontact (details )?(of|for) (your )?(manager|supervisor|referee)/;
  var aboutOther = function (f) {
    if (f.other !== undefined) { return f.other; }
    var k = key(f.label);
    f.other = !!k && CONTACT.test(k) && (OTHER_LABEL.test(k) || OTHER_SECTION.test(key(context(f).section || '')));
    return f.other;
  };
  // left empty and listed, never filled from the candidate's own answers, never asked of the
  // AI, and what the candidate types there is never kept as their own answer
  var otherPerson = function (f, el, done) {
    if (['file', 'checkbox', 'radio', 'password', 'dateparts'].indexOf(f.type) >= 0 || !aboutOther(f)) { return false; }
    if (f.value) { return true; }  // given already (by the candidate): left as it is
    var section = context(f).section || '';
    var name = leftName(f) + (section && !OTHER_LABEL.test(key(f.label)) ? ' (' + section.slice(0, 40) + ')' : '');
    done.left.push(name);
    done.reasons[name] = OTHER_WHY;
    if (el) {
      el.style.outline = '2px solid #f59e0b';
      el.style.outlineOffset = '2px';
      el.setAttribute('data-visaly-goto', name);
    }
    return true;
  };
  // What Visaly's reply said beyond the answers: which ones the AI wrote (marked on the page
  // for the candidate to check) and why a question is left to the candidate.
  var aiWrote = {}, aiWhy = {};
  (data.ai || []).forEach(function (label) { aiWrote[key(label)] = true; });
  var heard = function (reply) {
    var from = (reply && reply.sources) || {};
    Object.keys((reply && reply.answers) || {}).forEach(function (label) {
      aiWrote[key(label)] = from[label] === 'model';
    });
    Object.keys((reply && reply.why) || {}).forEach(function (label) { aiWhy[key(label)] = String(reply.why[label]); });
  };
  // The final check, once a step is filled: every box Visaly wrote is read again. A value the
  // page wiped or changed while it redrew is written once more; one the page still changes is
  // listed for the candidate, never counted as filled. Required boxes still empty and boxes
  // that show the page's own error are listed too: never "The form is filled in" over them.
  var intended = new Map();  // box -> what Visaly wrote there
  // boxes the candidate typed in themselves (their keys; Visaly's own writing presses none):
  // what they wrote is theirs, never written over or marked as the AI's
  var keyed = new WeakSet();
  document.addEventListener('keydown', function (e) { if (e.isTrusted && e.target) { keyed.add(e.target); } }, true);
  var meant = function (el, value) {
    if (el && value !== undefined && value !== null && String(value) !== '') { intended.set(el, String(value)); }
  };
  var CHANGED = 'the page changed Visaly’s answer: check it and put it right';
  var agrees = function (el, want) {
    var now = String(el.value == null ? '' : el.value);
    if (el.tagName === 'SELECT') {
      var on = el.selectedOptions && el.selectedOptions[0];
      return now === want || (!!on && key(on.text) === key(want));
    }
    var fold = function (s) { return String(s).toLowerCase().normalize('NFKD').replace(/[^\p{L}\p{N}]/gu, ''); };
    if (fold(now) === fold(want)) { return true; }
    var dn = now.replace(/\D/g, ''), dw = String(want).replace(/\D/g, '');
    if (el.type === 'tel' && dn.length >= 7 && dw.length >= 7 && dn.slice(-9) === dw.slice(-9)) { return true; }
    var a = dateOf(now), b = dateOf(want);
    if (a && b && a.year === b.year && a.month === b.month && a.day === b.day) { return true; }
    return now.trim() !== '' && !isNaN(Number(now)) && !isNaN(Number(want)) && Number(now) === Number(want);
  };
  var boxesOf = function (f) {
    if (f.type === 'dateparts') {
      return ['day', 'month', 'year'].map(function (p) { return f.parts[p] !== undefined && byId(f.parts[p]); }).filter(Boolean);
    }
    return [byId(f.type === 'radio' ? f.id + ':0' : f.id)].filter(Boolean);
  };
  var listFor = function (out, f, el, why, wasFilled) {
    var name = leftName(f);
    if (out.left.indexOf(name) >= 0) { return; }
    out.left.push(name);
    out.reasons[name] = why;
    if (wasFilled) { out.filled = Math.max(0, out.filled - 1); }
    if (el) {
      el.style.outline = '2px solid #f59e0b';
      el.style.outlineOffset = '2px';
      el.setAttribute('data-visaly-goto', name);
    }
  };
  var finalCheck = async function (list, out) {
    var off = function () {
      return list.filter(function (f) {
        return !f.other && boxesOf(f).some(function (el) {
          return el.isConnected && intended.has(el) && !keyed.has(el) && !agrees(el, intended.get(el));
        });
      });
    };
    var bad = off();
    if (bad.length) {  // written once more, then given a moment to settle
      bad.forEach(function (f) {
        boxesOf(f).forEach(function (el) {
          if (intended.has(el) && !agrees(el, intended.get(el))) { try { put(el, intended.get(el)); } catch (e) { /* gone */ } }
        });
      });
      await wait(700);
      bad = off();
    }
    bad.forEach(function (f) { listFor(out, f, boxesOf(f)[0], CHANGED, true); });
    unkept(list, out);  // required boxes still empty
    list.forEach(function (f) {  // boxes with an answer that show the page's own error
      if (f.other || ['file', 'password'].indexOf(f.type) >= 0 || !key(f.label) || empty(f)) { return; }
      var el = boxesOf(f)[0];
      if (!el || !el.isConnected || !shown(el)) { return; }
      var error = errorOf(el, f.label);
      if (error) { listFor(out, f, el, 'the form shows an error here: ' + error.slice(0, 140), intended.has(el)); }
    });
    markAI(list, out);
  };
  // Boxes filled with an answer the AI wrote: a quiet blue dashed outline and a note on hover,
  // and their names on the card, for the candidate to check. Never the candidate's own answers.
  var AI_TITLE = 'Written by the AI: check it before you submit';
  var markAI = function (list, out) {
    list.forEach(function (f) {
      var k = key(f.label), want = answers[k];
      if (!aiWrote[k] || !want || f.other || f.type === 'dateparts' || out.left.indexOf(leftName(f)) >= 0 || empty(f)) { return; }
      var el = boxesOf(f)[0];
      if (!el || keyed.has(el)) { return; }
      var ok;
      if (f.type === 'radio') {
        ok = (f.options || []).some(function (o, i) { return isOn(byId(f.id + ':' + i)) && key(o) === key(want); });
        el = el.closest('fieldset, [role=radiogroup], [role=group]') || el;
      } else if (f.type === 'listbox') {
        ok = fitsFor(f.label, want)(shownValue(el));
      } else if (f.type === 'checkbox') {
        ok = !!el.checked;
      } else if (f.rich) {
        ok = key(words(el)) === key(want);
      } else {
        ok = agrees(el, intended.has(el) ? intended.get(el) : want);
      }
      if (!ok) { return; }
      el.style.outline = '2px dashed #3b82f6';
      el.style.outlineOffset = '2px';
      el.setAttribute('title', AI_TITLE);
      el.setAttribute('data-visaly-ai', leftName(f));
    });
  };
  var aiNow = function () {
    var names = deepAll('[data-visaly-ai]').filter(function (x) {
      return x.isConnected && x.getAttribute('data-visaly-left') === null;
    }).map(function (x) { return x.getAttribute('data-visaly-ai'); });
    return names.filter(function (n, i) { return n && names.indexOf(n) === i; });
  };

  if (data.app && data.writer && data.writer.ready === false) { setTrouble(data.writer); }
  note(['Visaly is filling in the form…'], 'ok');
  marks(fields);
  var result = await step(fields, true);
  var filled = result.filled, attached = result.attached, left = result.left;
  var needsCv = result.needsCv;

  // Later questions: a follow-up that appears after an answer, or the next step the candidate
  // moves to. Filled as they appear; what was filled or typed before is left alone.
  var rounds = 0, busy = false;
  var later = setInterval(async function () {
    rounds += 1;
    if (rounds > 1200) { clearInterval(later); return; }  // half an hour
    if (busy || document.visibilityState === 'hidden') { return; }
    busy = true;
    try {
      var now = marks(inspect());
      if (now.some(function (f) { return f.type === 'password'; })) { return; }
      holdUploads();
      await mendProfile(now);
      // the AI was busy or slow: ask again every 15 seconds for what is still empty
      if (waiting.length && rounds % 10 === 0) {
        var open = waiting.filter(function (f) { return byId(f.type === 'radio' ? f.id + ':0' : f.id) && empty(f); });
        waiting = [];
        if (open.length) {
          var reply = await more(open);
          var mine = {filled: 0, left: []};
          var got = await refill(open, mine);
          if (!reply || reply.busy) { waiting = got.missed.filter(function (f) { return !f.tried; }); }
          if (reply && reply.busy && waiting.length && !mine.filled) { waitNote(waiting.length, got.left, got.reasons); }
          if (mine.filled) {
            report(mine.filled, [], got.left, got.reasons, {more: true, waiting: reply && reply.busy ? waiting.length : 0});
          }
        }
      }
      var fresh = now.filter(function (f) { return key(f.label || f.type) && !handled[mark(f)]; });
      if (!fresh.length) { return; }
      var next = await step(fresh, false);
      // the card always says how a new step ended: never left on "Finding answers"
      if (next.filled || next.attached.length || next.left.length) {
        report(next.filled, next.attached, next.left, next.reasons, {more: true, waiting: next.waiting});
      }
    } catch (error) { /* the page is changing: look again */ } finally { busy = false; }
  }, 1500);

  if (!filled && !attached.length) {  // nothing took: never "the form is filled in"
    note(['Visaly could not fill anything on this page.',
      left.length ? 'Every question here is left for you (outlined in orange).'
        : 'The form may be drawn in a way Visaly cannot read yet: fill it in yourself.'], 'warn');
    return {ok: false, filled: 0, attached: [], left: left, reasons: result.reasons || {},
            why: 'Visaly found the form but could not fill any of it.', host: location.hostname, opened: openedWith};
  }
  report(filled, attached, left, result.reasons, {waiting: result.waiting, needsCv: needsCv});
  return {ok: true, filled: filled, attached: attached, left: left, reasons: result.reasons || {}, ai: aiNow(), ai_slow: slowSeen,
          needs_cv: needsCv, driven: navigator.webdriver === true, host: location.hostname, opened: openedWith};
}
