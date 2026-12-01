
const csrftoken = document.querySelector('[name=csrfmiddlewaretoken]').value
let lastClickedHoleShapeId = null
let mmHolePlaceholder = null
let loadedSquareId = null
let hmImageObserver = null

function escapeRegExp(string) {
    return string.match(/(\d+)$/g); // $& means the whole matched string
};


async function loadSVG(data, element) {
    console.log(data, element)
    if ("svg" in data) {
        element.html(data['svg'])
    }
}

function svgUpdate(svgToUpdate) {
    for (const [key, value] of Object.entries(svgToUpdate)) {
        console.log(key, value)
        setSVGcss(value, document.getElementById(key))
    }
}

function setSVGcss(item, el) {
    if (!el) return;
    if (el.classList.contains('clicked')) {
        el.classList.remove(...el.classList);
        el.classList.add('clicked')
    } else {
        el.classList.remove(...el.classList);
    }
    if (item.has_active) {
        el.classList.add('has_active')
    } else if (item.has_queued) {
        el.classList.add('has_queued')
    }
    else if (item.has_completed) {
        el.classList.add('has_completed')
    }


    if (item.class_num === undefined) {
        el.classList.add(item.quality)
    } else {
        if (item.quality !== null && item.quality.length == 1) {
            el.classList.add(`quality-${item.quality}`)
        } else if (item.quality == 'bad') {
            el.classList.add(`quality-4`)
        } else {
            if (item.class_num != null) {
                el.classList.add(`class_${item.class_num}`)
            } else {
                el.classList.add(`class_0`)
            }
        }
    }
    if (item.status !== null) {
        el.classList.add(item.status)

        $(`#${item.id}_text`).removeClass(['queued', 'started', 'acquired', 'processed', 'targets_picked']).addClass(item.status)
        console.log('Setting status')
        el.setAttribute('status', item.status)
    }
    if (item.bis_type === "is_area") {
        el.classList.add('is_area')
    }

};

async function queueSquareTargets(elem) {
    var url = `/api/squares/${currentState.square}/all/`
    console.log(url)
    await apifetchAsync(url, { 'action': elem.value }, "PATCH", message=`Adding all target to queue for ${currentState.square}`);
    loadSquare(currentState.square)
}

async function suggestSimilar(magLevel) {
    var selection = squareSelection.join(',')
    if (magLevel == 'hole') {
        selection = holeSelection.join(',')
    }
    var url = `/sim_siam/suggest_similar/?mag_level=${magLevel}&grid_id=${currentState.grid_id}&similar_to_ids=${selection}`

    data = await fetchAsync(url, message=`Suggesting similar squares`)
    suggestion = data['suggestions']
    console.log('Suggestions:', suggestion)
    for (item of suggestion) {    
        $(`#${item}`).addClass('suggestion')
    }
    if (magLevel == 'hole') {
        holeSuggestion = suggestion
    } else {
        squareSuggestion = suggestion
    }
}




async function loadAtlas(metaonly = false, display_type = null, method = null) {
    var url = `/api/atlas/${Object.keys(fullmeta.atlas)[0]}/load/?format=json&display_type=${display_type}&method=${method}&metaonly=${metaonly}`
    console.log(url)
    const data = await fetchAsync(url, message='Loading Atlas');
    currentState['atlasDisplayType'] = data.displayType
    currentState['atlasMethod'] = data.method
    // loadSVG(data, generalElements.atlas)
    $("#Atlas_div").html(data.card)
    pushState()

};

$('#main').on("mouseenter mouseleave", '.legend', function () {
    $(this).closest('.mapCard').find(`[label='${$(this).attr('label')}']`).toggleClass('hovered')
})
$('#main').on("mousedown", '.legend', function () {
    let card = $(this).closest('.mapCard')
    let elems = card.find(`[label=${$(this).attr('label')}]`)
    for (elem of elems) {
        sele = squareSelection
        console.log(card.attr('targets'))
        if (card.attr('targets') == 'hole') {

            sele = holeSelection
        }
        selectElement(elem, sele)
        checkSelection(card.attr('targets'))
    }
})

$('#main').on('mousedown', '.showLegend', function () {
    console.log($(this), $(this).closest('.mapCard'))
    $(this).closest('.mapCard').find('#legend, #scaleBar').toggleClass('d-none');
    $(this).toggleClass('active');
})

$('#main').on('mousedown', '.toggleNumbers', function () {
    const $btn = $(this);
    const $card = $btn.closest('.mapCard');
    const prefix = $card.data('prefix');
    const willBeActive = !$btn.hasClass('active');
    $(`#${prefix}Text`).attr('visibility', willBeActive ? 'visible' : 'hidden');
    $btn.toggleClass('active');
});

$('#main').on('mousedown', '.toggleShapes', function () {
    const $btn = $(this);
    const $card = $btn.closest('.mapCard');
    const prefix = $card.data('prefix');
    const willBeActive = !$btn.hasClass('active');
    $(`#${prefix}Text, #${prefix}Shapes`).attr('visibility', willBeActive ? 'visible' : 'hidden');
    $btn.toggleClass('active');
});
// $("#main").find(".hasTooltip").tooltip();


function selectElement(elem, selection) {
    if (elem.getAttribute('label') == 'Out of range') {
        return
    }
    if (selection.includes(elem.id)) {
        console.log('Unselecting')
        elem.classList.remove('clicked')
        var selection = selection.splice(selection.indexOf(elem.id), 1)

    } else {
        selection.push(elem.id)
        elem.classList.add('clicked')
    }
    console.log(holeSelection, squareSelection)
};

