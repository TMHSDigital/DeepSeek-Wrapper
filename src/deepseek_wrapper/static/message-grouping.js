    function applyMessageGrouping() {
        const messages = document.querySelectorAll('.msg-row');
        if (messages.length < 2) return;
        
        // Loop through messages starting from the second one
        for (let i = 1; i < messages.length; i++) {
            const currentMsg = messages[i];
            const prevMsg = messages[i-1];
            
            // Check if current and previous messages are from the same sender
            const isSameSender = 
                (currentMsg.classList.contains('user') && prevMsg.classList.contains('user')) ||
                (currentMsg.classList.contains('assistant') && prevMsg.classList.contains('assistant'));
            
            // Add or remove grouped class
            if (isSameSender) {
                currentMsg.classList.add('grouped');
            } else {
                currentMsg.classList.remove('grouped');
            }
        }
    }
    
    // Apply grouping on initial load
    document.addEventListener('DOMContentLoaded', function() {
        applyMessageGrouping();
    });
