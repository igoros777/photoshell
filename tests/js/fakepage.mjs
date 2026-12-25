// A page in miniature for node: elements made on demand by id, document events, and the
// window bits the modules touch. Enough to drive a module's init function and check its wiring.

export function fakeElement(id) {
  let text = "";
  const el = {
    id, style: {}, hidden: false, innerHTML: "", value: "", disabled: false, dataset: {}, className: "", children: [],
    // (setting the text replaces the children, as in a page)
    get textContent() { return text; },
    set textContent(v) { text = String(v); this.children = []; },
    appendChild(child) {
      if (child && child.isFragment) this.children.push(...child.children.splice(0));
      else this.children.push(child);
      return child;
    },
    querySelectorAll() { return []; },
    removeChild(child) { this.children = this.children.filter((c) => c !== child); return child; },
    attrs: {}, listeners: {}, clientWidth: 800, clientHeight: 600, naturalWidth: 0, naturalHeight: 0,
    classList: { toggle() {}, add() {}, remove() {}, contains: () => false },
    setAttribute(k, v) { this.attrs[k] = String(v); },
    getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; },
    removeAttribute(k) { delete this.attrs[k]; },
    addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); },
    dispatch(type, extra = {}) { (this.listeners[type] || []).forEach((fn) => fn({ type, target: el, ...extra })); },
    click() { this.dispatch("click"); },
    focus() {}, scrollIntoView() {}, closest() { return null; }, querySelector() { return null; },
    tagName: "DIV",
  };
  return el;
}

export function fakePage() {
  const els = {};
  const listeners = {};
  const doc = {
    getElementById: (id) => (els[id] = els[id] || fakeElement(id)),
    addEventListener: (type, fn) => { (listeners[type] = listeners[type] || []).push(fn); },
    dispatchEvent: (ev) => { (listeners[ev.type] || []).forEach((fn) => fn(ev)); return true; },
    querySelector: () => null,
    querySelectorAll: () => [],
    createElement: (tag) => Object.assign(fakeElement(null), { tagName: String(tag).toUpperCase() }),
    createDocumentFragment: () => Object.assign(fakeElement(null), { isFragment: true }),
    body: { classList: { contains: () => false, add() {}, remove() {} } },
  };
  const storage = new Map();
  const win = {
    localStorage: { getItem: (k) => (storage.has(k) ? storage.get(k) : null), setItem: (k, v) => storage.set(k, String(v)) },
    confirm: () => true,
    Image: class { set src(v) { this._src = v; } },
    devicePixelRatio: 1,
  };
  const key = (k, extra = {}) => doc.dispatchEvent({ type: "keydown", key: k, target: els.body || fakeElement("body"),
                                                     ctrlKey: false, metaKey: false, altKey: false, shiftKey: false,
                                                     preventDefault() {}, ...extra });
  return { doc, win, els, key };
}

// Lets pending promises and zero-delay timers run.
export async function settle(rounds = 6) {
  for (let i = 0; i < rounds; i++) await new Promise((resolve) => setTimeout(resolve, 0));
}
