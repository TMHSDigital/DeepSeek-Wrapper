// The Settings page. It takes the place of the chat, which stays in the page (a reply goes on being
// written). Changes are kept at once, and the last one can be undone. Settings of the app are kept by
// the server; those of the page (see prefs.js) and the prompts are kept in this browser.
(function () {
    const byId = id => document.getElementById(id);
    const esc = text => String(text ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
    function h(markup) {
        const template = document.createElement('template');
        template.innerHTML = markup.trim();
        return template.content.firstElementChild;
    }
    let serial = 0;
    const uid = () => 'set-' + (++serial);
    const plural = (n, one, many = one + 's') => `${n.toLocaleString('en-US')} ${n === 1 ? one : many}`;

    // What the server said last
    const app = { version: '', needs: 'elsewhere', config: {}, defaults: {}, default_model: '', key: { state: 'none' }, tools: {} };
    const models = { list: [], current: '', outside: false, error: '' };
    let chats = null;

    async function ask(method, url, body) {
        const headers = {};
        if (body !== undefined) headers['Content-Type'] = 'application/json';
        const pass = getPref('ds_local_access');
        if (pass) headers['X-Local-Access'] = pass;
        let response, data;
        try {
            response = await fetch(url, { method, headers, cache: 'no-store', body: body === undefined ? undefined : JSON.stringify(body) });
            data = await response.json();
        } catch (error) {
            throw new Error('The app did not answer. Is it still running?');
        }
        if (response.ok && data.success) return data;
        lockedOut(data);
        if (data.needs && data.needs !== app.needs) { app.needs = data.needs; store.changed(); }
        throw Object.assign(new Error(data.error || 'The app refused this.'), { data });
    }

    /* Values, their names and how they read */

    const NAMES = {
        model: 'Model', reasoning: 'Reasoning', variety: 'Variety', limit: 'Longest reply', prompt: 'Prompt', theme: 'Colors',
        compact: 'Compact spacing', times: 'Message times', opened: 'Open reasoning', follow: 'Follow new replies', save: 'Save chats',
    };
    const REASONING = [['off', 'Off'], ['low', 'Low'], ['high', 'High'], ['max', 'Max']];
    const THEMES = [['system', 'Automatic'], ['light', 'Light'], ['dark', 'Dark']];
    const PREFS = { theme: 'theme', compact: 'ds_compact_density', times: 'ds_show_timestamps', opened: 'ds_details_default', follow: 'ds_follow_replies' };
    const CONFIG = { reasoning: 'reasoning', variety: 'temperature', limit: 'max_tokens', save: 'save_chats' };
    // Settings of earlier versions that are still honored where they were changed. Only Reset clears them.
    const OLD_PREFS = ['ds_reduced_motion', 'ds_history_window'];

    // The saved prompts. The one in use is known by its text (ds_system_prompt), which every message sends.
    function promptList() {
        const saved = getPref('ds_prompt_presets'), names = new Set();
        const unique = name => { let n = name, i = 2; while (names.has(n)) n = `${name} (${i++})`; names.add(n); return n; };
        const list = (Array.isArray(saved) ? saved : [])
            .filter(p => p && typeof p.name === 'string' && typeof p.prompt === 'string')
            .map(p => ({ name: unique(p.name.trim() || 'No name'), prompt: p.prompt }));
        // Earlier versions could use a text without saving it under a name.
        const text = getPref('ds_system_prompt').trim();
        if (text && !list.some(p => p.prompt.trim() === text)) list.push({ name: unique('My prompt'), prompt: text });
        return list;
    }
    function promptInUse() {
        const text = getPref('ds_system_prompt').trim(), same = promptList().filter(p => p.prompt.trim() === text);
        return !text ? '' : (same.find(p => p.name === getPref('ds_prompt_name')) || same[0]).name;
    }

    // A text in use, its name and the list belong together: Undo puts all three back.
    const PROMPT_PARTS = ['ds_prompt_presets', 'ds_system_prompt', 'ds_prompt_name'];
    const keep = (pref, value) => { if (!setPref(pref, value)) throw new Error('This browser could not store it. Its storage is full or switched off.'); };

    function get(key) {
        if (key === 'prompts') return Object.fromEntries(PROMPT_PARTS.map(p => [p, getPref(p)]));
        if (key === 'model') return models.current;
        if (key === 'prompt') return promptInUse();
        if (key === 'list') return promptList();
        if (key === 'save') return !!chats?.saving;
        if (key === 'keep') return chats?.retention_days || 0;
        if (key === 'old') return Object.fromEntries(OLD_PREFS.map(p => [p, getPref(p)]));
        return key in PREFS ? getPref(PREFS[key]) : app.config[CONFIG[key]];
    }
    async function put(key, value, all) {
        if (key === 'model') { await ask('POST', '/api/set-model', { model: value }); models.current = value; }
        else if (key === 'keep') { chats.retention_days = (await ask('POST', '/api/chat-retention', { days: value, would_delete: 0 })).days; }
        else if (key in CONFIG) {
            await ask('POST', '/api/set-config', { key: CONFIG[key], value });
            if (key === 'save') chats.saving = value; else app.config[CONFIG[key]] = value;
        }
        else if (key in PREFS) keep(PREFS[key], value);
        else if (key === 'old') OLD_PREFS.forEach(p => keep(p, value[p]));
        else if (key === 'prompts') PROMPT_PARTS.forEach(p => keep(p, value[p]));
        else if (key === 'list') keep('ds_prompt_presets', value);
        else if (key === 'prompt') {
            keep('ds_system_prompt', (all.list || promptList()).find(p => p.name === value)?.prompt || '');
            keep('ds_prompt_name', value);
        }
    }
    function read(key) {
        const value = get(key), of = list => list.find(([id]) => id === value)?.[1] ?? '';
        if (key === 'reasoning') return of(REASONING);
        if (key === 'theme') return of(THEMES);
        if (key === 'model') return value;
        if (key === 'limit') return value ? Number(value).toLocaleString('en-US') + ' tokens' : 'DeepSeek decides';
        if (key === 'variety') return Number(value ?? 1).toFixed(1);
        if (key === 'prompt') return value || 'None';
        return value ? 'on' : 'off';
    }

    const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
    const inBrowser = key => key in PREFS || ['prompts', 'list', 'prompt', 'old'].includes(key);
    const store = {
        last: null, problem: '', queue: Promise.resolve(), listeners: [],
        set(key, value) { return this.setAll({ [key]: value }); },
        // Changes for the server go one after the other, so that quick clicks arrive in their order. What
        // only this browser keeps does not wait for them. Resolves to whether it worked.
        setAll(changes, text, undoing = false) {
            const run = () => this.apply(changes, text, undoing);
            return Object.keys(changes).every(inBrowser) ? run() : this.queue = this.queue.then(run);
        },
        async apply(changes, text, undoing) {
            const keys = Object.keys(changes).filter(key => !same(get(key), changes[key]));
            this.problem = '';
            if (!keys.length) { this.changed(); return true; }
            const before = Object.fromEntries(keys.map(key => key === 'list' || key === 'prompt' ? ['prompts', get('prompts')] : [key, get(key)]));
            const done = [];
            try {
                for (const key of keys) { await put(key, changes[key], changes); done.push(key); }
            } catch (error) { this.problem = error.message; }
            const undo = Object.fromEntries(done.map(key => key === 'list' || key === 'prompt' ? 'prompts' : key).map(key => [key, before[key]]));
            // An undo that failed can be tried again.
            if (undoing) this.last = this.problem ? Object.fromEntries(keys.filter(key => !done.includes(key)).map(key => [key, changes[key]])) : null;
            else this.last = done.length ? undo : null;
            if (this.problem) say(`${done.length ? 'Only a part was saved' : undoing ? 'Not put back' : 'Not saved'}: ${this.problem}`, { undo: !!this.last, bad: true });
            else say(text || `Saved. ${NAMES[keys[0]]}: ${read(keys[0])}.`, { undo: !undoing });
            applyAppearance();
            this.changed();
            if (keys.includes('save') || keys.includes('keep')) refreshSavedChats();
            return !this.problem;
        },
        undo() { const last = this.last; if (last) return this.setAll(last, 'Put back as it was.', true); },
        changed() { this.listeners.forEach(fn => fn()); },
    };
    // Another tab changed something this browser keeps.
    window.addEventListener('storage', () => { applyAppearance(); store.changed(); });
    const onChange = fn => { store.listeners.push(fn); fn(); };

    // The line at the foot of the page
    function say(text, { undo = false, bad = false } = {}) {
        const line = byId('settings-saved');
        if (byId('settings-view').hidden) { if (bad) showToast(text, 'error'); return; }
        line.classList.toggle('bad', bad);
        line.replaceChildren(h(`<span>${esc(text)}</span>`));
        if (!undo) return;
        const button = h('<button type="button" class="link">Undo</button>');
        button.addEventListener('click', () => { line.tabIndex = -1; line.focus(); store.undo(); });
        line.append(button);
    }

    /* Controls */

    const radios = (el, key) => {
        el.addEventListener('change', e => store.set(key, e.target.value));
        onChange(() => el.querySelectorAll('input').forEach(i => { i.checked = i.value === get(key); }));
        return el;
    };
    function choice(key, options) {
        const name = uid();
        return radios(h(`<div class="choice" role="radiogroup" aria-label="${NAMES[key]}">${options.map(([value, label]) =>
            `<label><input type="radio" name="${name}" value="${value}"><span>${label}</span></label>`).join('')}</div>`), key);
    }
    function toggle(key, label, help = '') {
        const el = h(`<label class="check"><input type="checkbox" role="switch"><span>${label}${help && `<small>${help}</small>`}</span></label>`);
        const input = el.querySelector('input');
        input.addEventListener('change', () => store.set(key, input.checked));
        onChange(() => { input.checked = get(key); });
        return el;
    }

    function modelChoice() {
        const el = h('<div class="stack"></div>'), about = {
            'deepseek-flash': 'Quick, and good for most questions. Costs about a third of Pro.',
            'deepseek-v4-pro': 'Better at hard problems and long tasks.',
        };
        let shown;
        onChange(() => {
            const now = JSON.stringify([models.list, models.outside, models.error, !models.list.includes(models.current) && models.current]);
            if (now === shown) return;
            shown = now;
            if (!models.list.length) { el.replaceChildren(h(`<p class="none">${esc(models.error || 'Loading the models')}</p>`)); return; }
            const name = uid(), list = models.list.includes(models.current) ? models.list : [models.current, ...models.list];
            const rows = h(`<div class="rows" role="radiogroup" aria-label="Model">${list.map(id =>
                `<label class="model-option"><input type="radio" name="${name}" value="${esc(id)}"><span><span class="model-option-name">${esc(id)}</span>${about[id] ? `<small>${about[id]}</small>` : ''}</span></label>`).join('')}</div>`);
            rows.addEventListener('change', e => store.set('model', e.target.value));
            const inside = el.contains(document.activeElement);
            el.replaceChildren(rows);
            if (inside) setTimeout(() => (el.querySelector('input:checked') || el.querySelector('input'))?.focus());
            if (models.outside) el.append(h('<p class="after">DEEPSEEK_DEFAULT_MODEL is set where the app is started. A model chosen here is used until the app restarts.</p>'));
        });
        onChange(() => el.querySelectorAll('input').forEach(i => { i.checked = i.value === models.current; }));
        return el;
    }

    function reasoning() {
        const id = uid();
        const el = h(`<div class="stack"><small>The model thinks first and shows its notes above the reply. More takes longer and costs more.</small>
            <div class="variety"><label for="${id}">Variety <output></output></label>
            <input type="range" id="${id}" min="0" max="2" step="0.1" aria-describedby="${id}h"><small id="${id}h">Low for code and facts, high for ideas and stories. Only counts while reasoning is off.</small></div></div>`);
        el.prepend(choice('reasoning', REASONING));
        const range = el.querySelector('input[type=range]'), output = el.querySelector('output');
        range.addEventListener('change', () => store.set('variety', Number(range.value)));
        range.addEventListener('input', () => { output.textContent = Number(range.value).toFixed(1); });
        onChange(() => {
            range.value = get('variety') ?? 1;
            output.textContent = read('variety');
            range.disabled = get('reasoning') !== 'off';
        });
        return el;
    }

    function limit() {
        const id = uid();
        const el = h(`<div class="stack"><div class="unit"><input id="${id}" inputmode="numeric" autocomplete="off" placeholder="DeepSeek decides" aria-label="Longest reply, in tokens" aria-describedby="${id}h ${id}e"><span aria-hidden="true">tokens</span></div>
            <small id="${id}h">A longer reply is cut off there. 1,000 tokens are about 750 words.</small><p class="error" id="${id}e" role="alert"></p></div>`);
        const input = el.querySelector('input'), error = el.querySelector('.error');
        const written = value => value ? Number(value).toLocaleString('en-US') : '';
        const wrong = text => { error.textContent = text; text ? input.setAttribute('aria-invalid', 'true') : input.removeAttribute('aria-invalid'); };
        input.addEventListener('change', () => {
            const text = input.value.replace(/[,.\s]/g, '');
            const good = text === '' || (/^\d{1,6}$/.test(text) && +text >= 1 && +text <= 393216 && !/[.,]\d{1,2}$/.test(input.value.trim()));
            wrong(good ? '' : 'Enter a whole number from 1 to 393,216, or leave it empty.');
            if (good) { shown = undefined; store.set('limit', text === '' ? null : +text); }
        });
        let shown;
        onChange(() => {
            const now = get('limit') ?? null;
            if (now === shown) return;
            shown = now;
            wrong('');
            input.value = written(now);
        });
        return el;
    }

    // A question in place of the button that asked it. Yes runs act() and puts the button back.
    function question(text, yes, no) {
        const box = h(`<div class="sure" role="group" aria-label="${esc(text)}"><p>${esc(text)}</p><button type="button" class="danger">${yes}</button><button type="button">${no}</button></div>`);
        const [go, keep] = box.querySelectorAll('button');
        box.addEventListener('keydown', e => { if (e.key === 'Escape') { e.stopPropagation(); e.preventDefault(); keep.click(); } });
        return { box, go, keep };
    }
    function confirmable(button, text, yes, act) {
        button.addEventListener('click', () => {
            const { box, go, keep } = question(text, yes, 'Keep');
            go.addEventListener('click', async () => {
                go.disabled = keep.disabled = true;
                await act();
                if (box.isConnected) box.replaceWith(button);
                if (document.activeElement === document.body && button.isConnected) button.focus();
            });
            keep.addEventListener('click', () => { box.replaceWith(button); button.focus(); });
            button.replaceWith(box);
            keep.focus();
        });
        return button;
    }

    /* Prompts: one list. The radio says which one new messages use; Edit opens any of them without using it. */

    let promptEditor = null;   // the open editor, which asks before typed text is lost
    function prompts() {
        const el = h('<div class="prompts"></div>'), group = uid();
        let editing = null;    // the name of the prompt being edited; '' is a new one
        let saving = false;
        const close = focus => { editing = null; promptEditor = null; draw(focus); };
        const start = name => { const go = () => { editing = name; draw(); }; if (promptEditor) promptEditor.leave(go); else go(); };

        function editor(p) {
            const a = uid(), b = uid();
            const form = h(`<form class="prompt-edit" novalidate><label for="${a}">Name</label><input id="${a}" maxlength="60" autocomplete="off" value="${esc(p.name)}">
                <label for="${b}">What the model should know or do</label><textarea id="${b}" rows="9"></textarea><p class="error" role="alert"></p>
                <div class="acts"><button class="main">Save prompt</button><button type="button" data-cancel>Cancel</button></div></form>`);
            const name = form.querySelector('input'), text = form.querySelector('textarea'), acts = form.querySelector('.acts');
            text.value = p.prompt;
            const as_written = text.value;  // the browser may have changed line endings
            const dirty = () => name.value !== p.name || text.value !== as_written;
            const back = () => close(p.name ? ['edit', p.name] : ['new']);
            // Leave, or ask first; then() runs once the way is free.
            const leave = (then = back) => {
                if (!dirty()) { close(); then(); return; }
                if (form.closest('[hidden]')) { byId('settings-find').value = ''; find(); }  // a search hides it
                form.querySelector('.sure:not([data-leave]) button:last-child')?.click();  // not deleted after all
                const open = form.querySelector('.sure');
                if (open) { open.querySelector('button:last-child').focus(); return; }
                const { box, go, keep } = question('Discard your edits to this prompt?', 'Discard', 'Keep editing');
                box.dataset.leave = '';
                go.addEventListener('click', () => { close(); then(); });
                keep.addEventListener('click', () => { box.replaceWith(acts); text.focus(); });
                acts.replaceWith(box);
                keep.focus();
            };
            form.addEventListener('submit', async e => {
                e.preventDefault();
                const list = get('list'), title = name.value.trim();
                const problem = !title ? [name, 'Give the prompt a name.'] : !text.value.trim() ? [text, 'Write the prompt first.']
                    : text.value.length > 200000 ? [text, 'The prompt is too long. It can have 200,000 characters.']
                    : list.some(o => o.name !== p.name && o.name === title) ? [name, 'Another prompt has that name.'] : null;
                if (problem) { form.querySelector('.error').textContent = problem[1]; problem[0].focus(); return; }
                if (saving) return;
                const saved = { name: title, prompt: text.value.trim() }, used = p.name && get('prompt') === p.name;
                // Renamed or deleted in another tab meanwhile: what is written here becomes a prompt of its own.
                const there = list.some(o => o.name === p.name), next = there ? list.map(o => o.name === p.name ? saved : o) : [...list, saved];
                // A new prompt is used at once; an edited one stays as used or unused as it was.
                const changes = used && there ? { prompts: { ds_prompt_presets: next, ds_system_prompt: saved.prompt, ds_prompt_name: title } }
                    : p.name ? { list: next } : { list: next, prompt: title };
                if (dirty() && !await change(changes, `Prompt saved: ${title}.`)) {
                    form.querySelector('.error').textContent = 'Not saved. ' + store.problem;
                    return;
                }
                close(['edit', title]);
            });
            form.querySelector('[data-cancel]').addEventListener('click', () => leave());
            form.addEventListener('keydown', e => {
                if (e.key !== 'Escape') return;
                e.stopPropagation(); e.preventDefault();
                const keep = form.querySelector('.sure button:last-child');
                if (keep) keep.click(); else leave();
            });
            if (p.name) acts.append(confirmable(h('<button type="button" class="quiet bad">Delete</button>'), `Delete "${p.name}"?`, 'Delete', async () => {
                if (await change({ list: get('list').filter(o => o.name !== p.name), ...(get('prompt') === p.name && { prompt: '' }) }, `Prompt deleted: ${p.name}.`)) close(['use', '']);
            }));
            promptEditor = { form, leave, dirty };
            return form;
        }

        // The open editor stays until the browser has kept what is in it.
        async function change(changes, words) {
            saving = true;
            const worked = await store.setAll(changes, words);
            saving = false;
            return worked;
        }

        function draw(focus) {
            const used = get('prompt'), all = get('list'), open = promptEditor?.form;
            const lost = editing && !all.some(p => p.name === editing), at = el.contains(document.activeElement) && document.activeElement;
            const list = h('<div class="rows" role="radiogroup" aria-label="Prompt for new messages"></div>');
            for (const p of [{ name: '', prompt: '' }, ...all]) {
                const row = h(`<div class="prompt"><div class="prompt-top"><label class="model-option"><input type="radio" name="${group}"><span class="model-option-name">${esc(p.name || 'None')}</span></label></div></div>`);
                const radio = row.querySelector('input');
                radio.value = p.name;
                radio.checked = p.name === used;
                if (p.name && editing === p.name) row.append(open || editor(p));
                else if (p.name) {
                    const edit = h(`<button type="button" class="quiet" aria-label="Edit ${esc(p.name)}">Edit</button>`);
                    edit.dataset.edit = p.name;
                    edit.addEventListener('click', () => start(p.name));
                    row.firstChild.append(edit);
                    if (p.name === used) row.append(preview(p.prompt));
                }
                list.append(row);
            }
            const rest = [];
            if (!all.length) rest.push(h('<p class="none">You have no saved prompts. Write one to give the model a role, a tone or facts it should always know.</p>'));
            if (editing === '' || lost) rest.push(h(`<h3>${lost ? 'Removed or renamed in another tab' : 'New prompt'}</h3>`), open || editor({ name: '', prompt: '' }));
            else {
                const add = h('<button type="button" data-new>New prompt</button>');
                add.addEventListener('click', () => start(''));
                rest.push(add);
            }
            el.replaceChildren(list, ...rest);
            if (promptEditor && !open) promptEditor.form.querySelector('input').focus();
            else if (!focus && at?.isConnected) at.focus();
            if (!focus) return;
            const [kind, name] = focus;
            (kind === 'new' ? el.querySelector('[data-new]') : [...el.querySelectorAll(kind === 'edit' ? '[data-edit]' : 'input[type=radio]')]
                .find(e => (kind === 'edit' ? e.dataset.edit : e.value) === name))?.focus();
        }
        function preview(prompt) {
            const body = h('<div class="prompt-body"><p class="prompt-text"></p></div>'), text = body.firstChild;
            text.textContent = prompt;
            if (prompt.length <= 320 && prompt.split('\n').length < 6) return body;
            text.classList.add('folded');
            const more = h('<button type="button" class="link" aria-expanded="false">Show all</button>');
            more.addEventListener('click', () => {
                const whole = !text.classList.toggle('folded');
                more.textContent = whole ? 'Show less' : 'Show all';
                more.setAttribute('aria-expanded', String(whole));
            });
            text.after(more);
            return body;
        }
        el.addEventListener('change', async e => {
            if (e.target.type !== 'radio') return;
            const name = e.target.value;
            await store.set('prompt', name);
            draw(['use', name]);
        });
        let shown;
        onChange(() => {
            const now = JSON.stringify([get('prompt'), get('list')]);
            if (now === shown || saving) return;
            shown = now;
            if (editing && !promptEditor.dirty() && !get('list').some(p => p.name === editing)) { editing = null; promptEditor = null; }
            draw();
        });
        return el;
    }
    /* The DeepSeek key: whether it works, never what it is */

    const PLATFORM = '<a href="https://platform.deepseek.com" target="_blank" rel="noopener">platform.deepseek.com</a>';
    function deepseekKey() {
        const el = h('<div class="stack key"></div>');
        let replacing = false, busy = false;

        function form() {
            const id = uid(), none = app.key.state === 'none';
            const f = h(`<form class="inline" novalidate><label for="${id}">${none ? 'Your DeepSeek API key' : 'New key'}</label><input type="password" id="${id}" autocomplete="off" spellcheck="false" aria-describedby="${id}e">
                <button class="main">Save and check</button>${none ? '' : '<button type="button">Cancel</button>'}<p class="error" id="${id}e" role="alert"></p></form>`);
            const input = f.querySelector('input'), error = f.querySelector('.error'), buttons = f.querySelectorAll('button');
            f.addEventListener('submit', async e => {
                e.preventDefault();
                if (f.dataset.busy) return;
                const value = input.value.trim();
                error.textContent = '';
                if (!value) { error.textContent = 'Paste the key first.'; input.focus(); return; }
                f.dataset.busy = 'true';
                buttons[0].textContent = 'Checking';
                buttons.forEach(b => { b.disabled = true; });
                try {
                    app.key = (await ask('POST', '/api/deepseek-key', { api_key: value })).key;
                    input.value = '';
                    replacing = false;
                    byId('api-key-banner')?.remove();
                    say(none ? 'Key saved. You can chat now.' : 'The new key is in use.');
                    draw();
                    el.firstChild.focus();
                    store.changed();
                    loadModels();
                } catch (problem) {
                    delete f.dataset.busy;
                    buttons[0].textContent = 'Save and check';
                    buttons.forEach(b => { b.disabled = false; });
                    error.textContent = problem.message;
                    input.focus();
                }
            });
            f.querySelector('button[type=button]')?.addEventListener('click', () => { replacing = false; draw(); el.querySelector('[data-replace]').focus(); });
            return f;
        }
        async function check() {
            busy = true;
            draw();
            el.firstChild.focus();
            try { app.key = (await ask('POST', '/api/deepseek-key/check')).key; } catch (error) { say(error.message, { bad: true }); }
            busy = false;
            draw();
            el.querySelector('[data-check]')?.focus();
            store.changed();
        }
        function draw() {
            const { state, balance, source } = app.key;
            const text = busy ? '<p class="busy">Checking with DeepSeek</p>' : {
                works: `<p><strong class="ok">Your key works.</strong>${balance ? ` ${esc(balance)} left on the account.` : ''}</p>`,
                refused: `<p><strong class="bad">DeepSeek refused the key.</strong> It may be incomplete or revoked. You can make a new one at ${PLATFORM}.</p>`,
                unchecked: '<p><strong>Not checked.</strong> DeepSeek could not be reached. Try again in a moment.</p>',
                untested: '<p>A key is saved. It has not been checked since the app started.</p>',
                none: `<p>No key yet, so the chat cannot answer. Make one at ${PLATFORM}.</p>`,
            }[state];
            const status = h('<div role="status" tabindex="-1"></div>');
            status.append(h(text));
            el.replaceChildren(status);
            if (busy) return;
            if (app.needs === 'elsewhere') {
                el.append(h('<p class="after">The key can only be checked or replaced in a browser on the computer that runs the app. In a container or behind a proxy, set DEEPSEEK_API_KEY where the app is started.</p>'));
                return;
            }
            if (app.needs === 'code') { el.append(unlock()); return; }
            const outside = source === 'outside';
            if (state === 'none' && !outside || replacing) el.append(form());
            else {
                const acts = h('<div class="acts"></div>');
                if (!outside) {
                    const replace = h('<button type="button" data-replace>Replace the key</button>');
                    replace.addEventListener('click', () => { replacing = true; draw(); el.querySelector('input').focus(); });
                    acts.append(replace);
                }
                const again = h(`<button type="button" data-check>${balance ? 'Check again' : 'Check key and balance'}</button>`);
                again.addEventListener('click', check);
                acts.append(again);
                el.append(acts);
            }
            el.append(h(`<p class="after">${outside ? 'The key comes from DEEPSEEK_API_KEY where the app is started, so it can only be replaced there.'
                : source === 'config' ? 'The key is in config.json. A new one is kept in the file .env instead, as plain text.'
                : 'The key is kept in the file .env on this computer, as plain text. It is never shown here.'}</p>`));
        }
        let shown;
        onChange(() => {
            const now = JSON.stringify([app.key, app.needs]);
            if (now === shown) return;
            shown = now;
            // Leave a half-typed key alone.
            if (!busy && !(replacing && !app.needs && el.querySelector('input')?.value)) draw();
        });
        return el;
    }

    // Asked once in each browser while the app runs, unless the launcher opened the page: that proves the same by itself.
    function unlock() {
        const id = uid();
        const f = h(`<form class="inline" novalidate><label for="${id}">Access code</label><input id="${id}" autocomplete="off" spellcheck="false" aria-describedby="${id}h ${id}e"><button class="main">Continue</button>
            <p class="error" id="${id}e" role="alert"></p><small id="${id}h">Shows that you are at the computer that runs the app, which keys and passwords need. Open <code>local-access-code.txt</code> in the folder the app was started in, and paste what is in it. Once is enough until the app is restarted.</small></form>`);
        const input = f.querySelector('input'), error = f.querySelector('.error');
        f.addEventListener('submit', async e => {
            e.preventDefault();
            const code = input.value.trim();
            error.textContent = '';
            try {
                if (!code) throw new Error('Paste the code first.');
                setPref('ds_local_access', (await ask('POST', '/api/local-access', { code })).pass);
                await loadSettings();
                byId('settings').querySelector('.key [role=status]')?.focus();
            } catch (problem) { error.textContent = problem.message; input.focus(); }
        });
        return f;
    }

    /* Tools: each with its state in words, its settings, a test, and a way to take the key out again */

    const TOOLS = {
        web_search: { name: 'Web search', service: 'Google', words: 'web search google key', about: 'Lets the model look things up on the web. Google gives 100 searches a day for free.',
            fields: [['SEARCH_API_KEY', 'Google API key', 'secret'], ['SEARCH_ENGINE_ID', 'Search engine ID']] },
        weather: { name: 'Weather', service: 'OpenWeatherMap', words: 'weather openweathermap key', about: 'Current weather and forecasts. A free OpenWeatherMap account is enough.',
            fields: [['OPENWEATHERMAP_API_KEY', 'OpenWeatherMap API key', 'secret']] },
        wolfram_alpha: { name: 'Wolfram Alpha', service: 'Wolfram Alpha', words: 'wolfram alpha maths app id key', about: 'Exact math, units and reference data.',
            fields: [['WOLFRAM_ALPHA_APP_ID', 'App ID', 'secret']] },
        email: { name: 'Email', words: 'email mail smtp server password send', about: 'Lets the model write emails from your account.',
            fields: [['EMAIL_SMTP_SERVER', 'Mail server', '', 'smtp.gmail.com'], ['EMAIL_SMTP_PORT', 'Port', '', '587'], ['EMAIL_USERNAME', 'User name'],
                ['EMAIL_PASSWORD', 'Password', 'secret'], ['EMAIL_ALLOWED_RECIPIENTS', 'May also write to', '', 'Nobody else']] },
    };
    const rehearses = (id, tool) => id === 'email' && !tool.sending && tool.state !== 'off' && tool.state !== 'refused';
    const toolLabel = (id, tool) => rehearses(id, tool) ? 'Not sending'
        : { works: 'Works', off: 'Not set up', refused: 'Refused', untested: 'Not tested', unchecked: 'Not tested' }[tool.state];

    function ago(seconds) {
        const minutes = Math.round((Date.now() / 1000 - seconds) / 60);
        if (minutes < 1) return 'just now';
        if (minutes < 60) return plural(minutes, 'minute') + ' ago';
        return minutes < 1440 ? plural(Math.round(minutes / 60), 'hour') + ' ago' : 'on ' + new Date(seconds * 1000).toLocaleDateString();
    }

    function toolBody(id) {
        const about = TOOLS[id], el = h('<div class="stack tool-body"></div>');
        let busy = false, shown;

        function says(tool) {
            const service = about.service || tool.fields?.EMAIL_SMTP_SERVER || 'smtp.gmail.com';
            if (busy) return `<p class="busy">Asking ${esc(service)}</p>`;
            const answered = tool.state === 'works' && tool.tested ? id === 'email' ? `${esc(service)} accepted the sign-in ${ago(tool.tested)}.` : `${esc(service)} answered ${ago(tool.tested)}.` : '';
            const failed = tool.state === 'unchecked' ? esc(tool.message) : '';
            if (rehearses(id, tool)) return `<p><strong>Set up, but not sending.</strong> The model can write emails, and none leave this computer until you switch that on. ${answered || failed}</p>`;
            return {
                works: `<p><strong class="ok">Works.</strong> ${answered}</p>`,
                off: `<p>${about.about}</p>`,
                refused: `<p><strong class="bad">Refused.</strong> ${esc(tool.message)}</p>`,
                untested: '<p><strong>Not tested</strong> since the app started.</p>',
                unchecked: `<p><strong>Not tested.</strong> ${failed}</p>`,
            }[tool.state];
        }
        function status() {
            const box = h('<div role="status" tabindex="-1"></div>');
            box.append(h(says(app.tools[id])));
            return box;
        }
        async function run(work, focus) {
            busy = true;
            el.firstChild.replaceWith(status());
            const buttons = el.querySelectorAll('button, input');
            const off = [...buttons].filter(b => b.disabled);
            buttons.forEach(b => { b.disabled = true; });
            el.firstChild.focus();
            try {
                const tool = (await work()).tool;
                busy = false;
                app.tools[id] = tool;
                shown = null;
                store.changed();
                el.querySelector(focus)?.focus();
                return true;
            } catch (error) {
                busy = false;
                el.firstChild.replaceWith(status());
                buttons.forEach(b => { b.disabled = off.includes(b); });
                const field = el.querySelector(`[name="${error.data?.field}"]`), missing = error.message === 'Something is missing.' && field;
                el.querySelector('.error').textContent = missing ? `${field.labels[0].textContent} is missing.` : error.message;
                field?.setAttribute('aria-invalid', 'true');
                (field || el.querySelector('.acts button')).focus();
                store.changed();
                return false;
            }
        }
        function draw() {
            const tool = app.tools[id], off = tool.state === 'off', outside = tool.outside || [];
            el.replaceChildren(status());
            if (app.needs) return;
            const form = h('<form novalidate></form>'), error = uid();
            const retest = id === 'email' ? 'Test the sign-in' : tool.tested ? 'Test again' : 'Test';
            for (const [name, label, kind, hint = ''] of about.fields) {
                const f = uid(), secret = kind === 'secret', value = tool.fields[name];
                const line = h(`<div class="line"><label for="${f}">${label}</label><input id="${f}" name="${name}" type="${secret ? 'password' : 'text'}" autocomplete="${secret ? 'new-password' : 'off'}" spellcheck="false"
                    placeholder="${secret ? value ? 'Saved. Type to replace it.' : '' : hint}" aria-describedby="${error}"></div>`);
                const input = line.lastChild;
                if (!secret) input.value = input.defaultValue = value;
                input.disabled = outside.includes(name);
                form.append(line);
            }
            form.append(h(`<p class="error" id="${error}" role="alert"></p>`), h(`<div class="acts"><button class="${off || tool.state === 'refused' ? 'main' : ''}">${off ? 'Save and test' : retest}</button></div>`));
            const button = form.querySelector('.acts button');
            const changed = () => [...form.querySelectorAll('input[name]')].filter(i => i.value.trim() !== i.defaultValue);
            const password = form.elements.EMAIL_PASSWORD;
            form.addEventListener('input', e => {
                e.target.removeAttribute('aria-invalid');
                const any = off || changed().length;
                button.textContent = any ? 'Save and test' : retest;
                button.className = any ? 'main' : '';
                // The saved password belongs to the saved account and is never sent to another one.
                if (password && !off) password.placeholder = changed().some(i => /SERVER|PORT|USERNAME/.test(i.name)) ? 'Enter it again for this account' : 'Saved. Type to replace it.';
            });
            form.addEventListener('submit', e => {
                e.preventDefault();
                if (busy) return;
                form.querySelector('.error').textContent = '';
                const values = Object.fromEntries(changed().map(i => [i.name, i.value.trim()]));
                const save = off || Object.keys(values).length;
                run(() => ask('POST', `/api/tools/${id}${save ? '' : '/test'}`, save ? values : {}), '.acts button');
            });
            if (id === 'email' && !off) {
                const send = h('<div class="sending"><label class="check"><input type="checkbox" role="switch"><span>Send for real<small>To your own address, and to those named above.</small></span></label></div>');
                const input = send.querySelector('input');
                input.checked = tool.sending;
                input.disabled = outside.includes('EMAIL_DRY_RUN');
                input.addEventListener('change', () => {
                    // What is typed above but not saved would be lost by drawing the form again.
                    if (changed().length) {
                        input.checked = !input.checked;
                        form.querySelector('.error').textContent = 'Save your other changes first.';
                        return;
                    }
                    const on = input.checked;
                    run(() => ask('POST', '/api/email-sending', { on }), '[role=switch]').then(worked => {
                        if (worked) say(on ? 'Emails are now sent for real.' : 'Emails are not sent any more.'); else input.checked = !on;
                    });
                });
                form.querySelector('.error').before(send);
            }
            const set = outside.filter(name => name !== 'EMAIL_DRY_RUN');
            if (!off && !set.length) {
                form.querySelector('.acts').append(confirmable(h('<button type="button" class="quiet bad">Remove</button>'), `Remove ${about.name} and its saved ${id === 'email' ? 'password' : 'key'}?`, 'Remove',
                    async () => { if (await run(() => ask('DELETE', `/api/tools/${id}`), 'input')) say(`${about.name} removed.`); }));
            }
            if (outside.length) form.append(h(`<p class="after">${outside.join(', ')} ${outside.length === 1 ? 'is' : 'are'} set where the app is started, so ${outside.length === 1 ? 'it' : 'they'} can only be changed there.</p>`));
            el.append(form);
        }
        onChange(() => {
            const now = JSON.stringify([app.tools[id], app.needs]);
            if (busy || now === shown || !app.tools[id]) return;
            shown = now;
            draw();
        });
        return el;
    }
    function toolList() {
        const el = h('<div class="tools"></div>');
        for (const [id, about] of Object.entries(TOOLS)) {
            const row = h(`<details class="tool" data-tool="${id}"><summary>${about.name} <span class="tool-state"></span></summary></details>`);
            row.append(toolBody(id));
            onChange(() => {
                const tool = app.tools[id], label = row.querySelector('.tool-state');
                if (!tool) return;
                label.textContent = toolLabel(id, tool);
                label.className = 'tool-state' + (tool.state === 'refused' ? ' failed' : label.textContent === 'Works' ? ' ready' : '');
            });
            el.append(row);
        }
        const note = h('<p class="after"></p>');
        onChange(() => {
            note.replaceChildren('The calculator and the clock are always on.');
            if (app.needs === 'elsewhere') note.append(' The others can only be changed in a browser on the computer that runs the app.');
            if (app.needs !== 'code') return;
            const go = h('<button type="button" class="link">access code</button>');
            go.addEventListener('click', () => goTo('DeepSeek key', '.key input'));
            note.append(' To change the others, enter the ', go, ' first.');
        });
        el.append(note);
        return el;
    }

    /* Saved chats */

    const KEEP = [[0, 'Never'], [30, 'After 30 days'], [90, 'After 90 days'], [365, 'After a year']];
    function savedChats() {
        const id = uid();
        const el = h('<div class="stack chats"></div>');
        const away = h('<p>Chats are not saved here. They can only be saved for a browser on the computer that runs the app, because everybody who can open this page would see the same list. Whoever runs the app can change that with SAVE_CHATS.</p>');
        const save = toggle('save', 'Save chats on this computer', 'When off, a chat is gone once you start a new one.');
        const locked = h('<p class="after">This is set by SAVE_CHATS where the app is started, so it can only be changed there.</p>');
        const old = h(`<div class="line"><label for="${id}">Delete old chats</label><select id="${id}"></select></div>`), select = old.lastChild;
        const oldNote = h('<p class="after"></p>');
        const folder = h('<div class="line"><span>Folder</span><span class="folder"><code></code><button type="button" class="quiet" aria-label="Copy the folder">Copy</button></span></div>');
        const plain = h('<p class="after">Each chat is a plain text file. Anyone who can use this computer account can read it.</p>');
        const acts = h('<div class="acts"></div>');
        folder.querySelector('button').addEventListener('click', e => copyText(e.target, folder.querySelector('code').textContent));

        let asking = null;
        select.addEventListener('change', async () => {
            const days = Number(select.value), was = get('keep');
            asking?.remove();
            asking = null;
            if (days === was) return;
            try {
                if (days === 0) {
                    await ask('POST', '/api/chat-retention', { days });
                    chats.retention_days = 0;
                    say('Saved. Old chats are kept.');
                    store.changed();
                    return;
                }
                const count = (await ask('GET', `/api/chat-retention?days=${days}`)).would_delete;
                confirmRetention(days, count);
            } catch (error) { select.value = String(was); say(`Not saved: ${error.message}`, { bad: true }); }
        });
        function confirmRetention(days, count) {
            const time = days === 365 ? 'a year' : `${days} days`;
            const text = `Delete every chat, with its files, ${time} after its last message? ` + (count
                ? `${plural(count, 'chat is', 'chats are')} that old now and will be deleted at once. This cannot be undone.`
                : 'No chat is that old yet, so nothing is deleted now.');
            const { box, go, keep } = question(text, count ? `Delete ${plural(count, 'chat')} and switch on` : 'Switch on', 'Leave it');
            const back = () => { box.remove(); asking = null; select.value = String(get('keep')); select.focus(); };
            keep.addEventListener('click', back);
            go.addEventListener('click', async () => {
                go.disabled = keep.disabled = true;
                try {
                    const { deleted } = await ask('POST', '/api/chat-retention', { days, would_delete: count });
                    chats.retention_days = days;
                    store.last = null;
                    say(`Saved. ${deleted ? `${plural(deleted, 'chat')} deleted. ` : ''}Chats are now deleted after ${time}.`);
                    back();
                    await refreshSavedChats();
                    await leaveDeletedChat();
                } catch (error) {
                    box.remove(); asking = null;
                    if (typeof error.data?.would_delete === 'number') confirmRetention(days, error.data.would_delete);
                    else { select.value = String(get('keep')); say(`Not saved: ${error.message}`, { bad: true }); }
                }
            });
            asking = box;
            old.after(box);
            keep.focus();
        }

        let shown;
        onChange(() => {
            const now = JSON.stringify([chats && { ...chats, conversations: chats.conversations.length }, app.needs]);
            if (now === shown || !chats || asking) return;
            shown = now;
            if (!chats.available) { el.replaceChildren(away); return; }
            save.querySelector('input').disabled = chats.locked;
            const days = get('keep'), options = KEEP.some(([d]) => d === days) ? KEEP : [...KEEP, [days, `After ${plural(days, 'day')}`]];
            select.replaceChildren(...options.map(([value, label]) => new Option(label, value)));
            select.value = String(days);
            select.disabled = chats.retention_locked || !!app.needs;
            oldNote.textContent = chats.retention_locked ? 'This is set by CHAT_RETENTION_DAYS where the app is started, so it can only be changed there.'
                : app.needs === 'code' ? 'To change this, enter the access code under DeepSeek key first.'
                : app.needs ? 'This can only be changed in a browser on the computer that runs the app.' : '';
            folder.querySelector('code').textContent = chats.folder;
            const count = chats.conversations.length;
            if (!count) acts.replaceChildren(h('<p class="none" tabindex="-1">No chats are saved.</p>'));
            else acts.replaceChildren(confirmable(h(`<button type="button" class="danger">Delete ${count === 1 ? 'the saved chat' : `all ${plural(count, 'chat')}`}</button>`),
                `Delete ${count === 1 ? 'the saved chat and its' : `all ${plural(count, 'chat')} and their`} attached files? This cannot be undone.`, count === 1 ? 'Delete' : 'Delete all', deleteAll));
            const inside = el.contains(document.activeElement) && document.activeElement;
            el.replaceChildren(save, ...(chats.locked ? [locked] : []), old, ...(oldNote.textContent ? [oldNote] : []), folder, plain, acts);
            if (inside && inside.isConnected) inside.focus();
        });
        async function deleteAll() {
            if ('chatSaved' in document.body.dataset) window.__activeStream?.stop();
            const error = await deleteChats('/api/conversations');
            store.last = null;
            say(error || 'All saved chats deleted.', { bad: !!error });
            await refreshSavedChats();
            await leaveDeletedChat();
            el.querySelector('.none')?.focus();
        }
        return el;
    }
    // The chat behind this page may have been one of those deleted: go on with an empty one.
    async function leaveDeletedChat() {
        if (!('chatSaved' in document.body.dataset) || !chats || chats.conversations.some(c => c.id === document.body.dataset.chatId)) return;
        try { sessionStorage.setItem('ds_said', byId('settings-saved').textContent); } catch (error) { /* said already */ }
        window.location.replace('/?new=1#settings');
    }

    function about() {
        const docs = 'https://github.com/TMHSDigital/DeepSeek-Wrapper/', link = (path, text) => `<a href="${docs}${path}" target="_blank" rel="noopener">${text}</a>`;
        const el = h(`<div class="stack about"><p>DeepSeek Wrapper <span></span>. ${link('blob/main/docs/web-ui-guide.md', 'Guide')}, ${link('blob/main/CHANGELOG.md', 'what changed')}, ${link('issues', 'report a problem')}.</p>
            <dl class="keys"><dt>All commands</dt><dd><kbd>Ctrl K</kbd></dd><dt>Attach a file</dt><dd><kbd>Alt U</kbd></dd><dt>Light or dark</dt><dd><kbd>Alt T</kbd></dd><dt>Export the chat</dt><dd><kbd>Alt E</kbd></dd></dl><div class="acts"></div></div>`);
        onChange(() => { el.querySelector('span').textContent = app.version; });
        el.querySelector('.acts').append(confirmable(h('<button type="button">Reset settings</button>'), 'Set everything back to how it came? Your keys, prompts and chats stay.', 'Reset', () => {
            const values = { theme: 'system', compact: false, times: false, opened: false, follow: true,
                old: Object.fromEntries(OLD_PREFS.map(p => [p, prefDefault(p)])),
                reasoning: app.defaults.reasoning, variety: app.defaults.temperature, limit: app.defaults.max_tokens };
            if (models.list.includes(app.default_model)) values.model = app.default_model;
            if (chats?.available && !chats.locked) values.save = true;
            const deletes = get('keep') > 0;
            if (deletes && !app.needs && !chats.retention_locked) values.keep = 0;
            return store.setAll(values, 'Settings are back to how they came.' + (deletes && !('keep' in values) ? ' Old chats are still deleted.' : ''));
        }));
        return el;
    }
    function pageSwitches() {
        const el = h('<div class="switches"></div>');
        el.append(toggle('compact', 'Compact spacing'), toggle('times', 'Always show message times'), toggle('opened', 'Show reasoning opened'),
            toggle('follow', 'Follow new replies', 'Scrolls along until you scroll up.'));
        return el;
    }

    /* The page: its sections, and the list of them in the sidebar with what each is set to */

    const main = byId('settings'), sectionList = byId('settings-sections'), view = byId('settings-view'), rail = byId('settings-rail');
    const line = (label, control, words = '') => { const row = h(`<div class="row" data-words="${words}"><h3>${label}</h3></div>`); row.append(control); return row; };
    const whole = (control, words) => { const row = h(`<div data-find data-words="${words}"></div>`); row.append(control); return row; };
    const tools = () => Object.values(app.tools), refused = () => tools().filter(t => t.state === 'refused').length;
    const KEY_STATE = { works: 'Works', none: 'Not set', refused: 'Refused', untested: 'Not checked', unchecked: 'Not checked' };
    const SECTIONS = [
        ['Replies', () => [line('Model', modelChoice(), 'flash pro cheap price'), line('Reasoning', reasoning(), 'thinking temperature variety creative'), line('Longest reply', limit(), 'max tokens maximum length limit')], () => models.current.replace('deepseek-', '')],
        ['Prompts', () => [whole(prompts(), 'system prompt instructions role tone custom presets')], () => read('prompt')],
        ['Chat page', () => [line('Colors', choice('theme', THEMES), 'theme dark light mode night appearance colors automatic'), whole(pageSwitches(), 'appearance compact spacing message times timestamps density follow scroll show reasoning opened')], () => read('theme')],
        ['DeepSeek key', () => [whole(deepseekKey(), 'api key balance credit account access code')], () => KEY_STATE[app.key.state], () => /none|refused/.test(app.key.state)],
        ['Tools', () => [whole(toolList(), 'tools calculator clock date time always on')], () => refused() ? `${refused()} refused` : `${tools().filter(t => t.state !== 'off').length} of ${Object.keys(TOOLS).length} set up`, () => refused() > 0],
        ['Saved chats', () => [whole(savedChats(), 'chat privacy storage history save saving delete all old automatic retention folder')], () => !chats?.available ? 'Not saved' : chats.saving ? chats.conversations.length || 'None' : 'Not saving'],
        ['About', () => [whole(about(), 'version help guide documentation keyboard shortcuts commands attach export reset defaults report problem changelog')], () => app.version],
    ];
    const sections = {};
    let built = false, picked = null;

    function build() {
        built = true;
        const order = [...SECTIONS];
        if (app.key.state === 'none') order.unshift(...order.splice(3, 1));  // nothing works without it, so it comes first
        order.forEach(([name, content, value, bad]) => {
            const id = uid(), section = h(`<section aria-labelledby="${id}"><h2 id="${id}" tabindex="-1">${name}</h2></section>`);
            section.append(...content());
            main.append(section);
            const item = h(`<li><button type="button"><span class="name">${name}</span> <span class="value"></span></button></li>`);
            item.firstChild.addEventListener('click', () => goTo(name));
            sectionList.append(item);
            sections[name] = { section, item };
            onChange(() => {
                const shown = item.querySelector('.value');
                shown.textContent = value() ?? '';
                shown.classList.toggle('failed', !!bad?.());
            });
        });
    }
    function goTo(name, focus = 'h2') {
        closeRail();
        const { section } = sections[name];
        if (section.hidden) { byId('settings-find').value = ''; find(); }
        picked = section;
        section.scrollIntoView({ block: 'start' });
        section.querySelector(focus)?.focus({ preventScroll: focus === 'h2' });
        mark();
    }
    function mark() {
        const all = Object.values(sections), top = main.getBoundingClientRect().top + 90;
        const at = all.find(s => s.section === picked) || all.findLast(s => !s.section.hidden && s.section.getBoundingClientRect().top <= top) || all.find(s => !s.section.hidden);
        all.forEach(s => s === at ? s.item.firstChild.setAttribute('aria-current', 'true') : s.item.firstChild.removeAttribute('aria-current'));
    }
    main.addEventListener('scroll', mark, { passive: true });
    ['wheel', 'touchmove', 'keydown', 'pointerdown'].forEach(type => main.addEventListener(type, () => { picked = null; }, { passive: true }));

    // Every word must begin a word of the text.
    const plain = text => ' ' + text.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, ' ').trim();
    function find() {
        if (!built) return;
        const typed = byId('settings-find').value.trim(), words = plain(typed).trim();
        const has = text => words.split(' ').every(word => plain(text).includes(' ' + word));
        let any = false;
        for (const [name, { section, item }] of Object.entries(sections)) {
            const inTitle = has(name);
            let hits = false;
            section.querySelectorAll('.row, [data-find]').forEach(row => {
                const list = [...row.querySelectorAll('.tool')];
                list.forEach(tool => {
                    const hit = !!words && has(`${name} ${TOOLS[tool.dataset.tool].words}`);
                    tool.hidden = !(inTitle || hit);
                    if (words) tool.open = hit && !inTitle; else if (tool.dataset.found) tool.open = false;
                    tool.toggleAttribute('data-found', hit);
                });
                row.hidden = list.length ? list.every(tool => tool.hidden) && !has(row.dataset.words) : !(inTitle || has(`${name} ${row.querySelector('h3')?.textContent || ''} ${row.dataset.words}`));
                hits ||= !row.hidden;
            });
            section.hidden = item.hidden = !hits;
            any ||= hits;
        }
        byId('settings-nothing').textContent = any ? '' : `No setting matches "${typed}".`;
        picked = null;
        mark();
    }
    byId('settings-find').addEventListener('input', find);

    /* Loading */

    async function loadSettings() {
        try {
            const { success, ...data } = await ask('GET', '/api/settings');
            Object.assign(app, data);
        } catch (error) {
            if (built) say(error.message, { bad: true });
            return false;
        }
        store.changed();
        return true;
    }
    // The models, for this page and for the list next to the message box
    async function loadModels() {
        try {
            const data = await ask('GET', '/api/models');
            Object.assign(models, { list: data.models, current: data.current_model, outside: data.set_outside, error: '' });
            // Loading them shows whether DeepSeek takes the key.
            if (/works|refused/.test(data.key_state) && data.key_state !== app.key.state) app.key = { ...app.key, state: data.key_state, balance: null };
        } catch (error) {
            const none = error.data?.needs_api_key;
            Object.assign(models, { list: [], error: none ? 'The models are listed here once a key is set.' : error.message });
            modelPicker.dataset.none = none ? 'No API key' : 'No model list';
        }
        store.changed();
    }
    document.addEventListener('ds:chats', e => { chats = e.detail; if (built) store.changed(); });

    /* The two lists next to the message box show the same choices */

    const modelPicker = byId('model-picker'), promptPicker = byId('prompt-picker');
    onChange(() => {
        const list = !models.list.length ? [] : models.list.includes(models.current) ? models.list : [models.current, ...models.list];
        if (list.length || modelPicker.dataset.none) modelPicker.replaceChildren(...(list.length ? list.map(name => new Option(name, name, false, name === models.current)) : [new Option(modelPicker.dataset.none)]));
        modelPicker.disabled = !list.length;
        promptPicker.replaceChildren(new Option('No prompt', ''), ...promptList().map(p => new Option(p.name, p.name)));
        promptPicker.value = promptInUse();
    });
    modelPicker.addEventListener('change', () => store.set('model', modelPicker.value));
    promptPicker.addEventListener('change', () => store.set('prompt', promptPicker.value));

    /* Opening and closing. The page has an address of its own, so Back leads to the chat. */

    const chatParts = [byId('sidebar'), byId('page')];
    let opener = null, pushed = false, reading = null;

    function show(section) {
        if (!view.hidden) return;
        const history_ = byId('chat-history');
        reading = { following, top: history_.scrollTop };
        closeSidebar();
        chatParts.forEach(part => { part.hidden = true; });
        rail.hidden = view.hidden = false;
        document.body.classList.add('in-settings');
        document.title = 'Settings - DeepSeek Wrapper';
        byId('settings-saved').replaceChildren();
        store.last = null;
        if (built) arrive(section); else focusTop();
        return load(section);
    }
    // The page is built once the app has said what is set: until then there is nothing true to show.
    async function load(section) {
        const note = byId('settings-nothing'), slow = setTimeout(() => { if (!built) note.textContent = 'Loading the settings'; }, 300);
        loadModels();
        const [settings] = await Promise.all([loadSettings(), chats || refreshSavedChats()]);
        clearTimeout(slow);
        if (built) return;
        note.textContent = '';
        if (settings && chats) { build(); arrive(section); return; }
        const again = h('<button type="button">Try again</button>');
        again.addEventListener('click', () => { focusTop(); load(section); });
        note.append('The app did not answer. Is it still running? ', again);
    }
    // On a phone the heading is in the bar above, so the page itself takes the focus.
    const focusTop = () => { const title = main.querySelector('h1'); (title.offsetParent ? title : main).focus({ preventScroll: true }); };
    function arrive(section) {
        if (view.hidden) return;
        main.scrollTop = 0;
        if (sections[section]) goTo(section); else { mark(); focusTop(); }
    }
    function hide() {
        if (view.hidden) return;
        closeRail();
        chatParts.forEach(part => { part.hidden = false; });
        rail.hidden = view.hidden = true;
        document.body.classList.remove('in-settings');
        document.title = 'DeepSeek Wrapper';
        const chat = byId('chat-history');
        chat.querySelectorAll('.reasoning-details').forEach(d => { if (reading.opened !== getPref('ds_details_default')) d.open = getPref('ds_details_default'); });
        if (reading.following) scrollToLatest(); else { chat.scrollTop = reading.top; following = false; }
        if ('chatSaved' in document.body.dataset) markChatSaved();
        // A button in the closed drawer of a phone cannot take the focus.
        [opener, byId('settings-btn'), byId('sidebar-open')].find(b => b?.isConnected && b !== document.body && b.offsetParent
            && getComputedStyle(b).visibility === 'visible' && !(b.closest('#sidebar') && matchMedia('(max-width: 800px)').matches))?.focus();
    }
    window.openSettings = function (section) {
        if (!view.hidden) { if (sections[section]) goTo(section); return; }
        opener = document.activeElement;
        history.pushState({ settings: true }, '', '#settings');
        pushed = true;
        show(section);
        reading.opened = getPref('ds_details_default');
    };
    // then() runs once the chat is back; an open prompt asks first.
    window.closeSettings = function (then = () => {}) {
        if (view.hidden) { then(); return; }
        const go = () => {
            if (!pushed) { history.replaceState(null, '', location.pathname); hide(); then(); return; }
            window.addEventListener('popstate', () => then(), { once: true });
            history.back();
        };
        if (promptEditor) promptEditor.leave(go); else go();
    };
    window.addEventListener('popstate', () => {
        const wanted = location.hash === '#settings';
        if (!wanted && !view.hidden && promptEditor?.dirty()) {
            history.pushState({ settings: true }, '', '#settings');
            promptEditor.leave(() => history.back());
            return;
        }
        pushed = wanted;
        if (wanted) { show(); reading.opened = getPref('ds_details_default'); } else hide();
    });
    window.addEventListener('beforeunload', e => { if (promptEditor?.dirty()) e.preventDefault(); });

    // Phones: the list of sections is a drawer
    function closeRail() {
        if (rail.hidden || !document.body.classList.contains('rail-open')) return;
        document.body.classList.remove('rail-open');
        view.inert = false;
        byId('settings-rail-open').setAttribute('aria-expanded', 'false');
        byId('settings-rail-open').focus();
    }
    function openRail() {
        document.body.classList.add('rail-open');
        view.inert = true;
        byId('settings-rail-open').setAttribute('aria-expanded', 'true');
        rail.querySelector('[data-sections]').focus();
    }
    byId('sidebar-backdrop').addEventListener('click', closeRail, { capture: true });
    window.addEventListener('resize', () => { if (!matchMedia('(max-width: 800px)').matches) closeRail(); });
    for (const part of [rail, view]) {
        part.addEventListener('click', e => {
            if (e.target.closest('[data-back]')) { closeRail(); closeSettings(); }
            else if (e.target.closest('[data-sections]')) { if (document.body.classList.contains('rail-open')) closeRail(); else openRail(); }
        });
    }
    document.addEventListener('keydown', e => {
        if (e.key !== 'Escape' || view.hidden || e.defaultPrevented || document.querySelector('dialog[open]')) return;
        if (document.body.classList.contains('rail-open')) { closeRail(); return; }
        // In a field, Escape belongs to the field; it empties the search.
        if (!e.target.closest('input:not([type=radio], [type=checkbox], [type=range]), textarea, select, option')) closeSettings();
    });
    byId('settings-btn').addEventListener('click', () => openSettings());
    byId('enter-key')?.addEventListener('click', () => openSettings('DeepSeek key'));

    window.settingsChanged = () => store.changed();  // after a change made elsewhere on the page

    document.addEventListener('DOMContentLoaded', async () => {
        loadModels();
        // The launcher's ticket shows once that this browser is on the computer that runs the app.
        if (window.localTicket) {
            const ticket = window.localTicket;
            delete window.localTicket;
            try { setPref('ds_local_access', (await ask('POST', '/api/local-access', { ticket })).pass); } catch (error) { /* Settings asks for the code */ }
        }
        if (location.hash !== '#settings') return;
        let said = '';
        try { said = sessionStorage.getItem('ds_said') || ''; sessionStorage.removeItem('ds_said'); } catch (error) { /* no message */ }
        const section = said ? 'Saved chats' : undefined, ready = show(section);
        reading.opened = getPref('ds_details_default');
        await ready;
        if (said) say(said);
        // When everything has loaded, the browser goes to the place the address names and takes the focus from the heading.
        if (document.readyState !== 'complete') await new Promise(done => window.addEventListener('load', done, { once: true }));
        setTimeout(() => { if (built && document.activeElement === main) arrive(section); });
    });
})();
