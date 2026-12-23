// The page that asks for the access code. A browser that has shown it already, or
// that was opened by the launcher, goes on by itself.
(function () {
    const byId = id => document.getElementById(id);
    const form = byId('code-form'), input = byId('code'), problem = byId('code-error');

    async function prove(body) {
        let response, data;
        try {
            response = await fetch('/api/local-access', {
                method: 'POST', headers: { 'Content-Type': 'application/json' }, cache: 'no-store', body: JSON.stringify(body),
            });
            data = await response.json();
        } catch (error) {
            throw new Error('The app did not answer. Is it still running?');
        }
        if (!response.ok || !data.success) throw new Error(data.error || 'The app refused this.');
        setPref('ds_local_access', data.pass);
        // The cookie that came with the answer opens the page. Without it this would go round in circles.
        const open = await fetch('/api/conversations', { cache: 'no-store' });
        if (!open.ok) throw new Error('This browser does not keep cookies for this page. Allow them, then try again.');
        if (window.location.hash) window.location.reload();
        // With the origin, because a path that starts with // would be the name of another site.
        else window.location.replace(window.location.origin + window.location.pathname + window.location.search);
    }

    function askForCode(message) {
        byId('opening').hidden = true;
        form.hidden = false;
        problem.textContent = message || '';
        input.focus();
    }

    form.addEventListener('submit', async event => {
        event.preventDefault();
        problem.textContent = '';
        const code = input.value.trim();
        if (!code) return askForCode('Paste the code first.');
        try { await prove({ code }); } catch (error) { askForCode(error.message); }
    });

    (async function () {
        const ticket = window.localTicket, earlier = getPref('ds_local_access');
        byId('opening').hidden = !ticket && !earlier;
        // A pass from before a restart, or a link that was already used, is no reason for an error message.
        for (const body of [ticket && { ticket }, earlier && { pass: earlier }]) {
            if (!body) continue;
            try { return await prove(body); } catch (error) {
                if (/cookies|did not answer/.test(error.message)) return askForCode(error.message);
            }
        }
        askForCode();
    })();
})();
