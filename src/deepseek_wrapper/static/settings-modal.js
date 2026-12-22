// The Settings dialog.

let availableModels = [];
let currentModel = '';   // the model the server uses
let savedConfig = {};    // server settings as last loaded, so that only changes are sent

// Tool settings: the field for each one, and the name it has in .env.
const TOOL_FIELDS = {
    'websearch-api-key': 'SEARCH_API_KEY',
    'websearch-engine-id': 'SEARCH_ENGINE_ID',
    'weather-api-key': 'OPENWEATHERMAP_API_KEY',
    'wolfram-app-id': 'WOLFRAM_ALPHA_APP_ID',
    'email-smtp-server': 'EMAIL_SMTP_SERVER',
    'email-smtp-port': 'EMAIL_SMTP_PORT',
    'email-username': 'EMAIL_USERNAME',
    'email-password': 'EMAIL_PASSWORD',
};

// Preferences kept in this browser: the field for each one.
const PREF_FIELDS = {
    'settings-avatar': 'ds_badge',
    'settings-system-prompt': 'ds_system_prompt',
    'appearance-compact-density': 'ds_compact_density',
    'appearance-show-timestamps': 'ds_show_timestamps',
    'appearance-reduced-motion': 'ds_reduced_motion',
    'appearance-history-window': 'ds_history_window',
    'behavior-auto-scroll': 'ds_follow_replies',
    'behavior-details-default': 'ds_details_default',
};

document.addEventListener('DOMContentLoaded', function() {
    const modal = document.getElementById('settings-modal');
    const tabs = [...document.querySelectorAll('.modal-tab-btn')];
    tabs.forEach((button, i) => {
        button.addEventListener('click', () => switchTab(button.dataset.tab));
        button.addEventListener('keydown', event => {
            const step = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 }[event.key];
            if (!step) return;
            event.preventDefault();
            const next = tabs[(i + step + tabs.length) % tabs.length];
            switchTab(next.dataset.tab);
            next.focus();
        });
    });
    document.getElementById('settings-btn').addEventListener('click', () => openSettingsModal());
    document.querySelectorAll('[data-close-settings]').forEach(b => b.addEventListener('click', closeSettingsModal));
    document.getElementById('settings-form').addEventListener('submit', event => {
        event.preventDefault();
        saveSettingsModal();
    });
    // Esc closes a dialog by itself; a click on the backdrop lands on the dialog element.
    modal.addEventListener('close', () => modal.classList.remove('show'));
    modal.addEventListener('mousedown', event => { if (event.target === modal) closeSettingsModal(); });

    document.getElementById('refresh-models').addEventListener('click', async () => {
        const chosen = document.querySelector('#model-selection-container input:checked')?.value;
        const data = await loadModelOptions({ refresh: true, chosen });
        if (!data) return;
        if (data.from_api) showToast('Model list refreshed');
        else showToast('DeepSeek did not send its list, so this is the built-in one.', 'error');
    });
    document.getElementById('refresh-tool-status').addEventListener('click', loadToolStatus);
    document.getElementById('clear-tool-caches').addEventListener('click', clearToolCaches);
    document.getElementById('delete-all-btn').addEventListener('click', confirmDeleteAll);
});

window.openSettingsModal = function(tab = 'general') {
    const modal = document.getElementById('settings-modal');
    if (typeof closeSidebar === 'function') closeSidebar();
    if (!modal.open) modal.showModal();
    modal.classList.add('show');
    loadSettings();
    loadToolStatus();
    loadModelOptions();
    loadSavedChatsSettings();
    switchTab(tab);
    modal.querySelector('.modal-tab-btn.active').focus();
};

window.closeSettingsModal = function() {
    document.getElementById('settings-modal').close();
};

