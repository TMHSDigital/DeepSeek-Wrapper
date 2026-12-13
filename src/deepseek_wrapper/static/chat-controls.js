    // Theme Toggle, Scroll, Copy, Export, Drag/Drop, Keyboard shortcuts - existing JS
    const uploadForm = document.getElementById('upload-form');
    const fileInput = document.getElementById('file-input');
    const uploadBtn = document.getElementById('upload-btn'); // Though hidden, might be used by JS
    const uploadProgress = document.getElementById('upload-progress');
    const uploadStatus = document.getElementById('upload-status');
    const imagePreview = document.getElementById('image-preview');
    const fileChips = document.getElementById('file-chips');

    fileInput.addEventListener('change', function() {
        if (this.files.length > 0) {
            const f = this.files[0];
            uploadStatus.textContent = `Selected: ${f.name}`;
            uploadProgress.style.display = 'block';
            // Render chip
            renderFileChip(f);
            // Automatically submit form on file selection
            submitUploadForm(); 
        }
    });

    function renderFileChip(file){
        if (!fileChips) return;
        fileChips.innerHTML = '';
        const chip = document.createElement('div');
        chip.className = 'file-chip';
        const sizeKb = Math.max(1, Math.round(file.size/1024));
        chip.innerHTML = `
            <span class="name" title="${escapeHtml(file.name)}">${escapeHtml(file.name)}</span>
            <span class="size">${sizeKb} KB</span>
            <button class="remove" aria-label="Remove file" title="Remove">
                <svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="18" y1="6" x2="6" y2="18"></line><line x1="6" y1="6" x2="18" y2="18"></line></svg>
            </button>
        `;
        chip.querySelector('button.remove').addEventListener('click', function(){
            // Clear selection
            fileInput.value = '';
            uploadStatus.textContent = '';
            uploadProgress.style.display = 'none';
            imagePreview.innerHTML = '';
            chip.remove();
        });
        fileChips.appendChild(chip);
    }

    async function submitUploadForm() {
        if (!fileInput.files.length) { 
            uploadStatus.textContent = 'No file selected'; 
            uploadProgress.style.display = 'none';
            return; 
        }
        const file = fileInput.files[0];
        const formData = new FormData();
        formData.append('file', file);

        // Visually indicate upload start, even if button is hidden
        uploadStatus.textContent = 'Uploading...';
        uploadProgress.value = 0;
        uploadProgress.style.display = 'block';
        imagePreview.innerHTML = '';

        const xhr = new XMLHttpRequest();
        xhr.open('POST', '/upload', true);
        xhr.upload.onprogress = function(e) {
            if (e.lengthComputable) {
                uploadProgress.value = (e.loaded / e.total) * 100;
            }
        };
        xhr.onload = function() {
            uploadProgress.style.display = 'none'; // Hide progress after completion/error
            if (xhr.status === 200) {
                const data = JSON.parse(xhr.responseText);
                const nameChars = Array.from(data.filename);  // whole characters, so emoji are not split
                uploadStatus.textContent = '✓ Uploaded: ' + nameChars.slice(0, 25).join('') + (nameChars.length > 25 ? '...' : '');
                if (data.warning) uploadStatus.textContent += ' (' + data.warning + ')';
                if (data.truncated) uploadStatus.textContent += ' (long file: only the beginning is sent to the model)';
                if (data.content_type.startsWith('image/')) {
                    const img = document.createElement('img');
                    img.src = data.url;
                    img.alt = data.filename;
                    imagePreview.replaceChildren(img);
                }
                // Clear chips after successful upload
                if (fileChips) fileChips.innerHTML = '';
                // Add file message to chat history via SSE or similar mechanism if desired
                // For now, just confirm upload
            } else {
                // Show the server's reason ("File too large", "File type not allowed").
                let reason = '';
                try { reason = JSON.parse(xhr.responseText).error || ''; } catch (_) {}
                uploadStatus.textContent = '✗ Upload failed' + (reason ? ': ' + reason : '');
            }
            // Reset file input for next upload
            fileInput.value = ''; 
            // Hide status after a few seconds
            setTimeout(() => { 
                if (!fileInput.files.length) uploadStatus.textContent = ''; 
                imagePreview.innerHTML = '';
            }, 4000);
        };
        xhr.onerror = function() {
            uploadProgress.style.display = 'none';
            uploadStatus.textContent = '✗ Upload failed (network error)';
            fileInput.value = '';
            setTimeout(() => { 
                if (!fileInput.files.length) uploadStatus.textContent = '';
                imagePreview.innerHTML = ''; 
            }, 4000);
        };
        xhr.send(formData);
    }
    
    uploadForm.onsubmit = async function(e) { 
        e.preventDefault(); 
        submitUploadForm();
    };

    // Image paste support
    document.getElementById('user_message').addEventListener('paste', async function(e) {
        const items = e.clipboardData.items;
        for (let i = 0; i < items.length; i++) {
            if (items[i].type.indexOf('image') !== -1) {
                const file = items[i].getAsFile();
                if (file) {
                    // Use a DataTransfer object to set files on the input
                    const dataTransfer = new DataTransfer();
                    dataTransfer.items.add(file);
                    fileInput.files = dataTransfer.files;
                    // Trigger change event to start upload
                    fileInput.dispatchEvent(new Event('change'));
                    e.preventDefault(); // Prevent pasting image data into textarea
                    break; // Handle first image found
                }
            }
        }
    });

    // Auto-resize textarea on input
    document.getElementById('user_message').addEventListener('input', function() {
        autoResizeTextarea(this);
    });
    
    window.addEventListener('DOMContentLoaded', function() {
        var sendingStatus = document.getElementById('sending-status');
        if (sendingStatus) sendingStatus.style.display = 'none';
        // Initial resize for any pre-filled content (unlikely here, but good practice)
        autoResizeTextarea(document.getElementById('user_message'));

        // First-run inline help visibility
        const helpSeen = getPref('ds_help_seen');
        const help = document.getElementById('first-run-help');
        if (help && !helpSeen) help.hidden = false;
        document.getElementById('dismiss-help')?.addEventListener('click', function(){
            setPref('ds_help_seen', true);
            help.hidden = true;
        });
    });
    const chatHistoryElem = document.getElementById('chat-history');
    const scrollBottomBtn = document.getElementById('scroll-bottom');
    
    chatHistoryElem.addEventListener('scroll', function() {
        const isScrolledUp = chatHistoryElem.scrollTop < chatHistoryElem.scrollHeight - chatHistoryElem.clientHeight - 100; // Increased threshold
        if (isScrolledUp) {
            scrollBottomBtn.classList.add('visible');
        } else {
            scrollBottomBtn.classList.remove('visible');
        }
    });
    
    scrollBottomBtn.addEventListener('click', function() {
        chatHistoryElem.scrollTop = chatHistoryElem.scrollHeight;
    });
    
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
    function copyMessage(button) {
        const bubble = button.closest('.bubble');
        if (!bubble) return;
        
        // Get text content from the message bubble
        const content = bubble.querySelector('.content');
        let textToCopy = '';
        
        // If it's a rendered markdown content with HTML, we need to extract the text
        if (content.innerHTML.includes('<')) {
            // Create a temporary div to help extract text
            const tempDiv = document.createElement('div');
            tempDiv.innerHTML = content.innerHTML;
            
            // Handle code blocks specially - preserve formatting
            const codeBlocks = tempDiv.querySelectorAll('pre code');
            codeBlocks.forEach(block => {
                // Replace the code block with a placeholder that won't be affected by textContent
                const placeholder = `__CODE_BLOCK_${Math.random().toString(36).substr(2, 9)}__`;
                block._placeholder = placeholder;
                block._content = block.textContent;
                block.parentNode.textContent = placeholder;
            });
            
            // Get text content
            textToCopy = tempDiv.textContent;
            
            // Put back code blocks with proper formatting
            codeBlocks.forEach(block => {
                textToCopy = textToCopy.replace(block._placeholder, '\n```\n' + block._content + '\n```\n');
            });
        } else {
            // Simple text content
            textToCopy = content.textContent;
        }
        
        // Copy to clipboard
        navigator.clipboard.writeText(textToCopy)
            .then(() => {
                const tooltip = button.querySelector('.action-tooltip');
                const originalText = tooltip.textContent;
                tooltip.textContent = 'Copied!';
                tooltip.style.opacity = '1';
                setTimeout(() => {
                    tooltip.textContent = originalText;
                    tooltip.style.opacity = '';
                }, 1200);
                // Also show toast
                if (typeof showToast === 'function') {
                    showToast('Message copied');
                }
            })
            .catch(err => {
                console.error('Failed to copy text: ', err);
            });
    }
    const themeToggle = document.getElementById('theme-toggle');
    const htmlElement = document.documentElement;
    const lightIcon = themeToggle.querySelector('.light-icon');
    const darkIcon = themeToggle.querySelector('.dark-icon');
    
    const savedTheme = getPref('theme');
    setTheme(savedTheme);
    
    themeToggle.addEventListener('click', function() {
        const currentTheme = htmlElement.getAttribute('data-theme');
        const newTheme = currentTheme === 'light' ? 'dark' : 'light';
        setTheme(newTheme);
        setPref('theme', newTheme);
    });
    
    function setTheme(theme) {
        htmlElement.setAttribute('data-theme', theme);
        if (theme === 'light') {
            lightIcon.style.display = 'inline-block';
            darkIcon.style.display = 'none';
        } else {
            lightIcon.style.display = 'none';
            darkIcon.style.display = 'inline-block';
        }
    }

    // Settings button direct event listener
    document.addEventListener('DOMContentLoaded', function() {
        // Settings button handling - one clean implementation
        const settingsBtn = document.getElementById('settings-btn');
        if (settingsBtn) {
            console.log('Attaching settings button listener');
            // Remove any existing onclick attribute to prevent conflicts
            settingsBtn.removeAttribute('onclick');
            
            // Add event listener
            settingsBtn.addEventListener('click', function(e) {
                console.log('Settings button clicked');
                e.preventDefault(); // Prevent any default behavior
                
                if (typeof window.openSettingsModal === 'function') {
                    window.openSettingsModal();
                } else {
                    console.error('openSettingsModal function not found - this should not happen');
                    alert('Settings functionality is not available. Please reload the page.');
                }
            });
        }
    });

    const uploadArea = document.getElementById('upload-area');
    // const fileInput = document.getElementById('file-input'); // Already defined
    
    document.addEventListener('dragover', function(e) {
        e.preventDefault();
        uploadArea.classList.add('visible');
    });
    
    document.addEventListener('dragleave', function(e) {
        // Check if the leave event is truly leaving the window/document or just moving over child elements
        if (!e.relatedTarget || e.relatedTarget.nodeName === 'HTML') {
            uploadArea.classList.remove('visible');
        } else if (e.clientX === 0 && e.clientY === 0) { // Heuristic for leaving window
             uploadArea.classList.remove('visible');
        }
    });
        
    uploadArea.addEventListener('dragover', function(e) { /* e.preventDefault(); is in global */ this.classList.add('drag-over'); });
    uploadArea.addEventListener('dragleave', function() { this.classList.remove('drag-over'); });
    
    uploadArea.addEventListener('drop', function(e) {
        e.preventDefault();
        this.classList.remove('drag-over');
        this.classList.remove('visible');
        
        if (e.dataTransfer.files.length) {
            fileInput.files = e.dataTransfer.files;
            fileInput.dispatchEvent(new Event('change')); // Trigger upload
        }
    });
    
    uploadArea.addEventListener('click', function() { fileInput.click(); });
    
    // Export from the server's copy of the conversation (raw Markdown, reasoning, files, dates).
    document.getElementById('export-btn').addEventListener('click', function() {
        window.location.href = '/api/export?format=md';
    });

    // Import a conversation exported as JSON; it replaces the current one (#152).
    const importInput = document.getElementById('import-file');
    document.getElementById('import-btn').addEventListener('click', function() { importInput.click(); });
    importInput.addEventListener('change', async function() {
        const file = importInput.files && importInput.files[0];
        importInput.value = '';
        if (!file) return;
        if (!window.confirm(`Replace the current conversation with "${file.name}"?`)) return;
        try {
            const response = await fetch('/api/import', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: await file.text(),
            });
            const data = await response.json().catch(() => ({}));
            if (response.ok && data.success) {
                window.location.reload();
                return;
            }
            showToast(data.error || 'Could not import that file.', 'error');
        } catch (error) {
            showToast('Could not import that file.', 'error');
        }
    });
    
    document.addEventListener('keydown', function(e) {
        if (e.altKey && e.key === 't') { e.preventDefault(); document.getElementById('theme-toggle').click(); }
        if (e.altKey && e.key === 'e') { e.preventDefault(); document.getElementById('export-btn').click(); }
        if (e.altKey && e.key === 'u') { e.preventDefault(); document.getElementById('file-input').click(); } // Updated to click label effectively
        if (e.altKey && e.key === 's') { e.preventDefault(); document.getElementById('user_message').focus(); }
        if (e.key === 'Escape') {
            if (uploadArea.classList.contains('visible')) uploadArea.classList.remove('visible');
        }
    });

    // Basic toast system (ARIA live region)
    (function initToasts(){
        const container = document.getElementById('toast-container');
        if (!container) return;
        container.setAttribute('aria-live','polite');
        container.setAttribute('role','status');
    })();

    // Lightweight virtualization: hide older messages and reveal on demand
    (function initVirtualization(){
        const chat = document.getElementById('chat-history');
        const btn = document.getElementById('load-older');
        if (!chat || !btn) return;

        function applyWindow(){
            const items = Array.from(chat.querySelectorAll('.msg-row'));
            const win = getPref('ds_history_window');
            if (items.length <= win) {
                btn.style.display = 'none';
                items.forEach(el => el.style.display = '');
                return;
            }
            // Show last 50, hide the rest
            btn.style.display = '';
            items.forEach((el, idx) => {
                el.style.display = (idx < items.length - win) ? 'none' : '';
            });
            syncDateSeparators(chat);
        }

        // Initial
        applyWindow();

        // Reveal all on click
        btn.addEventListener('click', () => {
            Array.from(chat.querySelectorAll('.msg-row')).forEach(el => el.style.display = '');
            btn.style.display = 'none';
            syncDateSeparators(chat);
        });

        // Re-apply after new messages
        const mo = new MutationObserver(() => applyWindow());
        mo.observe(chat, { childList: true });
    })();

    // Minimal command palette overlay (Ctrl+K) for common actions
    (function initPalette(){
        const overlay = document.createElement('div');
        overlay.id = 'cmdk-overlay';
        overlay.style.cssText = 'position:fixed;inset:0;display:none;align-items:flex-start;justify-content:center;background:rgba(0,0,0,.35);z-index:10001;';
        overlay.innerHTML = `
            <div id="cmdk" role="dialog" aria-modal="true" aria-label="Command Palette" style="margin-top:10vh;background:var(--bg-main);color:var(--text-primary);border:1px solid var(--border-color);border-radius:12px;box-shadow:0 12px 40px rgba(0,0,0,.25);width:min(680px,90vw);overflow:hidden;">
              <div style="padding:.75rem 1rem;border-bottom:1px solid var(--border-color);display:flex;align-items:center;gap:.5rem;">
                <svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="8"></circle><line x1="21" y1="21" x2="16.65" y2="16.65"></line></svg>
                <input id="cmdk-input" placeholder="Type a command… (e.g., Settings, Theme, Export)" aria-label="Command input" style="flex:1;border:none;outline:none;background:transparent;color:inherit;font-size:1rem;" />
                <span style="font-size:.75rem;color:var(--text-secondary);">Esc</span>
              </div>
              <div id="cmdk-list" style="max-height:50vh;overflow:auto;padding:.25rem 0;">
              </div>
            </div>`;
        document.body.appendChild(overlay);

        const actions = [
            { id:'settings', label:'Open Settings', hint:'Ctrl+K, type: settings', run: () => openSettingsModal() },
            { id:'model', label:'Open Model tab', hint:'Go to Model', run: () => { openSettingsModal(); document.querySelector('.modal-tab-btn[data-tab="model"]').click(); } },
            { id:'theme', label:'Toggle Theme', hint:'Alt+T', run: () => document.getElementById('theme-toggle').click() },
            { id:'export', label:'Export Conversation', hint:'Alt+E', run: () => document.getElementById('export-btn').click() },
            { id:'export-json', label:'Export Conversation (JSON)', hint:'For Import', run: () => { window.location.href = '/api/export?format=json'; } },
            { id:'import', label:'Import Conversation', hint:'From a JSON export', run: () => document.getElementById('import-btn').click() },
            { id:'focus', label:'Focus Input', hint:'Alt+S', run: () => document.getElementById('user_message').focus() },
            { id:'regenerate', label:'Regenerate Last Reply', hint:'Ask again', run: () => regenerateLast() },
            { id:'edit', label:'Edit Last Message', hint:'Edit & resend', run: () => editLast() },
            { id:'clear', label:'Reset Conversation', hint:'Clear chat', run: () => document.getElementById('reset-form').submit() }
        ];

        function open(){ overlay.style.display='flex'; const input = document.getElementById('cmdk-input'); input.value=''; render(actions); setTimeout(()=>input.focus(), 0); }
        function close(){ overlay.style.display='none'; }
        function render(list){
            const listEl = document.getElementById('cmdk-list');
            listEl.innerHTML = '';
            list.forEach(a => {
                const item = document.createElement('button');
                item.type = 'button';
                item.style.cssText = 'display:flex;justify-content:space-between;align-items:center;width:100%;text-align:left;padding:.6rem 1rem;background:transparent;border:none;border-bottom:1px solid var(--border-color);color:var(--text-primary);cursor:pointer';
                item.innerHTML = `<span>${a.label}</span><span style="font-size:.8rem;color:var(--text-secondary)">${a.hint}</span>`;
                item.addEventListener('click', () => { a.run(); close(); });
                item.addEventListener('mouseover', () => item.style.background = 'rgba(0,0,0,0.04)');
                item.addEventListener('mouseout', () => item.style.background = 'transparent');
                listEl.appendChild(item);
            });
        }

        document.addEventListener('keydown', (e) => {
            if (e.ctrlKey && e.key.toLowerCase() === 'k') {
                e.preventDefault();
                if (overlay.style.display === 'flex') close(); else open();
            } else if (e.key === 'Escape' && overlay.style.display === 'flex') {
                close();
            }
        });

        overlay.addEventListener('click', (e) => { if (e.target === overlay) close(); });
        overlay.querySelector('#cmdk-input').addEventListener('input', function(){
            const q = this.value.toLowerCase();
            const filtered = actions.filter(a => a.label.toLowerCase().includes(q) || a.id.includes(q));
            render(filtered);
        });
    })();
    
    document.addEventListener('keyup', function(e) { if (e.key === 'Tab') document.body.classList.add('keyboard-nav'); });
    document.addEventListener('mousedown', function() { document.body.classList.remove('keyboard-nav'); });
    
    // Tool integration handling
    function insertToolPrompt(toolName, promptText) {
        const messageInput = document.getElementById('user_message');
        messageInput.value = promptText;
        messageInput.focus();
        
        // Place cursor at the end of text
        const textLength = messageInput.value.length;
        messageInput.setSelectionRange(textLength, textLength);
        
        // Auto-resize the textarea
        autoResizeTextarea(messageInput);
    }
    
    // Add tool quick access buttons in footer
    function createToolButton(toolName, icon, promptText) {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'tool-quick-btn';
        button.title = `Use ${toolName}`;
        button.innerHTML = icon;
        button.addEventListener('click', function() {
            insertToolPrompt(toolName, promptText);
        });
        return button;
    }
    
    // Handle settings modal tabs
    document.querySelectorAll('.modal-tab-btn').forEach(button => {
        button.addEventListener('click', () => {
            const tabName = button.getAttribute('data-tab');
            
            // Deactivate all tabs
            document.querySelectorAll('.modal-tab-btn').forEach(btn => {
                btn.classList.remove('active');
            });
            
            document.querySelectorAll('.modal-tab-content').forEach(content => {
                content.classList.remove('active');
            });
            
            // Activate selected tab
            button.classList.add('active');
            document.getElementById(`${tabName}-tab`).classList.add('active');
        });
    });
    
    // Tool caches are now handled in settings-modal.js
    
    // Initial API key status check
