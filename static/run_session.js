
function sessionNotification(event) {

    switch (event.type) {
        case 'session_logs':
        case 'log_batch':
            loadlogs(event);
            break;
        case 'disk_status':
            systemDiskUpdate(event);
            break;
        case 'session_pause_conf':
            setPause({ pause: event.status === 'pause_set' });
            break;
        case 'session_pause':
            isPaused(event.status === 'signal_send');
            appendActivity(event);
            break;
        case 'session_status':
            updateSessionStatus(event);
            updateSessionStatusPill(event);
            appendActivity(event);
            break;

        default:
            console.warn('Unhandled message type:', event.type, event);
            return; // not a message type this element cares about
    }
}

function appendLine(processType, line, isBacklog = false) {
    const el = document.getElementById(processType); // 'out' or 'proc'
    if (!el) return;

    // clear the "Fetching Logs..." stub the first time real content arrives
    if (el.dataset.stubCleared !== 'true') {
        el.innerHTML = '';
        el.dataset.stubCleared = 'true';
    }

    const atBottom = el.scrollHeight - el.clientHeight <= el.scrollTop + 8;

    const lineEl = document.createElement('div');
    if (isBacklog) lineEl.classList.add('log-backlog');
    lineEl.textContent = '> ' + line;
    el.appendChild(lineEl);

    const MAX_LINES = 1000;
    while (el.children.length > MAX_LINES) {
        el.removeChild(el.firstChild);
    }

    if (atBottom) {
        el.scrollTop = el.scrollHeight;
    }
}

function loadlogs(data) {
    if (data.type === 'session_logs') {
        // single live line
        appendLine(data.process_type, data.line, false);
        return;
    }

    if (data.type === 'log_batch') {
        // backlog array
        for (const entry of data.lines) {
            appendLine(entry.process_type, entry.line, true);
        }
    }
}

function systemDiskUpdate(data) {
    console.log(`Web sockets for session get disk update`)
    const disk = document.getElementById('disk');
    if (!disk) return;

    disk.innerHTML = `Disk usage: ${data.disk_usage[0]} GB total <wbr>| 
                        ${data.disk_usage[1]} GB free <wbr>| 
                        ${data.disk_usage[2]}% full`;
}

async function guarded(el, task, lock) {
    const buttons = [...(lock || [el])];
    const before  = buttons.map(b => b.disabled);
    buttons.forEach(b => b.disabled = true);
    try {
        return await task();
    } catch (err) {
        console.error(err);
    } finally {
        buttons.forEach((b, i) => b.disabled = before[i]); // restore, not force-enable
    }
}

async function togglePause(sessionId) {
    console.log('toggling pause')
    let url = `/api/sessions/${sessionId}/pause_between_grids/`
    const resp = await apifetchAsync(url, { 'pause': '' }, 'PUT', 'Toggling auto-pause');
    setPause(resp)
    console.log('Response:', resp)
}

function isPaused(paused) {
    console.log('Pause message was received')
    const paused_div = document.getElementById('paused')
    if (paused === true) {
        paused_div.classList.remove('hidden')
    } else {
        paused_div.classList.add('hidden')
    }
}

async function forceStart(el, session_id) {
    console.log(el.dataset.action)
    const run_status = await guarded(el, () => sessionControl(el, session_id));
    console.log(run_status)
}

async function forceStaffActions(el, session_id) {
    const action = el.dataset.action;
    console.log(`Running ${action}`)
    const data = await guarded(el, () =>
        apifetchAsync(`/api/sessions/${session_id}/${action}/`, null, 'POST', 'Running ' + action));
    console.log(data)
}

function setPause(data) {
    const pause = document.getElementById('pause')
    if (!pause) return;
    console.log(data.pause)
    const on = data.pause === true;
    pause.classList.toggle('active', on); 
    pause.setAttribute('aria-pressed', on);
}

async function continueRun(el, session_id) {
    const action = el.dataset.action;
    guarded(el, async () => {
        const resp = await apifetchAsync(`/api/sessions/${session_id}/continue_run/`,
                                         { continue: action }, 'PUT', 'Continuing or skipping');
        isPaused(resp);
        console.log('Response: ', resp)
    }, el.closest('#paused').querySelectorAll('button'));
}

async function sessionControl(el, session_id) {
    const all = document.querySelectorAll('#sessionControlsMenu .dropdown-item:not(.item-error)');
    const action = el.dataset.action
    const screen_mode = el.dataset.mode
    // let url = `/api/sessions/${session_id}/run_session/`;
    var r = confirm(`Do you want to ${action} this session?`);
    if (!r) return;

    let ok = false;
    await guarded(el, async () => {
        let requestData = { 'start': action === 'start', 'screening_mode': screen_mode };
        await apifetchAsync(`/api/sessions/${session_id}/run_session/`, requestData, "POST", message=`${action} session`);
        ok = true;
    }, all);
    if (!ok) return;
    all.forEach(b => b.disabled = (b.dataset.action === action));
}

function updateSessionStatus(event) {
    const all = document.querySelectorAll('#sessionControlsMenu .dropdown-item:not(.item-error)');
    const action = event.status === 'running' ? 'start' : 'stop';
    all.forEach(b => b.disabled = (b.dataset.action === action));
}

function updateSessionStatusPill(data) {
    const pill = $('#sessionStatus');

    if (!data || !data.status) {
        pill.css('background-color', '');          // back to the stylesheet default
        return;
    }

    const sessionStatusColorMap = {
        'complete': '#28a745',
        'finished': '#28a745',
        'running':  'var(--bs-primary)',
        'error':    '#dc3545',
        'killed':   'var(--bs-red)',
        'stopped':  'var(--bs-orange)',
    };
    const color = sessionStatusColorMap[data.status] || 'var(--bs-secondary)';
    pill.css('background-color', color)
        .css('border-color', color);
}

