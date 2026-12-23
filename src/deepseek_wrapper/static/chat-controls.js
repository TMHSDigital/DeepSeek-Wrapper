    // Everything around the conversation: the message box, attachments, the
    // sidebar's buttons, keyboard shortcuts. Loaded at the end of the page.
    const messageBox = document.getElementById('user_message');
    const chatHistoryElem = document.getElementById('chat-history');

    document.getElementById('chat-form').addEventListener('submit', function(e) {
        e.preventDefault();
        sendChat();
    });
    messageBox.addEventListener('input', () => autoResizeTextarea(messageBox));
    messageBox.addEventListener('keydown', function(e) {
        // While an input method is composing, Enter confirms the text; it does not send.
        if (e.key !== 'Enter' || e.shiftKey || e.isComposing) return;
        e.preventDefault();
        if (!window.__activeStream) sendChat();
    });
    document.querySelectorAll('[data-start]').forEach(button => button.addEventListener('click', function() {
        messageBox.value = button.dataset.start;
        autoResizeTextarea(messageBox);
        messageBox.focus();
        if ('attach' in button.dataset) fileInput.click();
    }));

    document.getElementById('reset-form').addEventListener('submit', function() {
        this.action = chatUrl('/reset');
    });

    // Attachments

    const fileInput = document.getElementById('file-input');
    const uploadLine = document.getElementById('upload-line');
    const uploadProgress = document.getElementById('upload-progress');
    const uploadStatus = document.getElementById('upload-status');

    document.getElementById('attach-btn').addEventListener('click', () => fileInput.click());
    fileInput.addEventListener('change', function() {
        if (this.files.length) uploadFile(this.files[0]);
        this.value = '';
    });

    function showUploadStatus(text, failed = false) {
        uploadLine.hidden = !text;
        uploadLine.classList.toggle('failed', failed);
        uploadStatus.textContent = text;
    }

    function uploadFile(file) {
        const formData = new FormData();
        formData.append('file', file);
        showUploadStatus(`Attaching ${file.name}`);
        uploadProgress.value = 0;
        uploadProgress.hidden = false;

        const xhr = new XMLHttpRequest();
        xhr.open('POST', chatUrl('/upload'), true);
        xhr.upload.onprogress = function(e) {
            if (e.lengthComputable) uploadProgress.value = (e.loaded / e.total) * 100;
        };
        xhr.onload = function() {
            uploadProgress.hidden = true;
            if (xhr.status === 200) {
                showUploadStatus('');
                addFileRow(JSON.parse(xhr.responseText));
                messageBox.focus();
            } else {
                // Show the server's reason ("File too large", "File type not allowed").
                let reason = '';
                try {
                    const data = JSON.parse(xhr.responseText);
                    if (lockedOut(data)) return;
                    reason = data.error || '';
                } catch (_) {}
                showUploadStatus(`${file.name} was not attached` + (reason ? ': ' + reason : '.'), true);
            }
        };
        xhr.onerror = function() {
            uploadProgress.hidden = true;
            showUploadStatus(`${file.name} was not attached: could not reach the app.`, true);
        };
        xhr.send(formData);
    }

    // The attached file as it will look after a reload, with any warning about it.
    function addFileRow(data) {
        const row = addMessageRow('user', new Date().toISOString());
        row.dataset.file = 'true';
        row.querySelector('.copy-btn').remove();
        const content = row.querySelector('.content');
        if ((data.content_type || '').startsWith('image/')) {
            const img = document.createElement('img');
            img.src = data.url;
            img.alt = data.filename;
            content.appendChild(img);
        } else {
            const link = document.createElement('a');
            link.href = data.url;
            link.download = '';
            link.textContent = data.filename;
            content.appendChild(link);
        }
        const warnings = [data.warning, data.truncated ? 'The file is long: only its beginning is sent to the model.' : ''];
        warnings.filter(Boolean).forEach(text => addNote(row, text));
        scrollToLatest();
        if (typeof refreshSavedChats === 'function') refreshSavedChats();
    }

    // Paste an image, or drop a file anywhere on the page.
    messageBox.addEventListener('paste', function(e) {
        const image = [...e.clipboardData.items].find(item => item.type.startsWith('image/'));
        const file = image && image.getAsFile();
        if (!file) return;
        e.preventDefault();
        uploadFile(file);
    });
    const uploadArea = document.getElementById('upload-area');
    const hasFiles = e => e.dataTransfer && [...e.dataTransfer.types].includes('Files');
    document.addEventListener('dragover', function(e) {
        if (!hasFiles(e)) return;
        e.preventDefault();
        uploadArea.hidden = false;
    });
    document.addEventListener('dragleave', function(e) {
        if (!e.relatedTarget) uploadArea.hidden = true;
    });
    document.addEventListener('drop', function(e) {
        if (!hasFiles(e)) return;
        e.preventDefault();
        uploadArea.hidden = true;
        const file = e.dataTransfer.files[0];
        if (file) closeSettings(() => uploadFile(file));
    });

    // Copy a message. Code blocks keep their fences.
    async function copyMessage(button) {
        const content = button.closest('.msg-row').querySelector('.content').cloneNode(true);
        content.querySelectorAll('.code-block-wrapper').forEach(block => {
            block.replaceWith('\n```\n' + block.querySelector('code, pre').textContent.replace(/\n$/, '') + '\n```\n');
        });
        // Laid out off screen, so that paragraphs and table rows end in line breaks.
        content.style.cssText = 'position:fixed;left:-9999px;width:800px;white-space:pre-wrap';
        const user = button.closest('.msg-row').classList.contains('user');
        document.body.appendChild(content);
        const text = (user ? content.textContent : content.innerText).trim();
        content.remove();
        await copyText(button, text);
    }
    chatHistoryElem.addEventListener('click', function(e) {
        const button = e.target.closest('.copy-btn');
        if (button) copyMessage(button);
    });

    // Light and dark

    const themeToggle = document.getElementById('theme-toggle');
    function nameThemeToggle() {
        themeToggle.textContent = document.documentElement.dataset.theme === 'dark' ? 'Light' : 'Dark';
        themeToggle.setAttribute('aria-label', `Switch to ${themeToggle.textContent.toLowerCase()} colors`);
    }
    themeToggle.addEventListener('click', function() {
        setPref('theme', document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark');
        applyAppearance();
        settingsChanged();
    });
    // The colors also change with the computer and in Settings.
    new MutationObserver(nameThemeToggle).observe(document.documentElement, { attributeFilter: ['data-theme'] });
    nameThemeToggle();

    // Export from the server's copy of the conversation (raw Markdown, reasoning, files, dates).
    function exportChat(format) {
        window.location.href = chatUrl('/api/export') + '&format=' + format;
    }
    document.getElementById('export-btn').addEventListener('click', () => exportChat('md'));
    document.getElementById('export-json-btn').addEventListener('click', () => exportChat('json'));

    // Import a conversation exported as JSON (#152). A saved chat stays as it
    // is; one that is not saved would be replaced, so ask first.
    const importInput = document.getElementById('import-file');
    document.getElementById('import-btn').addEventListener('click', () => importInput.click());
    importInput.addEventListener('change', async function() {
        const file = importInput.files && importInput.files[0];
        importInput.value = '';
        if (!file) return;
        const losesChat = !('chatSaved' in document.body.dataset) && chatHistoryElem.querySelector('.msg-row');
        if (losesChat && !window.confirm(`Replace the open chat with "${file.name}"? It is not saved.`)) return;
        try {
            const response = await fetch(chatUrl('/api/import'), {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: await file.text(),
            });
            const data = await response.json().catch(() => ({}));
            if (response.ok && data.success) {
                window.location.href = '/';
                return;
            }
            if (lockedOut(data)) return;
            showToast(data.error || 'Could not import that file.', 'error');
        } catch (error) {
            showToast('Could not import that file.', 'error');
        }
    });

    // Messages before the latest ones are hidden until asked for.
    const olderButton = document.getElementById('load-older');
    window.showOlderMessages = function() {
        const fromEnd = chatHistoryElem.scrollHeight - chatHistoryElem.scrollTop;
        chatHistoryElem.querySelectorAll('.msg-row').forEach(row => { row.hidden = false; });
        olderButton.hidden = true;
        syncDateSeparators(chatHistoryElem);
        chatHistoryElem.scrollTop = chatHistoryElem.scrollHeight - fromEnd;  // stay where the reader was
    };
    olderButton.addEventListener('click', showOlderMessages);
    (function hideOlderMessages() {
        const rows = [...chatHistoryElem.querySelectorAll('.msg-row')];
        const older = rows.slice(0, Math.max(0, rows.length - getPref('ds_history_window')));
        older.forEach(row => { row.hidden = true; });
        olderButton.hidden = !older.length;
    })();

    // Close the More menu after a choice, or when clicking elsewhere.
    const moreMenu = document.getElementById('more-menu');
    document.addEventListener('click', function(e) {
        if (!moreMenu.open || (e.target.closest && e.target.closest('#more-menu > summary'))) return;
        moreMenu.open = false;
    });

    document.addEventListener('keydown', function(e) {
        if (e.key === 'Escape' && moreMenu.open) {
            moreMenu.open = false;
            moreMenu.querySelector('summary').focus();
        }
        if (!e.altKey || e.ctrlKey || document.querySelector('dialog[open]')) return;
        const action = { t: () => themeToggle.click(), e: () => exportChat('md'), u: () => closeSettings(() => fileInput.click()),
                         s: () => closeSettings(() => messageBox.focus()) }[e.key];
        if (action) { e.preventDefault(); action(); }
    });

    // Every command in one searchable list (Ctrl+K)
    (function initPalette() {
        const palette = document.createElement('dialog');
        palette.id = 'cmdk';
        palette.setAttribute('aria-label', 'All commands');
        palette.innerHTML = '<input id="cmdk-input" placeholder="Type a command" aria-label="Command" autocomplete="off">' +
            '<div id="cmdk-list"></div>';
        document.body.appendChild(palette);
        const input = palette.querySelector('input');
        const list = palette.querySelector('#cmdk-list');
        const actions = [
            ['New chat', '', () => document.getElementById('reset-form').requestSubmit()],
            ['Settings', '', () => openSettings()],
            ['Change the model', '', () => openSettings('Replies')],
            ['DeepSeek key and balance', '', () => openSettings('DeepSeek key')],
            ['Saved chats settings', '', () => openSettings('Saved chats')],
            ['Switch between light and dark', 'Alt+T', () => themeToggle.click()],
            ['Attach a file', 'Alt+U', () => closeSettings(() => fileInput.click())],
            ['Export as Markdown', 'Alt+E', () => exportChat('md')],
            ['Export as JSON', '', () => exportChat('json')],
            ['Import a JSON export', '', () => importInput.click()],
            ['Regenerate the last reply', '', () => closeSettings(() => regenerateLast())],
            ['Edit the last message', '', () => closeSettings(() => editLast())],
            ['Go to the message box', 'Alt+S', () => closeSettings(() => messageBox.focus())],
        ];

        function render() {
            const query = input.value.trim().toLowerCase();
            list.replaceChildren(...actions.filter(([label]) => label.toLowerCase().includes(query)).map(([label, keys, run], i) => {
                const button = document.createElement('button');
                button.type = 'button';
                button.textContent = label;
                if (i === 0) button.className = 'first';
                const hint = document.createElement('span');
                hint.textContent = keys;
                button.appendChild(hint);
                button.addEventListener('click', () => { palette.close(); run(); });
                return button;
            }));
            if (!list.childNodes.length) list.innerHTML = '<p>No command with that name.</p>';
        }
        function open() {
            if (palette.open) return palette.close();
            if (document.querySelector('dialog[open]')) return;
            closeSidebar();
            input.value = '';
            render();
            palette.showModal();
            input.focus();
        }
        input.addEventListener('input', render);
        palette.addEventListener('keydown', function(e) {
            const buttons = [...list.querySelectorAll('button')];
            const at = buttons.indexOf(document.activeElement);
            if (e.key === 'Enter' && at === -1 && buttons.length) { e.preventDefault(); buttons[0].click(); }
            if (e.key === 'ArrowDown') { e.preventDefault(); (buttons[at + 1] || input).focus(); }
            if (e.key === 'ArrowUp') { e.preventDefault(); (at === 0 ? input : buttons.at(at === -1 ? -1 : at - 1))?.focus(); }
        });
        palette.addEventListener('mousedown', e => { if (e.target === palette) palette.close(); });
        document.getElementById('palette-btn').addEventListener('click', open);
        document.addEventListener('keydown', function(e) {
            if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); open(); }
        });
    })();
