var url = window.location.href;
var currentState = new Object
let sessionSocket = null;
let sessionRequest = 0;
let reportRequest = 0;



var pathname = new URL(url).pathname;

path = pathname.split('/')

function delay(fn, ms) {
    let timer = 0
    return function(...args) {
      clearTimeout(timer)
      timer = setTimeout(fn.bind(this, ...args), ms || 0)
    }
  }

function getCsrfToken() {
    var name = "csrftoken";
    var cookies = document.cookie.split(";");
    for (var c of cookies) {
        c = c.trim();
        if (c.startsWith(name + "=")) {
            return decodeURIComponent(c.substring(name.length + 1));
        }
    }
    try { return JSON.parse(document.body.getAttribute('hx-headers'))['X-CSRFToken'] || ""; }
    catch (e) { return ""; }
}

function selected() {
    $('.list-group-item.active', '#sidebar-container').removeClass('active');
    for (const [key, val] of Object.entries(currentState)) {
        // console.log(`${key}, ${val}`)
        if (['group', 'session_id', 'grid_id'].includes(key) && val !== undefined) {
            $(`#${val}`).addClass('active')
        }
    }
}



async function loadSidePanelState() {
    await loadSidePanel(null, null, false)
    const { group, session_id, grid_id } = currentState;
    if (group) await loadSidePanel('group', group, false);
    if (session_id) {
        await loadSession('session_id', session_id, false, grid_id);
    }
}

function pushState() {
    var string = "?"
    for (const [key, value] of Object.entries(currentState)) {
        string += `${key}=${value}&`;
    }
    window.history.replaceState(currentState, document.title, pathname + string)
}

function updateFullMeta(data) {
    console.log(data)
    fullmeta = {
        ...fullmeta, ...data,
        atlas: { ...fullmeta.atlas, ...data.atlas },
        squares: { ...fullmeta.squares, ...data.squares },
        holes: { ...fullmeta.holes, ...data.holes }
    }
    console.log(fullmeta)
}

(function() {
    const idGen = () => {
        return Math.floor((1 + Math.random()) * 0x10000)
            .toString(16)
            .substring(1);
    }

    const createLoadingMessage = (message) => {
        let id = idGen()
        $('#loadingMessages').append(
            `<div class="notification d-inline-flex justify-content-end">
                <div id="${id}" class="alert mb-0 mt-1 alert-primary fade show" role="alert">
                    <span>${message}</span>
                </div>
            </div>`)
        return id
    }

    const processLoadingMessage = (response, id) => {
        let elem = $(`#loadingMessages [id="${id}"]`)
        if (response.ok) {
            elem.removeClass('alert-primary').addClass('alert-success')
            setTimeout(function() {
                $(`#loadingMessages [id="${id}"]`).alert('close');
                $(`#loadingMessages [id="${id}"]`).parent().remove()
            }, 2000);
        } else {
            elem.removeClass('alert-primary').addClass('alert-danger')
        }
    }

    window.createLoadingMessage = createLoadingMessage;
    window.processLoadingMessage = processLoadingMessage;
})()

function createHTMXloadingMessage(event, message) {
    console.log('Creating htmx loading message')
    messageID = createLoadingMessage(message)
    event.target.setAttribute('messageid', messageID)
}
function applyTagFilter() {
      currentState['sample_type_tag'] = Array.from(document.querySelectorAll('.filter-sample-type:checked')).map(e => e.value)
      currentState['project_tag'] = Array.from(document.querySelectorAll('.filter-project:checked')).map(e => e.value)
      loadSidePanel('group', currentState['group'])
      $('#sidebarGrids').html('')
      bootstrap.Dropdown.getOrCreateInstance(document.querySelector('.bi-funnel')).hide()
}

function clearTagFilter() {
    currentState['sample_type_tag'] = []
    currentState['project_tag'] = []
    for (const e of document.querySelectorAll('.filter-sample-type, .filter-project')) { e.checked = false }
    loadSidePanel('group', currentState['group'])
    $('#sidebarGrids').html('')
}

