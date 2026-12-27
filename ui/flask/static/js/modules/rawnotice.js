// Protect RAW originals (2.6): the one-time notice after the upgrade of an existing installation
// (settings.raw_protect_notice), offering to turn protection on.

export const RAW_NOTICE = "PhotoShell 2.6 can keep camera files byte for byte as shot: with Protect RAW originals on, "
  + "a RAW's edits go to its XMP sidecar (or stay in PhotoShell), a DNG is left alone, and nothing PhotoShell does "
  + "changes the camera file. You can turn it on or off in Settings \u203a RAW edits.";

export function initRawNotice({ legacy, doc = document }) {
  const $ = (id) => doc.getElementById(id);
  const box = $("ps-raw-notice");
  const text = $("ps-raw-notice-text");

  async function post(patch) {
    try {
      const res = await fetch("/api/user_settings", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(patch) });
      if (!res.ok) throw new Error();
      box.hidden = true;
      if (patch.raw_protect) legacy.showToast("Protect RAW originals is on", "success");
      doc.dispatchEvent(new CustomEvent("ps:raw-settings"));
    } catch (e) {
      legacy.showToast("Couldn't save the setting", "danger");
    }
  }

  $("ps-raw-notice-on").addEventListener("click", () => post({ raw_protect: true, raw_protect_notice: false }));
  $("ps-raw-notice-later").addEventListener("click", () => post({ raw_protect_notice: false }));
  (async () => {
    try {
      const settings = await (await fetch("/api/user_settings")).json();
      text.textContent = RAW_NOTICE;
      box.hidden = !settings.raw_protect_notice;
    } catch (e) {
      box.hidden = true;
    }
  })();
  return {};
}
