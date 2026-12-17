/* Training set browser page: classes, set edit/delete, image removal, placeholder runs. */
const trainingPage = (function () {
    const page = document.getElementById('trainingSetPage')
    const setsUrl = page.dataset.apiBase              // .../training/api/sets/
    const apiBase = setsUrl.replace(/sets\/$/, '')    // .../training/api/
    const setId = Number(page.dataset.setId)

    async function call(url, method, body) {
        const opts = { method, credentials: 'same-origin', headers: { 'Accept': 'application/json', 'X-CSRFToken': getCsrfToken() } }
        if (body !== undefined) {
            opts.headers['Content-Type'] = 'application/json'
            opts.body = JSON.stringify(body)
        }
        const response = await fetch(url, opts)
        let data = null
        try { data = await response.json() } catch (e) { /* empty */ }
        if (!response.ok) {
            let detail = data && (data.detail || Object.entries(data).map(([k, v]) => `${k}: ${[].concat(v).join(' ')}`).join('; '))
            throw new Error(detail || `${response.status} ${response.statusText}`)
        }
        return data
    }

    function message(text, kind = 'danger') {
        const box = document.getElementById('trainingPageMessage')
        box.innerHTML = ''
        const div = document.createElement('div')
        div.className = `alert alert-${kind} alert-dismissible py-2`
        div.textContent = text
        const close = document.createElement('button')
        close.type = 'button'
        close.className = 'btn-close'
        close.dataset.bsDismiss = 'alert'
        div.appendChild(close)
        box.appendChild(div)
    }

    function reload(tab) {
        const url = new URL(window.location.href)
        url.searchParams.set('tab', tab)
        window.location.href = url.toString()
    }

    async function saveClass(button) {
        const row = button.closest('tr')
        const id = row.dataset.classId
        const field = (name) => row.querySelector(`[name="${name}"]`).value
        const body = {
            training_set: setId,
            name: field('name').trim(),
            index: Number(field('index')),
            color: field('color'),
            default_box_um: field('default_box_um') === '' ? null : Number(field('default_box_um')),
        }
        if (!body.name) return message('A class needs a name')
        try {
            if (id) await call(`${apiBase}classes/${id}/`, 'PATCH', body)
            else await call(`${apiBase}classes/`, 'POST', body)
            reload('classes')
        } catch (err) {
            message(`Could not save class: ${err.message}`)
        }
    }

    async function deleteClass(button) {
        const row = button.closest('tr')
        if (!confirm('Delete this class?')) return
        try {
            await call(`${apiBase}classes/${row.dataset.classId}/`, 'DELETE')
            reload('classes')
        } catch (err) {
            message(`Could not delete class: ${err.message}`)
        }
    }

    async function saveSet(event) {
        event.preventDefault()
        const form = event.target
        try {
            await call(`${setsUrl}${setId}/`, 'PATCH', {
                name: form.name.value.trim(), task_type: form.task_type.value, description: form.description.value,
            })
            window.location.reload()
        } catch (err) {
            bootstrap.Modal.getInstance(document.getElementById('editSetModal'))?.hide()
            message(`Could not save: ${err.message}`)
        }
    }

    async function deleteSet() {
        const name = document.querySelector('#editSetModal [name="name"]').value
        const typed = prompt(`This deletes the training set, all its annotations and its image copies.\nType the name "${name}" to confirm.`)
        if (typed === null) return
        if (typed.trim() !== name) return message('The name did not match; nothing was deleted.', 'warning')
        try {
            await call(`${setsUrl}${setId}/`, 'DELETE')
            window.location.href = page.querySelector('a[href]').getAttribute('href')
        } catch (err) {
            message(`Could not delete: ${err.message}`)
        }
    }

    async function deleteImage(imageId) {
        if (!confirm('Remove this image and its annotations from the training set?')) return
        try {
            await call(`${apiBase}images/${imageId}/`, 'DELETE')
            document.getElementById(`trainingImage${imageId}`)?.remove()
        } catch (err) {
            message(`Could not remove image: ${err.message}`)
        }
    }

    async function startRun(event) {
        event.preventDefault()
        const form = event.target
        const params = {
            epochs: Number(form.epochs.value),
            image_size: Number(form.image_size.value),
            batch_size: Number(form.batch_size.value),
            val_split: Number(form.val_split.value) / 100,
            only_done: form.only_done.checked,
        }
        try {
            await call(`${apiBase}runs/`, 'POST', { training_set: setId, model_type: form.model_type.value, params })
            reload('train')
        } catch (err) {
            message(`Could not start the run: ${err.message}`)
        }
    }

    return { saveClass, deleteClass, saveSet, deleteSet, deleteImage, startRun }
})()
