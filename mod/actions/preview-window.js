// Native right split-pane subagent previewer (terminal.keep / terminal.show / terminal.park).
import { focused, layout, panes, run, setShared, shared } from "herdr";

export const SIDE_PANE_KEY = "herdr-deck.sidePane";

function findNodePath(node, id, trail = []) {
  if (!node || typeof node !== "object") return null;
  const next = [...trail, node];
  if (node.id === id) return next;
  if (Array.isArray(node.children)) {
    for (const child of node.children) {
      const found = findNodePath(child, id, next);
      if (found) return found;
    }
  }
  return null;
}

export function isDeckPanelShown() {
  const tree = layout();
  if (!tree) return false;
  const path = findNodePath(tree, "deck");
  if (!path) return false;
  for (let i = 0; i < path.length; i++) {
    const node = path[i];
    if (node.hidden) return false;
    if (node.type === "stack" && i + 1 < path.length) {
      if (node.active !== path[i + 1].id) return false;
    }
  }
  return true;
}

export function rawSidePane() {
  const s = shared(SIDE_PANE_KEY);
  if (!s || typeof s !== "object" || !s.owner) return null;
  const activeTab = focused()?.tab ?? s.tab;
  if (!activeTab || (s.tab && s.tab !== activeTab)) return null;
  return { ...s, tab: activeTab };
}

export function currentSidePane() {
  const s = rawSidePane();
  if (!s) return null;
  const ownerPane = panes().find((p) => p.tab === s.tab && p.terminal === s.owner);
  if (!ownerPane) return null;
  return { ...s, pane: ownerPane.pane };
}

export function openSubagentPreview(terminal, list = [], root = null) {
  if (!terminal) return null;
  const items = Array.isArray(list) && list.length > 0 ? list : [terminal];
  const tab = focused()?.tab;
  if (!tab) return null;

  const cur = currentSidePane();
  const resolvedRoot = root ?? cur?.root ?? rawSidePane()?.root ?? null;
  if (cur && cur.pane) {
    if (terminal === cur.owner) {
      run("terminal.show", { pane: cur.pane });
    } else {
      run("terminal.show", { terminal, pane: cur.pane });
    }
    setShared(SIDE_PANE_KEY, { ...cur, root: resolvedRoot, showing: terminal, list: items });
    return cur.pane;
  }

  const existing = panes().find((p) => p.terminal === terminal);
  if (existing) {
    if (existing.tab === tab) {
      setShared(SIDE_PANE_KEY, {
        tab,
        root: resolvedRoot,
        owner: terminal,
        showing: terminal,
        list: items,
      });
      return existing.pane;
    }
    run("terminal.park", { terminal });
    const mainPane = panes().find((p) => p.tab === tab);
    if (mainPane && focused()?.pane !== mainPane.pane) {
      run("pane.focus", { pane: mainPane.pane });
    }
    run("terminal.keep", { terminal, place: "right" });
    setShared(SIDE_PANE_KEY, { tab, root: resolvedRoot, owner: terminal, showing: terminal, list: items });
    return "pending";
  }

  const mainPane = panes().find((p) => p.tab === tab);
  if (mainPane && focused()?.pane !== mainPane.pane) {
    run("pane.focus", { pane: mainPane.pane });
  }
  run("terminal.keep", { terminal, place: "right" });
  setShared(SIDE_PANE_KEY, { tab, root: resolvedRoot, owner: terminal, showing: terminal, list: items });
  return "pending";
}

export function closeSubagentPreview() {
  const s = shared(SIDE_PANE_KEY);
  setShared(SIDE_PANE_KEY, null);
  if (!s?.owner) return;

  const sidePane = panes().find((p) => p.terminal === s.owner);
  if (sidePane) {
    if (s.showing && s.showing !== s.owner) {
      run("terminal.show", { pane: sidePane.pane });
    }
    run("terminal.park", { terminal: s.owner });
  }
}

export function swipePreview(delta) {
  const cur = currentSidePane();
  if (!cur) return null;
  const list = Array.isArray(cur.list) && cur.list.length > 0 ? cur.list : [cur.showing || cur.owner];
  if (list.length <= 1) return cur.showing || cur.owner;
  const curTid = cur.showing || cur.owner;
  const idx = Math.max(0, list.indexOf(curTid));
  const nextIdx = (idx + delta + list.length) % list.length;
  const nextTid = list[nextIdx];
  openSubagentPreview(nextTid, list, cur.root);
  return nextTid;
}

export function promoteToTab(terminal, cx = null) {
  if (!terminal) return;
  const s = shared(SIDE_PANE_KEY);
  if (s?.owner === terminal) {
    closeSubagentPreview();
    if (cx) {
      cx.spawn(async (cx) => {
        await cx.sleep(250);
        run("terminal.keep", { terminal, place: "tab" });
      });
    } else {
      run("terminal.keep", { terminal, place: "tab" });
    }
    return;
  }

  if (s?.owner) closeSubagentPreview();
  const keptPane = panes().find((p) => p.terminal === terminal);
  if (keptPane) {
    run("pane.focus", { pane: keptPane.pane });
  } else {
    run("terminal.keep", { terminal, place: "tab" });
  }
}