function checkSelection(type = 'square') {
    var selection = squareSelection
    var menuBtn = '#squareSeleMenuBtn'
    var clearBtn = '#squareClearSele'
    if (type == 'hole') {
        selection = holeSelection
        menuBtn = '#holeSeleMenuBtn'
        clearBtn = '#holeClearSele'
    } else if (type == 'targets') {
        selection = targetsSelection
        menuBtn = '#addTargetsBtn'
        clearBtn = '#clearTargets'
    }

    if (selection.length > 0) {
        $(menuBtn).removeClass("disabled")
        $(clearBtn).removeClass("disabled")
        return
    }
    $(menuBtn).addClass("disabled")
    $(clearBtn).addClass("disabled")

}


function clearSelection(type) {
    console.log(`Clearing Selection, ${type} `)
    const normalizedType = (type === 'holes' || type === 'hole') ? 'hole' : type;
    if (normalizedType == 'hole') {
        button = $('#holeClearSele')
        selection = holeSelection
        suggestion = holeSuggestion
    } else {
        selection = squareSelection
        suggestion = squareSuggestion
        button = $('#squareClearSele')
    }
    while (selection.length != 0) {
        document.getElementById(selection[0]).classList.remove('clicked')
        selection.shift()
    }

    while (suggestion.length != 0) {
        $(`#${suggestion[0]}`).removeClass('suggestion')
        suggestion.shift()
    }
    button.prop("disabled", true)
    popup_sele = null
    console.log(`Selection cleared:`, selection)
    console.log(`suggestion cleared:`, suggestion)

    console.log(`Original squareSelection and holeSelection arrays:`, squareSelection, holeSelection)
    checkSelection(type)
}

function clearTargetsSelection() {
    console.log('Clearing targetsSelection')
    while (targetsSelection.length != 0) {
        targetsSelection[0][0].remove()
        targetsSelection.shift()
    }
    $('#clearTargets').prop("disabled", true)
    checkSelection('targets')
}

async function loadSquare(full_id, metaonly = false, display_type = null, method = null) {
    console.log('Loading Square:', full_id)
    if ($(`#${full_id}`).attr('status') != 'completed')
        return
    if (full_id !== loadedSquareId) {
        resetHolePanels()
        loadedSquareId = full_id
    }

    var url = `/api/squares/${full_id}/load/?format=json&display_type=${display_type}&method=${method}&metaonly=${metaonly}`
    console.log('URL:', url)
    const data = await fetchAsync(url, message=`Loading Square ${full_id}`)
    currentState['squareDisplayType'] = data.displayType
    currentState['squareMethod'] = data.method
    // loadSVG(data, generalElements.square)
    $("#Square_div").html(data.card)
    pushState()
    htmx.process(htmx.find('#Square_div'))

};

function resetHolePanels() {
    if (hmImageObserver) hmImageObserver.disconnect()
    if (mmHolePlaceholder !== null) $('#mmHole').html(mmHolePlaceholder)
    $('#Hole').empty()            // removes every high-mag card
    $('#Hole_div').scrollLeft(0)  // only resets the tray's scroll position
    lastClickedHoleShapeId = null
}

async function loadHole(id, metaonly = false) {
    let data = await fetchAsync(`/api/holes/${id}/load`, message=`Loading Hole ${id}`)
    $("#mmHole").html(data.card)
    hm_data = await fetchAsync(`/api/holes/${id}/highmag/?squareMethod=${currentState['squareMethod']}`, message=`Loading high mag data.`)
    $('#Hole').html(hm_data)
    lastClickedHoleShapeId = null
    observeHighMagImages()
    grabCuration()
};

// High-mag micrographs are rendered as <image data-href=...>; only fetch them once their card nears the visible tray.
function observeHighMagImages() {
    if (hmImageObserver) hmImageObserver.disconnect()
    const images = document.querySelectorAll('#Hole image.lazyHm[data-href]')
    const load = (img) => {
        img.setAttribute('href', img.getAttribute('data-href'))
        img.removeAttribute('data-href')
    }
    if (!('IntersectionObserver' in window)) {
        images.forEach(load)
        return
    }
    hmImageObserver = new IntersectionObserver((entries, observer) => {
        for (const entry of entries) {
            if (!entry.isIntersecting) continue
            load(entry.target)
            observer.unobserve(entry.target)
        }
    }, { root: document.getElementById('Hole_div'), rootMargin: '0px 100% 0px 100%' })
    images.forEach(img => hmImageObserver.observe(img))
}

function grabCuration() {
    $('#Hole_div .holeCard').each(function () {
        var related = $(`#square-svg #${$(this).attr('hole_id')}`)
        var label = related.attr('label')
        if (label != "target") {
            $(this).css("border", `3px solid ${related.attr('stroke')}`)
            console.log($(this).find('.dropdown-item .active'))
            $(this).find('.dropdown-item.active').removeClass('active')
            $(this).find(`[label = '${label}']`).addClass('active')
        }
    })
}


function showNumber(id) {
    console.log(id)
}

function add_text(item, text, size) {
    ft_sz = Math.floor(size / 3000 * 80)
    el = document.createElementNS("http://www.w3.org/2000/svg", 'text')
    el.setAttribute("x", item.x + Math.floor(Math.sqrt(item.area) / 2))
    el.setAttribute("y", item.y - Math.floor(Math.sqrt(item.area) / 2))
    el.setAttribute("class", 'svgtext ' + item.status)
    el.setAttribute("font-size", ft_sz)
    el.setAttribute("stroke-width", Math.floor(ft_sz / 5))
    el.textContent = text
    return el
}

async function changeGridStatus(status) {
    if (status == 'aborting') {
        var r = confirm("Do you want to stop acquisition and move to the next sample?");
    } else if (status == 'started') {
        var r = confirm("Do you want to restart this grid?\nYou'll need to rerun the session to run the sample");
    }
    if (r == true) {
        console.log(status, fullmeta.grid_id)
        var url = `/api/grids/${fullmeta.grid_id}/`
        await apifetchAsync(url, { 'status': status }, "PATCH", message=`Setting grid status to ${status}`);
        await reportMain()
        websocketMain()
    } else {
        console.log("Cancel")
    }
}

