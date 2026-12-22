// The sidebar: the questions of the open chat, the saved chats, and on phones
// the drawer that holds them.
(function () {
    const byId = id => document.getElementById(id);
    const chat = byId('chat-history');
    const questionList = byId('question-list');
    const savedList = byId('saved-list');
    const savedNote = byId('saved-note');

    // Questions in this chat

    function questionRows() {
        return [...chat.querySelectorAll('.msg-row.user:not([data-file])')];
    }

    function renderQuestions() {
        const items = questionRows().map(row => {
            const item = document.createElement('li');
            const button = document.createElement('button');
            button.type = 'button';
            const text = document.createElement('span');
            text.textContent = row.querySelector('.content').textContent.trim().slice(0, 160);
            button.appendChild(text);
            button.addEventListener('click', () => goTo(row));
            item.appendChild(button);
            return item;
        });
        if (!items.length) {
            const none = document.createElement('li');
            none.className = 'none';
            none.textContent = 'Your questions appear here.';
            items.push(none);
        }
        questionList.replaceChildren(...items);
        markCurrent();
    }

    function goTo(row) {
        closeSidebar();
        if (row.hidden) showOlderMessages();
        row.tabIndex = -1;
        row.focus({ preventScroll: true });
        row.scrollIntoView({ block: 'start' });
        markCurrent(row);
    }

    // The question being read: the last one that starts above the upper part of the view.
    function markCurrent(chosen) {
        const buttons = questionList.querySelectorAll('button');
        const rows = questionRows();
        let current = rows.indexOf(chosen);
        if (current === -1) {
            const line = chat.getBoundingClientRect().top + chat.clientHeight / 3;
            const atEnd = chat.scrollHeight - chat.scrollTop - chat.clientHeight < 4;
            rows.forEach((row, i) => {
                if (!row.hidden && (atEnd || row.getBoundingClientRect().top <= line)) current = i;
            });
        }
        buttons.forEach((button, i) => {
            if (i !== current) return button.removeAttribute('aria-current');
            if (button.hasAttribute('aria-current')) return;
            button.setAttribute('aria-current', 'true');
            // Keep it in view, without moving anything but the list.
            const top = button.offsetTop - questionList.offsetTop;
            if (top < questionList.scrollTop) questionList.scrollTop = top;
            else if (top + button.offsetHeight > questionList.scrollTop + questionList.clientHeight) {
                questionList.scrollTop = top + button.offsetHeight - questionList.clientHeight;
            }
        });
    }

    let marking = false;
    chat.addEventListener('scroll', () => {
        if (marking) return;
        marking = true;
        requestAnimationFrame(() => { marking = false; markCurrent(); });
    });
    new MutationObserver(changes => {
        const touched = changes.some(c => [...c.addedNodes, ...c.removedNodes].some(
            n => n.classList && n.classList.contains('user')));
        if (touched) renderQuestions();
    }).observe(chat, { childList: true });
    renderQuestions();

    // Saved chats

    function shortDate(value) {
        const date = new Date(value);
        if (Number.isNaN(date.getTime())) return '';
        const now = new Date();
        if (date.toDateString() === now.toDateString()) {
            return date.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' });
        }
        const year = date.getFullYear() === now.getFullYear() ? undefined : 'numeric';
        return date.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year });
    }

    function button(label, onClick, className) {
        const b = document.createElement('button');
        b.type = 'button';
        b.textContent = label;
        if (className) b.className = className;
        b.addEventListener('click', onClick);
        return b;
    }

    function savedItem(saved) {
        const item = document.createElement('li');
        const link = document.createElement('a');
        link.href = '/c/' + saved.id;
        link.textContent = saved.title;
        link.title = saved.title;
        if (saved.id === document.body.dataset.chatId) link.setAttribute('aria-current', 'page');
        const time = document.createElement('time');
        time.dateTime = saved.updated;
        time.textContent = shortDate(saved.updated);
        const remove = button('Delete', () => confirmDelete(item, saved), 'delete');
        remove.setAttribute('aria-label', `Delete chat: ${saved.title}`);
        item.append(link, time, remove);
        return item;
    }

    function confirmDelete(item, saved) {
        const row = document.createElement('li');
        row.className = 'confirm';
        const question = document.createElement('span');
        question.textContent = 'Delete this chat?';
        const back = () => {
            row.replaceWith(item);
            item.querySelector('.delete').focus();
        };
        const yes = button('Delete', async () => {
            yes.disabled = true;
            if (saved.id === document.body.dataset.chatId && window.__activeStream) window.__activeStream.stop();
            const error = await deleteChats('/api/conversations/' + saved.id);
            if (error) {
                showToast(error, 'error');
                back();
                yes.disabled = false;
            } else if (saved.id === document.body.dataset.chatId) {
                window.location.href = '/';
            } else {
                row.remove();
                await refreshSavedChats();
                (savedList.querySelector('a') || byId('settings-btn')).focus();
            }
        });
        const no = button('Keep', back);
        row.append(question, yes, no);
        row.addEventListener('keydown', event => {
            if (event.key === 'Escape') { event.stopPropagation(); back(); }
        });
        item.replaceWith(row);
        no.focus();
    }

    // Returns an error message, or '' when it worked.
    window.deleteChats = async function (url) {
        try {
            const response = await fetch(url, { method: 'DELETE' });
            const data = await response.json().catch(() => ({}));
            return response.ok && data.success ? '' : (data.error || 'Could not delete it.');
        } catch (error) {
            return 'Could not reach the app. Is it still running?';
        }
    };

    window.refreshSavedChats = async function () {
        let data;
        try {
            data = await (await fetch('/api/conversations', { cache: 'no-store' })).json();
        } catch (error) {
            return null;
        }
        const chats = data.conversations || [];
        byId('saved-chats').hidden = !data.available;
        // Leave the list alone while a delete is being confirmed in it.
        if (!savedList.querySelector('.confirm')) savedList.replaceChildren(...chats.map(savedItem));
        savedNote.replaceChildren();
        if (!data.saving || !chats.length) {
            savedNote.append(data.saving ? 'Your chats are saved on this computer. ' : 'New chats are not being saved. ',
                button('Change this', () => { closeSidebar(); openSettingsModal('chats'); }));
        }
        savedNote.hidden = !savedNote.childNodes.length;
        return data;
    };
    refreshSavedChats();

    // A page brought back with the Back button may be out of date.
    window.addEventListener('pageshow', event => { if (event.persisted) window.location.reload(); });

    // Phones: the sidebar is a drawer

    const opener = byId('sidebar-open');
    const isDrawer = () => window.matchMedia('(max-width: 800px)').matches;

    function openSidebar() {
        document.body.classList.add('rail-open');
        opener.setAttribute('aria-expanded', 'true');
        byId('page').inert = true;
        byId('sidebar-close').focus();
    }

    window.closeSidebar = function () {
        if (!document.body.classList.contains('rail-open')) return;
        document.body.classList.remove('rail-open');
        opener.setAttribute('aria-expanded', 'false');
        byId('page').inert = false;
        opener.focus();
    };

    opener.addEventListener('click', openSidebar);
    byId('sidebar-close').addEventListener('click', closeSidebar);
    byId('sidebar-backdrop').addEventListener('click', closeSidebar);
    window.addEventListener('resize', () => { if (!isDrawer()) closeSidebar(); });
    document.addEventListener('keydown', event => {
        if (event.key === 'Escape' && !document.querySelector('dialog[open]')) closeSidebar();
    });
})();
