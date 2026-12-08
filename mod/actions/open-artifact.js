// One-click artifact opener: URLs -> browser, diffs -> Changes panel, local files -> better-files viewer tab.
import { notify, panes, run, setShared, shared, spaces } from "herdr";

const VIEWERS_KEY = "better-files.viewers";

function baseName(p) {
  return String(p || "").replace(/\/+$/, "").split("/").pop() || String(p || "");
}

function openFileInViewer(filePath) {
  const activeSpace = spaces().find((s) => s.active);
  if (!activeSpace) {
    notify({ title: "No active space", body: filePath, level: "warning", timeout: 2500 });
    return;
  }

  const allPanes = panes();
  const entries = shared(VIEWERS_KEY) ?? {};
  const liveEntries = Object.entries(entries).filter(
    ([, entry]) =>
      entry &&
      entry.space === activeSpace.id &&
      entry.tab &&
      allPanes.some((p) => p.tab === entry.tab && p.mod === "better-files"),
  );

  // 1. Already open in a tab? Select it
  const existing = liveEntries.find(([, entry]) => entry.file?.path === filePath);
  if (existing?.[1]?.tab) {
    run("tab.select", { id: existing[1].tab });
    return;
  }

  const fileObj = {
    path: filePath,
    name: baseName(filePath),
    root: activeSpace.folder || filePath.slice(0, filePath.lastIndexOf("/")) || "/",
  };

  // 2. Reuse shared preview viewer tab in this space if available
  const preview = liveEntries.find(([, entry]) => entry.preview);
  if (preview) {
    const [id, entry] = preview;
    setShared(VIEWERS_KEY, { ...entries, [id]: { ...entry, file: fileObj } });
    run("tab.rename", { id: entry.tab, name: fileObj.name });
    run("tab.select", { id: entry.tab });
    return;
  }

  // 3. Otherwise open a new better-files viewer tab
  const id = `v${Date.now().toString(36)}${Math.random().toString(36).slice(2, 8)}`;
  setShared(VIEWERS_KEY, {
    ...entries,
    [id]: { space: activeSpace.id, file: fileObj, preview: true, tab: null, at: Date.now() },
  });
  run("tab.new", {
    space: activeSpace.id,
    name: fileObj.name,
    mod: "better-files",
    props: { mode: "viewer", viewer: id, space: activeSpace.id, file: fileObj },
  });
}

export function openArtifact(art, cx) {
  if (!art?.path) return;
  const target = String(art.path).trim();
  if (/^https?:\/\//i.test(target)) {
    cx.open_url(target);
    return;
  }
  if (art.kind === "diff") {
    run("layout.select", { stack: "panel-body", child: "changes" });
    run("layout.show", { id: "panel" });
    return;
  }
  openFileInViewer(target);
}