function createLongHTMXloadingMessage(event,message) {
    console.log('Creating long htmx loading message')
    messageID = createLoadingMessage(message)
    event.target.setAttribute('messageid', messageID)
    // event.target.setAttribute('hx-target', `#${messageID}`)
    event.target.setAttribute("hx-vals", JSON.stringify({message_id:messageID}))
}

function processHTMXloadingMessage(event) {
    console.log('Processing htmx loading message')
    const responseCode = event.detail.xhr.status;
    const response = {ok: responseCode < 400}
    processLoadingMessage(response, event.target.getAttribute('messageid'))
}

async function fetchAsync(url, message='alert') {
    let id = createLoadingMessage(message)
    let response = await fetch(url);
    processLoadingMessage(response,id)
    const contentType = response.headers.get("content-type");
    if (contentType && contentType.indexOf("application/json") !== -1) {
        return response.json()
    } else {
        return response.text()
    }
};


async function apifetchAsync(url, dict, method, message='alert!') {
    const content = {
        method: method,
        headers: {
            'X-CSRFToken': getCsrfToken(),
            'Accept': 'application/json',
            'Content-Type': 'application/json',
            'mode': 'same-origin'
        },
        signal: AbortSignal.timeout(120000)
    }
    let id = createLoadingMessage(message)
    if (dict != null) {
        content.body = JSON.stringify(dict)
    }
    let response = await fetch(url, content);
    processLoadingMessage(response,id)
    const text = await response.text();
    if (!text) return null;                              // e.g. 204 No Content
    try {
        return JSON.parse(text);
    } catch (e) {
        throw new Error(`${message}: server returned invalid JSON: ${e}`);
    }
};

function pickHex(color1, color2, min, max, val) {
    var value = (val - min) / (max - min)
    var p = Math.min.apply(null, [1, value]);
    console.log(value, p)
    var w = p * 2 - 1;
    var w1 = (w / 1 + 1) / 2;
    var w2 = 1 - w1;
    var rgb = [Math.round(color1[0] * w1 + color2[0] * w2),
    Math.round(color1[1] * w1 + color2[1] * w2),
    Math.round(color1[2] * w1 + color2[2] * w2)];
    return rgb;
}

function arrayRemove(arr, value) {

    return arr.filter(function (ele) {
        return ele != value;
    });
}

async function updateTarget(type, ids, key, new_value, useAPI = false) {
    console.log(`UPDATING ${type}, ${ids}, ${key} to ${new_value}`)

    var dict = {}
    dict['key'] = key
    dict['new_value'] = new_value
    dict['type'] = type
    dict['ids'] = ids
    console.log(dict)
    var url = `/api/updatetargets/`
    if (socket !== null) {
        if (socket.readyState !== WebSocket.OPEN) {
            console.log('Websocket closed, cannot run update')

        } else {
            console.log('Using websocket')
            return await websocketSend('update.target', dict)
        }
    }
    if (useAPI) {
        console.log('Running api')
        return await apifetchAsync(url, dict, "PATCH")
    }
}

function checkState() {

    var state = url.match(/([a-zA-Z_]+)=([a-zA-Z0-9-_%]*)/g)
    if (state != null) {
        for (i in state) {
            var split = state[i].split('=')
            currentState[split[0]] = split[1]
        }
    }
    console.log(currentState)
}

async function loadSidePanel(requestfield = null, val = null, push = true) {
    var loadinto = 'sidebarGroups'
    var url = "/api/sidepanel/"
    var params = []
    if (requestfield !== null) {
        params.push(`${requestfield}=${val}`)
        currentState[requestfield] = val
        loadinto = 'sidebarSessions'
        if (currentState[requestfield] && currentState[requestfield] != val) {
            console.log('Resetting hole and square state')
            delete currentState['grid_id']
            delete currentState['tab']
            delete currentState['hole']
            delete currentState['square']
            delete currentState['squareMethod']
            delete currentState['squareDisplayType']
            delete currentState['atlasMethod']
            delete currentState['atlasDisplayType']
        }
    }
    if (currentState['own_sessions'] !== undefined) {
        params.push(`own_sessions=${currentState['own_sessions']}`)
    }
    for (const v of (currentState['sample_type_tag'] || [])) { params.push(`sample_type_tag=${v}`) }
    for (const v of (currentState['project_tag'] || [])) { params.push(`project_tag=${v}`) }
    if (params.length > 0) {
        url += '?' + params.join('&')
    }

    console.log(url, push)
    let models = await fetchAsync(url, message=`Loading ${requestfield}.`)
    $(`#${loadinto}`).html(models)
    toggleSearchBar(loadinto)
    adjustThirdSection()

    if (push) {
        pushState()
        selected()
    }
}

