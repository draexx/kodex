(function () {
    const toastRegion = () => document.getElementById('toastRegion');

    function notify(message, type = 'info') {
        const region = toastRegion();
        if (!region) return;

        const toast = document.createElement('div');
        toast.className = `toast toast-${type}`;
        toast.setAttribute('role', type === 'error' ? 'alert' : 'status');
        toast.textContent = message;
        region.appendChild(toast);

        window.setTimeout(() => {
            toast.classList.add('toast-leaving');
            window.setTimeout(() => toast.remove(), 180);
        }, 4200);
    }

    function confirmAction(message, actionLabel = 'Continuar') {
        const dialog = document.getElementById('confirmDialog');
        if (!dialog || typeof dialog.showModal !== 'function') {
            return Promise.resolve(window.confirm(message));
        }

        document.getElementById('confirmMessage').textContent = message;
        document.getElementById('confirmAction').textContent = actionLabel;
        dialog.returnValue = '';

        return new Promise((resolve) => {
            dialog.addEventListener('close', () => {
                resolve(dialog.returnValue === 'confirm');
            }, { once: true });
            dialog.showModal();
        });
    }

    window.KodexUI = { notify, confirm: confirmAction };
}());
