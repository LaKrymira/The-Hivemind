// The real main-window message handler is the sole native entry point.
const priorReceive = window.receive;
const events = new EventTarget();
let latestState = null, seen = null, detail = false, failure = null;
let beforeRefresh = 0;
const floatButton = document.getElementById('quotaFloat');
const pressed = value => floatButton.getAttribute('aria-pressed') === String(value);
window.receive = packet => {
    try {
        priorReceive(packet);
        if (packet.type === 'fatal' || (packet.type === 'notice' && packet.error)) throw new Error(packet.text);
        if (packet.type === 'state') latestState = packet;
        if (packet.type === 'appearance') seen = packet.quotaVisible;
        if (packet.type === 'showQuota') detail = true;
    } catch (e) { failure = e; }
    events.dispatchEvent(new Event('packet'));
};
const until = (check, label) => new Promise((resolve, reject) => {
    const done = error => {
        clearTimeout(timer);
        events.removeEventListener('packet', test);
        error ? reject(error) : resolve();
    };
    const timer = setTimeout(() => done(new Error('Timeout: ' + label)), 5000);
    function test() {
        if (failure) done(failure);
        else if (check()) done();
    }
    events.addEventListener('packet', test);
    test();
});
window.quotaTest = {
    ready() {
        // The harness deliberately defers the first file-system report. Wait
        // for it before installing time-sensitive, synthetic account samples.
        return until(() => latestState?.root === first && latestState.fs && !latestState.fsPending &&
                latestState.quotaVisible === false &&
                ['codex','gravity','cage'].every(p => latestState.providers[p]?.available) &&
                document.title === 'The Hivemind' && floatButton?.getClientRects().length && pressed(false),
                'ready state and visible Hivemind toolbar');
    },
    toggle(show) {
        seen = null;
        floatButton.click();
        return until(() => seen === show && pressed(show), 'visibility');
    },
    state() { return until(() => latestState?.quotaVisible === true, 'visible in state'); },
    markRefresh() { beforeRefresh = latestState.providers.codex.limitAt; },
    refreshed() {
        return until(() => latestState.providers.codex.limitAt > beforeRefresh &&
            Object.values(latestState.providers).every(p => !p.loading && !p.quotaLoading),
            'refresh via existing stdio engine');
    },
    hideSidebar() {
        if (!document.getElementById('layout').classList.contains('noPanel')) {
            document.getElementById('sidebar').click();
        }
        if (!document.getElementById('layout').classList.contains('noPanel')) throw new Error('sidebar visible');
    },
    details() {
        return until(() => {
            const rows = [...document.querySelectorAll('#meters .quota')];
            return detail && document.querySelector('#rightHead .active[data-id="quota"]') &&
                document.querySelector('#meters').getClientRects().length &&
                !document.getElementById('layout').classList.contains('noPanel') &&
                rows.map(row => row.dataset.engine).join(',') === 'codex,gravity,cage' &&
                rows.every(row => row.querySelector('.quotaLine b')?.textContent === '77%');
        }, 'details should open the hidden sidebar with the three remaining values');
    },
    closed() { return until(() => seen === false && pressed(false), 'hide by native button'); }
};

