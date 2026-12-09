/*
 * Gallery tab of the grid report.
 *
 * Self-contained: loads one JSON payload (/api/grids/<id>/gallery/) and does sorting, paging,
 * the table view and the atlas/square/hole location overlays in the browser. It shares no
 * state with reports.js; ids and classes are prefixed with "gal-" so the Report tab is untouched.
 */
window.SmartscopeGallery = (function () {
    const SVG_NS = 'http://www.w3.org/2000/svg'
    const CHUNK = 150
    const PRELOAD_AHEAD = 12

    // Sort keys: default direction and how to show the value in a tile caption.
    const METRICS = {
        completion_time: { dir: -1, fmt: hm => hm.completion_time ? new Date(hm.completion_time).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : '' },
        ctffit: { dir: 1, fmt: hm => fmt(hm.ctffit, 1, ' Å') },
        defocus: { dir: 1, fmt: hm => fmt(hm.defocus / 10000, 2, ' µm') },
        astig: { dir: 1, fmt: hm => fmt(hm.astig, 0, ' Å') },
        ice_thickness: { dir: 1, fmt: hm => fmt(hm.ice_thickness, 0, ' nm') },
        offset: { dir: 1, fmt: hm => fmt(hm.offset, 2, ' µm') },
        label: { dir: 1, fmt: hm => fmt(hm.ctffit, 1, ' Å') },
    }

    let active = null   // the instance currently on the page

    function fmt(value, digits, unit = '') {
        if (value === null || value === undefined || Number.isNaN(value)) return '–'
        return Number(value).toFixed(digits) + unit
    }

    function thumbUrl(hm) {
        return hm.thumb || `/api/highmag/${encodeURIComponent(hm.id)}/image/?kind=thumb`
    }

    function compare(key, dir) {
        if (key === 'label') {
            return (a, b) => dir * ((a.hole_number - b.hole_number) || (a.number - b.number))
        }
        return (a, b) => {
            const va = a[key], vb = b[key]
            if (va === vb) return 0
            if (va === null || va === undefined) return 1      // missing values always last
            if (vb === null || vb === undefined) return -1
            return va < vb ? -dir : dir
        }
    }

    function svgEl(tag, attrs) {
        const el = document.createElementNS(SVG_NS, tag)
        for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v)
        return el
    }

    /* ---------- one map panel: <img> + svg overlay ---------- */
    class MapPanel {
        constructor(el) {
            this.el = el
            this.src = null
            this.img = document.createElement('img')
            this.img.decoding = 'async'
            this.img.alt = ''
            this.svg = svgEl('svg', { preserveAspectRatio: 'none' })
            this.context = svgEl('g', { class: 'gal-context' })
            this.mark = svgEl('g', { class: 'gal-mark' })
            this.svg.append(this.context, this.mark)
            el.append(this.img, this.svg)
            el.classList.add('gal-empty-map')
        }
        show(src, w, h) {
            if (!src || !w || !h) { this.clear(); return false }
            if (src === this.src) return false
            this.src = src
            this.el.classList.remove('gal-empty-map')
            this.el.style.setProperty('--ar', `${w} / ${h}`)
            this.svg.setAttribute('viewBox', `0 0 ${w} ${h}`)
            this.img.src = src
            this.context.replaceChildren()
            return true
        }
        clear() {
            this.src = null
            this.img.removeAttribute('src')
            this.context.replaceChildren()
            this.mark.replaceChildren()
            this.el.classList.add('gal-empty-map')
        }
        setContext(shapes) { this.context.replaceChildren(...shapes) }
        setMark(shapes) { this.mark.replaceChildren(...shapes) }
    }

    function circle(x, y, r) {
        if (x === null || y === null || !r) return null
        return svgEl('circle', { cx: x, cy: y, r: r })
    }

    function square(x, y, size) {
        if (x === null || y === null || !size) return null
        return svgEl('rect', { x: x - size / 2, y: y - size / 2, width: size, height: size })
    }

    /* ---------- the gallery instance ---------- */
    class Gallery {
        constructor(root) {
            this.root = root
            this.gridId = root.dataset.gridId
            this.sortKey = 'completion_time'
            this.sortDir = -1
            this.view = 'gallery'
            this.data = null
            this.order = []
            this.rendered = 0
            this.current = null      // high mag shown on the maps
            this.modalIndex = null
            this.table = null
            this.q = sel => root.querySelector(sel)

            this.scroll = this.q('.gal-scroll')
            this.grid = this.q('.gal-grid')
            this.tableEl = this.q('.gal-table')
            this.maps = {
                atlas: new MapPanel(this.q('.gal-map[data-level="atlas"]')),
                square: new MapPanel(this.q('.gal-map[data-level="square"]')),
                hole: new MapPanel(this.q('.gal-map[data-level="hole"]')),
            }
            this.modalEl = this.q('.gal-modal')
            this.modal = bootstrap.Modal.getInstance(this.modalEl) || new bootstrap.Modal(this.modalEl)
            this.bind()
            this.load()
        }

        bind() {
            // Tooltips go on <body> so the card's overflow and the modal don't clip them;
            // hover-only so they don't stick after a click.
            this.tooltips = [...this.root.querySelectorAll('[data-bs-toggle="tooltip"]')].map(el =>
                new bootstrap.Tooltip(el, { container: 'body', trigger: 'hover' }))
            this.root.querySelectorAll('[data-gal-view]').forEach(btn =>
                btn.addEventListener('click', () => this.setView(btn.dataset.galView)))
            this.q('.gal-sort').addEventListener('change', e => {
                this.sortKey = e.target.value
                this.sortDir = METRICS[this.sortKey].dir
                this.applySort()
            })
            this.q('.gal-dir').addEventListener('click', () => { this.sortDir *= -1; this.applySort() })
            this.q('.gal-refresh').addEventListener('click', () => this.load())

            // Hover: one delegated listener, coalesced to one update per frame.
            let pending = null
            this.grid.addEventListener('mouseover', e => {
                const tile = e.target.closest('.gal-tile')
                if (!tile) return
                if (pending === null) requestAnimationFrame(() => { this.showLocation(pending); pending = null })
                pending = tile.dataset.id
            })
            this.grid.addEventListener('click', e => {
                const tile = e.target.closest('.gal-tile')
                if (tile) this.openCard(this.indexOf(tile.dataset.id))
            })

            this.observer = new IntersectionObserver(entries => {
                if (entries.some(e => e.isIntersecting)) this.renderChunk()
            }, { root: this.scroll, rootMargin: '600px 0px' })
            this.observer.observe(this.q('.gal-sentinel'))

            this.q('.gal-prev').addEventListener('click', () => this.step(-1))
            this.q('.gal-next').addEventListener('click', () => this.step(1))
            this.modalEl.addEventListener('hidden.bs.modal', () => {
                this.modalIndex = null
                this.q('.gal-modal-body').replaceChildren()
            })
        }

        async load() {
            const btn = this.q('.gal-refresh i')
            btn.classList.add('gal-spin')
            try {
                const response = await fetch(`/api/grids/${this.gridId}/gallery/`, { headers: { Accept: 'application/json' } })
                if (!response.ok) throw new Error(`HTTP ${response.status}`)
                this.data = await response.json()
            } catch (err) {
                console.error('Gallery: could not load high mags', err)
                this.q('.gal-count').textContent = 'Could not load high mags'
                return
            } finally {
                btn.classList.remove('gal-spin')
            }
            this.byId = new Map(this.data.highmags.map(hm => [hm.id, hm]))
            // High mags per medium-mag image and holes-with-data per square, for the faint context markers.
            this.byMmHole = new Map()
            this.holesBySquare = new Map()
            for (const hm of this.data.highmags) {
                if (!this.byMmHole.has(hm.mm_hole)) this.byMmHole.set(hm.mm_hole, [])
                this.byMmHole.get(hm.mm_hole).push(hm)
                if (!this.holesBySquare.has(hm.square)) this.holesBySquare.set(hm.square, new Set())
                this.holesBySquare.get(hm.square).add(hm.hole)
            }
            this.drawAtlas()
            if (this.table) this.table.setGridOption('rowData', this.data.highmags)
            this.applySort()
            if (this.current && this.byId.has(this.current)) {
                const id = this.current
                this.current = null
                this.showLocation(id)
            } else if (this.order.length) {
                this.showLocation(this.order[0].id)
            }
        }

        updateDirButton() {
            const btn = this.q('.gal-dir')
            btn.querySelector('i').className = this.sortDir > 0 ? 'bi bi-sort-up' : 'bi bi-sort-down'
            const text = this.sortDir > 0 ? 'Ascending: click for descending' : 'Descending: click for ascending'
            // Bootstrap 5.0 tooltips read their text from data-bs-original-title once initialised.
            btn.setAttribute('data-bs-original-title', text)
            btn.setAttribute('aria-label', text)
            // If the tooltip is open (the user just clicked), update its visible text too.
            const tip = bootstrap.Tooltip.getInstance(btn)
            const inner = tip && tip.tip && tip.tip.querySelector('.tooltip-inner')
            if (inner) inner.textContent = text
        }

        indexOf(id) { return this.order.findIndex(hm => hm.id === id) }

        /* ---------- sorting and rendering ---------- */
        applySort() {
            if (!this.data) return
            this.order = this.data.highmags.slice().sort(compare(this.sortKey, this.sortDir))
            this.q('.gal-sort').value = this.sortKey
            this.updateDirButton()
            this.q('.gal-count').textContent = `${this.order.length} micrograph${this.order.length === 1 ? '' : 's'}`
            this.q('.gal-empty').classList.toggle('d-none', this.order.length > 0)
            this.grid.replaceChildren()
            this.rendered = 0
            this.scroll.scrollTop = 0
            this.renderChunk()
            if (this.table) this.syncTableSort()
        }

        renderChunk() {
            if (this.view !== 'gallery' || this.rendered >= this.order.length) return
            const metric = METRICS[this.sortKey]
            const frag = document.createDocumentFragment()
            const end = Math.min(this.rendered + CHUNK, this.order.length)
            for (let i = this.rendered; i < end; i++) {
                const hm = this.order[i]
                const tile = document.createElement('div')
                tile.className = 'gal-tile'
                tile.dataset.id = hm.id
                if (hm.id === this.current) tile.classList.add('gal-current')
                const sq = this.data.squares[hm.square]
                tile.innerHTML =
                    `<img loading="lazy" decoding="async" alt="">` +
                    `<div class="gal-caption"><span>${sq ? `Sq ${sq.number} · ` : ''}H ${hm.label}</span>` +
                    `<span class="gal-metric">${metric.fmt(hm)}</span></div>`
                tile.firstChild.src = thumbUrl(hm)
                frag.append(tile)
            }
            this.grid.append(frag)
            this.rendered = end
        }

        setView(view) {
            this.view = view
            this.root.querySelectorAll('[data-gal-view]').forEach(b => b.classList.toggle('active', b.dataset.galView === view))
            this.scroll.classList.toggle('d-none', view !== 'gallery')
            this.tableEl.classList.toggle('d-none', view !== 'table')
            if (view === 'table') {
                if (!this.table) this.createTable()
                else { this.table.setGridOption('rowData', this.data ? this.data.highmags : []); this.syncTableSort() }
            } else {
                this.renderChunk()
            }
        }

        /* ---------- table view (ag-grid) ---------- */
        createTable() {
            const num = (field, header, digits, extra = {}) => ({
                field, headerName: header, type: 'numericColumn', width: 110,
                valueFormatter: p => fmt(p.value, digits), ...extra,
            })
            const options = {
                rowData: this.data ? this.data.highmags : [],
                getRowId: p => p.data.id,
                rowHeight: 48,
                animateRows: false,
                defaultColDef: { sortable: true, resizable: true, filter: true },
                columnDefs: [
                    {
                        headerName: '', field: 'thumb', width: 60, sortable: false, filter: false,
                        cellRenderer: p => {
                            const img = document.createElement('img')
                            img.loading = 'lazy'; img.decoding = 'async'; img.className = 'gal-cell-thumb'
                            img.src = thumbUrl(p.data)
                            return img
                        },
                    },
                    {
                        headerName: 'Square', width: 90, type: 'numericColumn',
                        valueGetter: p => (this.data.squares[p.data.square] || {}).number,
                    },
                    {
                        field: 'label', headerName: 'Hole', width: 90,
                        comparator: (a, b, na, nb) => (na.data.hole_number - nb.data.hole_number) || (na.data.number - nb.data.number),
                    },
                    num('ctffit', 'CTF fit (Å)', 1),
                    num('defocus', 'Defocus (Å)', 0),
                    num('astig', 'Astig (Å)', 0),
                    num('angast', 'Astig angle (°)', 0),
                    num('ice_thickness', 'Ice (nm)', 0),
                    num('offset', 'Offset (µm)', 2),
                    num('pixel_size', 'Pixel (Å)', 3),
                    { field: 'frames', headerName: 'Frames', width: 220 },
                    {
                        field: 'completion_time', headerName: 'Completed', width: 170,
                        valueFormatter: p => p.value ? new Date(p.value).toLocaleString() : '',
                    },
                ],
                onCellMouseOver: p => this.showLocation(p.data.id),
                onRowClicked: p => this.openCard(this.indexOf(p.data.id)),
                onSortChanged: () => this.tableSortChanged(),
            }
            this.table = agGrid.createGrid(this.tableEl, options)
            this.syncTableSort()
        }

        syncTableSort() {
            if (!this.table) return
            this._syncing = true
            this.table.applyColumnState({
                state: [{ colId: this.sortKey, sort: this.sortDir > 0 ? 'asc' : 'desc' }],
                defaultState: { sort: null },
            })
            this._syncing = false
        }

        tableSortChanged() {
            if (this._syncing) return
            // Follow the table's order so the modal's previous/next matches what is on screen.
            const sorted = this.table.getColumnState().find(c => c.sort)
            if (sorted && METRICS[sorted.colId]) {
                this.sortKey = sorted.colId
                this.sortDir = sorted.sort === 'asc' ? 1 : -1
            }
            const order = []
            this.table.forEachNodeAfterFilterAndSort(node => order.push(node.data))
            this.order = order
            this.q('.gal-sort').value = this.sortKey
            this.updateDirButton()
            this.grid.replaceChildren()
            this.rendered = 0
        }

        /* ---------- location overlays ---------- */
        drawAtlas() {
            const atlas = this.data.atlas
            if (!atlas) { this.maps.atlas.clear(); return }
            this.maps.atlas.show(atlas.url, atlas.w, atlas.h)
            // Faint outline of every square that has high mags.
            const shapes = []
            for (const id of this.holesBySquare.keys()) {
                const sq = this.data.squares[id]
                const s = sq && square(sq.x, sq.y, sq.size)
                if (s) shapes.push(s)
            }
            this.maps.atlas.setContext(shapes)
        }

        showLocation(id) {
            if (!id || id === this.current || !this.data) return
            const hm = this.byId.get(id)
            if (!hm) return
            this.root.querySelectorAll('.gal-tile.gal-current').forEach(t => t.classList.remove('gal-current'))
            const tile = this.grid.querySelector(`.gal-tile[data-id="${CSS.escape(id)}"]`)
            if (tile) tile.classList.add('gal-current')
            this.current = id

            const sq = this.data.squares[hm.square]
            const hole = this.data.holes[hm.hole]
            const mm = this.data.holes[hm.mm_hole]

            // Atlas: the square.
            const atlasMark = sq && square(sq.x, sq.y, sq.size)
            this.maps.atlas.setMark(atlasMark ? [atlasMark] : [])

            // Square: swap image if needed, then the hole.
            if (sq && this.maps.square.show(sq.url, sq.w, sq.h)) {
                const ctx = []
                for (const hid of this.holesBySquare.get(hm.square) || []) {
                    const h = this.data.holes[hid]
                    const c = h && circle(h.x, h.y, h.r)
                    if (c) ctx.push(c)
                }
                this.maps.square.setContext(ctx)
            } else if (!sq) this.maps.square.clear()
            const holeMark = hole && circle(hole.x, hole.y, hole.r)
            this.maps.square.setMark(holeMark ? [holeMark] : [])
            this.q('[data-title="square"]').textContent = sq ? `Square ${sq.number}` : 'Square'

            // Medium mag: swap image if needed, then the exposure.
            if (mm && this.maps.hole.show(mm.url, mm.w, mm.h)) {
                const ctx = []
                for (const other of this.byMmHole.get(hm.mm_hole) || []) {
                    const c = circle(other.x, other.y, mm.hm_r)
                    if (c) ctx.push(c)
                }
                this.maps.hole.setContext(ctx)
            } else if (!mm) this.maps.hole.clear()
            const hmMark = mm && circle(hm.x, hm.y, mm.hm_r)
            this.maps.hole.setMark(hmMark ? [hmMark] : [])
            this.q('[data-title="hole"]').textContent = `Hole ${hm.label}`

            this.preloadAround(id)
        }

        preloadAround(id) {
            const i = this.indexOf(id)
            if (i < 0) return
            this._preloaded = this._preloaded || new Set()
            for (let k = Math.max(0, i - 3); k < Math.min(this.order.length, i + PRELOAD_AHEAD); k++) {
                const hm = this.order[k]
                for (const url of [(this.data.squares[hm.square] || {}).url, (this.data.holes[hm.mm_hole] || {}).url]) {
                    if (!url || this._preloaded.has(url)) continue
                    this._preloaded.add(url)
                    const img = new Image()
                    img.decoding = 'async'
                    img.src = url
                }
            }
        }

        /* ---------- zoomed card ---------- */
        async openCard(index) {
            if (index < 0 || index >= this.order.length) return
            this.modalIndex = index
            const hm = this.order[index]
            this.showLocation(hm.id)
            this.q('.gal-modal-pos').textContent = `${index + 1} / ${this.order.length}`
            this.q('.gal-prev').disabled = index === 0
            this.q('.gal-next').disabled = index === this.order.length - 1
            const body = this.q('.gal-modal-body')
            if (!this.modalEl.classList.contains('show')) this.modal.show()

            const method = (window.currentState && currentState.squareMethod) || ''
            const qs = method ? `?squareMethod=${encodeURIComponent(method)}` : ''
            let html
            try {
                const response = await fetch(`/api/highmag/${hm.id}/card/${qs}`)
                if (!response.ok) throw new Error(`HTTP ${response.status}`)
                html = await response.text()
            } catch (err) {
                console.error('Gallery: could not load card', err)
                body.innerHTML = '<div class="text-danger p-3">Could not load this high mag.</div>'
                return
            }
            if (this.modalIndex !== index) return   // the user already moved on
            body.innerHTML = html
            const wrapper = body.firstElementChild
            if (wrapper) wrapper.className = 'w-100 p-0'
            const card = body.querySelector('.holeCard')
            if (card) {
                // Avoid duplicate ids with the Report tab, which may show the same card.
                card.dataset.hmId = card.id
                card.removeAttribute('id')
                card.classList.add('gal-card')
            }
            body.querySelectorAll('.zoomBtn').forEach(b => b.closest('div').remove())
            body.querySelectorAll('image.lazyHm[data-href]').forEach(img => {
                img.setAttribute('href', img.getAttribute('data-href'))
                img.removeAttribute('data-href')
            })
        }

        step(delta) {
            if (this.modalIndex === null) return
            this.openCard(this.modalIndex + delta)
            const hm = this.order[this.modalIndex]
            const tile = hm && this.grid.querySelector(`.gal-tile[data-id="${CSS.escape(hm.id)}"]`)
            if (tile) tile.scrollIntoView({ block: 'nearest' })
        }

        destroy() {
            (this.tooltips || []).forEach(t => t.dispose())
            if (this.observer) this.observer.disconnect()
            if (this.table) this.table.destroy()
            this.modal.dispose()
        }
    }

    // One keyboard handler for whichever gallery is on the page.
    document.addEventListener('keydown', e => {
        if (!active || active.modalIndex === null || !document.body.contains(active.root)) return
        if (e.key === 'ArrowLeft') { active.step(-1); e.preventDefault() }
        if (e.key === 'ArrowRight') { active.step(1); e.preventDefault() }
    })

    return {
        init(root) {
            if (!root) return
            if (active && active.root !== root) active.destroy()
            active = new Gallery(root)
            return active
        },
        get active() { return active },
    }
})()
