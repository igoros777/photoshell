// Settings: the library folder (the one folder that holds every shoot) and
// its catalog (build, update, prune, remove: app.js's catalog code, which
// works on the #search-dir field). The folder browser it opens is a
// Bootstrap modal, so this dialog is shown non-modally over a backdrop of
// its own (a top-layer modal dialog would cover the folder browser).

export function initSettings({ store, legacy, doc = document }) {
  const $ = (id) => doc.getElementById(id);
  const dialog = $("ps-settings");
  const field = $("search-dir");
  const openButton = $("ps-settings-button");
  const backdrop = doc.createElement("div");
  backdrop.className = "ps-dialog-backdrop";
  backdrop.hidden = true;
  doc.body.appendChild(backdrop);
  let onClose = null;

  function open(callback) {
    onClose = callback || null;
    field.value = store.get().library || "";
    legacy.checkCatalogStatus();
    backdrop.hidden = false;
    dialog.show();
    field.focus();
  }

  function close() {
    if (!dialog.open) return;
    const value = field.value.trim();
    if (!field.classList.contains("is-invalid")) store.set({ library: value });
    dialog.close();
    backdrop.hidden = true;
    openButton.focus();
    const cb = onClose;
    onClose = null;
    if (cb) cb();
  }

  openButton.addEventListener("click", () => open());
  $("ps-settings-close").addEventListener("click", close);
  $("ps-settings-done").addEventListener("click", close);
  backdrop.addEventListener("click", close);
  dialog.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !doc.querySelector(".modal.show")) {
      e.preventDefault();
      e.stopPropagation();
      close();
    }
  });

  return { open, close };
}
