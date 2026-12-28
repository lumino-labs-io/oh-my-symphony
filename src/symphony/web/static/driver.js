// The external operator owns scheduling, checkout state and approval gates.
(() => {
  const phases = {
    design: 'Design',
    build: 'Build',
    eval: 'Evaluation',
    merge: 'Delivery',
    next: 'Next steps',
  };
  const drafts = new Map();
  const priority = ['Unranked', 'Urgent', 'High', 'Medium', 'Low'];
  const byImpact = (a, b) => (a.priority || 5) - (b.priority || 5) || b.score - a.score;
  const inbox = (id) => '#/inbox?id=' + encodeURIComponent(id);
  const artifact = (id, name) =>
    '/control/artifact/' + encodeURIComponent(id) + '/' + encodeURIComponent(name);
  const pending = (d) => d.phase === 'new' || (d.phase === 'next' && !d.running && !d.blocked);

  window.mountDriver = (view, el, markdown, workspace) => {
    const ticket = (id) =>
      workspace()
        ? link(workspace() + '/issue/' + encodeURIComponent(id), id)
        : el('a', { href: inbox(id) }, id);
    const box = (cls, children) => el('div', { class: cls }, children);
    const row = (children) => box('driver-row', children);
    const card = (children) => box('driver-card', children);
    const title = (text) => el('h2', null, text);
    const hint = (text) => el('small', null, text);
    const copy = (text) => box('driver-copy', markdown(text));
    const link = (url, text) =>
      /^https:\/\//i.test(url)
        ? el('a', { href: url, target: '_blank', rel: 'noopener noreferrer' }, text + ' ↗')
        : hint(text);
    const button = (text, fn, primary = false) =>
      el(
        'button',
        { type: 'button', class: 'btn btn-sm' + (primary ? ' btn-primary' : ''), onClick: fn },
        text,
      );
    const fold = (label, children, open = false) =>
      el('details', { open }, [el('summary', null, label), ...children]);
    const notice = el('div', { class: 'driver-notice', role: 'status' }, 'Connecting to driver…');
    const content = el('fieldset', { class: 'driver-content' });
    const page = box('driver-page', [notice, content]);
    view.append(page);
    let closed = false,
      busy = false,
      version = '',
      generation = 0,
      current,
      timer;
    let selected = new URLSearchParams(location.hash.split('?')[1]).get('ticket') || '';
    let chosen,
      historyId = '',
      past;
    const show = (text) => {
      notice.textContent = text;
    };
    const signal = (message) => {
      if (localStorage.driverNotify === 'on' && window.Notification?.permission === 'granted') {
        try {
          new Notification('Symphony', { body: message, tag: 'driver-review' });
        } catch {
          /* mobile */
        }
      }
    };

    function transcript(d) {
      const items = d.messages.map((m) =>
        box('driver-message', [
          row([el('strong', null, m.who), hint(new Date(m.at * 1000).toLocaleString())]),
          copy(m.text),
        ]),
      );
      if (!items.length) return hint('Waiting for the first driver report.');
      let n = items.length - 1;
      while (n > 0 && d.messages[n].who === 'Driver' && d.messages[n - 1].who === 'Driver') n--;
      const latest = items.splice(n);
      return card([items.length > 0 ? fold('Earlier messages · ' + items.length, items) : null, ...latest]);
    }

    function review(d) {
      const g = d.github;
      const nodes = [];
      if (d.pr)
        nodes.push(
          card([
            row([
              link(d.pr, 'PR #' + d.pr.split('/').pop()),
              hint(g.state || 'GitHub'),
              hint(d.published?.slice(0, 9)),
            ]),
            el(
              'strong',
              null,
              [
                g.ci ? 'CI · ' + g.ci : 'Checks unknown',
                g.threads ? g.threads + ' open threads' : '',
                g.changes ? 'Changes requested' : '',
                g.incomplete ? 'Partial status' : '',
              ]
                .filter(Boolean)
                .join(' · '),
            ),
            row([link(d.pr + '/files', 'Files'), link(d.pr + '/checks', 'Checks')]),
          ]),
        );
      if (d.media?.length)
        nodes.push(
          card([
            title('Walkthrough'),
            ...d.media.map((name) => {
              const src = artifact(d.id, name);
              return name.endsWith('.webm')
                ? el('video', { src, controls: true, preload: 'metadata' })
                : el(
                    'a',
                    { href: src, target: '_blank', rel: 'noopener' },
                    el('img', { src, alt: name, loading: 'lazy' }),
                  );
            }),
          ]),
        );
      const related = new Map(d.related.map((i) => [i.identifier, i.title]));
      if (related.size) {
        const ids = new Set([...(d.waves || []).flat(), ...related.keys()]);
        nodes.push(
          card([
            title('Epic scope · ' + related.size),
            ...[...ids].map((id) => {
              const deps = d.edges?.[id] || [];
              const status = d.verified?.includes(id)
                ? 'Reviewed'
                : d.holds?.[id] ||
                  (d.running && (d.current === id || d.workers.some((w) => w.id === id))
                    ? 'Working'
                    : deps.length
                      ? 'After ' + deps.join(', ')
                      : 'Planned');
              return box('driver-issue', [row([ticket(id), hint(String(status))]), related.get(id)]);
            }),
          ]),
        );
      }
      if (d.sources.length)
        nodes.push(
          card(
            fold(
              'Planning sources · ' + d.sources.length,
              d.sources.map((s) => row(link(s.url, s.title))),
            ),
          ),
        );
      return nodes;
    }

    function picker(issues, input, assign) {
      const roots = issues.filter((i) => !i.parent).sort(byImpact);
      const select = el('select', { 'aria-label': 'Epic or standalone issue' }, [
        el('option', { value: '' }, 'Choose an epic or ticket…'),
        ...roots.map((i) =>
          el(
            'option',
            { value: i.identifier, disabled: !i.available },
            [priority[i.priority], i.identifier, i.title, !i.available ? 'Owned or in review' : '']
              .filter(Boolean)
              .join(' · '),
          ),
        ),
      ]);
      select.value = selected;
      const body = box('driver-selection');
      function update() {
        const item = roots.find((i) => i.identifier === selected);
        input.value = drafts.get('pick:' + selected) || '';
        assign.disabled = !item?.available;
        if (!item)
          return body.replaceChildren(
            hint(
              selected
                ? 'Ticket unavailable. Choose another assignment.'
                : 'The Linear description supplies the goal.',
            ),
          );
        const children = issues.filter((i) => i.parent === selected).sort(byImpact);
        const allowed = children.filter((i) => i.available).map((i) => i.identifier);
        const all = () => {
          chosen = new Set(allowed);
        };
        if (!chosen) all();
        chosen = new Set(allowed.filter((id) => chosen.has(id)));
        const count = hint('');
        function summary() {
          const missing = new Set(
            children
              .filter((i) => chosen.has(i.identifier))
              .flatMap((i) => i.blockers || [])
              .filter((id) => !chosen.has(id)),
          );
          count.textContent =
            chosen.size +
            ' of ' +
            children.length +
            ' selected · ' +
            (missing.size ? 'Waiting on ' + [...missing].join(', ') : 'Dependency order');
          assign.disabled = !item.available || !chosen.size;
        }
        const lines = children.map((i) =>
          el('label', { class: 'driver-choice' }, [
            el('input', {
              type: 'checkbox',
              disabled: !i.available,
              checked: chosen.has(i.identifier),
              onChange: (e) => {
                if (e.target.checked) chosen.add(i.identifier);
                else chosen.delete(i.identifier);
                summary();
              },
            }),
            box('', [
              i.identifier + ' · ' + i.title,
              hint(
                !i.available
                  ? 'Owned or in review'
                  : i.blockers?.length
                    ? 'After ' + i.blockers.join(', ')
                    : i.state,
              ),
            ]),
          ]),
        );
        if (children.length) {
          summary();
          lines.unshift(
            row([
              button('Select full epic', () => {
                all();
                update();
              }),
              count,
            ]),
          );
        }
        body.replaceChildren(
          row([el('a', { href: inbox(selected) }, selected), item.title]),
          ...lines,
          fold('Linear brief', [copy(item.description || item.title)], true),
        );
      }
      select.onchange = () => {
        selected = select.value;
        chosen = null;
        update();
      };
      update();
      return card([title('Assign work'), select, body]);
    }

    async function send(path, payload, clearKey) {
      if (busy || closed || content.disabled) return;
      busy = true;
      generation++;
      content.disabled = true;
      show('Sending…');
      try {
        const res = await fetch('/control/' + path, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-Symphony-Action': '1' },
          body: JSON.stringify(payload),
        });
        if (!res.ok) {
          if (res.status === 409) throw Error((await res.json()).error);
          throw Error(
            res.status === 413
              ? 'Message too long.'
              : 'Action unconfirmed. Check the latest state before retrying.',
          );
        }
        const data = await res.json();
        if (clearKey) drafts.delete(clearKey);
        if (payload.op === 'assign') {
          selected = '';
          chosen = null;
        }
        if (!closed) {
          version = '';
          render(data);
          page.scrollTop = 0;
          show('');
        }
      } catch (err) {
        if (!closed) {
          show(err.message);
          version = '';
        }
      } finally {
        busy = false;
        content.disabled = !version;
        if (!version && !closed) refresh();
      }
    }

    function workflow(d, issues) {
      const pick = pending(d);
      const key = () => (pick ? 'pick:' + selected : d.id);
      const input = el('textarea', {
        rows: 3,
        maxlength: 6000,
        'aria-label': 'Message to driver',
        placeholder: pick
          ? 'Optional notes for the driver…'
          : 'Answer the driver or describe what should change…',
        onInput: (e) => drafts.set(key(), e.target.value),
      });
      input.value = drafts.get(key()) || '';
      const actions = row([]);
      const parts = [];
      function add(op, label, primary = false, confirmText = '') {
        const control = button(
          label,
          () => {
            const text = input.value.trim();
            if (['reply', 'answer'].includes(op) && !text) {
              show('Write a message first.');
              input.focus();
              return;
            }
            if (text && ['approve', 'deliver', 'retry', 'refresh_plan', 'expand'].includes(op)) {
              show('Send your feedback first or clear it before proceeding.');
              input.focus();
              return;
            }
            if (confirmText && !window.confirm(confirmText)) return;
            send(
              'driver',
              { op, rev: d.rev, sha: d.published, text, ticket: selected, children: [...(chosen || [])] },
              ['assign', 'answer', 'reply', 'feedback', 'archive'].includes(op) ? key() : null,
            );
          },
          primary,
        );
        actions.append(control);
        return control;
      }
      if (pick) parts.push(picker(issues, input, add('assign', 'Send to driver', true)));
      else if (d.running) {
        if (!d.merged && !d.stop)
          add(
            'stop',
            d.phase === 'merge' ? 'Cancel pending merge' : 'Stop all workers',
            false,
            'Stop this assignment and its active workers?',
          );
        else actions.append(hint(d.stop ? 'Stopping…' : 'Preparing recommendations…'));
      } else if (d.merged) {
        if (d.blocked) add('retry', 'Retry recommendations', true);
      } else {
        if (d.phase === 'design') {
          if (!d.blocked)
            add(
              'approve',
              'Approve design & start work',
              true,
              'Approve this design and begin implementation?',
            );
          add('reply', 'Send reply', d.blocked);
          if (
            issues.some(
              (i) =>
                i.parent === d.ticket && i.available && !d.related.some((c) => c.identifier === i.identifier),
            )
          )
            add('expand', 'Plan full epic');
          add('refresh_plan', 'Refresh plan');
        } else {
          if (d.blocked) {
            add(
              'reply',
              'Send instructions & rework',
              true,
              'Return to implementation with these instructions?',
            );
            add('answer', 'Ask only (read-only)');
          }
          if (!d.blocked && d.phase === 'eval' && d.published)
            add(
              'deliver',
              'Approve evaluation & merge after CI',
              true,
              'Mark ' +
                d.pr +
                ' ready and squash merge ' +
                d.published +
                ' into main after CI passes? This may deploy.',
            );
          if (!d.blocked)
            add('reply', 'Request changes', false, 'Return to implementation with this feedback?');
        }
        if (d.blocked)
          add(
            'retry',
            d.phase === 'merge' ? 'Retry merge after CI' : 'Retry current step',
            false,
            d.phase === 'merge' ? 'Retry the approved merge after CI?' : '',
          );
        if (d.pr) add('feedback', 'Apply GitHub feedback', false, 'Start work on GitHub review feedback?');
      }
      if (!d.running && !pick)
        add(
          'archive',
          'Archive',
          false,
          'Archive this assignment and free the driver for new work? The checkout is preserved.',
        );
      const help =
        d.blocked && d.phase !== 'design' && !d.merged
          ? 'Send instructions to change the implementation. Ask only leaves work paused. Retry repeats this step without new instructions.'
          : d.phase === 'eval' && !d.running
            ? 'Approval marks the PR ready and authorizes a squash merge after CI passes.'
            : '';
      parts.push(card([help ? hint(help) : null, !d.running && (!d.merged || pick) ? input : null, actions]));
      return parts;
    }

    function operations(data) {
      const toggle = (path, label) =>
        button(label, () => {
          if (confirm(label + ' for the scheduler? This does not stop active jobs.')) send(path, {});
        });
      const controls = [
        toggle(data.paused ? 'resume' : 'pause', data.paused ? 'Resume launches' : 'Pause launches'),
        toggle(
          data.polling ? 'stop' : 'start',
          data.polling ? 'Stop Linear polling' : 'Start Linear polling',
        ),
      ];
      if (window.Notification)
        controls.push(
          button(localStorage.driverNotify === 'on' ? 'Mute alerts' : 'Notify while open', async (e) => {
            const enabled =
              localStorage.driverNotify !== 'on' && (await Notification.requestPermission()) === 'granted';
            localStorage.driverNotify = enabled ? 'on' : 'off';
            e.target.textContent = enabled ? 'Mute alerts' : 'Notify while open';
            if (Notification.permission === 'denied') show('Notifications are blocked in browser settings.');
          }),
        );
      return card([
        title('Operations'),
        hint(
          [
            data.paused ? 'Launches paused' : 'Launches enabled',
            data.polling ? 'Linear polling on' : 'Linear polling off',
          ].join(' · '),
        ),
        row(controls),
        ...(data.windows || []).map((w) =>
          hint(
            w.windowDurationMins / 60 +
              'h · ' +
              w.usedPercent +
              '% used · resets ' +
              new Date(w.resetsAt * 1000).toLocaleString(),
          ),
        ),
      ]);
    }

    function render(data) {
      const live = data.epic;
      const next = JSON.stringify([
        workspace(),
        data.windows,
        live,
        data.paused,
        data.polling,
        data.issues,
        historyId,
        past,
      ]);
      if (next === version) return;
      if (current?.running && !live.running && current.id === live.id)
        signal(live.ticket + ' · Review needed');
      const d = past || live;
      const active = document.activeElement;
      const focus = content.contains(active) && active.tagName === 'TEXTAREA';
      const scroll = page.scrollTop;
      const opened = [...content.querySelectorAll('details[open]')].map((n) => n.firstChild.textContent);
      const timeline = box(
        'driver-phases',
        Object.entries(phases).map(([id, label], i) =>
          el('span', { 'aria-current': id === d.phase ? 'step' : null }, i + 1 + '  ' + label),
        ),
      );
      const status = past
        ? 'Archived'
        : d.running
          ? 'Working'
          : d.blocked
            ? 'Needs input'
            : pending(d)
              ? 'Ready'
              : 'Review needed';
      const header = box('driver-heading', [
        row([
          el('strong', { class: 'driver-status' }, status),
          d.phase !== 'new' ? ticket(d.ticket) : null,
          data.paused ? hint('Launches paused') : null,
          past
            ? button('Back to live driver', () => {
                past = null;
                historyId = '';
                render(data);
                page.scrollTop = 0;
              })
            : null,
        ]),
        el('h1', null, d.phase === 'new' ? 'Start an assignment' : d.title),
        timeline,
      ]);
      const main = [],
        side = [];
      if (!past && !pending(d) && selected && selected !== d.ticket) {
        main.push(
          card([
            title('Selected · ' + selected),
            hint(
              'The driver handles one epic at a time. Finish or archive the current assignment to assign this ticket.',
            ),
          ]),
        );
      }
      if (d.phase !== 'new') main.push(transcript(d));
      if (!past) main.push(...workflow(live, data.issues));
      if (d.phase !== 'new') side.push(...review(d));
      if (!past) side.push(operations(data));
      const history = (live.history || []).filter((id) => id !== live.id || live.phase === 'new');
      if (history.length)
        side.push(
          card(
            fold(
              'Past assignments · ' + history.length,
              history.map((id) =>
                button(id, async () => {
                  historyId = id;
                  try {
                    const res = await fetch(artifact(id, 'history.json'));
                    if (!res.ok) throw Error();
                    const snapshot = await res.json();
                    if (!closed && historyId === id) {
                      past = snapshot;
                      render(data);
                      page.scrollTop = 0;
                    }
                  } catch {
                    show('Unable to load this assignment.');
                  }
                }),
              ),
            ),
          ),
        );
      content.replaceChildren(
        header,
        box('driver-grid', [box('driver-main', main), box('driver-side', side)]),
      );
      for (const n of content.querySelectorAll('details'))
        if (opened.includes(n.firstChild.textContent)) n.open = true;
      if (focus && live.id === current?.id) {
        const input = content.querySelector('textarea');
        if (input) {
          input.focus({ preventScroll: true });
          input.setSelectionRange(active.selectionStart, active.selectionEnd);
        }
      }
      current = live;
      version = next;
      page.scrollTop = scroll;
    }

    async function refresh() {
      if (busy || closed) return;
      const seq = ++generation;
      const controller = new AbortController();
      const timeout = setTimeout(() => controller.abort(), 15000);
      try {
        const res = await fetch('/control/state', { signal: controller.signal, cache: 'no-store' });
        if (!res.ok) throw Error();
        const data = await res.json();
        if (closed || seq !== generation) return;
        render(data);
        content.disabled = false;
        if (notice.textContent.startsWith('Connecting') || notice.textContent.startsWith('Disconnected'))
          show('');
      } catch {
        if (seq === generation && !closed) {
          content.disabled = true;
          show('Disconnected. Actions disabled until the driver reconnects.');
        }
      } finally {
        clearTimeout(timeout);
      }
    }
    async function poll() {
      await refresh();
      if (!closed) timer = setTimeout(poll, 5000);
    }
    poll();
    return () => {
      closed = true;
      clearTimeout(timer);
    };
  };
})();