// Save everything or, as far as possible, nothing: the fields are checked first,
// and what the server may refuse goes before the preferences kept in this browser.
window.saveSettingsModal = async function() {
    const numbers = [];
    try {
        for (const [id, key, name] of [['model-temperature', 'temperature', 'Temperature'],
                                       ['model-max-tokens', 'max_tokens', 'Maximum reply length']]) {
            if (key in savedConfig) numbers.push([key, readNumber(document.getElementById(id), name)]);
        }
        await saveApiKeys(changedApiKeys());
        for (const [key, value] of numbers) await saveConfig(key, value);
        if ('extract_answer_only' in savedConfig) {
            await saveConfig('extract_answer_only', document.getElementById('extract-answer-only').checked);
        }
        const saveChats = document.getElementById('save-chats');
        if ('save_chats' in savedConfig && !saveChats.disabled) await saveConfig('save_chats', saveChats.checked);
        if (await saveModelSelection() === false) throw new Error('the model could not be changed');
    } catch (error) {
        // Keep the dialog open so the user can correct the value.
        showToast('Not saved: ' + error.message, 'error');
        return;
    }

    for (const [id, key] of Object.entries(PREF_FIELDS)) {
        const field = document.getElementById(id);
        setPref(key, field.type === 'checkbox' ? field.checked : field.value);
    }
    applyAppearance();
    document.dispatchEvent(new Event('ds:settings-saved'));
    if (typeof refreshSavedChats === 'function') refreshSavedChats();

    closeSettingsModal();
    showToast('Settings saved successfully');
};

// The number in a field; an emptied field means the default, which is its placeholder.
function readNumber(field, name) {
    const value = Number(field.value === '' && !field.validity.badInput ? field.placeholder : field.value || NaN);
    const whole = field.step === '1';
    if (Number.isNaN(value) || value < field.min || value > field.max || (whole && !Number.isInteger(value))) {
        throw new Error(`${name} must be a ${whole ? 'whole ' : ''}number from ${field.min} to ${Number(field.max).toLocaleString('en-US')}`);
    }
    return value;
}

async function postJson(url, body, failure) {
    let data;
    try {
        const response = await fetch(url, {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify(body)
        });
        data = await response.json();
    } catch (error) {
        throw new Error(failure + ' (the app did not answer)');
    }
    if (!data.success) throw new Error(data.error || failure);
}

// A server setting, if it changed.
async function saveConfig(key, value) {
    if (savedConfig[key] === value) return;
    await postJson('/api/set-config', { key, value }, 'could not save ' + key);
    savedConfig[key] = value;
}

function loadSettings() {
    for (const [id, key] of Object.entries(PREF_FIELDS)) {
        const field = document.getElementById(id);
        if (field.type === 'checkbox') field.checked = getPref(key);
        else field.value = String(getPref(key));
    }
    document.dispatchEvent(new Event('ds:settings-loaded'));

    // Keys are never sent back to the page; say which ones are set.
    Object.keys(TOOL_FIELDS).forEach(id => {
        const field = document.getElementById(id);
        if (field.type === 'password') field.value = field.defaultValue = '';
    });
    fetch('/api/key-status')
        .then(response => response.json())
        .then(data => {
            for (const [id, key] of Object.entries(TOOL_FIELDS)) {
                const field = document.getElementById(id);
                if (typeof data[key] === 'string') field.value = field.defaultValue = data[key];
                else if (field.type === 'password') field.placeholder = data[key] ? 'Saved. Type here to replace it.' : 'Not set';
            }
        })
        .catch(error => console.error('Error loading API key status:', error));

    fetch('/api/config')
        .then(response => response.json())
        .then(data => {
            if (!data.success) return;
            savedConfig = data.config;
            document.getElementById('extract-answer-only').checked = savedConfig.extract_answer_only === true;
            document.getElementById('model-temperature').value = savedConfig.temperature;
            document.getElementById('model-max-tokens').value = savedConfig.max_tokens;
        })
        .catch(error => console.error('Error loading config settings:', error));
}

// Save API keys: only the fields that were changed.
function changedApiKeys() {
    const apiKeys = {};
    for (const [id, key] of Object.entries(TOOL_FIELDS)) {
        const field = document.getElementById(id);
        const value = field.value.trim();
        if (value === field.defaultValue) continue;
        if (!value) throw new Error(`to remove ${key}, delete it from the .env file`);
        apiKeys[key] = value;
    }
    return apiKeys;
}