function toggleSearchBar(sectionId) {
    const $section = $(`#${sectionId}`)
    const $search = $section.siblings('.position-relative')
    // console.log(sectionId, $section.find('a').length, $search.length)
    if ($section.find('a').length > 3) {
        $search.show()
    } else {
        $search.hide()
    }
}

function adjustThirdSection() {
    const $sections = $('.sidebar-section');
    const $third = $sections.eq(2);
    const $container = $('#sidebar-container');
    
    const containerHeight = $container.innerHeight();
    const firstHeight = $sections.eq(0).outerHeight(true);
    const secondHeight = $sections.eq(1).outerHeight(true);
    const resizersHeight = $('.section-resizer').toArray()
                            .reduce((sum, el) => sum + $(el).outerHeight(true), 0);
    
    const remaining = containerHeight - firstHeight - secondHeight - resizersHeight;
    
    if (remaining > 0) {
        const headerHeight = $third.find('li').outerHeight(true) || 0;
        const scrollMaxHeight = remaining - headerHeight;
        if (scrollMaxHeight > 0) {
            $third.find('#sidebarGrids')
                  .css('max-height', scrollMaxHeight + 'px');
        }
    }
}

async function loadSession(requestfield, val, push = true, restoredGridId = null) {
    const request = ++sessionRequest;
    var sidepanel_url = "/api/sidepanel/"
    var session_url = `/api/sessionrun/?session_id=${val}`
    var params = [`${requestfield}=${val}`]
    for (const v of (currentState['sample_type_tag'] || [])) { params.push(`sample_type_tag=${v}`) }
    for (const v of (currentState['project_tag'] || [])) { params.push(`project_tag=${v}`) }
    if (params.length > 0) {
        sidepanel_url += '?' + params.join('&')
    }

    console.log(sidepanel_url, session_url, push);
    const [mainHtml, gridsHtml] = await Promise.all([
        fetchAsync(session_url, message=`Loading ${requestfield}.`),
        fetchAsync(sidepanel_url, message=`Loading grid panel.`),
    ]);

    if (request !== sessionRequest) return;
    reportRequest++; // Ignore pending grid responses from the previous workspace.
    if (sessionSocket) { sessionSocket.disconnect(); sessionSocket = null; }
    if (!restoredGridId || currentState.session_id != val) {
        console.log('Resetting hole and square state')
        delete currentState['grid_id']
        delete currentState['tab']
        delete currentState['hole']
        delete currentState['square']
        delete currentState['squareMethod']
        delete currentState['squareDisplayType']
        delete currentState['atlasMethod']
        delete currentState['atlasDisplayType']
    }

    
    var isNotFound = typeof mainHtml === 'string' && mainHtml.indexOf('data-report-not-found') !== -1;
    if (isNotFound) {
        delete currentState[requestfield]
        $(`#main`).html(mainHtml)
        if (push) { pushState(); selected(); }
        return;
    }

    currentState[requestfield] = val
    if (!restoredGridId) currentState.tab = 'session';
    $(`#sidebarGrids`).html(gridsHtml)
    $(`#main`).html(mainHtml)
    if (push) { pushState(); selected(); }
    adjustThirdSection()
    // initBootstrapWidgets(document.getElementById('sessionBar')); 
    htmx.process(htmx.find(`#main`))

    sessionSocket = createSessionSocket(val, {
        onMessage: function (event) {
            sessionNotification(event);
        },
    });
    sessionSocket.connect();
    console.log(`Web sockets for session updates was created!`)

    if (restoredGridId) {
        await loadReport('grid_id', restoredGridId, push, currentState.tab !== 'session');
        return;
    }

    // The sidebar is filtered and ordered by grid position.
    const grids = Array.from(document.querySelectorAll('#sidebarGrids [data-grid-status]'));
    const grid = grids.find(item => item.dataset.gridStatus !== 'complete') || grids[0];
    if (grid) await loadReport('grid_id', grid.dataset.gridId, push, false);
}

