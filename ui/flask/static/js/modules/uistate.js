// The workspace store's keys: what the page starts with, and which of them
// are remembered between visits. (Its own module so tests can read it.)

export const STORE_DEFAULTS = {
  folder: "",
  recent: [],
  library: "",
  view: "thumbs",
  scope: "folder",
  query: "",
  thisLevelOnly: false,
  drawerOpen: false,
  drawerTab: "runs",
  drawerHeight: 280,
  inspectorOpen: true,
  // a shoot's reference originals (originals/ beside processed/) are left out
  // unless this is on; never remembered, and off again in every folder opened
  showOriginals: false,
};

export const PERSISTED = Object.keys(STORE_DEFAULTS).filter((k) => k !== "showOriginals");