function rateGrid(el, gridId, value) {
    var url = `/api/grids/${gridId}/`;
    if ( el.classList.contains('active')) {
        value = null
    }
    const container = el.closest('.quality-controls');
    container.querySelectorAll('.quality-btn').forEach(btn => btn.classList.remove('active'));
    
    apifetchAsync(url, { 'quality': value }, "PATCH", message=`Setting grid quality to ${value}`);
    
    if (value != null) {
        el.classList.add('active');
    }
}

// --- Tab visibility ---
function updateSwitchers(activeTabId) {
    document.querySelectorAll('.tab-switchers').forEach(switcher => {
        switcher.classList.toggle('d-none', switcher.dataset.tab !== activeTabId);
    });
}

document.querySelectorAll('[data-bs-toggle="tab"]').forEach(tab => {
    tab.addEventListener('shown.bs.tab', e => {
        const activeTab = e.target.getAttribute('data-bs-target').replace('#', '');
        updateSwitchers(activeTab);
    });
});

// Show correct switchers on page load
const activeTab = document.querySelector('[data-bs-toggle="tab"].active');
if (activeTab) updateSwitchers(activeTab.getAttribute('data-bs-target').replace('#', ''));


function hideSVG(el) {
    const visibility = el.checked ? 'visible' : 'hidden'

    if (el.dataset.action == 'Numbers') {
        $('#atlasText,#squareText,#holeText').attr('visibility', visibility);
    }
    if (el.dataset.action == 'Labels') {
        $('#atlasText,#squareText,#holeText,#atlasShapes,#squareShapes,#holeShapes').attr('visibility', visibility);
    }
}

document.querySelectorAll('.form-check-input[data-action]').forEach(input => {
    input.addEventListener('change', function() {
        hideSVG(this);
    });
});

function hideSVGlabel(el, parentid) {
    elements = document.getElementById(parentid).getElementsByClassName(el.value);
    // find final visibility
    let final = 'visible'
    if (el.classList.contains('active')) {
        final = 'hidden'
        el.classList.remove('active')
    } else {
        el.classList.add('active')
    }
    for (let element of elements) {
        element.setAttribute('visibility', final);
    }
}

function openMenu(el, menu) {
    menu.classList.remove('show')
    report = document.getElementById('main').getBoundingClientRect()
    elBox = el.getBoundingClientRect()
    X = elBox.left - report.left
    Y = elBox.bottom - report.top
    menu.classList.toggle('show')
    menu.style.left = X
    menu.style.top = Y
}
function openGoTo(el) {
    openMenu(el, document.getElementById('popupMenuGoTo'))
}

function optionMenu(meta, type = 'holes') {
    var queueBtn = document.getElementById('opt-queued-square')
    var skipBtn = document.getElementById(`opt-skip-square`)
    var queueDiv = document.getElementById('squareQueue')
    if (type == 'holes') {
        var queueBtn = document.getElementById('opt-queued-hole')
        var queueDiv = document.getElementById('holeQueue')
        var skipBtn = document.getElementById(`opt-skip-hole`)
    }
    if (queueBtn == null) {
        return
    }
    if (fullmeta.status == 'complete') {
        queueDiv.classList.add('d-none')
        queueDiv.classList.remove('d-block')
        return
    }
    queueDiv.classList.remove('d-none')
    queueDiv.classList.add('d-block')
    let statuses = meta.map( function (_key) {
        return $(`#${_key}`).attr('status')
    })
    statuses = Array.from(new Set(statuses))
    console.log('Statuses:',statuses)
    queueBtn.disabled = true
    skipBtn.disabled = false
    if (statuses.length == 1 && !statuses.includes('completed')) {
        queueBtn.disabled = false
        if (statuses[0] == 'queued' || statuses[0] == 'skipped') {
            queueBtn.value = 0
            queueBtn.innerHTML = 'Remove from queue'
        }
        else {
            queueBtn.value = 1
            queueBtn.innerHTML = 'Add to queue'
        }
    }
    if (statuses.includes('completed') || statuses.includes('queued') || statuses.includes(undefined)) {
        skipBtn.disabled = true
    }
}

function closePopup(element) {
    console.log(element);
    element.classList.add('hidden');
    deactivateButton(element)
    document.getElementById('zoomedContent').innerHTML = zoomedContentCln.innerHTML
    hmSelection = null
    popupsele = null
}

function deactivateButton(element) {
    var active = element.getElementsByClassName('active')
    while (active.length > 0) {
        active[0].classList.remove('active')
    }
}

function grabFormData(e) {
    e.preventDefault();
    const formData = new FormData(e.target);
    const data = Array.from(formData.entries()).reduce((memo, pair) => ({
        ...memo,
        [pair[0]]: pair[1],
    }), {});
    console.log(data)
    return data
}

$('#main').on('keyup', '#editNotesForm', delay(function (e) {
    $('#editNotesForm').submit();
}, 500));


$('#main').on('submit', '#editNotesForm', function (e) {
    let data = grabFormData(e)
    var url = `/api/grids/${currentState.grid_id}/`
    apifetchAsync(url, data, "PATCH", message=`Edit grid notes`)
});

// $('#main').on('submit', '#editCollectionParamsForm', function (e) {
//     let data = grabFormData(e)
//     var url = `/api/grids/${currentState.grid_id}/editcollectionparams/`
//     apifetchAsync(url, data, "PATCH", message=`Changing grid collection parameters`)
// });


document.addEventListener("pipelineSelected", (e) => {
    const label = e.detail?.label;
    if (label) document.getElementById("gridPreprocessingLabel").textContent = label;
});

document.addEventListener("navigationStrategySelected", (e) => {
    const label = e.detail?.label;
    if (label) document.getElementById("gridNavigationLabel").textContent = label;
});

document.addEventListener("protocolSelected", (e) => {
    const label = e.detail?.label;
    if (label) document.getElementById("gridProtocolLabel").textContent = label;
});

