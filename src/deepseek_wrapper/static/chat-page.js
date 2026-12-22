    // The conversation: showing messages, sending, streaming replies. Loaded in
    // <head>, so nothing here touches the body before DOMContentLoaded.

    // Page state, declared up front so no element id can stand in for it.
    window.__activeStream = null;
    window.__pendingEdit = false;

    // Address of a route for the chat this page shows, so that a tab never
    // writes into the chat of another one. "new" means nothing was sent yet.
    function chatUrl(path) {
        const empty = !document.querySelector('#chat-history .msg-row');
        return `${path}?chat=${document.body.dataset.chatId}${empty ? '&new=1' : ''}`;
    }

    // A saved chat gets its own address: a reload finds it even after a restart.
    function markChatSaved() {
        document.body.dataset.chatSaved = '';
        const address = '/c/' + document.body.dataset.chatId;
        if (window.location.pathname !== address) history.replaceState(null, '', address);
    }

    async function copyText(button, text) {
        const label = button.textContent;
        try {
            await navigator.clipboard.writeText(text);
            button.textContent = 'Copied';
            button.dataset.copied = '';
        } catch (err) {
            button.textContent = 'Could not copy';
        }
        setTimeout(() => { button.textContent = label; delete button.dataset.copied; }, 1500);
    }

    // Copy buttons on code blocks (rendered as HTML strings, so one
    // delegated listener serves them all).
    document.addEventListener('click', function copyCodeOnClick(event) {
        const button = event.target.closest && event.target.closest('.code-copy-btn');
        const code = button && button.closest('.code-block-wrapper').querySelector('code, pre');
        if (code) copyText(button, code.textContent);
    });

    // Following new replies: the view stays at the end until the reader
    // scrolls up, and follows again once they are back at the end.
    let following = true;
    let lastScrollTop = 0;

    function distanceFromEnd() {
        const chat = document.getElementById('chat-history');
        return chat.scrollHeight - chat.scrollTop - chat.clientHeight;
    }
    function updateScrollButton() {
        document.getElementById('scroll-bottom').classList.toggle('visible', distanceFromEnd() > 100);
    }
    function onChatScroll() {
        const top = document.getElementById('chat-history').scrollTop;
        if (distanceFromEnd() < 24) following = true;
        else if (top < lastScrollTop) following = false;
        lastScrollTop = top;
        updateScrollButton();
    }
    function scrollToLatest() {
        const chat = document.getElementById('chat-history');
        following = true;
        chat.scrollTop = lastScrollTop = chat.scrollHeight;
        updateScrollButton();
    }
    // Called whenever the conversation grows.
    function followReply() {
        if (following && getPref('ds_follow_replies')) scrollToLatest();
        else updateScrollButton();
    }

    function formatDateSeparator(ts){
        const d = new Date(ts);
        const today = new Date();
        const yesterday = new Date();
        yesterday.setDate(today.getDate()-1);
        if (d.toDateString() === today.toDateString()) return 'Today';
        if (d.toDateString() === yesterday.toDateString()) return 'Yesterday';
        return d.toLocaleDateString(undefined, { weekday:'long', month:'short', day:'numeric', year: d.getFullYear()!==today.getFullYear()? 'numeric': undefined });
    }

    // Message times are stored as ISO 8601 UTC; show them in the reader's
    // time zone and locale. Older values (plain "HH:MM:SS") are shown as is.
    function parseTimestamp(value){
        if (!value || value.indexOf('T') === -1) return null;
        const d = new Date(value);
        return isNaN(d.getTime()) ? null : d;
    }
    function setTimestamp(el, value){
        if (!el) return;
        el.setAttribute('data-time', value || '');
        const d = parseTimestamp(value);
        el.title = d ? d.toLocaleString() : '';
        el.textContent = d ? d.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' }) : (value || '');
    }

    function dateSeparator(label){
        const sep = document.createElement('div');
        sep.className = 'date-separator';
        sep.setAttribute('data-label', label);
        sep.textContent = label;
        return sep;
    }
    // Hide a date label when every message under it is hidden (older messages).
    function syncDateSeparators(container){
        container.querySelectorAll('.date-separator').forEach(sep => {
            let el = sep.nextElementSibling, visible = false;
            while (el && !el.classList.contains('date-separator')) {
                if (el.classList.contains('msg-row') && !el.hidden) { visible = true; break; }
                el = el.nextElementSibling;
            }
            sep.hidden = !visible;
        });
    }
    // Server-rendered messages: localize their times and add the date labels
    // that live messages get as they arrive.
    function localizeRenderedMessages(container){
        let lastLabel = null;
        container.querySelectorAll('.msg-row[data-time]').forEach(function(row){
            setTimestamp(row.querySelector('.timestamp'), row.getAttribute('data-time'));
            const d = parseTimestamp(row.getAttribute('data-time'));
            if (!d) return;
            const label = formatDateSeparator(d.getTime());
            if (label !== lastLabel){
                row.before(dateSeparator(label));
                lastLabel = label;
            }
        });
    }
    function maybeInsertDateSeparator(container, ts){
        const separators = container.querySelectorAll('.date-separator');
        const lastSep = separators.length ? separators[separators.length - 1] : null;
        const label = formatDateSeparator(ts);
        if (!lastSep || lastSep.getAttribute('data-label') !== label) container.appendChild(dateSeparator(label));
    }

    // Fold a question that would fill the screen, such as pasted code.
    function foldLongQuestion(row) {
        const content = row.querySelector('.content');
        if (row.dataset.file || row.querySelector('.fold-btn') || content.scrollHeight < 340) return;
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'fold-btn';
        const label = () => {
            const open = row.classList.contains('unfolded');
            button.textContent = open ? 'Show less' : 'Show all';
            button.setAttribute('aria-expanded', String(open));
        };
        button.addEventListener('click', () => {
            row.classList.toggle('unfolded');
            label();
            if (!row.classList.contains('unfolded')) row.scrollIntoView({ block: 'nearest' });
        });
        row.classList.add('long');
        label();
        content.after(button);
    }

    function focusInput() {
        // On a touch screen this would open the keyboard over the reply.
        if (window.matchMedia('(hover: none)').matches) return;
        document.getElementById('user_message')?.focus({ preventScroll: true });
    }

    document.addEventListener('DOMContentLoaded', function() {
        const chat = document.getElementById('chat-history');
        if ('chatSaved' in document.body.dataset) markChatSaved();
        else if (window.location.search) history.replaceState(null, '', '/');  // a reload must not ask for a new chat again
        localizeRenderedMessages(chat);
        syncDateSeparators(chat);
        chat.querySelectorAll('.msg-row.user').forEach(foldLongQuestion);
        // Replies rendered by the server get the same code-block controls.
        chat.querySelectorAll('.msg-row.assistant .content').forEach(decorateCodeBlocks);
        highlightCodeBlocks();
        if (getPref('ds_details_default')) chat.querySelectorAll('.reasoning-details').forEach(d => { d.open = true; });
        chat.addEventListener('scroll', onChatScroll);
        // Images and fonts that load late change the height; stay at the end.
        chat.addEventListener('load', () => { if (following) scrollToLatest(); }, true);
        window.addEventListener('resize', () => { if (following) scrollToLatest(); });
        document.fonts?.ready.then(() => { if (following) scrollToLatest(); });
        document.getElementById('scroll-bottom').addEventListener('click', scrollToLatest);
        chat.addEventListener('click', event => { if (event.target.closest('.retry-btn')) retryLast(); });
        refreshLastMessageActions();
        autoResizeTextarea(document.getElementById('user_message'));
        scrollToLatest();
        delete document.documentElement.dataset.loading;
        focusInput();
        loadCurrentModel();
    });

    window.autoResizeTextarea = function(textarea) {
        textarea.style.height = 'auto';  // shrink first, so scrollHeight is the text's own height
        const maxHeight = parseInt(getComputedStyle(textarea).maxHeight) || Infinity;
        textarea.style.overflowY = textarea.scrollHeight > maxHeight ? 'auto' : 'hidden';
        textarea.style.height = Math.min(textarea.scrollHeight, maxHeight) + 'px';
    };

    // While a reply streams, the send button becomes a Stop button.
    function setSendButtonStreaming(btn, streaming) {
        btn.textContent = streaming ? 'Stop' : 'Send';
        btn.setAttribute('aria-label', streaming ? 'Stop generating' : 'Send message');
        btn.title = streaming ? 'Stop generating (Esc)' : '';
        btn.dataset.streaming = streaming ? 'true' : 'false';
    }

    // While a reply streams, the Stop button stops it here, on click: the
    // message box is required and is empty by then, so the browser's form
    // validation would block the submit that would otherwise call sendChat().
    document.addEventListener('click', function(e) {
        if (!window.__activeStream) return;
        if (!(e.target instanceof Element) || !e.target.closest('#send-btn')) return;
        e.preventDefault();
        window.__activeStream.stop();
    });

    document.addEventListener('keydown', function(e) {
        // An open dialog, menu or drawer takes Esc for itself.
        if (e.key !== 'Escape' || document.querySelector('dialog[open], #more-menu[open], .rail-open')) return;
        if (window.__activeStream) {
            e.preventDefault();
            window.__activeStream.stop();
        } else if (window.__pendingEdit) {
            e.preventDefault();
            cancelEdit();
        }
    });

    // Messages

    // Add an empty message, with the same structure as the ones in chat.html.
    function addMessageRow(role, timestamp) {
        const chat = document.getElementById('chat-history');
        const empty = chat.querySelector('.empty-chat');
        if (empty) {
            empty.remove();
            autoResizeTextarea(document.getElementById('user_message'));  // it is taller on an empty page
        }
        maybeInsertDateSeparator(chat, Date.now());
        const row = document.createElement('div');
        row.className = 'msg-row ' + role;
        row.innerHTML = '<div class="content"></div><div class="notes"></div><div class="message-actions">' +
            '<button type="button" class="action-btn copy-btn" title="Copy">Copy</button><span class="timestamp"></span></div>';
        setTimestamp(row.querySelector('.timestamp'), timestamp);
        chat.appendChild(row);
        return row;
    }

    function addNote(row, text, className = '') {
        const note = document.createElement('p');
        note.className = className;
        note.textContent = text;
        row.querySelector('.notes').appendChild(note);
    }

    // The card for a failed reply; error_html() in web.py renders the same one.
    function addProblem(row, error, hint, canRetry = true) {
        const card = document.createElement('div');
        card.className = 'problem';
        card.innerHTML = '<strong></strong><p></p><button type="button" class="retry-btn">Try again</button>';
        card.querySelector('strong').textContent = error;
        card.querySelector('p').textContent = hint || '';
        if (!hint) card.querySelector('p').remove();
        if (!canRetry) card.querySelector('button').remove();
        row.querySelector('.notes').appendChild(card);
    }

    function lastRow(role) {
        const rows = document.querySelectorAll(`#chat-history .msg-row.${role}:not([data-file])`);
        return rows.length ? rows[rows.length - 1] : null;
    }

    // Show Regenerate on the last reply and Edit on the last user message.
    // A failed reply has Try again instead, while it is the last one.
    function refreshLastMessageActions() {
        document.querySelectorAll('.regen-btn, .edit-btn').forEach(b => b.remove());
        const user = lastRow('user');
        const assistant = lastRow('assistant');
        const answered = user && assistant && user.compareDocumentPosition(assistant) & Node.DOCUMENT_POSITION_FOLLOWING;
        document.querySelectorAll('.retry-btn').forEach(b => {
            b.hidden = !!window.__activeStream || !answered || !assistant.contains(b);
        });
        if (window.__activeStream) return;
        const add = (row, className, label, run) => {
            const button = document.createElement('button');
            button.type = 'button';
            button.className = 'action-btn ' + className;
            button.textContent = button.title = label;
            button.addEventListener('click', run);
            row.querySelector('.copy-btn').after(button);
        };
        if (answered && !assistant.querySelector('.problem')) add(assistant, 'regen-btn', 'Regenerate', regenerateLast);
        if (user && !user.dataset.unsent) add(user, 'edit-btn', 'Edit', editLast);
    }

    // Take the last user message and the reply to it off the page. Files
    // attached after it stay, as they do on the server. Returns a function
    // that puts everything back.
    function removeLastExchange() {
        const removed = [];
        for (let node = lastRow('user'); node; node = node.nextElementSibling) {
            if (node.classList.contains('msg-row') && !node.dataset.file) removed.push([node, node.nextSibling]);
        }
        removed.forEach(([node]) => node.remove());
        return () => {
            const chat = document.getElementById('chat-history');
            removed.reverse().forEach(([node, next]) => chat.insertBefore(node, next));
        };
    }

    function regenerateLast() {
        if (window.__activeStream || !lastRow('user')) return;
        sendChat({ regenerate: true });
    }

    // Try again: ask for the last message once more. If it never reached the
    // server it is back in the message box, and is sent from there.
    let resend = null;
    function retryLast() {
        if (window.__activeStream) return;
        if (resend) resend();
        else regenerateLast();
    }

    function editLast() {
        const user = lastRow('user');
        if (window.__activeStream || !user) return;
        const input = document.getElementById('user_message');
        input.value = user.querySelector('.content').textContent;
        startEditing(input);
        input.focus();
    }
    function startEditing(input) {
        window.__pendingEdit = true;
        autoResizeTextarea(input);
        input.placeholder = 'Editing your last message';
        showToast('Editing your last message. Enter sends it, Esc cancels.');
    }
    function cancelEdit() {
        const input = document.getElementById('user_message');
        window.__pendingEdit = false;
        input.value = '';
        input.placeholder = 'Write a message';
        autoResizeTextarea(input);
    }

    function sendChat(options = {}) {
        // Clicking the button while a reply streams stops it.
        if (window.__activeStream) { window.__activeStream.stop(); return; }

        const btn = document.getElementById('send-btn');
        const input = document.getElementById('user_message');
        const status = document.getElementById('sending-status');
        const regenerate = !!options.regenerate;
        const editing = !regenerate && window.__pendingEdit;
        const text = regenerate ? '' : input.value;
        if (!regenerate && !text.trim()) return;

        const url = chatUrl('/chat/stream');
        // A message that was not delivered is about to be sent again.
        document.querySelectorAll('[data-unsent]').forEach(row => row.remove());
        resend = null;
        const putBack = regenerate || editing ? removeLastExchange() : () => {};
        if (!regenerate) {
            cancelEdit();  // empties the box and ends editing
        }

        // The message and system prompt travel in the POST body, never in the
        // URL, so they stay out of access logs and browser history.
        const streamBody = { user_message: text };
        const systemPrompt = getPref('ds_system_prompt').trim();
        if (systemPrompt) streamBody.system_prompt = systemPrompt;
        if (regenerate) streamBody.regenerate = true;
        if (editing) streamBody.edit = true;
        // The reader's time zone, so the model's "today" is the reader's date.
        try {
            const tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
            if (tz) streamBody.tz = tz;
        } catch (_) {}

        // fetch() and a stream reader, not EventSource: EventSource can only
        // make GET requests, which would put the message in the URL.
        const abortController = new AbortController();
        const streamRequest = fetch(url, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', 'Accept': 'text/event-stream' },
            body: JSON.stringify(streamBody),
            credentials: 'same-origin',
            cache: 'no-store',
            signal: abortController.signal
        });
        let delivered = false;  // the server has the message
        let finished = false;   // a 'complete' or 'error' event arrived, or Stop was pressed

        let row = null;             // the reply being written
        let assistantMsgElement = null;
        let liveStatus = null;

        function setLiveStatus(message) {
            status.textContent = message;
            if (liveStatus) liveStatus.textContent = message;
        }

        // Turn the reply being written into a finished one.
        function settle() {
            finished = true;
            if (liveStatus) liveStatus.remove();
            if (assistantMsgElement && assistantMsgElement.classList.contains('streaming-content')) {
                const partial = assistantMsgElement.dataset.fullContent || '';
                assistantMsgElement.innerHTML = partial ? renderMarkdown(partial) : '';
                assistantMsgElement.classList.remove('streaming-content');
                delete assistantMsgElement.dataset.fullContent;
            }
            window.__activeStream = null;
            setSendButtonStreaming(btn, false);
        }
        function endStream(message) {
            status.textContent = message;
            refreshLastMessageActions();
            followReply();
            focusInput();
            if (typeof refreshSavedChats === 'function') refreshSavedChats();
        }

        window.__activeStream = {
            stop() {
                // Aborting the request tells the server to stop; it keeps the partial reply.
                abortController.abort();
                settle();
                if (row) addNote(row, 'Stopped', 'stopped-note');
                if (!delivered) undelivered();
                endStream('Stopped');
            }
        };
        setSendButtonStreaming(btn, true);
        setLiveStatus('Sending');
        refreshLastMessageActions();

        // Nothing reached the server: put the page back as it was, with the text in the box.
        function undelivered() {
            putBack();
            if (regenerate) return;
            input.value = text;
            autoResizeTextarea(input);
            if (editing) startEditing(input);
        }

        function failed(error, hint, canRetry = true) {
            settle();
            if (!delivered) {
                undelivered();
                row = addMessageRow('assistant', new Date().toISOString());
                row.dataset.unsent = 'true';
                row.querySelector('.message-actions').remove();
                addProblem(row, error, hint, canRetry);
                resend = () => sendChat(options);
            } else {
                if (!row) row = addMessageRow('assistant', new Date().toISOString());
                addProblem(row, error, hint, canRetry);
            }
            endStream(error);
            if (!delivered) row.querySelectorAll('.retry-btn').forEach(b => { b.hidden = false; });
        }

        function showReasoning(chunk) {
            let details = row.querySelector('.reasoning-details');
            if (!details) {
                details = document.createElement('details');
                details.className = 'reasoning-details';
                details.innerHTML = '<summary>Reasoning</summary><div class="reasoning-text"></div>';
                details.open = getPref('ds_details_default');
                assistantMsgElement.before(details);
            }
            details.querySelector('.reasoning-text').append(chunk);
            followReply();
        }

        function handleStreamEvent(data) {
            switch (data.type) {
                case 'user_msg_received': {
                    delivered = true;
                    const userRow = addMessageRow('user', data.message.timestamp);
                    userRow.querySelector('.content').textContent = data.message.content;
                    foldLongQuestion(userRow);
                    if (data.saved) markChatSaved();
                    else if (data.saved === false) {
                        showToast('This chat could not be saved. Check that the disk is not full or read-only.', 'error');
                    }
                    if (typeof refreshSavedChats === 'function') refreshSavedChats();
                    scrollToLatest();
                    break;
                }

                case 'assistant_msg_start':
                    row = addMessageRow('assistant', data.message.timestamp);
                    assistantMsgElement = row.querySelector('.content');
                    assistantMsgElement.classList.add('streaming-content');
                    liveStatus = document.createElement('p');
                    liveStatus.className = 'live-status';
                    row.append(liveStatus);
                    setLiveStatus('Thinking');
                    followReply();
                    break;

                case 'tool_call':
                    setLiveStatus(`Using ${data.name.replace(/_/g, ' ')}`);
                    break;

                case 'reasoning_chunk':
                    showReasoning(data.chunk);
                    break;

                case 'content_chunk':
                    if (!assistantMsgElement.dataset.fullContent) setLiveStatus('Writing');
                    // Accumulate the full content for proper markdown rendering
                    assistantMsgElement.dataset.fullContent = (assistantMsgElement.dataset.fullContent || '') + data.chunk;
                    // Re-render at most once per animation frame, without code highlighting
                    if (!assistantMsgElement._renderPending) {
                        assistantMsgElement._renderPending = true;
                        const target = assistantMsgElement;
                        requestAnimationFrame(() => {
                            target._renderPending = false;
                            if (!target.classList.contains('streaming-content')) return;  // already finished
                            // Half of a closing ``` would show as a stray line of the code.
                            const soFar = (target.dataset.fullContent || '').replace(/\n`{1,2}$/, '');
                            target.innerHTML = renderMarkdown(soFar, { highlight: false });
                            followReply();
                        });
                    }
                    break;

                case 'complete':
                    // The server's rendering: the same HTML the reply has after a reload.
                    assistantMsgElement.classList.remove('streaming-content');
                    delete assistantMsgElement.dataset.fullContent;
                    settle();
                    assistantMsgElement.innerHTML = data.content_html;
                    decorateCodeBlocks(assistantMsgElement);
                    highlightCodeBlocks();
                    row.querySelector('.notes').innerHTML = data.notes_html;
                    row.querySelector('.message-actions').insertAdjacentHTML('beforeend', data.usage_html);
                    setTimestamp(row.querySelector('.timestamp'), data.message.timestamp);
                    endStream('The reply is ready');
                    break;

                case 'error':
                    failed(data.error, data.hint);
                    break;
            }
        }

        // Read the Server-Sent Events from the response body, one event at a time.
        streamRequest.then(async (response) => {
            if (!response.ok) {
                const data = await response.json().catch(() => ({}));
                const message = typeof data.error === 'string' ? data.error : 'The app could not take this message.';
                // Sending the same message again only helps if something went wrong on the server.
                failed(message, regenerate ? '' : 'Your message is back in the box below.', response.status >= 500);
                return;
            }
            const reader = response.body.getReader();
            const decoder = new TextDecoder();
            let buffer = '';
            for (;;) {
                const { done, value } = await reader.read();
                if (done) break;
                buffer += decoder.decode(value, { stream: true }).replace(/\r\n?/g, '\n');
                let boundary;
                while ((boundary = buffer.indexOf('\n\n')) !== -1) {
                    const data = buffer.slice(0, boundary).split('\n')
                        .filter(line => line.startsWith('data:'))
                        .map(line => line.slice(5).replace(/^ /, ''))
                        .join('\n');
                    buffer = buffer.slice(boundary + 2);
                    if (data && !finished) handleStreamEvent(JSON.parse(data));
                }
            }
            // The server closed the stream without saying it was done.
            if (!finished) throw new Error('stream ended early');
        }).catch((error) => {
            if (finished) return;  // for example stopped on purpose
            console.error('Chat stream error:', error);
            if (delivered) failed('The connection to the app was lost before the reply was finished.', 'Check that the app is still running, then try again.');
            else failed('Could not reach the app.', 'Check that it is still running, then try again.' + (regenerate ? '' : ' Your message is back in the box below.'));
        });
    }

    function ensureHljs() {
        return new Promise((resolve) => {
            if (window.hljs) return resolve(true);
            const existing = document.getElementById('hljs-script');
            existing.addEventListener('load', () => resolve(true));
        });
    }

    // Give each code block a bar with its language and a copy button. Used for
    // replies rendered here and for those rendered by the server.
    function decorateCodeBlocks(container) {
        container.querySelectorAll('pre').forEach(preBlock => {
            if (preBlock.closest('.code-block-wrapper')) return;  // already done
            const wrapper = document.createElement('div');
            wrapper.className = 'code-block-wrapper';
            wrapper.innerHTML = '<div class="code-top"><span class="code-lang-label"></span>' +
                '<button type="button" class="code-copy-btn">Copy code</button></div>';
            const code = preBlock.querySelector('code');
            const lang = code && [...code.classList].find(name => name.startsWith('language-'));
            wrapper.querySelector('.code-lang-label').textContent = lang ? lang.replace('language-', '') : '';
            preBlock.replaceWith(wrapper);
            wrapper.appendChild(preBlock);
        });
    }

    async function highlightCodeBlocks() {
        if (!window.hljs) await ensureHljs();
        document.querySelectorAll('pre code:not(.hljs)').forEach((block) => {
            try { window.hljs.highlightElement(block); } catch (_) {}
        });
    }

    // The live preview of a reply. The finished one is replaced by the server's HTML.
    function renderMarkdown(text, options = {}) {
        try {
            const html = marked.parse(text, {gfm: true, breaks: true});
            const container = document.createElement('div');
            container.innerHTML = sanitizeHtml(html);
            decorateCodeBlocks(container);
            // Skipped while a reply streams; only blocks not yet highlighted are touched.
            if (options.highlight !== false) setTimeout(highlightCodeBlocks, 0);
            return container.innerHTML;
        } catch (error) {
            console.warn('Markdown rendering error:', error);
            return escapeHtml(text).replace(/\n/g, '<br>');
        }
    }

    // The model list next to the message box
    async function loadCurrentModel() {
        const picker = document.getElementById('model-picker');
        let options = [], message = 'No model';
        try {
            const data = await (await fetch('/api/models')).json();
            if (data.success) {
                options = data.models.includes(data.current_model) ? data.models : [data.current_model, ...data.models];
                picker.replaceChildren(...options.map(name => new Option(name, name, false, name === data.current_model)));
            } else {
                message = data.needs_api_key ? 'No API key' : 'No model list';
            }
        } catch (error) {
            console.error('Error loading the models:', error);
        }
        if (!options.length) picker.replaceChildren(new Option(message));
        picker.disabled = !options.length;
    }
