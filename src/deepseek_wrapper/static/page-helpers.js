    // Escape text for insertion into HTML.
    function escapeHtml(value) {
        return String(value == null ? '' : value)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#39;');
    }
    // Clean rendered Markdown before it goes into the page. If DOMPurify
    // did not load, show the markup as text instead of rendering it.
    // Images are shown only from this site; others become plain links, so
    // the browser does not fetch them on its own.
    function sanitizeHtml(html) {
        if (window.DOMPurify && typeof window.DOMPurify.sanitize === 'function') {
            const template = document.createElement('template');
            // No id or name: they would create page globals (DOM clobbering).
            template.innerHTML = window.DOMPurify.sanitize(html, {FORBID_ATTR: ['id', 'name']});
            template.content.querySelectorAll('img').forEach(function(img) {
                const src = img.getAttribute('src') || '';
                let url = null;
                try { url = new URL(src, window.location.href); } catch (e) { url = null; }
                // Keep only images uploaded to this app; anything else becomes a link.
                if (url && url.origin === window.location.origin && !url.search && !url.hash &&
                    /^\/uploads\/[0-9a-f]{32}\.(png|jpe?g|gif|bmp|webp)$/i.test(url.pathname)) return;
                const link = document.createElement('a');
                if (url && (url.protocol === 'http:' || url.protocol === 'https:')) {
                    link.href = url.href;
                    link.rel = 'noopener noreferrer';
                    link.target = '_blank';
                }
                link.textContent = img.getAttribute('alt') || src;
                img.replaceWith(link);
            });
            return template.innerHTML;
        }
        return escapeHtml(html);
    }
    if (typeof marked === 'undefined') {
        console.error('Marked.js failed to load!');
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

// The app was restarted while this page was open, so it asks for the access code
// again (see locked.html). What is in the message box comes back afterwards.
function lockedOut(data) {
    if (!data || !data.access_locked) return false;
    try { sessionStorage.setItem('ds_draft', document.getElementById('user_message').value); } catch (error) { /* not kept */ }
    window.location.reload();
    return true;
}