// $('#main').on('click', '#gridParamBtn', function (e) {
//     target = e.target
//     var expanded = target.getAttribute('aria-expanded')
//     if (expanded == 'false') {
//         target.innerHTML = '- Grid details'
//         target.classList.add('active')
//     } else {
//         target.innerHTML = '+ Grid details'
//         target.classList.remove('active')
//     }
// })

// $('#main').on('click', '#legendsBtn', function (e) {
//     target = e.target
//     var expanded = target.getAttribute('aria-expanded')
//     if (expanded == 'false') {
//         target.innerHTML = 'Hide legend'
//         target.classList.add('active')
//     } else {
//         target.innerHTML = 'Show legend'
//         target.classList.remove('active')
//     }
// })

// $('#main').on('click', '#gridStatsBtn', function (e) {
//     target = e.target
//     var expanded = target.getAttribute('aria-expanded')
//     console.log(expanded)

//     if (expanded == 'false') {
//         target.innerHTML = 'Hide Stats'
//         target.classList.add('active')
//     } else {
//         target.innerHTML = 'Show Stats'
//         target.classList.remove('active')
//     }
// })


async function popupSele(element) {
    var type = popupsele[1]
    var ids = popupsele[0]
    var new_value = element.value
    var do_reload = false
    console.log('Choosing!', new_value)
    if (type === 'squares') {
        var reload = loadAtlas
        var reloadArgs = { 'metaonly': true }
        var clearSeleArgs = [squareSelection, type]
    }
    else if (type === 'holes') {
        var reload = loadSquare
        var reloadArgs = { 'full_id': currentState.square, 'metaonly': true }
        var clearSeleArgs = [holeSelection, type]
    }
    if (element.parentElement.id === 'quality') {
        var column = 'quality'
    } else {
        var column = 'selected'
        reloadArgs.metaonly = false
        do_reload = true
        new_value = parseInt(new_value)

    }
    let data = await updateTarget(type, ids, column, new_value)
    if (data) {
        console.log('Data', data)
        if (do_reload) {
            await reload(...Object.values(reloadArgs))
            // updateFullMeta(data.fullmeta)
            let svgToUpdate = { ...data.fullmeta.squares }
            svgUpdate(svgToUpdate)
        } else {
            // updateFullMeta(data.fullmeta)
            let svgToUpdate = { ...data.fullmeta.squares, ...data.fullmeta.holes }
            svgUpdate(svgToUpdate)
        }

    }
    clearSelection(...clearSeleArgs)
    element.parentElement.parentElement.classList.remove('show')
    popup_sele = null
}



async function updateTargets(model, display_type, method, key, new_value, ids = null) {

    var sele = squareSelection.concat(squareSuggestion)
    let stateKey = 'atlas'
    if (model == 'holes') {
        sele = holeSelection
        stateKey = 'square'
    }
    if (ids) {
        sele = ids
    }
    let request = {
        type: model,
        ids: sele,
        display_type: display_type || currentState[`${stateKey}DisplayType`],
        method: method || currentState[`${stateKey}Method`],
        key: key,
        new_value: new_value
    }
    console.log('updateClassifier request: ', request)
    var url = `/api/updatetargets/`
    resp = await apifetchAsync(url, request, "PATCH", message=`Updating targets ${key} to ${new_value}`)
    updateData(resp)
    // resp = await websocketSend('update.target', request)
    console.log('updateClassifier response: ', resp)
    clearSelection(model)
}

async function loadMeta() {
    return await fetchAsync(`/api/grids/${currentState.grid_id}/fullmeta`, message='Loading specimen metadata')
}

function countBisGroupSizes() {
    var bisGroupSizes = new Object()
    jQuery.map(fullmeta.holes, function (obj) {
        if (obj.bis_group != null && [null, '1', '2'].includes(obj.quality)) {
            bisGroupSizes[obj.bis_group] = bisGroupSizes[obj.bis_group] + 1 || 1
        }
    })
    return bisGroupSizes
};

function renderCounts() {
    document.getElementById('holeCountQueued').innerHTML = fullmeta.counts.queued
    document.getElementById('holeCountAcquired').innerHTML = fullmeta.counts.completed
    document.getElementById('holeCountPerhour').innerHTML = fullmeta.counts.perhour
    document.getElementById('holeLasthour').innerHTML = fullmeta.counts.lasthour
}


function addSVGCoord(svgElement, x, y) {
    var pt = svgElement.createSVGPoint()
    pt.x = x
    pt.y = y
    var target = add_target(pt)
    svgElement.appendChild(target)
    return [target, [pt.x, pt.y]]
}

function SvgCoords(evt) {

    var el = evt.target
    var svg = el.parentElement
    var pt = svg.createSVGPoint()
    pt.x = evt.clientX;
    pt.y = evt.clientY;
    var cursorpt = pt.matrixTransform(svg.getScreenCTM().inverse());
    console.log("(" + cursorpt.x + ", " + cursorpt.y + ")");
    var target = add_target(cursorpt)
    svg.appendChild(target)
    return [target, [cursorpt.x, cursorpt.y]]
}

function add_target(item) {
    el = document.createElementNS("http://www.w3.org/2000/svg", 'path')
    el.setAttribute("d", `M${item.x - 10} ${item.y - 30} h20 v20 h20 v20 h-20 v20 h-20 v-20 h-20 v-20 h20 z`)
    el.setAttribute("class", "temporaryTarget")
    el.setAttribute('style', 'fill: red')
    return el
}

async function addTargets(btn, selection) {
    console.log(selection)
    var coords = []
    for (i in selection) {
        coords.push(selection[i][1])
    }

    console.log(`Adding targets on square: ${currentState.square}`, coords)
    clearTargetsSelection()
    var url = "/api/addtargets/"
    let res = await apifetchAsync(url, { 'session_id': fullmeta.session_id, 'square_id': currentState.square, 'targets': coords }, 'POST', message='Adding targets')
    console.log(res)
    loadSquare(currentState.square, false)
}

