// Protect RAW originals (2.6): a run that would change a refused camera file stops before it starts
// (409 {refused}); app.js emits "ps:raw-refused" with {refused, error, retry(extra)} and this dialog asks:
// Allow sidecars for this shoot / Allow edits inside DNGs / Leave these out and run / Cancel.

export function initRawRefusal({ legacy, doc = document }) {
  const $ = (id) => doc.getElementById(id);
  const dialog = $("ps-raw-refusal");
  const list = $("ps-raw-refusal-list");
  const btnSidecars = $("ps-raw-refusal-sidecars");
  const btnDng = $("ps-raw-refusal-dng");
  const btnLeave = $("ps-raw-refusal-leave");
  const btnCancel = $("ps-raw-refusal-cancel");
  let current = null;

  function close() {
    current = null;
    if (dialog.open && dialog.close) dialog.close();
    dialog.open = false;
  }

  function render(refused) {
    list.textContent = "";
    for (const item of refused) {
      const row = doc.createElement("li");
      const name = doc.createElement("strong");
      name.textContent = item.file.split("/").pop();
      name.title = item.file;
      const why = doc.createElement("span");
      why.className = "ps-raw-refusal-reason";
      why.textContent = " " + item.reason;
      row.appendChild(name);
      row.appendChild(why);
      list.appendChild(row);
    }
    btnSidecars.hidden = !refused.some((item) => item.switch === "sidecars");
    btnDng.hidden = !refused.some((item) => item.switch === "dng_inside");
    btnLeave.textContent = refused.length === 1 ? "Leave it out and run" : "Leave these out and run";
  }

  async function allow(switchName) {
    const { refused, retry } = current;
    const shoots = [...new Set(refused.filter((r) => r.switch === switchName).map((r) => r.shoot))];
    close();
    try {
      for (const shoot of shoots) {
        const res = await fetch("/api/raw/shoots", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ path: shoot, [switchName]: true }) });
        if (!res.ok) throw new Error();
      }
    } catch (e) {
      legacy.showToast("Couldn't change the shoot's setting", "danger");
      return;
    }
    doc.dispatchEvent(new CustomEvent("ps:raw-settings"));
    retry({});
  }

  btnSidecars.addEventListener("click", () => current && allow("sidecars"));
  btnDng.addEventListener("click", () => current && allow("dng_inside"));
  btnLeave.addEventListener("click", () => {
    if (!current) return;
    const { refused, retry } = current;
    close();
    retry({ exclude_refused: refused.map((r) => r.file) });
  });
  btnCancel.addEventListener("click", close);
  dialog.addEventListener("cancel", () => { current = null; });

  doc.addEventListener("ps:raw-refused", (e) => {
    const { refused = [], retry } = e.detail || {};
    if (!refused.length || typeof retry !== "function") return;
    current = { refused, retry };
    render(refused);
    if (dialog.showModal) dialog.showModal();
    dialog.open = true;
  });
  return {};
}
