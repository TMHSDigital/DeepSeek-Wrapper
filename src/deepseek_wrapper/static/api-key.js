// Shown only when the server has no DeepSeek API key: save the key, then reload.
(function () {
    const form = document.getElementById('api-key-form');
    if (!form) return;
    const input = document.getElementById('deepseek-api-key');
    const status = document.getElementById('api-key-status');
    const button = form.querySelector('button[type="submit"]');

    form.addEventListener('submit', async function (event) {
        event.preventDefault();
        const key = input.value.trim();
        if (!key) {
            status.textContent = 'Enter an API key.';
            return;
        }
        button.disabled = true;
        status.textContent = 'Saving...';
        try {
            const response = await fetch('/api/deepseek-key', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ api_key: key }),
            });
            const data = await response.json().catch(() => ({}));
            if (response.ok && data.success) {
                input.value = '';
                status.textContent = 'Saved. Loading...';
                window.location.reload();
                return;
            }
            status.textContent = data.error || 'Could not save the key.';
        } catch (error) {
            status.textContent = 'Could not reach the server.';
        }
        button.disabled = false;
    });
})();
