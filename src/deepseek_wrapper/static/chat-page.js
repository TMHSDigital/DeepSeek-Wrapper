    // Page state, declared up front so no element id can stand in for it.
    window.__activeStream = null;
    window.__pendingEdit = false;

    // Copy buttons on code blocks (rendered as HTML strings, so one
    // delegated listener serves them all).
    document.addEventListener('click', function copyCodeOnClick(event) {
        const button = event.target.closest && event.target.closest('.code-copy-btn');
        if (!button) return;
        const wrapper = button.closest('.code-block-wrapper');
        const code = wrapper && wrapper.querySelector('code');
        if (!code || !navigator.clipboard) return;
        const tooltip = button.querySelector('.code-copy-tooltip');
        navigator.clipboard.writeText(code.textContent)
            .then(() => {
                if (!tooltip) return;
                tooltip.textContent = 'Copied!';
                setTimeout(() => { tooltip.textContent = 'Copy'; }, 2000);
            })
            .catch(err => console.error('Failed to copy code: ', err));
    });

    // Test function to verify JavaScript is working
    console.log('DeepSeek-Wrapper JavaScript loaded successfully');

    function scrollChat() {
        const chatHistoryElem = document.getElementById('chat-history');
        const scrollBottomBtn = document.getElementById('scroll-bottom');
        // Hide if no messages or empty chat
        if (!chatHistoryElem || chatHistoryElem.children.length === 0 || chatHistoryElem.querySelector('.empty-chat')) {
            scrollBottomBtn.classList.remove('visible');
            return;
        }
        // Show only if not at bottom
        const isScrolledUp = chatHistoryElem.scrollTop < chatHistoryElem.scrollHeight - chatHistoryElem.clientHeight - 100;
        if (isScrolledUp && chatHistoryElem.scrollHeight > chatHistoryElem.clientHeight) {
            scrollBottomBtn.classList.add('visible');
        } else {
            scrollBottomBtn.classList.remove('visible');
        }
    }

    // Date separators
    function formatDateSeparator(ts){
        const d = new Date(ts);
        const today = new Date();
        const isToday = d.toDateString() === today.toDateString();
        const yesterday = new Date();
        yesterday.setDate(today.getDate()-1);
        const isYesterday = d.toDateString() === yesterday.toDateString();
        if (isToday) return 'Today';
        if (isYesterday) return 'Yesterday';
        return d.toLocaleDateString(undefined, { weekday:'long', month:'short', day:'numeric', year: d.getFullYear()!==today.getFullYear()? 'numeric': undefined });
    }

    // Message times are stored as ISO 8601 UTC; show them in the reader's
    // time zone and locale. Older values (plain "HH:MM:SS") are shown as is.
    function parseTimestamp(value){
        if (!value || value.indexOf('T') === -1) return null;
        const d = new Date(value);
        return isNaN(d.getTime()) ? null : d;
    }
    function formatTimestamp(value){
        const d = parseTimestamp(value);
        return d ? d.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' }) : (value || '');
    }
    function setTimestamp(el, value){
        if (!el) return;
        el.setAttribute('data-time', value || '');
        const d = parseTimestamp(value);
        el.title = d ? d.toLocaleString() : '';
        el.textContent = formatTimestamp(value);
    }
    // Server-rendered messages: localize their times and add the date separators
    // that live messages get as they arrive.
    // Hide a date label when every message under it is hidden (history window).
    function syncDateSeparators(container){
        if (!container) return;
        container.querySelectorAll('.date-separator').forEach(sep => {
            let el = sep.nextElementSibling, visible = false;
            while (el && !el.classList.contains('date-separator')) {
                if (el.classList.contains('msg-row') && el.style.display !== 'none') { visible = true; break; }
                el = el.nextElementSibling;
            }
            sep.style.display = visible ? '' : 'none';
        });
    }

    function localizeRenderedMessages(container){
        let lastLabel = null;
        container.querySelectorAll('.msg-row[data-time]').forEach(function(row){
            setTimestamp(row.querySelector('.timestamp'), row.getAttribute('data-time'));
            const d = parseTimestamp(row.getAttribute('data-time'));
            if (!d) return;
            const label = formatDateSeparator(d.getTime());
            if (label !== lastLabel){
                const sep = document.createElement('div');
                sep.className = 'date-separator';
                sep.setAttribute('data-label', label);
                sep.innerHTML = `<span>${label}</span>`;
                row.parentNode.insertBefore(sep, row);
                lastLabel = label;
            }
        });
    }

    function maybeInsertDateSeparator(container, ts){
        const separators = container.querySelectorAll('.date-separator');
        const lastSep = separators.length ? separators[separators.length - 1] : null;
        const label = formatDateSeparator(ts);
        const needs = !lastSep || lastSep.getAttribute('data-label') !== label;
        if (needs){
            const sep = document.createElement('div');
            sep.className = 'date-separator';
            sep.setAttribute('data-label', label);
            sep.innerHTML = `<span>${label}</span>`;
            container.appendChild(sep);
        }
    }
    function focusInput() {
        var input = document.getElementById('user_message');
        if (input) input.focus();
    }
    window.onload = function() {
        localizeRenderedMessages(document.getElementById('chat-history'));
        syncDateSeparators(document.getElementById('chat-history'));
        // Replies rendered by the server get the same code-block controls.
        document.querySelectorAll('#chat-history .content').forEach(decorateCodeBlocks);
        highlightCodeBlocks();
        scrollChat();
        focusInput();
        autoResizeTextarea(document.getElementById('user_message'));
    };
    function handleKey(e) {
        if (e.key === 'Enter' && !e.shiftKey) {
            e.preventDefault();
            sendChat();
        }
    }
    // Make autoResizeTextarea globally available
    window.autoResizeTextarea = function(textarea) {
        if (!textarea) {
            console.warn('autoResizeTextarea: textarea element not found');
            return;
        }
        textarea.style.height = 'auto'; // Temporarily shrink to get scrollHeight
        let newHeight = textarea.scrollHeight;
        const maxHeight = parseInt(getComputedStyle(textarea).maxHeight);
        if (maxHeight && newHeight > maxHeight) {
            newHeight = maxHeight;
            textarea.style.overflowY = 'auto';
        } else {
            textarea.style.overflowY = 'hidden';
        }
        textarea.style.height = newHeight + 'px';
    };

    // Verify function is available (debug-only)
    // console.log('autoResizeTextarea function defined:', typeof window.autoResizeTextarea === 'function');

    const STOP_ICON = '<svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 24 24" fill="currentColor" stroke="none" aria-hidden="true"><rect x="6" y="6" width="12" height="12" rx="2"></rect></svg>';

    // While a reply streams, the send button becomes a Stop button.
    function setSendButtonStreaming(btn, streaming) {
        if (!btn) return;
        if (!btn.dataset.sendHtml) btn.dataset.sendHtml = btn.innerHTML;
        btn.disabled = false;
        btn.innerHTML = streaming ? STOP_ICON : btn.dataset.sendHtml;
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
        if (e.key !== 'Escape') return;
        if (window.__activeStream) {
            e.preventDefault();
            window.__activeStream.stop();
        } else if (window.__pendingEdit) {
            e.preventDefault();
            cancelEdit();
        }
    });

    const REGEN_ICON = '<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="23 4 23 10 17 10"></polyline><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"></path></svg>';
    const EDIT_ICON = '<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 20h9"></path><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"></path></svg>';

    function lastRow(role) {
        const rows = [...document.querySelectorAll(`#chat-history .msg-row.${role}`)].filter(r => r.dataset.file !== 'true');
        return rows.length ? rows[rows.length - 1] : null;
    }

    // Show Regenerate on the last reply and Edit on the last user message.
    function refreshLastMessageActions() {
        document.querySelectorAll('.regen-btn, .edit-btn').forEach(b => b.remove());
        if (window.__activeStream) return;
        const user = lastRow('user');
        const assistant = lastRow('assistant');
        if (user && assistant && user.compareDocumentPosition(assistant) & Node.DOCUMENT_POSITION_FOLLOWING) {
            const actions = assistant.querySelector('.message-actions');
            if (actions) {
                const b = document.createElement('button');
                b.type = 'button';
                b.className = 'action-btn regen-btn';
                b.setAttribute('aria-label', 'Regenerate reply');
                b.innerHTML = '<span class="action-tooltip">Regenerate</span>' + REGEN_ICON;
                b.addEventListener('click', regenerateLast);
                actions.appendChild(b);
            }
        }
        if (user) {
            const actions = user.querySelector('.message-actions');
            if (actions) {
                const b = document.createElement('button');
                b.type = 'button';
                b.className = 'action-btn edit-btn';
                b.setAttribute('aria-label', 'Edit and resend');
                b.innerHTML = '<span class="action-tooltip">Edit</span>' + EDIT_ICON;
                b.addEventListener('click', editLast);
                actions.appendChild(b);
            }
        }
    }

    // Remove the last user message and everything after it from the page.
    function removeLastExchange() {
        const user = lastRow('user');
        if (!user) return;
        let node = user;
        while (node) {
            const next = node.nextElementSibling;
            if (node.classList && node.classList.contains('msg-row')) node.remove();
            node = next;
        }
    }

    function regenerateLast() {
        if (window.__activeStream || !lastRow('user')) return;
        sendChat({ regenerate: true });
    }

    function editLast() {
        const user = lastRow('user');
        if (window.__activeStream || !user) return;
        const input = document.getElementById('user_message');
        input.value = (user.querySelector('.content')?.innerText || '').trim();
        autoResizeTextarea(input);
        window.__pendingEdit = true;
        input.dataset.placeholder = input.dataset.placeholder || input.placeholder;
        input.placeholder = 'Editing your last message (Enter to resend, Esc to cancel)';
        if (typeof showToast === 'function') showToast('Editing last message: Enter to resend, Esc to cancel');
        input.focus();
    }

    function cancelEdit() {
        const input = document.getElementById('user_message');
        window.__pendingEdit = false;
        input.value = '';
        autoResizeTextarea(input);
        if (input.dataset.placeholder) input.placeholder = input.dataset.placeholder;
    }

    document.addEventListener('DOMContentLoaded', refreshLastMessageActions);

    function sendChat(options = {}) {
        // Clicking the button while a reply streams stops it.
        if (window.__activeStream) { window.__activeStream.stop(); return; }

        var btn = document.getElementById('send-btn');
        var input = document.getElementById('user_message');
        var sendingStatus = document.getElementById('sending-status');
        var chatHistory = document.getElementById('chat-history');
        var emptyChatDiv = document.querySelector('.empty-chat');
        
        const regenerate = !!options.regenerate;
        const editing = !regenerate && !!window.__pendingEdit;
        if (!regenerate && !input.value.trim()) return;
        if (emptyChatDiv) emptyChatDiv.style.display = 'none'; // Hide empty chat message
        if (regenerate || editing) removeLastExchange();
        if (editing) {
            window.__pendingEdit = false;
            if (input.dataset.placeholder) input.placeholder = input.dataset.placeholder;
        }
        
        setSendButtonStreaming(btn, true);
        if (sendingStatus) sendingStatus.style.display = 'block';
        
        const userMessageValue = regenerate ? '' : input.value; // Capture value before clearing
        if (!regenerate) input.value = '';
        autoResizeTextarea(input); // Reset height after clearing
        
        // The message and system prompt travel in the POST body, never in the
        // URL, so they stay out of access logs and browser history.
        const streamBody = { user_message: userMessageValue };
        // Send the custom system prompt from Settings, if one is set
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
        const streamRequest = fetch('/chat/stream', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', 'Accept': 'text/event-stream' },
            body: JSON.stringify(streamBody),
            credentials: 'same-origin',
            cache: 'no-store',
            signal: abortController.signal
        });
        let streamFinished = false;  // a 'complete' or 'error' event arrived

        let assistantMsgElement = null;
        let contextNote = '';  // set when older messages were not sent to the model
        let currentAssistantBubble = null;

        function endStream() {
            window.__activeStream = null;
            if (sendingStatus) sendingStatus.style.display = 'none';
            setSendButtonStreaming(btn, false);
            refreshLastMessageActions();
        }

        window.__activeStream = {
            stop() {
                // Aborting the request tells the server to stop; it keeps the partial reply.
                abortController.abort();
                if (assistantMsgElement) {
                    const partial = assistantMsgElement.dataset.fullContent || '';
                    try {
                        assistantMsgElement.innerHTML = partial ? renderMarkdown(partial) : '';
                    } catch (_) {
                        assistantMsgElement.innerHTML = escapeHtml(partial).replace(/\n/g, '<br>');
                    }
                    assistantMsgElement.classList.remove('streaming-content');
                    delete assistantMsgElement.dataset.fullContent;
                    const note = document.createElement('p');
                    note.className = 'stopped-note';
                    note.innerHTML = '<em>Stopped</em>';
                    assistantMsgElement.appendChild(note);
                }
                if (currentAssistantBubble) {
                    const wrapper = currentAssistantBubble.querySelector('.thinking-wrapper');
                    const reasoningEl = currentAssistantBubble.querySelector('.reasoning-text');
                    if (wrapper && !(reasoningEl && reasoningEl.textContent.trim())) wrapper.remove();
                    else if (wrapper) {
                        const bar = wrapper.querySelector('.thinking-bar');
                        if (bar) bar.remove();
                        const title = wrapper.querySelector('.thinking-title span');
                        if (title) title.textContent = 'Reasoning';
                    }
                }
                endStream();
                focusInput();
            }
        };
        
        function handleStreamEvent(data) {
            try {
                switch(data.type) {
                    case 'user_msg_received':
                        maybeInsertDateSeparator(chatHistory, Date.now());
                        const userMsgHtml = `
                            <div class="msg-row user" data-timestamp="${Date.now()}">
                                <div class="bubble user-msg">
                                    <span class="content">${escapeHtml(data.message.content).replace(/\n/g, '<br>')}</span>
                                    <span class="timestamp" data-time="${escapeHtml(data.message.timestamp)}" title="${escapeHtml(parseTimestamp(data.message.timestamp) ? parseTimestamp(data.message.timestamp).toLocaleString() : '')}">${escapeHtml(formatTimestamp(data.message.timestamp))}</span>
                                    <div class="message-actions">
                                        <button class="action-btn copy-btn" onclick="copyMessage(this)" aria-label="Copy message">
                                            <span class="action-tooltip">Copy</span>
                                            <svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="9" width="13" height="13" rx="2" ry="2"></rect><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"></path></svg>
                                        </button>
                                    </div>
                                </div>
                                <div class="avatar">
                                    <span class="avatar-icon">
                                        <svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2"></path><circle cx="12" cy="7" r="4"></circle></svg>
                                    </span>
                                </div>
                            </div>
                        `;
                        chatHistory.insertAdjacentHTML('beforeend', userMsgHtml);
                        applyMessageGrouping();
                        scrollChat();
                        break;
                        
                    case 'context_trimmed':
                        contextNote = data.note || '';
                        break;

                    case 'assistant_msg_start':
                        maybeInsertDateSeparator(chatHistory, Date.now());
                        const thinkingId = `thinking-details-${Date.now()}-${Math.floor(Math.random()*1e6)}`;
                        const assistantMsgHtml = `
                            <div class="msg-row assistant" data-timestamp="${Date.now()}">
                                <div class="avatar">
                                    <span class="avatar-icon">
                                        <svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 2c5.5 0 10 4.5 10 10s-4.5 10-10 10S2 17.5 2 12 6.5 2 12 2"></path><path d="M10 8.484C13.207 7.894 14 11.138 14 12.5c0 .469-.003 1.22-.933 1.916"></path><path d="M15 9.5a3.5 3.5 0 0 0-3-2 3.5 3.5 0 0 0-3 2"></path><path d="M9.5 15a3.5 3.5 0 0 0 5 0"></path></svg>
                                    </span>
                                </div>
                                <div class="bubble assistant-msg">
                                    <div class="thinking-wrapper" data-expanded="false">
                                        <div class="thinking-header">
                                            <div class="thinking-title">
                                                <svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 14s1-1 4-1 5 2 8 2 5-1 6-2"></path><path d="M5 17s1-1 4-1 5 2 8 2 5-1 6-2"></path><path d="M8 20s1-1 4-1 5 2 8 2 5-1 6-2"></path></svg>
                                                <span>Thinking…</span>
                                            </div>
                                            <button class="thinking-toggle" aria-expanded="false" onclick="toggleThinking(this)" aria-controls="${thinkingId}">Show details</button>
                                        </div>
                                        <div class="thinking-bar" role="progressbar" aria-busy="true" aria-label="Thinking in progress" aria-live="polite">
                                            <div class="progress"></div>
                                        </div>
                                        <div class="thinking-details" id="${thinkingId}" hidden>
                                            <span class="reasoning-text" style="display: block; white-space: pre-wrap;"></span>
                                        </div>
                                    </div>
                                    <span class="content streaming-content" style="display: block;"></span>
                                    <span class="timestamp"></span>
                                    <div class="message-actions">
                                        <button class="action-btn copy-btn" onclick="copyMessage(this)" aria-label="Copy message">
                                            <span class="action-tooltip">Copy</span>
                                            <svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="9" width="13" height="13" rx="2" ry="2"></rect><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"></path></svg>
                                        </button>
                                    </div>
                                </div>
                            </div>
                        `;
                        chatHistory.insertAdjacentHTML('beforeend', assistantMsgHtml);
                        applyMessageGrouping();
                        const newAssistantRow = chatHistory.lastElementChild;
                        currentAssistantBubble = newAssistantRow.querySelector('.bubble.assistant-msg');
                        assistantMsgElement = currentAssistantBubble.querySelector('.content.streaming-content');
                        scrollChat();
                        break;

                    case 'tool_call':
                        if (currentAssistantBubble) {
                            const title = currentAssistantBubble.querySelector('.thinking-title span');
                            if (title) title.textContent = `Using ${data.name}…`;
                        }
                        break;

                    case 'reasoning_chunk':
                        if (currentAssistantBubble) {
                            const reasoningEl = currentAssistantBubble.querySelector('.reasoning-text');
                            const title = currentAssistantBubble.querySelector('.thinking-title span');
                            if (title && title.textContent === 'Thinking…') title.textContent = 'Reasoning…';
                            if (reasoningEl) reasoningEl.textContent += data.chunk;
                            if (getPref('ds_details_default') || sessionStorage.getItem('ds_thinking_expanded') === 'true') {
                                setThinkingExpanded(currentAssistantBubble, true);
                            }
                        }
                        break;

                    case 'content_chunk':
                        if (assistantMsgElement) {
                            // Accumulate the full content for proper markdown rendering
                            assistantMsgElement.dataset.fullContent = (assistantMsgElement.dataset.fullContent || '') + data.chunk;
                            // Re-render at most once per animation frame, without code highlighting
                            if (!assistantMsgElement._renderPending) {
                                assistantMsgElement._renderPending = true;
                                const target = assistantMsgElement;
                                requestAnimationFrame(() => {
                                    target._renderPending = false;
                                    if (!target.classList.contains('streaming-content')) return;  // already finalised
                                    try {
                                        target.innerHTML = renderMarkdown(target.dataset.fullContent || '', { highlight: false });
                                    } catch (error) {
                                        console.warn('Markdown rendering error during streaming:', error);
                                        target.innerHTML = escapeHtml(target.dataset.fullContent || '').replace(/\n/g, '<br>');
                                    }
                                });
                            }
                            // Auto-scroll behavior if enabled
                            try {
                                if (getPref('ds_auto_scroll')) {
                                    const chatHistoryElem = document.getElementById('chat-history');
                                    chatHistoryElem.scrollTop = chatHistoryElem.scrollHeight;
                                } else {
                                    scrollChat();
                                }
                            } catch (_) { scrollChat(); }
                        }
                        break;
                        
                    case 'complete':
                        streamFinished = true;
                        if (assistantMsgElement) {
                            // Use the accumulated content for final rendering (more reliable)
                            const finalContent = data.message.content || assistantMsgElement.dataset.fullContent || '';
                            try {
                                if (typeof data.content_html === 'string') {
                                    // The server's rendering: the same HTML the reply has after a reload.
                                    assistantMsgElement.innerHTML = data.content_html;
                                    decorateCodeBlocks(assistantMsgElement);
                                    highlightCodeBlocks();
                                } else {
                                    assistantMsgElement.innerHTML = renderMarkdown(finalContent);
                                }
                            } catch (error) {
                                console.warn('Final markdown rendering error:', error);
                                assistantMsgElement.innerHTML = escapeHtml(finalContent).replace(/\n/g, '<br>');
                            }
                            assistantMsgElement.classList.remove('streaming-content');
                            delete assistantMsgElement.dataset.fullContent;
                            if (Array.isArray(data.message.tools) && data.message.tools.length) {
                                const note = document.createElement('p');
                                note.className = 'tools-used';
                                note.style.cssText = 'font-size:0.85em;opacity:0.75;margin-top:0.5em';
                                const em = document.createElement('em');
                                em.textContent = 'Tools used: ' + data.message.tools.map(t => {
                                    const args = Object.entries(t.arguments || {}).map(([k, v]) => `${k}: ${v}`).join(', ');
                                    const mark = t.success === true ? 'ok' : (t.success === false ? 'failed' : '?');
                                    return `${t.name}(${args}) ${mark}`;
                                }).join('; ');
                                note.appendChild(em);
                                assistantMsgElement.appendChild(note);
                            }
                            if (data.message.usage) {
                                const u = data.message.usage;
                                const prompt = u.prompt_tokens || 0, completion = u.completion_tokens || 0;
                                const note = document.createElement('p');
                                note.className = 'usage-note';
                                note.style.cssText = 'font-size:0.8em;opacity:0.6;margin-top:0.25em';
                                const cached = u.prompt_cache_hit_tokens || 0;
                                const fromCache = cached ? `, ${cached.toLocaleString('en-US')} from cache` : '';
                                note.textContent = `${(prompt + completion).toLocaleString('en-US')} tokens ` +
                                    `(${prompt.toLocaleString('en-US')} in${fromCache}, ${completion.toLocaleString('en-US')} out)`;
                                assistantMsgElement.appendChild(note);
                            }
                            if (data.message.truncated) {
                                const note = document.createElement('p');
                                note.className = 'stopped-note';
                                note.innerHTML = '<em>This reply was cut off before it finished.</em>';
                                assistantMsgElement.appendChild(note);
                            }
                            if (contextNote) {
                                const note = document.createElement('p');
                                note.className = 'stopped-note context-note';
                                const em = document.createElement('em');
                                em.textContent = contextNote;
                                note.appendChild(em);
                                assistantMsgElement.appendChild(note);
                            }
                        }
                        if (currentAssistantBubble) {
                            const wrapper = currentAssistantBubble.querySelector('.thinking-wrapper');
                            const reasoningEl = currentAssistantBubble.querySelector('.reasoning-text');
                            if (wrapper && !(reasoningEl && reasoningEl.textContent.trim())) {
                                // Nothing to show in the Thinking panel for models without reasoning.
                                wrapper.remove();
                            } else if (wrapper) {
                                const title = wrapper.querySelector('.thinking-title span');
                                if (title) title.textContent = 'Reasoning';
                                const bar = wrapper.querySelector('.thinking-bar');
                                if (bar) bar.remove();
                            }
                        }
                        if(currentAssistantBubble){
                            setTimestamp(currentAssistantBubble.querySelector('.timestamp'), data.message.timestamp);
                            // Mark thinking bar complete and aria updates
                            const thinkingBar = currentAssistantBubble.querySelector('.thinking-bar');
                            if (thinkingBar) {
                                thinkingBar.setAttribute('aria-busy','false');
                                thinkingBar.setAttribute('aria-label','Thinking complete');
                            }
                        }
                        applyMessageGrouping();
                        endStream();
                        focusInput();
                        break;
                        
                    case 'error':
                        streamFinished = true;
                        const errorBanner = document.createElement('div');
                        errorBanner.className = 'error-banner';
                        errorBanner.innerHTML = `<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"></circle><line x1="12" y1="8" x2="12" y2="12"></line><line x1="12" y1="16" x2="12.01" y2="16"></line></svg> ${escapeHtml(data.error)}`;
                        document.querySelector('.chat-container').appendChild(errorBanner); // Append to chat container
                        setTimeout(() => errorBanner.remove(), 5000); // Auto-remove after 5s

                        // Same clean-up as Stop: show the partial reply, end the
                        // thinking state, then say what went wrong in the bubble.
                        if (window.__activeStream) {
                            window.__activeStream.stop();
                        } else {
                            endStream();
                            focusInput();
                        }
                        if (assistantMsgElement) {
                            const notes = assistantMsgElement.querySelectorAll('.stopped-note');
                            const note = notes.length ? notes[notes.length - 1] : document.createElement('p');
                            note.className = 'stopped-note';
                            note.innerHTML = '<em></em>';
                            note.firstChild.textContent = 'Error communicating with AI: ' + data.error;
                            assistantMsgElement.appendChild(note);
                        }
                        break;
                }
            } catch (error) {
                console.error("Error processing event:", error);
            }
        }

        function connectionFailed(message) {
            endStream();
            focusInput();
            const errorBanner = document.createElement('div');
            errorBanner.className = 'error-banner';
            errorBanner.innerHTML = `<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"></circle><line x1="12" y1="8" x2="12" y2="12"></line><line x1="12" y1="16" x2="12.01" y2="16"></line></svg> ${escapeHtml(message)}`;
            document.querySelector('.chat-container').appendChild(errorBanner);
            setTimeout(() => errorBanner.remove(), 5000);
        }

        // Read the Server-Sent Events from the response body, one event at a time.
        streamRequest.then(async (response) => {
            if (!response.ok) {
                let message = 'Connection error. Please try again.';
                try {
                    const err = await response.json();
                    if (typeof err.error === 'string') message = err.error;
                } catch (_) {}
                connectionFailed(message);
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
                    const eventText = buffer.slice(0, boundary);
                    buffer = buffer.slice(boundary + 2);
                    const data = eventText.split('\n')
                        .filter(line => line.startsWith('data:'))
                        .map(line => line.slice(5).replace(/^ /, ''))
                        .join('\n');
                    if (!data) continue;
                    let event;
                    try { event = JSON.parse(data); } catch (error) {
                        console.error('Error processing event:', error);
                        continue;
                    }
                    handleStreamEvent(event);
                }
            }
            // The server closed the stream without saying it was done.
            if (!streamFinished) throw new Error('stream ended early');
        }).catch((error) => {
            // Stop aborts the request on purpose; that is not a failure.
            if (error.name === 'AbortError' || streamFinished) return;
            console.error('Chat stream error:', error);
            connectionFailed('Connection error. Please try again.');
        });
    }
    
    function setThinkingExpanded(bubble, expanded){
        const wrapper = bubble.querySelector('.thinking-wrapper');
        if (!wrapper) return;
        const details = wrapper.querySelector('.thinking-details');
        const btn = wrapper.querySelector('.thinking-toggle');
        wrapper.setAttribute('data-expanded', expanded ? 'true' : 'false');
        if (details) details.hidden = !expanded;
        if (btn){ btn.textContent = expanded ? 'Hide details' : 'Show details'; btn.setAttribute('aria-expanded', String(expanded)); }
    }

    // Toggle thinking details expansion
    function toggleThinking(btn){
        const wrapper = btn.closest('.thinking-wrapper');
        const expanded = wrapper.getAttribute('data-expanded') === 'true';
        const details = wrapper.querySelector('.thinking-details');
        wrapper.setAttribute('data-expanded', expanded ? 'false' : 'true');
        btn.setAttribute('aria-expanded', (!expanded).toString());
        btn.textContent = expanded ? 'Show details' : 'Hide details';
        if (details){
            if (expanded){
                details.hidden = true;
            } else {
                details.hidden = false;
            }
        }
        // Persist preference this session
        sessionStorage.setItem('ds_thinking_expanded', (!expanded).toString());
    }

    function ensureHljs() {
        return new Promise((resolve) => {
            if (window.hljs) return resolve(true);
            const existing = document.getElementById('hljs-script');
            if (existing) { existing.addEventListener('load', () => resolve(true)); return; }
            const s = document.createElement('script');
            s.src = 'https://cdn.jsdelivr.net/npm/@highlightjs/cdn-assets@11.12.0/highlight.min.js';
            s.integrity = 'sha384-wjfDDhOPPdjtva8vWBhWeVprSpmxisEu5aYT3q1JyACqXpdKpo3PWZTMVq24MBix';
            s.crossOrigin = 'anonymous';
            s.id = 'hljs-script';
            s.defer = true;
            s.onload = () => resolve(true);
            s.onerror = () => resolve(false);
            document.head.appendChild(s);
        });
    }

    // Wrap each code block with a copy button and language label. Used for
    // replies rendered here and for those rendered by the server.
    function decorateCodeBlocks(container) {
    // Add copy buttons to code blocks
    container.querySelectorAll('pre').forEach(preBlock => {
        if (preBlock.parentNode && preBlock.parentNode.classList &&
            preBlock.parentNode.classList.contains('code-block-wrapper')) return;  // already done
        // Create wrapper for the code block
        const wrapper = document.createElement('div');
        wrapper.className = 'code-block-wrapper';

        // Create copy button
        const copyBtn = document.createElement('button');
        copyBtn.className = 'code-copy-btn';
        copyBtn.innerHTML = `<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="9" width="13" height="13" rx="2" ry="2"></rect><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"></path></svg>`;
        copyBtn.setAttribute('aria-label', 'Copy code');

        // Create tooltip
        const tooltip = document.createElement('span');
        tooltip.className = 'code-copy-tooltip';
        tooltip.textContent = 'Copy';
        copyBtn.appendChild(tooltip);

        // Clicks are handled by one delegated listener (see
        // copyCodeOnClick): this button is serialized to HTML, which
        // would drop a listener attached here.
        copyBtn.type = 'button';

        // Create language label if language is specified
        const codeBlock = preBlock.querySelector('code');
        if (codeBlock && codeBlock.className.includes('language-')) {
            const langClass = Array.from(codeBlock.classList).find(cl => cl.startsWith('language-'));
            if (langClass) {
                const lang = langClass.replace('language-', '');
                if (lang && lang !== 'plaintext') {
                    const langLabel = document.createElement('span');
                    langLabel.className = 'code-lang-label';
                    langLabel.textContent = lang;
                    wrapper.appendChild(langLabel);
                }
            }
        }

        // Add elements to DOM
        wrapper.appendChild(copyBtn);
        preBlock.parentNode.insertBefore(wrapper, preBlock);
        wrapper.appendChild(preBlock);
    });
    }

    async function highlightCodeBlocks() {
        if (!window.hljs) await ensureHljs();
        if (!window.hljs) return;
        document.querySelectorAll('pre code:not(.hljs)').forEach((block) => {
            try { window.hljs.highlightElement(block); } catch (_) {}
        });
    }

    function renderMarkdown(text, options = {}) {
        const highlight = options.highlight !== false;
        if (!text || typeof text !== 'string') {
            console.log('renderMarkdown: invalid input', {text, type: typeof text});
            return '';
        }

        // Keep logs quiet in production UI

        try {
            // Parse Markdown to HTML
            // Minimal logging to avoid console noise

            // Default renderer: the finished reply is replaced by the server's HTML,
            // so this only renders the live preview. Highlighting runs afterwards.
            const html = marked.parse(text, {gfm: true, breaks: true});
            

            // Add container for processing
            const container = document.createElement('div');
            container.innerHTML = sanitizeHtml(html);

            decorateCodeBlocks(container);

            // Highlight code blocks after rendering (lazy-load hljs if needed).
            // Skipped while a reply streams; only blocks not yet highlighted are touched.
            if (highlight) setTimeout(highlightCodeBlocks, 0);

            return container.innerHTML;
        } catch (error) {
            console.warn('Markdown rendering error:', error);
            console.log('Falling back to basic formatting');
            // Enhanced fallback to simple formatting
            return escapeHtml(text)
                .replace(/\n/g, '<br>')
                .replace(/^### (.*$)/gm, '<h3>$1</h3>')
                .replace(/^## (.*$)/gm, '<h2>$1</h2>')
                .replace(/^# (.*$)/gm, '<h1>$1</h1>')
                .replace(/\*\*(.*?)\*\*/g, '<strong>$1</strong>')
                .replace(/\*(.*?)\*/g, '<em>$1</em>')
                .replace(/`(.*?)`/g, '<code>$1</code>')
                .replace(/^\d+\. (.*$)/gm, '<li>$1</li>')
                .replace(/^- (.*$)/gm, '<li>• $1</li>');
        }
    }
    // Settings functions - use the external implementation from settings-modal.js
    function openSettings() {
        openSettingsModal();
    }
    
    function closeSettings() {
        closeSettingsModal();
    }
    
    function saveSettings() {
        saveSettingsModal();
    }
    
    // The theme toggle is wired up further down, after its button exists.

    // Keyboard shortcut hints in tooltips (this script runs in <head>, before the body exists)
    document.addEventListener('DOMContentLoaded', function() {
        document.getElementById('export-btn')?.setAttribute('title','Export conversation (Alt+E)');
        document.getElementById('theme-toggle')?.setAttribute('title','Toggle theme (Alt+T)');
        document.getElementById('file-input')?.setAttribute('title','Attach file (Alt+U)');
    });
    
    // Model indicator
    async function loadCurrentModel() {
        try {
            const response = await fetch('/api/models');
            const data = await response.json();
            
            if (data.success) {
                const indicator = document.getElementById('current-model-indicator');
                indicator.textContent = data.current_model;
                indicator.setAttribute('aria-live', 'polite');
                indicator.setAttribute('title', `Current model: ${data.current_model}`);
            } else {
                document.getElementById('current-model-indicator').textContent =
                    data.needs_api_key ? 'No API key' : 'Error';
            }
        } catch (error) {
            console.error('Error loading model info:', error);
            document.getElementById('current-model-indicator').textContent = 'Error';
        }
    }
    
    // Load model on page load
    loadCurrentModel();
    
    // Make model indicator clickable to open settings (Model tab), once the body exists
    document.addEventListener('DOMContentLoaded', function() {
        document.querySelector('.model-indicator')?.addEventListener('click', function() {
            // Open settings modal and switch to model tab
            openSettingsModal();

            // Switch to model tab
            document.querySelectorAll('.modal-tab-btn').forEach(btn => {
                btn.classList.remove('active');
            });
            document.querySelectorAll('.modal-tab-content').forEach(content => {
                content.classList.remove('active');
            });

            document.querySelector('.modal-tab-btn[data-tab="model"]')?.classList.add('active');
            document.getElementById('model-tab')?.classList.add('active');
        });
    });