async function saveApiKeys(apiKeys) {
    if (Object.keys(apiKeys).length) {
        await postJson('/save_api_keys', apiKeys, 'the tool settings could not be saved');
    }
}

// Show a short message at the bottom of the window
function showToast(message, type = 'success') {
    const container = document.getElementById('toast-container');
    if (!container) return;
    // Showing the popover again puts it above a dialog that opened meanwhile.
    if (container.hidePopover) {
        if (container.matches(':popover-open')) container.hidePopover();
        container.showPopover();
    }
    const toast = document.createElement('div');
    toast.className = `toast ${type}`;
    toast.textContent = message;
    container.appendChild(toast);
    setTimeout(() => toast.classList.add('show'), 10);
    setTimeout(() => {
        toast.remove();
        if (!container.childElementCount && container.hidePopover) container.hidePopover();
    }, type === 'error' ? 8000 : 3000);
}

// Tools: one row each, with its state

const TOOL_STATES = {
    ready: 'Ready',
    untested: 'Key saved, not tested',
    rehearsal: 'Rehearsal only, sends nothing',
    error: 'The key does not work',
    not_configured: 'Not set up',
};

// The server calls a tool ready once its keys are filled in. Only a key that was used is known to work.
function toolState(tool) {
    if (!tool) return 'not_configured';
    if (tool.status !== 'ready') return tool.status;
    if (tool.dry_run) return 'rehearsal';
    return tool.api_key_validated ? 'ready' : 'untested';
}

function setToolState(name, state) {
    const label = document.querySelector(`.tool[data-tool="${name}"] .tool-state`);
    if (!label) return;
    label.className = 'tool-state ' + state;
    label.textContent = TOOL_STATES[state] || state;
}

async function loadToolStatus() {
    const names = [...document.querySelectorAll('.tool')].map(row => row.dataset.tool);
    const note = document.getElementById('tool-status-note');
    try {
        const data = await (await fetch('/api/tool-status')).json();
        if (!data.success) throw new Error(data.error || 'The tools could not be checked.');
        names.forEach(name => setToolState(name, toolState(data.tools.find(t => t.name === name))));
        const stored = data.cache_stats.total_entries;
        note.textContent = stored ? `${stored} tool ${stored === 1 ? 'result is' : 'results are'} stored for reuse.` : '';
        document.getElementById('clear-tool-caches').disabled = !stored;
    } catch (error) {
        names.forEach(name => setToolState(name, ''));
        note.textContent = error.message;
    }
}

async function clearToolCaches() {
    try {
        const data = await (await fetch('/api/clear-caches', { method: 'POST' })).json();
        showToast(data.success ? 'Stored tool results cleared' : data.error, data.success ? 'success' : 'error');
    } catch (error) {
        showToast('Could not reach the app. Is it still running?', 'error');
    }
    loadToolStatus();
}

// Saved chats

async function loadSavedChatsSettings() {
    resetDeleteAll();
    const data = await refreshSavedChats();
    if (!data) return;
    const byId = id => document.getElementById(id);
    byId('chats-unavailable').hidden = data.available;
    byId('chats-settings').hidden = !data.available;
    byId('save-chats').checked = data.saving;
    byId('save-chats').disabled = !data.available || data.locked;
    byId('chats-locked').hidden = !data.locked;
    byId('chats-folder').textContent = data.folder || '';
    byId('chats-retention').textContent = data.retention_days
        ? ` Chats are deleted ${data.retention_days} days after their last change.` : '';
    byId('delete-all-btn').disabled = !data.conversations.length;
    byId('delete-all').dataset.count = data.conversations.length;
}

function resetDeleteAll() {
    const box = document.getElementById('delete-all');
    const button = document.getElementById('delete-all-btn');
    button.hidden = false;
    [...box.children].forEach(el => { if (el !== button) el.remove(); });
}