async function loadReport(requestfield = null, id = null, push = true, activate = true) {
    const request = ++reportRequest;
    console.log(`Loading report for grid: ${requestfield}, ${id}, ${push}`)
    
    console.log('Previous grid:', currentState.grid_id)
    if (currentState.grid_id && currentState.grid_id != id) {
        console.log('Resetting hole and square state')
        delete currentState['hole']
        delete currentState['square']
        delete currentState['squareMethod']
        delete currentState['squareDisplayType']
        delete currentState['atlasMethod']
        delete currentState['atlasDisplayType']
    }
    const sessionBtn = document.getElementById('tab-btn-session');
    if (!sessionBtn) return;
    const sessionItem = document.getElementById('tab-btn-session').closest('li');
    const panes = document.getElementById('workspaceContent');

    if (!currentState.grid_id || currentState.grid_id != id || !document.querySelector(`[data-tab="${id}"]`)) {
        var url = `/api/report/?grid_id=${id}`
        console.log(url)
        var report = await fetchAsync(url,message=`Loading report for grid ${id}`)
        if (request !== reportRequest) return;
        if (typeof report === 'string' && report.indexOf('data-report-not-found') !== -1) return ;

        const title = document.querySelector(`[data-grid-id="${id}"]`)?.textContent.trim() ?? `Grid ${id}`;
        if (!document.querySelector(`[data-tab="grid"]`)) {
            sessionItem.insertAdjacentHTML('afterend', `
            <li class="nav-item">
                <button class="nav-link" data-bs-toggle="tab" data-bs-target="#pane-grid"
                        data-tab="grid" type="button"><span class="tab-title">${title}</span>
                </button>
            </li>`);
            panes.insertAdjacentHTML('beforeend',
            `<div class="tab-pane fade report-pane" id="pane-grid"><div class="text-muted">Loading…</div></div>`);
        } else {
            document.querySelector('[data-tab="grid"] .tab-title').textContent = title;
        }
        
        $(`#pane-grid`).empty().html(report)

        if (typeof csrftoken === 'undefined') {
            await Promise.all([$.getScript(reportscript), $.getScript(websocketscript)]);
            if (request !== reportRequest) return;
        }
        if (activate) {
            currentState['tab'] = 'grid';
        }
        currentState[requestfield] = id
        if (push) { pushState(); selected(); }

        await reportMain()
        if (request !== reportRequest) return;
        websocketMain()
        console.trace('htmx.process called here')
        htmx.process(htmx.find(`#pane-grid`))
    }
    if (activate) {
        bootstrap.Tab.getOrCreateInstance(document.querySelector(`[data-tab="grid"]`)).show();
    }
}

// placeholder for no executed function
function noop() {}


// session download functionality, it's shared in session page and management_table page
// Throws on 401/403 after redirecting to login; otherwise returns the response.
async function checkAuth(response) {
    if (response.status === 401 || response.status === 403) {
        window.location.href = `${window.LOGIN_URL}?next=${encodeURIComponent(window.location.pathname)}`;
        throw new Error("unauthorized");
    }
    return response;
}

function extractFilename(response, fallback) {
    var header = response.headers.get("Content-Disposition") || "";
    var match = header.match(/filename="?([^"]+)"?/);
    return match ? match[1] : fallback;
}

async function downloadSession(el) {
    try {
        var response = await fetch(`/sessions_history/sessions/${el.session_id}/export/`);
        await checkAuth(response);
        if (!response.ok) {
            var errBody = await response.json().catch(() => null);
            throw new Error(errBody && errBody.detail ? errBody.detail : "Export failed");
        }

        var blob = await response.blob();
        var objectUrl = window.URL.createObjectURL(blob);
        var link = document.createElement("a");
        link.href = objectUrl;
        link.download = extractFilename(response, `${el.session_label || el.session_id}.zip`);
        document.body.appendChild(link);
        link.click();
        link.remove();
        window.URL.revokeObjectURL(objectUrl);
    } catch (err) {
        if (err.message !== "unauthorized") {
            alert(err.message || "Could not download this session. Please try again.");
        }
    }
}