function getRegroupBISallUrl(object_id) {
    return `/api/grids/${object_id}/regroup_bis/`
}
function getRegroupBISurl(object_id) {
    return `/api/squares/${object_id}/regroup_bis/`
}

function getRegroupBISandReselectUrl(object_id) {
    return `/api/grids/${object_id}/regroup_and_reselect/`
}

async function regroupBIS(object_id, getUrlFunc=getRegroupBISurl) {
    let url= getUrlFunc(object_id)
    let res = await apifetchAsync(url, {}, 'PATCH', message=`Regrouping BIS on ${object_id}`)
    console.log('regroupBIS: ', res)
    await loadSquare(currentState.square, false)
}

async function deleteHoles(square_id) {
    result = confirm('Are you sure you want to delete all holes on this square?')
    let url = `/api/squares/${square_id}/delete_holes/`
    let res = await apifetchAsync(url, {}, 'DELETE', message=`Deleting holes on ${square_id}`)
    console.log('deleteHoles: ', res)
    await loadSquare(currentState.square, false)
}

function populateReportHead(fullmeta) {
    if (!fullmeta || !fullmeta.status) return;
    var date = new Date(fullmeta.last_update)
    $('#gridLastUpdate').html(date.toLocaleString('en-CA', { 'localeMatcher': 'lookup', 'hour12': false }))
    $('#gridStatus').html(`${fullmeta.status}`)

    const colorMap = {
        'complete':  '#28a745',
        'started':   'var(--bs-primary)',
        'skipped':   'var(--bs-secondary)',
        'error':     '#dc3545',
        'aborting':  'var(--bs-red)',
        'paused':    'var(--bs-orange)',
    };
    const color = colorMap[fullmeta.status] || 'var(--bs-secondary)';

    $('#gridStatus').css('color', color).css('text-transform', 'uppercase');
    $('#gridStatusIcon').css('color', color);
    $('#gridStatusIcon').closest('.badge-pill').css('border-color', color).css('--pill-color', color);

    if (fullmeta.status == 'complete') {
        $('#stop-button').prop("disabled", true)
        $('#restart-button').prop("disabled", false)
    } else {
        $('#stop-button').prop("disabled", false)
        $('#restart-button').prop("disabled", true)
    }
}

async function reportMain() {
    generalElements = {
        'atlas': document.getElementById('Atlas_im'),
        'square': document.getElementById('Square_im'),
        'hole': document.getElementById('mmHole')
    }
    currentTarget = null
    hm_data = null
    hovered = [];
    squareSelection = []
    holeSelection = []
    squareSuggestion = []
    holeSuggestion = []
    popupsele = null
    hmSelection = null
    targetsSelection = []
    zoomedContentCln = document.getElementById('zoomedContent').cloneNode(true)
    if (mmHolePlaceholder === null) mmHolePlaceholder = $('#mmHole').html()
    fullmeta = await loadMeta()
    populateReportHead(fullmeta)
    // renderCounts()
    if (fullmeta.status != null) {
        const firstAtlas = Object.values(fullmeta.atlas ?? {})[0];     // undefined if no atlas entries yet
        console.log(firstAtlas?.status)
        if (firstAtlas?.status == 'completed') {
            await loadAtlas(metaonly = false, display_type = currentState['atlasDisplayType'] || null, method = currentState['atlasMethod'] || null);
            if (![null, undefined].includes(currentState.square)) {
                await loadSquare(currentState.square, metaonly = false, display_type = currentState['squareDisplayType'] || null, method = currentState['squareMethod'] || null)
            }
            if (![null, undefined].includes(currentState.hole)) {
                await loadHole(currentState.hole)
            }
            return
        }
        console.log('atlas is acquiring')
        $('#Atlas_im').html('<h3>Grid is started. Atlas will appear once acquired.</h3>')
        return
    }
    $('#Atlas_im').html('<h3>Grid is not yet started. Atlas will appear once acquired.</h3>')
};
$('#main').on('change', ".card circle", function () {
    console.log('Changed!')
})

$('#main').on('mouseenter', ".holeCard", function (e) {
    var hole = document.getElementById($(this).attr('hole_id'))
    var highmag = document.getElementById($(this).attr('id'))
    if (hole) {
        hovered.push(hole)
        hole.classList.add("hovered")
    }
    if (highmag) {
        hovered.push(highmag)
        highmag.classList.add("hovered")
    }
}).on("mouseleave", ".holeCard", function () {
    for (let i in hovered) {
        hovered[i].classList.remove("hovered")
    };
    hovered = []
}
);

// Square-level: circle id matches .holeCard's hole_id attribute
$('#main').on('mouseenter', '#squareShapes circle', function () {
    highlightAndCenterHighMag($(this).attr('id'), 'hole_id')
}).on('mouseleave', '#squareShapes circle', function () {
    clearHighMagHighlight()
})

// Medium-mag: click a circle to center/highlight the matching high-mag card (circle id matches .holeCard id)
$('#main').on('click', '#holeShapes circle', function (e) {
    e.stopPropagation()
    let id = this.id
    if (!id) return
    if (id === lastClickedHoleShapeId) {   // clicking the same circle again toggles off
        lastClickedHoleShapeId = null
        clearHighMagHighlight()
        return
    }
    lastClickedHoleShapeId = id
    highlightAndCenterHighMag(id, 'id')
})