function appendActivity(data) {
    const list = document.getElementById('activityTimeline');
    if (!list || !data || !data.status) return;

    const key = `${data.object_type ?? ''}|${data.status}|${data.update_time}`;
    if (list.querySelector(`[data-key="${CSS.escape(key)}"]`)) return;   // already shown (reconnect replay)

    document.getElementById('activityEmpty')?.remove();
    list.querySelector('.is-current')?.classList.remove('is-current');

    const li = document.createElement('li');
    li.className = 'activity-node is-current';
    li.dataset.key = key;
    li.innerHTML =
        '<span class="activity-dot"><i class="bi bi-clock"></i></span>' +
        '<div class="activity-label"></div>' +
        '<div class="activity-time text-body-secondary"></div>';
    li.querySelector('.activity-label').textContent = activityLabel(data);
    li.querySelector('.activity-time').textContent  = formatSessionDate(data.update_time);
    list.appendChild(li);

    list.parentElement.scrollLeft = list.parentElement.scrollWidth;       // keep the newest node in view
}

function activityLabel(data) {
    const type = data.object_type;
    if (!type) {                                         // old-style events: just show the status
        if (data.status === 'signal_send') return 'Session paused';
        if (data.status === 'signal_received') return 'Session resumed';
        if (TERMINAL_STATUSES.includes(data.status)) return `Session finished with status: ${data.status}`
        return `Session status: ${data.status}`;
    }                      

    const parts = type.split(':');
    const xx = parts[0];

    if (xx === 'PR') {                                   // PR:<name>
        const name = parts.slice(1).join(':');
        var process = name ? `process ID: ${name}` : '';
        const state = TERMINAL_STATUSES.includes(data.status) ? 'finished' : 'started';
        return `Session ${state} with status: ${data.status}, ${process}`;
    }

    if (xx === 'GR') {                                   // GR:<S|E>:<name>
        const y = parts[1];
        const name = parts.slice(2).join(':');
        if (y === 'S') return `Grid ${name} is started`;
        if (y === 'E') return `Grid ${name} is completed`;
    }

    return `Session status: ${data.status}`;      // unknown format: fall back rather than show nothing
}

function formatSessionDate(value) {
    if (!value) return '--';
    const date = new Date(value);
    if (isNaN(date.getTime())) return '--';
    return date.toLocaleString('en-CA', { 'localeMatcher': 'lookup', 'hour12': false });
}

function buildDeleteCard(label) {
    const wrap = document.createElement('div');
    wrap.className = 'card';
    wrap.innerHTML = `
        <div class="card-header p-2 d-flex align-items-center justify-content-between">
            <h6 class="mb-0">Delete session</h6>
            <button type="button" class="btn-close btn-sm" data-role="cancel" aria-label="Close"></button>
        </div>
        <div class="card-body p-2">
            Are you sure you want to delete <strong data-role="label"></strong>?
            This cannot be undone.
            <div class="text-danger small mt-2 d-none" data-role="error"></div>
        </div>
        <div class="card-footer p-2 d-flex justify-content-end gap-2">
            <button type="button" class="btn btn-sm btn-secondary" data-role="cancel">Cancel</button>
            <button type="button" class="btn btn-sm btn-danger" data-role="confirm">Delete</button>
        </div>`;
    // textContent (not innerHTML) so a session label can never inject markup
    wrap.querySelector('[data-role="label"]').textContent = label;
    return wrap;
}

function deleteCurrentSession(btn) {
    // second click on the button closes the popover
    const existing = bootstrap.Popover.getInstance(btn);
    if (existing) { existing.hide(); return; }

    const { session_id, session_label } = btn.dataset;
    const card = buildDeleteCard(session_label);

    const pop = new bootstrap.Popover(btn, {
        placement: 'bottom',
        trigger: 'manual',          // we control open/close
        html: true,
        sanitize: false,            // default sanitizer strips <button>
        container: 'body',
        customClass: 'delete-popover',
        content: card,
    });

    const outsideClick = e => {
        const tip = pop.tip;
        if (tip && !tip.contains(e.target) && !btn.contains(e.target)) pop.hide();
    };

    btn.addEventListener('shown.bs.popover', () => {
        // defer so the click that opened it doesn't immediately close it
        setTimeout(() => document.addEventListener('click', outsideClick), 0);
    }, { once: true });

    btn.addEventListener('hidden.bs.popover', () => {
        document.removeEventListener('click', outsideClick);
        pop.dispose();              // next click rebuilds a fresh card
    }, { once: true });

    card.querySelectorAll('[data-role="cancel"]').forEach(b =>
        b.addEventListener('click', () => pop.hide()));

    const confirmBtn = card.querySelector('[data-role="confirm"]');
    const errorEl = card.querySelector('[data-role="error"]');
    const cardButtons = [...card.querySelectorAll('button')];

    confirmBtn.addEventListener('click', async () => {
        errorEl.classList.add('d-none');
        card.querySelectorAll('button').forEach(b => b.disabled = true);

        const result = await guarded(confirmBtn, () =>
            apifetchAsync(
                `/sessions_history/sessions/${session_id}/delete/`,
                null,
                'DELETE',
                `Deleting ${session_label}...`
            ),
            cardButtons
        );
        if (result?.redirect_url) {
            window.location.href = result.redirect_url;   // server says where to go next
            return;
        }
        errorEl.textContent = result?.data?.detail || result?.data?.error
            || 'Could not delete the session. Please try again.';
        errorEl.classList.remove('d-none');
        });

    pop.show();
}