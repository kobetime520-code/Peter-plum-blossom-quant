// 在 Node 裡以極簡 DOM 替身執行 index.html 的主程式，輸出各區塊產生的 HTML（供 test_index_page.py 比對；不連網）
// 用法：node index_page_probe.js <index.html> <戰報.json> [mobile] [viewMode] [backtest.json]
const fs = require('fs');
const [, , page, report, width, view, backtest] = process.argv;
const html = fs.readFileSync(page, 'utf8');
const script = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(m => m[1]).find(t => t.includes('plum_blossom_data.json'));
const files = { 'plum_blossom_data.json': report, 'backtest_report.json': backtest };
const byId = {}, errors = [], docEvents = {};
class El {
    constructor(tag = 'div') { Object.assign(this, { tag, own: '', text: '', children: [], sub: {}, attrs: {}, dataset: {}, style: { setProperty() {}, removeProperty() {} }, on: {}, className: '' });
        this.classList = { add() {}, remove() {}, toggle() {}, contains: () => false }; }
    get innerHTML() { return this.own; } set innerHTML(v) { this.own = String(v); this.children = []; this.sub = {}; }
    get textContent() { return this.text; } set textContent(v) { this.text = String(v); }
    get innerText() { return this.text; } set innerText(v) { this.text = String(v); }
    setAttribute(k, v) { this.attrs[k] = String(v); } getAttribute(k) { return this.attrs[k] ?? null; } hasAttribute(k) { return k in this.attrs; } removeAttribute(k) { delete this.attrs[k]; }
    addEventListener(k, f) { (this.on[k] ||= []).push(f); }
    appendChild(c) { this.children.push(c); return c; }
    querySelector(q) {
        if (q[0] === '.' && !this.own.includes(q.slice(1))) return null;
        return this.sub[q] ||= new El();
    }
    querySelectorAll() { return []; }
    getBoundingClientRect() { return { top: 0, left: 0, width: 0, height: 0 }; }
    dump() { return this.own + this.text + Object.values(this.sub).map(x => x.dump()).join('') + this.children.map(x => `<${x.tag} ${JSON.stringify(x.attrs)} class="${x.className}">${x.dump()}</${x.tag}>`).join(''); }
}
const readings = byId['kpi-bar'] = new El(); readings.own = 'kf-readings';
const store = view && view !== '-' ? { viewMode: view } : {};
global.document = { documentElement: new El(), body: new El(), createElement: t => new El(t), getElementById: i => byId[i] ||= new El(),
    querySelector: () => null, querySelectorAll: q => q === '.pool27' ? byId['main-container'].children.filter(c => /pool27/.test(c.className)) : [], addEventListener: (k, f) => (docEvents[k] ||= []).push(f) };
global.window = global; global.addEventListener = () => {};
global.localStorage = { getItem: k => store[k] ?? null, setItem: (k, v) => { store[k] = v; } };
global.matchMedia = q => ({ matches: /reduced-motion/.test(q) || (width === 'mobile' && /max-width/.test(q)), addEventListener() {} });
global.getComputedStyle = () => ({ color: '', getPropertyValue: () => '' });
global.MutationObserver = class { observe() {} disconnect() {} };
global.Chart = class { destroy() {} };
global.Event = class {};
global.fetch = async u => { const f = files[u.split('?')[0]]; if (!f) throw new Error('no file'); return { ok: true, json: async () => JSON.parse(fs.readFileSync(f, 'utf8')) }; };
console.warn = (...a) => errors.push(a.map(x => x && x.stack || String(x)).join(' ')); console.error = console.warn;
const api = new Function(script + '\n;return { nav: () => initPoolNav(fullData.pools), search: q => { for (const f of document.getElementById("global-search").on.input) f({ target: { value: q } }); } };')();
setTimeout(() => {
    api.nav();
    const out = { pools: {}, order: [], open: [] };
    for (const c of byId['main-container'].children) {
        const k = c.attrs['data-pool-name'];
        if (!k) { out.order.push(c.text); continue; }
        out.order.push(k); if ('open' in c.attrs) out.open.push(k);
        const cards = c.children[0] || c.sub['.pool-grid-container'];
        out.pools[k] = { head: c.own, body: cards ? cards.dump() : '' };
    }
    const nav = byId['pool-quick-nav'];
    out.nav = nav.children.map(c => c.own);
    out.filters = {};
    for (const b of nav.children.filter(c => /nav-f/.test(c.className))) {
        if (b.disabled) continue;
        b.on.click[0]();
        out.filters[b.own] = byId['main-container'].children.map(c => (c.sub['.pool-grid-container'] || new El()).dump()).join('');
        b.on.click[0]();
    }
    out.sorts = store;
    for (const id of ['voyage', 'kpi-bar', 'pool-health-wrap', 'lh-scheme', 'backtest-body', 'kpi-buy', 'kpi-tiger', 'kpi-ocean', 'dash-industry-title']) out[id] = byId[id] ? byId[id].dump() : '';
    out.kpiShown = byId['kpi-bar'].style.display;
    api.search('2'); out.search = byId['search-grid'].own;
    out.main = byId['main-container'].dump();
    out.errors = errors;
    process.stdout.write(JSON.stringify(out));
}, 60);