function highlightAndCenterHighMag(holeId, matchAttr) {
    let cards = $('#Hole .holeCard')
    let matched = matchAttr === 'id'
        ? cards.filter(`#${holeId}`)
        : cards.filter(`[hole_id="${holeId}"]`)

    if (matched.length === 0) return

    cards.not(matched).removeClass('highmag-linked')
    matched.addClass('highmag-linked')

    let target = matched.get(0)
    let index = cards.index(target)

    let container = document.getElementById('Hole_div')

    // measure the outer column wrapper, not the card itself, to include px-1 spacing
    let targetColumn = target.closest('.col-12, [class*="col-"]') || target.parentElement
    let slotWidth = targetColumn.getBoundingClientRect().width

    let visibleCount = Math.max(1, Math.round(container.clientWidth / slotWidth))
    let centerSlot = Math.floor(visibleCount / 2)

    let desiredScroll = (index - centerSlot) * slotWidth
    desiredScroll = Math.max(0, desiredScroll)

    let maxScroll = container.scrollWidth - container.clientWidth
    desiredScroll = Math.min(desiredScroll, maxScroll)

    $(container).stop(true).animate({ scrollLeft: desiredScroll }, 300)
}

function clearHighMagHighlight() {
    $('#Hole .holeCard').removeClass('highmag-linked')
}

function clickHole(elem) {
    selectElement(elem, holeSelection);
    checkSelection('hole')
    currentState.hole = elem.id
    var center = elem
    if (elem.classList.contains('is_area')) {
        center = elem.parentElement.getElementsByClassName('center')[0]
    }
    if (center.classList.contains('completed') | center.classList.contains('processed')) {
        loadHole(center.id);
        console.log(currentState)
        pushState()
    }
};

async function extendLattice(square_id) {
    const url = `/api/squares/${square_id}/extend_lattice/`
    data = await fetchAsync(url, message=`Extending lattice for ${square_id}`)
    console.log(data)
    while (point = data.pop()) {
        console.log(point)
        targetsSelection.push(addSVGCoord(document.getElementById('square-svg'), point[0], point[1]))
    }
    checkSelection('targets')

}

function openExtendLatticeForm(square_id, grid_id) {
    document.getElementById('dialogueForm').style.display = 'block';
    document.getElementById('dialogueOverlay').style.display = 'block';
    // Store the squareId and grid_id for use during submission
    document.getElementById('extendLatticeForm').dataset.square_id = square_id;
    document.getElementById('extendLatticeForm').dataset.grid_id = grid_id;
}

// Function to close the form and hide the overlay
function closeExtendLatticeForm() {
    document.getElementById('dialogueForm').style.display = 'none';
    document.getElementById('dialogueOverlay').style.display = 'none';
}

async function submitExtendLatticeForm() {
    try {
        // Retrieve the square_id and grid_id from the form's dataset
        const square_id = document.getElementById('extendLatticeForm').dataset.square_id;
        const grid_id = document.getElementById('extendLatticeForm').dataset.grid_id;
        const url = `/api/grids/${grid_id}/write_grid_geometry/`;

        // Collect extend lattice form data
        const formData = {
            square_mesh_spacing: parseFloat(document.getElementById('squareMeshSpacing').value) || null,
            square_mesh_rotation: parseFloat(document.getElementById('squareMeshRotation').value) || null,
            hole_square_spacing: parseFloat(document.getElementById('holeSquareSpacing').value) || null,
            hole_square_rotation: parseFloat(document.getElementById('holeSquareRotation').value) || null,
            hole_medmag_spacing: parseFloat(document.getElementById('holeMedmagSpacing').value) || null,
            hole_medmag_rotation: parseFloat(document.getElementById('holeMedmagRotation').value) || null,
        };

        console.log('Submitting grid data:', formData);

        const response = await fetch(url, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-CSRFToken': csrftoken, 
            },
            body: JSON.stringify(formData),
        });

        if (!response.ok) {
            throw new Error(`HTTP error! status: ${response.status}`);
        }

        const result = await response.json();
        console.log('Form submission result:', result);

        // Close the form after a successful submission
        closeExtendLatticeForm();

        // call extendLattice to perform further actions
        extendLattice(square_id);

    } catch (error) {
        console.error('Error submitting form:', error);
    }
}



$('#main').on("mousedown", '#Square_div svg', function (event) {
    if (isPanZoomActive(this.id)) return;
    if (event.shiftKey) {
        targetsSelection.push(SvgCoords(event))
        console.log(targetsSelection)
        checkSelection('targets')
    }
});

function showIframe() {
    iframepopup = document.getElementById('iframepopup')
    iframepopup.classList.remove('hidden')

    var iframe = document.createElement('iframe');
    iframe.src = `/autoscreenViewer/run/session/${fullmeta.session_id}`
    iframe.width = '100%'
    iframe.height = '100%'
    iframepopup.appendChild(iframe)
};


function clickSquare(elem) {
    // let meta = fullmeta['squares'][elem.id]
    selectElement(elem, squareSelection);
    checkSelection('square')
    if (elem.getAttribute('status') == 'completed') {
        if (currentState.square === elem.id) {
            console.log('Reloading square meta')
            loadSquare(elem.id, true)
            return
        }
        currentState.square = elem.id;
        delete currentState.hole
        clearSelection('hole')
        clearTargetsSelection()
        loadSquare(elem.id);
        console.log(currentState)
        pushState()
    }
};

// $('#main').on('click', function (event) {
//     if (event.target.id != 'goToSeleMenu' && !$(event.target).closest('#popupMenu').length) {
//         closeOptionMenu()
//     }
// });



$('#main').on("mouseenter", '#Square_div circle', function () {
    hovered = []
    var parent = this.parentElement.children
    if (this.parentElement.id) {
        for (let item of parent) {
            hovered.push(item);
            item.classList.add("hovered")
        }
    } else {
        hovered.push(this)
        this.classList.add("hovered")
    };
}).on("mouseleave", '#Square_div circle', function () {
    for (let i in hovered) {
        hovered[i].classList.remove("hovered")
    };
    hovered = []
}
);

function colorBISgroups() {
    consope.log('Coloring!')
    let colors = ['#a50026', '#d73027', '#f46d43', '#fdae61', '#fee090', '#ffffbf', '#e0f3f8', '#abd9e9', '#74add1', '#4575b4', '#313695']
    var count = 0
    $('#squareShapes').children("*[id]").each(function () {
        let index = count % colors.length
        randomColor = colors[index]
        $(this).children().attr('class', '').attr('fill', randomColor).attr('stroke', randomColor).attr('fill-opacity', 1)
        count++
    })

}

