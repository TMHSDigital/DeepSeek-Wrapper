// Saved system prompts (#150): a list next to the message box, managed in Settings, Prompt.
// The active prompt is the ds_system_prompt preference, which every message sends;
// choosing a saved prompt just copies its text there.
(function () {
    const picker = document.getElementById('prompt-picker');
    const list = document.getElementById('preset-list');
    const nameInput = document.getElementById('preset-name');
    const textArea = document.getElementById('settings-system-prompt');
    const status = document.getElementById('preset-status');

    function presets() {
        const value = getPref('ds_prompt_presets');
        return Array.isArray(value)
            ? value.filter(p => p && typeof p.name === 'string' && typeof p.prompt === 'string')
            : [];
    }

    function savePresets(items) {
        setPref('ds_prompt_presets', items);
        render();
    }

    function option(value, label) {
        const o = document.createElement('option');
        o.value = value;
        o.textContent = label;
        return o;
    }

    function say(message) {
        if (status) status.textContent = message;
    }

    // The list: Default, each saved prompt, and Custom when the active text matches none.
    function renderPicker() {
        if (!picker) return;
        const active = getPref('ds_system_prompt');
        const items = presets();
        picker.replaceChildren(option('', 'Default prompt'));
        items.forEach((p, i) => picker.appendChild(option(String(i), p.name)));
        const match = items.findIndex(p => p.prompt === active);
        if (active && match === -1) picker.appendChild(option('custom', 'Custom prompt'));
        picker.value = !active ? '' : (match === -1 ? 'custom' : String(match));
    }

    function renderList() {
        if (!list) return;
        const selected = list.value;
        list.replaceChildren(...presets().map((p, i) => option(String(i), p.name)));
        if (selected && list.querySelector(`option[value="${selected}"]`)) list.value = selected;
    }

    function render() {
        renderPicker();
        renderList();
    }

    function selectedIndex() {
        const i = parseInt(list && list.value, 10);
        return Number.isNaN(i) ? -1 : i;
    }

    if (picker) {
        picker.addEventListener('change', () => {
            if (picker.value === 'custom') return;
            const chosen = presets()[parseInt(picker.value, 10)];
            setPref('ds_system_prompt', chosen ? chosen.prompt : '');
            if (textArea) textArea.value = chosen ? chosen.prompt : '';
            renderPicker();
            if (typeof showToast === 'function') {
                showToast(chosen ? `Using the "${chosen.name}" prompt` : 'Using the default prompt');
            }
        });
    }

    const byId = id => document.getElementById(id);

    byId('preset-save')?.addEventListener('click', () => {
        const name = nameInput.value.trim();
        const text = textArea.value.trim();
        if (!name) return say('Enter a name for the prompt.');
        if (!text) return say('Write the prompt in the box above first.');
        const items = presets();
        const existing = items.findIndex(p => p.name === name);
        if (existing === -1) items.push({ name, prompt: text });
        else items[existing].prompt = text;
        savePresets(items);
        list.value = String(existing === -1 ? items.length - 1 : existing);
        say(existing === -1 ? `Saved "${name}".` : `Updated "${name}".`);
    });

    // Enter in the name field saves the prompt, not the whole Settings form.
    nameInput?.addEventListener('keydown', event => {
        if (event.key !== 'Enter') return;
        event.preventDefault();
        byId('preset-save').click();
    });

    byId('preset-load')?.addEventListener('click', () => {
        const chosen = presets()[selectedIndex()];
        if (!chosen) return say('Choose a saved prompt first.');
        textArea.value = chosen.prompt;
        nameInput.value = chosen.name;
        say(`Loaded "${chosen.name}". Save settings to use it.`);
    });

    byId('preset-rename')?.addEventListener('click', () => {
        const items = presets();
        const i = selectedIndex();
        const name = nameInput.value.trim();
        if (!items[i]) return say('Choose a saved prompt first.');
        if (!name) return say('Enter the new name.');
        if (items.some((p, j) => j !== i && p.name === name)) return say(`"${name}" is already taken.`);
        const old = items[i].name;
        items[i].name = name;
        savePresets(items);
        list.value = String(i);
        say(`Renamed "${old}" to "${name}".`);
    });

    byId('preset-delete')?.addEventListener('click', () => {
        const items = presets();
        const i = selectedIndex();
        if (!items[i]) return say('Choose a saved prompt first.');
        const [removed] = items.splice(i, 1);
        savePresets(items);
        say(`Deleted "${removed.name}".`);
    });

    document.addEventListener('ds:settings-loaded', render);
    document.addEventListener('ds:settings-saved', render);
    render();
})();
