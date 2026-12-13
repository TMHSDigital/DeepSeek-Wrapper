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
    // Ensure marked is available globally
    if (typeof marked === 'undefined') {
        console.error('Marked.js failed to load!');
    } else {
        console.log('Marked.js loaded successfully, version available');
    }