function closeCardZoom(card) {
    let svg = card.find('svg')[0]
    card.removeClass('popupFull')
    card.find('.zoomIcon').removeClass("bi-zoom-out").addClass("bi-zoom-in")
    if (svg) {
        if (zoomState[svg.id]) {
            resetZoomPan(svg.id)   // restore the actual viewBox before discarding state
        }
        delete zoomState[svg.id]
        if (panZoomState.svgId === svg.id) {
            panZoomState.enabled = false
            panZoomState.svgId = null
        }
        card.find('.panZoomBtn').removeClass('active')
        card.removeClass('panZoomActive')
    }
}

$("#main").on('mousedown', '.zoomBtn', function () {
    let card = $(this).closest('.holeCard')

    if (card.hasClass('popupFull')) {
        closeCardZoom(card)
        return
    }

    $('.holeCard.popupFull').not(card).each(function () {
        closeCardZoom($(this))
    })

    card.find('image.lazyHm[data-href]').each(function () {
        this.setAttribute('href', this.getAttribute('data-href'))
        this.removeAttribute('data-href')
        if (hmImageObserver) hmImageObserver.unobserve(this)
    })
    card.addClass('popupFull')
    card.find('.zoomIcon').removeClass("bi-zoom-in").addClass("bi-zoom-out")
})

function zoomOnOtherCard(elem, inc) {
    let elems = $('#Hole').find('.holeCard')
    let elem_ind = elems.index(elem)
    let new_ind = elem_ind + inc
    if (new_ind < 0 | new_ind > elems.length -1 ) {
        console.log(new_ind, 'Out of range:', 0, elems.length)
        return
    }
    console.log('Zooming out:', elem)
    elem.find('.zoomBtn').trigger('mousedown')
    let new_elem = elems.eq(new_ind)
    console.log('Zooming in on:', new_elem)
    new_elem.find('.zoomBtn').trigger('mousedown')
}

function scrollToOtherCard(inc) {
    let elem = $('#Hole')
    let elem_position = elem.scrollLeft()
    let cards = elem.find('.holeCard')
    let elem_size = elem.width()
    let span = Math.abs(cards.eq(0).position().left - cards.eq(-1).position().left) / cards.length

    let current_position = elem.scrollLeft()
    let new_position = current_position + elem_size * inc
    console.log('Moving by', elem_size, 'to', new_position)
    elem.animate({'scrollLeft': new_position}, 500); 
}

$(document).keydown(function(e){
    // left = 37
    // right = 39
    if (e.keyCode != 37 && e.keyCode != 39) {
        return
    }
    e.preventDefault()
    let inc = 0
    if (e.keyCode == 39) {
        inc = 1
    }
    if (e.keyCode == 37) {
        inc = -1
    }
    let elem = $('.holeCard.popupFull')
    
    if (elem.length != 0) {
        zoomOnOtherCard(elem, inc)
        return
    }
    scrollToOtherCard(inc)


});


function updateData(data) {
    if (data.type == 'update') {
        // updateFullMeta(data.fullmeta)
        if (Object.keys(data.fullmeta.atlas).length === 0) {
            console.log('UPDATING!!')
            let svgToUpdate = { ...data.fullmeta.squares, ...data.fullmeta.holes }
            svgUpdate(svgToUpdate)
            populateReportHead(data.fullmeta)
            return
        } else if (data.fullmeta.atlas[Object.keys(data.fullmeta.atlas)[0]].status == 'completed') {
            reportMain()
            return
        }
    }
    else if (data.type == 'reload') {
        loadSVG(data, $(`#main ${data.element}`))
    } else {
        console.log(data)
    }
}

/**
 * This code allows to draw a line over the "Square_im" element
 * inside the "square_div" container. It calculates and displays 
 * the angle of the drawn line relative to the horizontal axis.
 
 Step 1: Capture mouse events on "square_im"
 Step 2: Draw a line dynamically and a horizontal reference axis
 Step 3: Compute the angle of rotation
 Step 4: Display angle and arc remove the line after 1 second
*/

let lineStartX, lineStartY, lineEndX, lineEndY;
let isDrawing = false;
let isDrawingEnabled = false;
let timeoutId = null;

// this code allows to draw over click of angleMeasure 
$(document).on("click", "#angleMeasure", function () {
    isDrawingEnabled = !isDrawingEnabled;
    console.log("Drawing Mode:", isDrawingEnabled);

    // Clear existing lines & angles when reactivating
    if (isDrawingEnabled) {
        clearExistingLines();
    }
});

// this code captures the starting coordinates on mouse down 
$('#main').on("mousedown", '#Square_div svg', function (event) {
    if (isPanZoomActive(this.id)) return;
    if (!isDrawingEnabled) return;

    let svg = event.target.closest("svg");
    let coords = getLineCoords(event);

    lineStartX = coords.x;
    lineStartY = coords.y;
    isDrawing = true;

    clearExistingLines();

    // initiates angular line over mouse movement
    let line = document.createElementNS("http://www.w3.org/2000/svg", 'line');
    line.setAttribute("id", "drawnLine");
    line.setAttribute("x1", lineStartX);
    line.setAttribute("y1", lineStartY);
    line.setAttribute("x2", lineStartX);
    line.setAttribute("y2", lineStartY);
    line.setAttribute("stroke", "red");
    line.setAttribute("stroke-width", "10");
    svg.appendChild(line);

    // initiates horizontal reference line 
    let hAxis = document.createElementNS("http://www.w3.org/2000/svg", 'line');
    hAxis.setAttribute("id", "horizontalAxis");
    hAxis.setAttribute("x1", lineStartX);
    hAxis.setAttribute("y1", lineStartY);
    hAxis.setAttribute("x2", lineStartX + 150);
    hAxis.setAttribute("y2", lineStartY);
    hAxis.setAttribute("stroke", "red");
    hAxis.setAttribute("stroke-width", "10");
    svg.appendChild(hAxis);

    // initiates angle Text
    let text = document.createElementNS("http://www.w3.org/2000/svg", 'text');
    text.setAttribute("id", "angleText");
    text.setAttribute("x", lineStartX + 20);
    text.setAttribute("y", lineStartY - 20);
    text.setAttribute("fill", "red");
    text.setAttribute("font-size", "200px");
    text.setAttribute("font-weight", "bold");
    text.textContent = "0°";
    svg.appendChild(text);

    // initiates arc between horizontal and drawn line
    let arc = document.createElementNS("http://www.w3.org/2000/svg", 'path');
    arc.setAttribute("id", "angleArc");
    arc.setAttribute("fill", "none");
    arc.setAttribute("stroke", "red");
    arc.setAttribute("stroke-width", "10");
    svg.appendChild(arc);
});