function confirmDeleteAll() {
    const box = document.getElementById('delete-all');
    const count = Number(box.dataset.count);
    const question = document.createElement('p');
    question.textContent = `Delete ${count === 1 ? 'the saved chat' : `all ${count} saved chats`} and the files attached to ` +
        `${count === 1 ? 'it' : 'them'}? This cannot be undone.`;
    const yes = document.createElement('button');
    yes.type = 'button';
    yes.className = 'danger';
    yes.id = 'delete-all-yes';
    yes.textContent = 'Delete them';
    const no = document.createElement('button');
    no.type = 'button';
    no.textContent = 'Keep them';
    no.addEventListener('click', () => { resetDeleteAll(); document.getElementById('delete-all-btn').focus(); });
    yes.addEventListener('click', async () => {
        yes.disabled = true;
        const openChatIsSaved = 'chatSaved' in document.body.dataset;
        if (openChatIsSaved && window.__activeStream !== null) window.__activeStream.stop();
        const error = await deleteChats('/api/conversations');
        if (error) showToast(error, 'error');
        else if (openChatIsSaved) { window.location.href = '/'; return; }
        else showToast('Saved chats deleted');
        loadSavedChatsSettings();
    });
    document.getElementById('delete-all-btn').hidden = true;
    box.append(question, yes, no);
    no.focus();
}

function switchTab(tabName) {
    document.querySelectorAll('.modal-tab-btn').forEach(btn => {
        const active = btn.dataset.tab === tabName;
        btn.classList.toggle('active', active);
        btn.setAttribute('aria-selected', String(active));
        btn.tabIndex = active ? 0 : -1;
        if (active) {
            btn.scrollIntoView({ block: 'nearest', inline: 'nearest' });
            document.getElementById('settings-page').textContent = btn.textContent;
        }
    });
    document.querySelectorAll('.modal-tab-content').forEach(content => {
        content.classList.toggle('active', content.id === `${tabName}-tab`);
    });
    document.querySelector('.modal-content').scrollTop = 0;
}

// Models

function modelDescription(model) {
    if (model === 'deepseek-flash' || model.startsWith('deepseek-v4-flash')) return 'Fast, for everyday questions. Shows its reasoning.';
    if (model.endsWith('-pro')) return 'The most capable, for hard problems, code and long tasks.';
    return 'Offered by the DeepSeek API.';
}

// Fill the list of models. After a refresh, a choice that is not saved yet stays chosen.
async function loadModelOptions({ refresh = false, chosen } = {}) {
    const container = document.getElementById('model-selection-container');
    try {
        const data = await (await fetch('/api/models' + (refresh ? '?refresh=1' : ''))).json();
        if (!data.success) {
            container.textContent = data.error || 'The models could not be loaded.';
            return false;
        }
        availableModels = data.models;
        currentModel = data.current_model;
        if (!availableModels.includes(chosen)) chosen = currentModel;
        document.getElementById('model-set-outside').hidden = !data.set_outside;
        container.replaceChildren(...availableModels.map(model => {
            const modelElement = document.createElement('label');
            modelElement.className = 'model-option';
            modelElement.dataset.model = model;
            modelElement.innerHTML = '<input type="radio" name="model"><span><span class="model-option-name"></span><small></small></span>';
            // Model IDs come from the API: insert them as text, not HTML.
            modelElement.querySelector('.model-option-name').textContent = model;
            modelElement.querySelector('small').textContent = modelDescription(model);
            const input = modelElement.querySelector('input');
            input.value = model;
            input.checked = model === chosen;
            return modelElement;
        }));
        return data;
    } catch (error) {
        container.textContent = 'The models could not be loaded: the app did not answer.';
        return false;
    }
}

async function saveModelSelection() {
    const chosen = document.querySelector('#model-selection-container input:checked');
    if (!chosen || chosen.value === currentModel) return true;
    return setModel(chosen.value);
}

// Use another model from now on. Also called by the list next to the message box.
async function setModel(model) {
    try {
        const response = await fetch('/api/set-model', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({model: model})
        });
        const data = await response.json();
        if (data.success) {
            currentModel = model;
            loadCurrentModel();
            return true;
        } else {
            showToast(data.error || 'The model could not be changed', 'error');
            return false;
        }
    } catch (error) {
        showToast('Could not reach the app. Is it still running?', 'error');
        return false;
    }
}
