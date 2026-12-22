// The page's saved preferences: one table of localStorage keys, their types
// and defaults. Read them with getPref(key) and save them with setPref(key, value)
// instead of calling localStorage directly, so every script agrees on the defaults.
const PREFERENCES = {
    theme: { type: 'string', default: () => (window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light') },
    // Shown beside the reader's own messages; empty shows nothing.
    ds_badge: { type: 'string', default: '' },
    // Empty means the server's own default system prompt.
    ds_system_prompt: { type: 'string', default: '' },
    ds_compact_density: { type: 'bool', default: false },
    ds_show_timestamps: { type: 'bool', default: false },
    ds_reduced_motion: { type: 'bool', default: false },
    ds_history_window: { type: 'int', default: 50 },
    ds_follow_replies: { type: 'bool', default: true },
    ds_details_default: { type: 'bool', default: false },
    // Saved system prompts: a list of {name, prompt}. The examples can be deleted.
    ds_prompt_presets: { type: 'json', default: () => [
        { name: 'Code reviewer', prompt: 'You are a careful senior code reviewer. Point out bugs, risky edge cases and unclear code first, then smaller style issues. Quote the lines you mean and suggest concrete fixes.' },
        { name: 'Translator', prompt: 'You are a translator. Translate the user\'s text into English, or into the language they ask for, keeping meaning, tone and formatting. Reply with the translation only.' },
        { name: 'Concise answers', prompt: 'Answer as briefly as possible: a sentence or a short list. Expand only when asked.' },
    ] },
};

function prefDefault(key) {
    const pref = PREFERENCES[key];
    if (!pref) throw new Error('Unknown preference: ' + key);
    return typeof pref.default === 'function' ? pref.default() : pref.default;
}

function getPref(key) {
    const pref = PREFERENCES[key];
    if (!pref) throw new Error('Unknown preference: ' + key);
    let raw = null;
    try { raw = localStorage.getItem(key); } catch (e) { /* storage blocked */ }
    if (raw === null || raw === '') return prefDefault(key);
    if (pref.type === 'bool') return raw === 'true';
    if (pref.type === 'int') {
        const n = parseInt(raw, 10);
        return Number.isNaN(n) ? prefDefault(key) : n;
    }
    if (pref.type === 'json') {
        try { return JSON.parse(raw); } catch (e) { return prefDefault(key); }
    }
    return raw;
}

function setPref(key, value) {
    const pref = PREFERENCES[key];
    if (!pref) throw new Error('Unknown preference: ' + key);
    let stored;
    if (pref.type === 'bool') stored = value ? 'true' : 'false';
    else if (pref.type === 'json') stored = JSON.stringify(value);
    else if (pref.type === 'int') {
        const n = parseInt(value, 10);
        stored = Number.isNaN(n) ? null : String(n);
    } else stored = value == null ? '' : String(value).trim() === '' ? null : String(value);
    try {
        if (stored === null) localStorage.removeItem(key);
        else localStorage.setItem(key, stored);
    } catch (e) { /* storage blocked */ }
}

// Put the saved look on the page. Runs here, in <head>, so that the page is
// never drawn in the wrong colours first, and again whenever Settings change.
function applyAppearance() {
    const root = document.documentElement;
    root.setAttribute('data-theme', getPref('theme') === 'dark' ? 'dark' : 'light');
    root.toggleAttribute('data-compact', getPref('ds_compact_density'));
    root.toggleAttribute('data-show-timestamps', getPref('ds_show_timestamps'));
    root.toggleAttribute('data-reduced-motion', getPref('ds_reduced_motion'));
    const avatar = getPref('ds_badge').trim();
    root.toggleAttribute('data-avatar', avatar !== '');
    root.style.setProperty('--avatar', JSON.stringify(avatar));
}
applyAppearance();
document.documentElement.dataset.loading = '';  // chat-page.js takes it off once the conversation is in place