// Update line, arc & angle on mouse movement
$('#main').on("mousemove", '#Square_div svg', function (event) {
    if (!isDrawing || !isDrawingEnabled) return;

    let coords = getLineCoords(event);
    lineEndX = coords.x;
    lineEndY = coords.y;

    let line = document.getElementById("drawnLine");
    let text = document.getElementById("angleText");
    let arc = document.getElementById("angleArc");

    if (line) {
        line.setAttribute("x2", lineEndX);
        line.setAttribute("y2", lineEndY);
    }

    if (text) {
        let angle = calculateAngleAnticlockwise(lineStartX, lineStartY, lineEndX, lineEndY);
        text.textContent = `${angle.toFixed(2)}°`;

        //Position text in the middle of the arc
        let textX = lineStartX + 40;
        let textY = lineStartY - 30;
        text.setAttribute("x", textX);
        text.setAttribute("y", textY);
    }

    if (arc) {
        updateArcPath(lineStartX, lineStartY, lineEndX, lineEndY);
    }
});

//Finalize drawing on mouse up
$('#main').on("mouseup", '#Square_div svg', function (event) {
    if (!isDrawing || !isDrawingEnabled) return;

    isDrawing = false;
    let coords = getLineCoords(event);
    lineEndX = coords.x;
    lineEndY = coords.y;

    let angle = calculateAngleAnticlockwise(lineStartX, lineStartY, lineEndX, lineEndY);
    console.log(`Final Angle: ${angle.toFixed(2)}°`);

    isDrawingEnabled = false;
    timeoutId = setTimeout(clearExistingLines, 2000);
});

// Convert mouse event to SVG coordinates
function getLineCoords(evt) {
    let svg = evt.target.closest("svg");
    let pt = svg.createSVGPoint();
    pt.x = evt.clientX;
    pt.y = evt.clientY;
    let cursorpt = pt.matrixTransform(svg.getScreenCTM().inverse());
    return { x: cursorpt.x, y: cursorpt.y };
}

// Calculate angle
function calculateAngleAnticlockwise(x1, y1, x2, y2) {
    let angle = Math.atan2(y1 - y2, x2 - x1) * (180 / Math.PI);

    if (angle < 0) {
        angle += 360;
    }

    return angle;
}

// function to update arc, horizontal axis grows same as drawn line
function updateArcPath(x1, y1, x2, y2) {
    let radius = 150; // Offset arc 150px away from center
    let angle = calculateAngleAnticlockwise(x1, y1, x2, y2); // 

    // Extend horizontal axis dynamically to match drawn line length
    let hAxisLength = Math.abs(x2 - x1);
    document.getElementById("horizontalAxis").setAttribute("x2", x1 + hAxisLength);

    // define arcs start and end coordinates
    let arcStartX = x1 + radius;
    let arcStartY = y1;
    let arcEndX = x1 + radius * Math.cos(angle * (Math.PI / 180));
    let arcEndY = y1 - radius * Math.sin(angle * (Math.PI / 180));

    let largeArcFlag = angle > 180 ? 1 : 0;
    let sweepFlag = 0;

    let arcPath = `M ${arcStartX} ${arcStartY} A ${radius} ${radius} 0 ${largeArcFlag} ${sweepFlag} ${arcEndX} ${arcEndY}`;
    document.getElementById("angleArc").setAttribute("d", arcPath);
}

function downloadPNG(element_id,image_name="downloaded-image") {
    const svg = document.getElementById(element_id);
    const svgData = new XMLSerializer().serializeToString(svg);
  
    const svgBlob = new Blob([svgData], { type: "image/svg+xml;charset=utf-8" });
    const url = URL.createObjectURL(svgBlob);
  
    const img = new Image();
    img.onload = function () {
      const canvas = document.createElement("canvas");
      canvas.width = svg.width.baseVal.value;
      canvas.height = svg.height.baseVal.value;
  
      const ctx = canvas.getContext("2d");
      ctx.drawImage(img, 0, 0);
  
      URL.revokeObjectURL(url); // Clean up
  
      // Create a link to download the image
      const pngUrl = canvas.toDataURL("image/png");
      const downloadLink = document.createElement("a");
      downloadLink.href = pngUrl;
      downloadLink.download = `${image_name}.png`;
      downloadLink.click();
    };
  
    img.src = url;
  }

$('#main').on("mousedown",".opt-overlay", function (event) {
    event.preventDefault();
    svg_id = $(this).closest('.card').find('svg').attr('id')
    console.log(`Downloading ${svg_id}`)
    downloadPNG(svg_id, $(this).attr('name'))
})

// this function to remove existing lines, angle arc
function clearExistingLines() {
    $('#drawnLine').remove();
    $('#horizontalAxis').remove();
    $('#angleText').remove();
    $('#angleArc').remove();
    if (timeoutId) {
        clearTimeout(timeoutId);
        timeoutId = null;
    }
}

