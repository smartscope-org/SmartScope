const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { test } = require('node:test');
const vm = require('node:vm');

const base = readFileSync('static/base.js', 'utf8');
const template = readFileSync(
    'Smartscope/server/frontend/templates/autoscreenViewer/session_page.html', 'utf8'
);

function browser(statuses) {
    const grids = statuses.map((gridStatus, i) => ({
        dataset: { gridStatus, gridId: 'grid' + i }
    }));
    const reports = [];
    const element = { closest: () => element, insertAdjacentHTML() {} };
    const page = vm.createContext({
        window: { location: { href: 'http://localhost/' } }, URL,
        document: {
            getElementById: () => element,
            querySelectorAll: selector => selector.includes('sidebarGrids') ? grids : [],
            querySelector: () => null
        },
        $: () => ({ html() {}, empty() { return this; } }),
        htmx: { process() {}, find() {} },
        createSessionSocket: () => ({ connect() {}, disconnect() {} }),
        csrftoken: 'test', websocketMain() {},
        reportMain() { reports.push(page.currentState.grid_id); },
        bootstrap: { Tab: { getOrCreateInstance: () => ({ show() { page.shown = true; } }) } },
        shown: false, reports
    });
    vm.runInContext(base, page);
    Object.assign(page, {
        async fetchAsync() { return ''; }, async loadSidePanel() {},
        selected() {}, pushState() {}, adjustThirdSection() {}
    });
    return page;
}

test('session clicks preload the first incomplete grid or fall back to the first', async () => {
    for (const [statuses, expected] of [
        [['complete', 'started', ''], ['grid1']],
        [['complete', ''], ['grid1']],
        [['complete', 'complete'], ['grid0']],
        [[], []]
    ]) {
        const page = browser(statuses);
        page.currentState = { session_id: 'old', grid_id: 'previous', tab: 'grid' };
        await page.loadSession('session_id', 'new');
        assert.deepEqual(page.reports, expected);
        assert.equal(page.currentState.grid_id, expected[0]);
        assert.equal(page.currentState.tab, 'session');
        assert.equal(page.shown, false);
    }
});

test('restore loads the explicit grid once and respects the requested tab', async () => {
    for (const tab of ['session', 'grid', undefined]) {
        const page = browser(['started', '']);
        page.currentState = { grid_id: 'grid1', session_id: 's', tab };
        await page.loadSidePanelState();
        assert.deepEqual(page.reports, ['grid1']);
        assert.equal(page.shown, tab !== 'session');
    }
});

test('a late preload cannot replace a manually selected grid', async () => {
    const page = browser(['started', '']);
    let finish;
    page.fetchAsync = url => url.endsWith('grid_id=grid0')
        ? new Promise(resolve => { finish = resolve; }) : '';
    const preload = page.loadReport('grid_id', 'grid0', true, false);
    await page.loadReport('grid_id', 'grid1');
    finish('');
    await preload;
    assert.deepEqual(page.reports, ['grid1']);
    assert.equal(page.currentState.tab, 'grid');
    assert.equal(page.shown, true);
});

test('the log dock starts collapsed and the chevron expands it', () => {
    assert.match(template, /class="log-dock collapsed"/);
    assert.match(template, /class="log-dock-toggle [^"]+"[^>]*aria-expanded="false" title="Expand logs"/);
    const handlers = {};
    const tabs = { addEventListener(type, handler) { handlers[type] = handler; } };
    const button = { closest: () => dock, setAttribute(key, value) { this[key] = value; } };
    const dock = {
        classList: { contains: () => true, toggle(key, value) { dock[key] = value; } },
        querySelector: () => button
    };
    const script = template.split('<script>')[1].split('</script>')[0];
    vm.runInNewContext(script, { document: {
        querySelectorAll: () => [], getElementById: id => id === 'sessionTabs' ? tabs : null
    } });
    handlers.click({ target: { closest: () => button } });
    assert.equal(dock.collapsed, false);
    assert.equal(button['aria-expanded'], 'true');
    assert.equal(button.title, 'Collapse logs');
});
