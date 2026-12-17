/*
 * Training-set annotation editor.
 *
 * Shapes are kept in original-image pixels (the SVG viewBox is shape_y x shape_x, like the report
 * SVGs), so finder coordinates and pixel_size apply directly. They are normalized to [0, 1] only
 * when talking to the API.
 *
 * Depends on image_interactions.js (initZoomPan, zoomAt, startPan, updatePan, endPan, resetZoomPan).
 * Wrapped so loading the file twice (HTMX overlays) does not redeclare anything.
 */
window.TrainingAnnotator = window.TrainingAnnotator || (function () {
    'use strict'

    const SVG_NS = 'http://www.w3.org/2000/svg'
    const TOOLS = {
        select: { key: 'v', icon: 'bi-cursor', label: 'Select / move / resize (V)' },
        fixed: { key: 'f', icon: 'bi-plus-square-dotted', label: 'Fixed-size box centered on click (F)' },
        box: { key: 'b', icon: 'bi-bounding-box', label: 'Drag a box (B)' },
        polygon: { key: 'p', icon: 'bi-pentagon', label: 'Polygon: click points, Enter/double-click to close, Esc to cancel (P)' },
    }
    const MIN_DRAG_SCREEN_PX = 4
    const HANDLE_SCREEN_PX = 6
    let activeInstance = null
    let uid = 0

    function el(tag, attrs = {}, parent = null) {
        const node = document.createElementNS(SVG_NS, tag)
        for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v)
        if (parent) parent.appendChild(node)
        return node
    }

    function html(str) {
        const t = document.createElement('template')
        t.innerHTML = str.trim()
        return t.content.firstElementChild
    }

    function escapeHtml(s) {
        return String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]))
    }

    function csrfToken() {
        if (typeof getCsrfToken === 'function') return getCsrfToken()
        const m = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/)
        return m ? decodeURIComponent(m[1]) : ''
    }

    async function api(url, method = 'GET', body = undefined) {
        const opts = { method, headers: { 'Accept': 'application/json' }, credentials: 'same-origin' }
        if (body !== undefined) {
            opts.headers['Content-Type'] = 'application/json'
            opts.headers['X-CSRFToken'] = csrfToken()
            opts.body = JSON.stringify(body)
        }
        const response = await fetch(url, opts)
        let data = null
        try { data = await response.json() } catch (e) { /* empty body */ }
        if (!response.ok) {
            let detail = data && (data.detail || JSON.stringify(data))
            throw new Error(detail || `${response.status} ${response.statusText}`)
        }
        return data
    }

    const clamp = (v, lo, hi) => Math.min(Math.max(v, lo), hi)

    class TrainingAnnotator {
        constructor(root, opts) {
            this.root = root
            this.opts = opts
            this.apiBase = opts.apiBase.replace(/\/$/, '')
            this.svgId = `trainingSvg${++uid}`
            this.shapes = []
            this.nextShapeId = 1
            this.selectedId = null
            this.activeClassId = null
            this.tool = 'select'
            this.boxUm = null
            this.dirty = false
            this.polygon = null   // points of the polygon being drawn
            this.drag = null      // current mouse interaction
            this.cursor = null    // last pointer position, svg coordinates
            this.spaceDown = false
            this._onKey = this.onKey.bind(this)
            this._onKeyUp = this.onKeyUp.bind(this)
            this._onMouseUp = this.onMouseUp.bind(this)
            this._onMouseMove = this.onMouseMove.bind(this)
            this._onBeforeUnload = (e) => { if (this.dirty && this.isAttached()) { e.preventDefault(); e.returnValue = '' } }
            root.dataset.initialized = '1'
            root.trainingAnnotator = this
            this.init().catch(err => this.fatal(err))
        }

        // ---------- setup ----------

        async init() {
            this.root.innerHTML = '<div class="text-muted p-3"><span class="spinner-border spinner-border-sm"></span> Loading…</div>'
            const [image, trainingSet, annotations] = await Promise.all([
                api(`${this.apiBase}/images/${this.opts.imageId}/`),
                api(`${this.apiBase}/sets/${this.opts.setId}/`),
                api(`${this.apiBase}/images/${this.opts.imageId}/annotations/`),
            ])
            this.image = image
            this.set = trainingSet
            this.classes = trainingSet.classes.slice().sort((a, b) => a.index - b.index)
            this.W = image.shape_y   // columns
            this.H = image.shape_x   // rows
            this.shapes = annotations.map(a => this.fromApi(a)).filter(Boolean)
            this.activeClassId = this.classes.length ? this.classes[0].id : null
            this.boxUm = this.activeClass()?.default_box_um ?? null
            this.build()
            const preferred = trainingSet.task_type === 'segmentation' ? 'polygon' : 'fixed'
            this.setTool(preferred === 'fixed' && !this.image.pixel_size ? 'box' : preferred)
            this.render()
            this.setDirty(false)
            if (activeInstance && activeInstance !== this) activeInstance.detach()
            activeInstance = this
            document.addEventListener('keydown', this._onKey)
            document.addEventListener('keyup', this._onKeyUp)
            document.addEventListener('mouseup', this._onMouseUp)
            document.addEventListener('mousemove', this._onMouseMove)
            window.addEventListener('beforeunload', this._onBeforeUnload)
        }

        fatal(err) {
            console.error(err)
            this.root.innerHTML = `<div class="alert alert-danger m-2">Could not load the annotator: ${escapeHtml(err.message)}</div>`
        }

        isAttached() { return document.body.contains(this.root) }

        detach() {
            document.removeEventListener('keydown', this._onKey)
            document.removeEventListener('keyup', this._onKeyUp)
            document.removeEventListener('mouseup', this._onMouseUp)
            document.removeEventListener('mousemove', this._onMouseMove)
            window.removeEventListener('beforeunload', this._onBeforeUnload)
            if (activeInstance === this) activeInstance = null
        }

        build() {
            const statusOptions = this.opts.statusChoices
                .map(([v, l]) => `<option value="${v}" ${v === this.image.status ? 'selected' : ''}>${escapeHtml(l)}</option>`).join('')
            const toolButtons = Object.entries(TOOLS).map(([name, t]) =>
                `<button type="button" class="btn btn-sm btn-outline-secondary" data-tool="${name}" title="${escapeHtml(t.label)}"><i class="bi ${t.icon}"></i></button>`).join('')
            const nav = (this.opts.prevUrl || this.opts.nextUrl) ? `
                <div class="btn-group btn-group-sm">
                    <button type="button" class="btn btn-outline-secondary" data-nav="prev" ${this.opts.prevUrl ? '' : 'disabled'} title="Previous image"><i class="bi bi-chevron-left"></i></button>
                    <button type="button" class="btn btn-outline-secondary" data-nav="next" ${this.opts.nextUrl ? '' : 'disabled'} title="Next image"><i class="bi bi-chevron-right"></i></button>
                </div>` : ''
            this.root.innerHTML = ''
            this.root.appendChild(html(`
                <div class="ta-editor d-flex flex-column h-100">
                    <div class="ta-toolbar d-flex flex-wrap align-items-center gap-2 py-1">
                        <div class="btn-group" role="group">${toolButtons}</div>
                        <div class="ta-boxsize input-group input-group-sm" title="Side length of the fixed-size box">
                            <span class="input-group-text">Box</span>
                            <input type="number" class="form-control" min="0" step="any" data-role="box-um">
                            <span class="input-group-text">µm</span>
                            <span class="input-group-text text-muted" data-role="box-px">— px</span>
                            <button type="button" class="btn btn-outline-secondary" data-role="box-default" title="Save this size as the default for the active class"><i class="bi bi-pin-angle"></i></button>
                        </div>
                        <button type="button" class="btn btn-sm btn-outline-danger" data-role="delete" title="Delete selected shape (Del)"><i class="bi bi-trash"></i></button>
                        <button type="button" class="btn btn-sm btn-outline-secondary" data-role="reset-zoom" title="Reset zoom (0). Wheel to zoom, middle-drag or Space+drag to pan"><i class="bi bi-arrows-fullscreen"></i></button>
                        <button type="button" class="btn btn-sm btn-outline-secondary" data-role="import" title="Add the boxes found by the finder on this image (not saved until you save)"><i class="bi bi-magic"></i> Import detections</button>
                        <div class="ms-auto d-flex align-items-center gap-2">
                            <span class="small" data-role="message"></span>
                            <select class="form-select form-select-sm w-auto" data-role="status" title="Labeling status">${statusOptions}</select>
                            <button type="button" class="btn btn-sm btn-primary" data-role="save" title="Save (Ctrl+S)"><i class="bi bi-save"></i> Save</button>
                            ${nav}
                        </div>
                    </div>
                    <div class="ta-classes d-flex flex-wrap align-items-center gap-1 py-1" data-role="classes"></div>
                    <div class="ta-canvas flex-grow-1 position-relative">
                        <svg id="${this.svgId}" xmlns="${SVG_NS}" viewBox="0 0 ${this.W} ${this.H}" preserveAspectRatio="xMidYMid meet"></svg>
                    </div>
                    <div class="ta-status small text-muted d-flex gap-3 py-1" data-role="info"></div>
                </div>`))
            this.svg = this.root.querySelector('svg')
            el('image', { href: this.image.file_url, x: 0, y: 0, width: this.W, height: this.H, preserveAspectRatio: 'none' }, this.svg)
            this.layerShapes = el('g', { class: 'ta-shapes' }, this.svg)
            this.layerOverlay = el('g', { class: 'ta-overlay' }, this.svg)
            initZoomPan(this.svgId)
            zoomState[this.svgId].maxScale = 40

            this.$ = (role) => this.root.querySelector(`[data-role="${role}"]`)
            this.root.querySelectorAll('[data-tool]').forEach(b => b.addEventListener('click', () => this.setTool(b.dataset.tool)))
            this.$('delete').addEventListener('click', () => this.deleteSelected())
            this.$('reset-zoom').addEventListener('click', () => { resetZoomPan(this.svgId); this.render() })
            this.$('import').addEventListener('click', () => this.importDetections())
            this.$('save').addEventListener('click', () => this.save())
            this.$('status').addEventListener('change', (e) => this.updateStatus(e.target.value))
            this.$('box-default').addEventListener('click', () => this.saveBoxDefault())
            const boxInput = this.$('box-um')
            boxInput.addEventListener('input', () => {
                const v = parseFloat(boxInput.value)
                this.boxUm = v > 0 ? v : null
                this.updateBoxSizeLabel(false)
                this.renderOverlay()
            })
            this.root.querySelectorAll('[data-nav]').forEach(b => b.addEventListener('click', () => {
                const url = b.dataset.nav === 'prev' ? this.opts.prevUrl : this.opts.nextUrl
                if (url && this.confirmDiscard()) { this.dirty = false; window.location.href = url }
            }))

            this.svg.addEventListener('mousedown', (e) => this.onMouseDown(e))
            this.svg.addEventListener('dblclick', (e) => this.onDblClick(e))
            this.svg.addEventListener('contextmenu', (e) => this.onContextMenu(e))
            this.svg.addEventListener('mouseleave', () => { this.cursor = null; this.renderOverlay() })
            this.svg.addEventListener('wheel', (e) => {
                e.preventDefault()
                zoomAt(this.svgId, e.clientX, e.clientY, e.deltaY)
                this.render()
            }, { passive: false })

            if (!this.image.pixel_size) {
                const b = this.root.querySelector('[data-tool="fixed"]')
                b.disabled = true
                b.title = 'Fixed-size boxes need a pixel size, and this image has none recorded'
                boxInput.disabled = true
            }
            this.buildClasses()
            this.updateBoxSizeLabel(true)
        }

        buildClasses() {
            const container = this.$('classes')
            container.innerHTML = ''
            if (!this.classes.length) {
                container.appendChild(html(`<span class="text-danger small">This training set has no classes. Add one in the training set browser before annotating.</span>`))
                return
            }
            this.classes.forEach((c, i) => {
                const key = i < 9 ? `<kbd class="me-1">${i + 1}</kbd>` : ''
                const b = html(`<button type="button" class="btn btn-sm ta-class-btn" data-class="${c.id}" title="Class index ${c.index}">
                    ${key}<span class="ta-swatch" style="background:${c.color}"></span>${escapeHtml(c.name)}</button>`)
                b.addEventListener('click', () => this.setActiveClass(c.id))
                container.appendChild(b)
            })
            this.highlightClass()
        }

        // ---------- state helpers ----------

        activeClass() { return this.classes.find(c => c.id === this.activeClassId) || null }
        classById(id) { return this.classes.find(c => c.id === id) || null }
        selected() { return this.shapes.find(s => s.id === this.selectedId) || null }

        setTool(tool) {
            if (tool === 'fixed' && !this.image.pixel_size) tool = 'box'
            this.cancelPolygon()
            this.tool = tool
            this.root.querySelectorAll('[data-tool]').forEach(b => b.classList.toggle('active', b.dataset.tool === tool))
            this.root.querySelector('.ta-boxsize').classList.toggle('ta-dim', tool !== 'fixed')
            this.svg.dataset.tool = tool
            this.renderOverlay()
        }

        setActiveClass(id) {
            this.activeClassId = id
            const cls = this.activeClass()
            if (cls && cls.default_box_um) {
                this.boxUm = cls.default_box_um
                this.updateBoxSizeLabel(true)
            }
            const shape = this.selected()
            if (shape && shape.classId !== id) {
                shape.classId = id
                this.setDirty(true)
            }
            this.highlightClass()
            this.render()
        }

        highlightClass() {
            this.root.querySelectorAll('[data-class]').forEach(b => {
                const active = Number(b.dataset.class) === this.activeClassId
                b.classList.toggle('active', active)
            })
        }

        boxSidePx() {
            if (!this.boxUm || !this.image.pixel_size) return null
            return this.boxUm * 10000 / this.image.pixel_size
        }

        updateBoxSizeLabel(syncInput) {
            if (syncInput) this.$('box-um').value = this.boxUm ?? ''
            const px = this.boxSidePx()
            this.$('box-px').textContent = px ? `${Math.round(px)} px` : '— px'
        }

        setDirty(dirty) {
            this.dirty = dirty
            this.$('save').classList.toggle('btn-warning', dirty)
            this.$('save').classList.toggle('btn-primary', !dirty)
            if (dirty) this.message('Unsaved changes', 'text-warning')
            this.updateInfo()
        }

        message(text, cls = 'text-muted') {
            const m = this.$('message')
            m.className = `small ${cls}`
            m.textContent = text
        }

        updateInfo() {
            const boxes = this.shapes.filter(s => s.kind === 'box').length
            const polys = this.shapes.length - boxes
            const px = this.image.pixel_size ? `${(this.image.pixel_size / 10).toFixed(2)} nm/px` : 'no pixel size'
            this.$('info').innerHTML = `<span>${escapeHtml(this.image.source_level)} · ${escapeHtml(this.image.source_name)}</span>
                <span>${this.W}×${this.H} px · ${px}</span><span>${boxes} boxes · ${polys} polygons</span>`
        }

        confirmDiscard() {
            return !this.dirty || window.confirm('You have unsaved annotations. Leave without saving?')
        }

        // ---------- conversions ----------

        fromApi(a) {
            const g = a.geometry
            const base = { id: this.nextShapeId++, classId: a.label_class, kind: a.kind }
            if (a.kind === 'box') return { ...base, x: g.x * this.W, y: g.y * this.H, w: g.w * this.W, h: g.h * this.H }
            if (a.kind === 'polygon') return { ...base, points: g.points.map(([x, y]) => [x * this.W, y * this.H]) }
            return null
        }

        toApi(s) {
            const nx = (v) => clamp(v / this.W, 0, 1)
            const ny = (v) => clamp(v / this.H, 0, 1)
            if (s.kind === 'box') {
                const x = nx(s.x), y = ny(s.y)
                return { label_class: s.classId, kind: 'box', geometry: { x, y, w: Math.min(nx(s.w), 1 - x), h: Math.min(ny(s.h), 1 - y) } }
            }
            return { label_class: s.classId, kind: 'polygon', geometry: { points: s.points.map(([x, y]) => [nx(x), ny(y)]) } }
        }

        svgPoint(e) {
            const pt = this.svg.createSVGPoint()
            pt.x = e.clientX
            pt.y = e.clientY
            const p = pt.matrixTransform(this.svg.getScreenCTM().inverse())
            return { x: p.x, y: p.y }
        }

        /** svg units per screen pixel at the current zoom */
        unitsPerPx() {
            const rect = this.svg.getBoundingClientRect()
            const state = zoomState[this.svgId]
            if (!rect.width || !rect.height || !state) return 1
            return Math.max(state.w / rect.width, state.h / rect.height)
        }

        clipBox(x0, y0, x1, y1) {
            const ax = clamp(Math.min(x0, x1), 0, this.W), bx = clamp(Math.max(x0, x1), 0, this.W)
            const ay = clamp(Math.min(y0, y1), 0, this.H), by = clamp(Math.max(y0, y1), 0, this.H)
            return { x: ax, y: ay, w: bx - ax, h: by - ay }
        }

        // ---------- rendering ----------

        render() {
            this.layerShapes.innerHTML = ''
            const u = this.unitsPerPx()
            for (const s of this.shapes) {
                const cls = this.classById(s.classId)
                const color = cls ? cls.color : '#888888'
                const sel = s.id === this.selectedId
                const attrs = { class: `ta-shape${sel ? ' ta-selected' : ''}`, stroke: color, fill: color, 'data-shape': s.id }
                if (s.kind === 'box') el('rect', { ...attrs, x: s.x, y: s.y, width: s.w, height: s.h }, this.layerShapes)
                else el('polygon', { ...attrs, points: s.points.map(p => p.join(',')).join(' ') }, this.layerShapes)
            }
            const s = this.selected()
            if (s && this.tool === 'select') {
                const r = HANDLE_SCREEN_PX * u
                for (const h of this.handlesFor(s)) {
                    el('rect', { class: 'ta-handle', x: h.x - r, y: h.y - r, width: 2 * r, height: 2 * r, 'data-handle': h.name }, this.layerShapes)
                }
            }
            this.renderOverlay()
            this.updateInfo()
        }

        handlesFor(s) {
            if (s.kind === 'box') {
                return [
                    { name: 'nw', x: s.x, y: s.y }, { name: 'ne', x: s.x + s.w, y: s.y },
                    { name: 'sw', x: s.x, y: s.y + s.h }, { name: 'se', x: s.x + s.w, y: s.y + s.h },
                ]
            }
            return s.points.map((p, i) => ({ name: `v${i}`, x: p[0], y: p[1] }))
        }

        renderOverlay() {
            if (!this.layerOverlay) return
            this.layerOverlay.innerHTML = ''
            const cls = this.activeClass()
            const color = cls ? cls.color : '#888888'
            const u = this.unitsPerPx()
            if (this.tool === 'fixed' && this.cursor && !this.drag) {
                const side = this.boxSidePx()
                if (side) {
                    const b = this.clipBox(this.cursor.x - side / 2, this.cursor.y - side / 2, this.cursor.x + side / 2, this.cursor.y + side / 2)
                    el('rect', { class: 'ta-preview', stroke: color, x: b.x, y: b.y, width: b.w, height: b.h }, this.layerOverlay)
                }
            }
            if (this.drag && this.drag.type === 'newbox') {
                const b = this.clipBox(this.drag.start.x, this.drag.start.y, this.drag.current.x, this.drag.current.y)
                el('rect', { class: 'ta-preview', stroke: color, x: b.x, y: b.y, width: b.w, height: b.h }, this.layerOverlay)
            }
            if (this.polygon && this.polygon.length) {
                const pts = this.polygon.slice()
                if (this.cursor) pts.push([this.cursor.x, this.cursor.y])
                el('polyline', { class: 'ta-preview', stroke: color, points: pts.map(p => p.join(',')).join(' ') }, this.layerOverlay)
                const r = HANDLE_SCREEN_PX * u
                this.polygon.forEach((p, i) => el('circle', { class: i === 0 ? 'ta-vertex ta-first' : 'ta-vertex', cx: p[0], cy: p[1], r }, this.layerOverlay))
            }
        }

        // ---------- mouse ----------

        onMouseDown(e) {
            if (!this.classes.length) return
            const p = this.svgPoint(e)
            if (e.button === 1 || (e.button === 0 && this.spaceDown)) {
                e.preventDefault()
                startPan(this.svgId, e.clientX, e.clientY)
                this.drag = { type: 'pan' }
                return
            }
            if (e.button !== 0) return
            e.preventDefault()

            if (this.tool === 'select') {
                const handle = e.target.dataset.handle
                const shape = this.selected()
                if (handle && shape) {
                    this.drag = { type: 'handle', handle, shapeId: shape.id, orig: JSON.parse(JSON.stringify(shape)) }
                    return
                }
                const shapeId = Number(e.target.dataset.shape)
                if (shapeId) {
                    this.selectedId = shapeId
                    const s = this.selected()
                    this.activeClassId = s.classId
                    this.highlightClass()
                    this.drag = { type: 'move', shapeId, start: p, orig: JSON.parse(JSON.stringify(s)), moved: false }
                } else {
                    this.selectedId = null
                }
                this.render()
                return
            }

            if (this.tool === 'fixed') {
                const side = this.boxSidePx()
                if (!side) { this.message('Enter a box size in µm first', 'text-danger'); this.$('box-um').focus(); return }
                const b = this.clipBox(p.x - side / 2, p.y - side / 2, p.x + side / 2, p.y + side / 2)
                if (b.w > 0 && b.h > 0) this.addShape({ kind: 'box', ...b })
                return
            }

            if (this.tool === 'box') {
                this.drag = { type: 'newbox', start: p, current: p }
                return
            }

            if (this.tool === 'polygon') {
                if (!this.polygon) this.polygon = []
                const r = HANDLE_SCREEN_PX * 1.5 * this.unitsPerPx()
                const first = this.polygon[0]
                if (this.polygon.length >= 3 && Math.hypot(p.x - first[0], p.y - first[1]) <= r) {
                    this.closePolygon()
                    return
                }
                this.polygon.push([clamp(p.x, 0, this.W), clamp(p.y, 0, this.H)])
                this.renderOverlay()
            }
        }

        onMouseMove(e) {
            if (!this.isAttached()) return this.detach()
            if (this.drag && this.drag.type === 'pan') {
                updatePan(this.svgId, e.clientX, e.clientY)
                return
            }
            const overSvg = e.target === this.svg || this.svg.contains(e.target)
            if (!overSvg && !this.drag) return
            const p = this.svgPoint(e)
            this.cursor = overSvg ? p : null
            if (!this.drag) { this.renderOverlay(); return }

            if (this.drag.type === 'newbox') {
                this.drag.current = p
                this.renderOverlay()
            } else if (this.drag.type === 'move') {
                const s = this.shapes.find(x => x.id === this.drag.shapeId)
                let dx = p.x - this.drag.start.x, dy = p.y - this.drag.start.y
                const o = this.drag.orig
                if (s.kind === 'box') {
                    s.x = clamp(o.x + dx, 0, this.W - o.w)
                    s.y = clamp(o.y + dy, 0, this.H - o.h)
                } else {
                    const xs = o.points.map(q => q[0]), ys = o.points.map(q => q[1])
                    dx = clamp(dx, -Math.min(...xs), this.W - Math.max(...xs))
                    dy = clamp(dy, -Math.min(...ys), this.H - Math.max(...ys))
                    s.points = o.points.map(([x, y]) => [x + dx, y + dy])
                }
                this.drag.moved = true
                this.render()
            } else if (this.drag.type === 'handle') {
                const s = this.shapes.find(x => x.id === this.drag.shapeId)
                const o = this.drag.orig
                const q = { x: clamp(p.x, 0, this.W), y: clamp(p.y, 0, this.H) }
                if (s.kind === 'box') {
                    const h = this.drag.handle
                    const x0 = h.includes('w') ? q.x : o.x, x1 = h.includes('e') ? q.x : o.x + o.w
                    const y0 = h.includes('n') ? q.y : o.y, y1 = h.includes('s') ? q.y : o.y + o.h
                    Object.assign(s, this.clipBox(x0, y0, x1, y1))
                } else {
                    const i = Number(this.drag.handle.slice(1))
                    s.points[i] = [q.x, q.y]
                }
                this.drag.moved = true
                this.render()
            }
        }

        onMouseUp(e) {
            if (!this.drag) return
            const drag = this.drag
            this.drag = null
            if (drag.type === 'pan') { endPan(this.svgId); this.render(); return }
            if (drag.type === 'newbox') {
                const b = this.clipBox(drag.start.x, drag.start.y, drag.current.x, drag.current.y)
                const min = MIN_DRAG_SCREEN_PX * this.unitsPerPx()
                if (b.w >= min && b.h >= min) this.addShape({ kind: 'box', ...b })
                else this.renderOverlay()
                return
            }
            if (drag.type === 'move' || drag.type === 'handle') {
                const s = this.shapes.find(x => x.id === drag.shapeId)
                if (s && s.kind === 'box' && (s.w <= 0 || s.h <= 0)) Object.assign(s, drag.orig)
                if (drag.moved) this.setDirty(true)
                this.render()
            }
        }

        onDblClick(e) {
            if (this.tool !== 'polygon' || !this.polygon) return
            e.preventDefault()
            // the two clicks of a double click each added a point; drop the duplicate
            if (this.polygon.length >= 2) {
                const [a, b] = this.polygon.slice(-2)
                if (Math.hypot(a[0] - b[0], a[1] - b[1]) <= HANDLE_SCREEN_PX * this.unitsPerPx()) this.polygon.pop()
            }
            this.closePolygon()
        }

        onContextMenu(e) {
            e.preventDefault()
            if (this.polygon) { this.polygon.pop(); if (!this.polygon.length) this.polygon = null; this.renderOverlay(); return }
            const shapeId = Number(e.target.dataset.shape)
            if (shapeId) {
                this.shapes = this.shapes.filter(s => s.id !== shapeId)
                if (this.selectedId === shapeId) this.selectedId = null
                this.setDirty(true)
                this.render()
            }
        }

        // ---------- editing ----------

        addShape(shape) {
            const s = { id: this.nextShapeId++, classId: this.activeClassId, ...shape }
            this.shapes.push(s)
            this.selectedId = s.id
            this.setDirty(true)
            this.render()
            return s
        }

        closePolygon() {
            if (this.polygon && this.polygon.length >= 3) this.addShape({ kind: 'polygon', points: this.polygon })
            else if (this.polygon) this.message('A polygon needs at least 3 points', 'text-danger')
            this.polygon = null
            this.renderOverlay()
        }

        cancelPolygon() {
            this.polygon = null
            this.renderOverlay()
        }

        deleteSelected() {
            if (this.selectedId === null) return
            this.shapes = this.shapes.filter(s => s.id !== this.selectedId)
            this.selectedId = null
            this.setDirty(true)
            this.render()
        }

        // ---------- keyboard ----------

        onKey(e) {
            if (!this.isAttached()) return this.detach()
            const t = e.target
            if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.tagName === 'SELECT' || t.isContentEditable)) return
            if (document.querySelector('.modal.show')) return
            const key = e.key
            if ((e.ctrlKey || e.metaKey) && key.toLowerCase() === 's') { e.preventDefault(); this.save(); return }
            if (e.ctrlKey || e.metaKey || e.altKey) return
            if (key === ' ') { this.spaceDown = true; this.svg.classList.add('ta-panning'); e.preventDefault(); return }
            if (key === 'Escape') {
                e.stopImmediatePropagation()
                if (this.polygon) this.cancelPolygon()
                else { this.selectedId = null; this.render() }
                return
            }
            if (key === 'Enter' && this.polygon) { e.preventDefault(); this.closePolygon(); return }
            if (key === 'Delete' || key === 'Backspace') { e.preventDefault(); this.deleteSelected(); return }
            if (key === '0') { resetZoomPan(this.svgId); this.render(); return }
            if (key === '[' || key === ']') {
                if (this.boxUm) {
                    this.boxUm = +(this.boxUm * (key === ']' ? 1.1 : 1 / 1.1)).toPrecision(4)
                    this.updateBoxSizeLabel(true)
                    this.renderOverlay()
                }
                return
            }
            if (/^[1-9]$/.test(key)) {
                const cls = this.classes[Number(key) - 1]
                if (cls) this.setActiveClass(cls.id)
                return
            }
            const tool = Object.entries(TOOLS).find(([, v]) => v.key === key.toLowerCase())
            if (tool) this.setTool(tool[0])
        }

        onKeyUp(e) {
            if (e.key === ' ') { this.spaceDown = false; this.svg && this.svg.classList.remove('ta-panning') }
        }

        // ---------- server actions ----------

        async save() {
            const btn = this.$('save')
            btn.disabled = true
            this.message('Saving…')
            try {
                const result = await api(`${this.apiBase}/images/${this.image.id}/annotations/`, 'PUT', this.shapes.map(s => this.toApi(s)))
                this.shapes = result.annotations.map(a => this.fromApi(a))
                this.selectedId = null
                this.image.status = result.status
                this.$('status').value = result.status
                this.setDirty(false)
                this.message(`Saved ${this.shapes.length} annotation${this.shapes.length === 1 ? '' : 's'}`, 'text-success')
                this.render()
                this.root.dispatchEvent(new CustomEvent('training:saved', { bubbles: true, detail: { imageId: this.image.id } }))
            } catch (err) {
                this.message(`Save failed: ${err.message}`, 'text-danger')
            } finally {
                btn.disabled = false
            }
        }

        async updateStatus(value) {
            try {
                const image = await api(`${this.apiBase}/images/${this.image.id}/`, 'PATCH', { status: value })
                this.image.status = image.status
                this.message('Status updated', 'text-success')
            } catch (err) {
                this.$('status').value = this.image.status
                this.message(`Could not update status: ${err.message}`, 'text-danger')
            }
        }

        async saveBoxDefault() {
            const cls = this.activeClass()
            if (!cls || !this.boxUm) { this.message('Pick a class and a box size first', 'text-danger'); return }
            try {
                const updated = await api(`${this.apiBase}/classes/${cls.id}/`, 'PATCH', { default_box_um: this.boxUm })
                cls.default_box_um = updated.default_box_um
                this.message(`Default box for "${cls.name}" set to ${updated.default_box_um} µm`, 'text-success')
            } catch (err) {
                this.message(`Could not save default: ${err.message}`, 'text-danger')
            }
        }

        async importDetections() {
            const btn = this.$('import')
            btn.disabled = true
            this.message('Importing detections…')
            try {
                const detections = await api(`${this.apiBase}/images/${this.image.id}/detections/`)
                const byName = new Map(this.classes.map(c => [c.name.toLowerCase(), c.id]))
                const byIndex = new Map(this.classes.map(c => [String(c.index), c.id]))
                const side = this.boxSidePx()
                let added = 0, skipped = 0
                for (const d of detections) {
                    const label = d.label == null ? null : String(d.label).toLowerCase()
                    const classId = (label && (byName.get(label) ?? byIndex.get(label))) ?? this.activeClassId
                    let b
                    if (d.centered) {
                        if (!side) { skipped++; continue }
                        const cx = d.x * this.W, cy = d.y * this.H
                        b = this.clipBox(cx - side / 2, cy - side / 2, cx + side / 2, cy + side / 2)
                    } else {
                        b = { x: d.x * this.W, y: d.y * this.H, w: d.w * this.W, h: d.h * this.H }
                    }
                    if (b.w <= 0 || b.h <= 0) { skipped++; continue }
                    this.shapes.push({ id: this.nextShapeId++, classId, kind: 'box', ...b })
                    added++
                }
                if (added) this.setDirty(true)
                this.render()
                let msg = `Imported ${added} detection${added === 1 ? '' : 's'} — review, then save`
                if (skipped) msg += ` (${skipped} skipped: set a box size for point targets)`
                this.message(msg, added ? 'text-success' : 'text-muted')
            } catch (err) {
                this.message(`Import failed: ${err.message}`, 'text-danger')
            } finally {
                btn.disabled = false
            }
        }
    }

    /** Initialize every .training-annotator element that is not initialized yet. */
    TrainingAnnotator.initAll = function (scope = document) {
        scope.querySelectorAll('.training-annotator:not([data-initialized])').forEach(node => {
            new TrainingAnnotator(node, {
                imageId: Number(node.dataset.imageId),
                setId: Number(node.dataset.setId),
                apiBase: node.dataset.apiBase,
                prevUrl: node.dataset.prevUrl || null,
                nextUrl: node.dataset.nextUrl || null,
                statusChoices: JSON.parse(node.dataset.statusChoices),
            })
        })
    }

    return TrainingAnnotator
})()
