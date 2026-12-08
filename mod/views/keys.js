// Unified keyboard map & calm ? shortcuts dialog for herdr-deck (gitview-style).
import { View, div } from "gpui-kit";
import { h_flex, v_flex } from "gpui-base";
import { closeOverlay, openOverlay, props, run, setShared, shared, theme } from "herdr";
import { closeSubagentPreview, currentSidePane } from "../actions/preview-window.js";
import { MONO, RADIUS, SPACE, TYPE, deckTokens } from "./tokens.js";
import { HoverIconBtn } from "./ui.js";

const KEYS_OVERLAY_KEY = "herdr-deck.keysOverlay";

export function keyName(e) {
  if (!e) return "";
  if (e.key === "?" || e.key_char === "?") return "?";
  if (e.key === " " || e.key === "space") return "space";
  const k = String(e.key || "");
  if (e.modifiers?.shift && k.length === 1 && /^[a-z]$/i.test(k)) {
    return k.toUpperCase();
  }
  return k.toLowerCase();
}

export const SESSION_KEYS = [
  {
    caps: ["j", "k"],
    label: "move / preview",
    on: {
      j: (d, cx) => d.sessionView.move(1, cx),
      down: (d, cx) => d.sessionView.move(1, cx),
      k: (d, cx) => d.sessionView.move(-1, cx),
      up: (d, cx) => d.sessionView.move(-1, cx),
    },
  },
  {
    caps: ["g", "G"],
    label: "top / bottom",
    on: {
      g: (d, cx) => d.sessionView.jumpEdge(false, cx),
      home: (d, cx) => d.sessionView.jumpEdge(false, cx),
      G: (d, cx) => d.sessionView.jumpEdge(true, cx),
      end: (d, cx) => d.sessionView.jumpEdge(true, cx),
    },
  },
  {
    caps: ["tab"],
    label: "subagents / artifacts",
    on: { tab: (d, cx) => d.sessionView.switchSection(cx) },
  },
  {
    caps: ["space"],
    label: "toggle preview",
    on: { space: (d, cx) => d.sessionView.togglePreview(cx) },
  },
  {
    caps: ["enter"],
    label: "toggle / open file",
    on: { enter: (d, cx) => d.sessionView.activateSelected(cx) },
  },
  {
    caps: ["l", "h"],
    label: "focus split / terminal",
    on: {
      l: (d) => d.sessionView.focusSidePane(),
      right: (d) => d.sessionView.focusSidePane(),
      h: () => run("pane.go", { direction: "left" }),
      left: () => run("pane.go", { direction: "left" }),
    },
  },
  {
    caps: ["x"],
    label: "close subagent",
    on: { x: (d, cx) => d.sessionView.killSelected(cx, (msg) => d.setFlash(msg)) },
  },
  {
    caps: ["p"],
    label: "expand / collapse plan",
    on: { p: (d, cx) => d.sessionView.togglePlan(cx) },
  },
  {
    caps: ["w"],
    label: "workflows tab",
    when: (d) => (d.store.workflows ?? []).length > 0,
    on: {
      w: (d) => {
        if ((d.store.workflows ?? []).length > 0) d.tab = "workflows";
      },
      "2": (d) => {
        if ((d.store.workflows ?? []).length > 0) d.tab = "workflows";
      },
    },
  },
  {
    caps: ["escape"],
    label: "close preview / back",
    on: {
      escape: () => {
        if (closeKeysDialog()) {
          /* closed */
        } else if (currentSidePane()) {
          closeSubagentPreview();
        } else {
          run("pane.go", { direction: "left" });
        }
      },
    },
  },
  {
    caps: ["?"],
    label: "all shortcuts",
    on: { "?": (d) => toggleKeysDialog(d) },
  },
];

export const WORKFLOW_KEYS = [
  {
    caps: ["j", "k"],
    label: "select workflow",
    on: {
      j: (d, cx) => d.workflowsView.move(1, cx),
      down: (d, cx) => d.workflowsView.move(1, cx),
      k: (d, cx) => d.workflowsView.move(-1, cx),
      up: (d, cx) => d.workflowsView.move(-1, cx),
    },
  },
  {
    caps: ["enter"],
    label: "expand / collapse",
    on: {
      enter: (d, cx) => d.workflowsView.toggleSelected(cx),
      space: (d, cx) => d.workflowsView.toggleSelected(cx),
    },
  },
  {
    caps: ["s"],
    label: "stop workflow",
    on: { s: (d, cx) => d.workflowsView.stopSelected(cx, (msg) => d.setFlash(msg)) },
  },
  {
    caps: ["x"],
    label: "dismiss finished",
    on: { x: (d, cx) => d.workflowsView.dismissSelected(cx, (msg) => d.setFlash(msg)) },
  },
  {
    caps: ["1", "w"],
    label: "session tab",
    on: {
      "1": (d) => {
        d.tab = "session";
      },
      w: (d) => {
        d.tab = "session";
      },
    },
  },
  {
    caps: ["escape"],
    label: "close preview / back",
    on: {
      escape: () => {
        if (closeKeysDialog()) return;
        if (currentSidePane()) closeSubagentPreview();
        else run("pane.go", { direction: "left" });
      },
    },
  },
  {
    caps: ["?"],
    label: "all shortcuts",
    on: { "?": (d) => toggleKeysDialog(d) },
  },
];

export function handleDeckKey(deck, keyStr, cx) {
  const table = deck.activeTab() === "workflows" ? WORKFLOW_KEYS : SESSION_KEYS;
  for (const entry of table) {
    if (entry.on[keyStr]) {
      entry.on[keyStr](deck, cx);
      return true;
    }
  }
  if (keyStr === "1") {
    deck.tab = "session";
    return true;
  }
  return false;
}

export function closeKeysDialog() {
  const cur = shared(KEYS_OVERLAY_KEY);
  if (!cur?.overlay) return false;
  try {
    closeOverlay(cur.overlay);
  } catch {
    /* already closed */
  }
  setShared(KEYS_OVERLAY_KEY, null);
  return true;
}

export function toggleKeysDialog(deck) {
  if (closeKeysDialog()) return;
  const hasWf = (deck?.store?.workflows ?? []).length > 0;
  const groups = [
    {
      title: "Session",
      keys: SESSION_KEYS.filter((e) => !e.when || e.when(deck)).map((e) => ({ caps: e.caps, label: e.label })),
    },
  ];
  if (hasWf) {
    groups.push({
      title: "Workflows",
      keys: WORKFLOW_KEYS.map((e) => ({ caps: e.caps, label: e.label })),
    });
  }
  const rows = groups.reduce((n, g) => n + 1 + g.keys.length, 0);
  const id = openOverlay({
    mod: "herdr-deck",
    kind: "dialog",
    width: 420,
    height: Math.min(560, 74 + rows * 25 + groups.length * 14),
    props: { view: "keys", groups },
  });
  setShared(KEYS_OVERLAY_KEY, { overlay: id });
}

const CAP_SYMBOL = {
  enter: "⏎",
  escape: "esc",
  tab: "⇥",
  space: "␣",
  up: "↑",
  down: "↓",
  left: "←",
  right: "→",
};

function Keycap(tk, k) {
  const label = CAP_SYMBOL[k] ?? k;
  const isSym = label.length === 1 && CAP_SYMBOL[k] !== undefined;
  return div()
    .flex_none()
    .min_w(18)
    .h(18)
    .px(5)
    .flex()
    .items_center()
    .justify_center()
    .rounded(4)
    .bg(tk.stepActiveBg)
    .border_1()
    .border_color(tk.cardBorder)
    .when(!isSym, (el) => el.font_family(MONO))
    .text_size(isSym ? 11 : 10)
    .text_color(tk.textPrimary)
    .child(label);
}

export class KeysDialog extends View {
  init(_given, cx) {
    this.handle = cx.focus_handle();
    this.handle.focus();
  }

  render() {
    const t = theme();
    const tk = deckTokens(t);
    const p = props() ?? {};
    const groups = Array.isArray(p.groups) ? p.groups : [];

    return v_flex()
      .id("deck-keys-dialog")
      .size_full()
      .p(16)
      .gap(12)
      .bg(tk.panelBg)
      .track_focus(this.handle)
      .on_key_down((e, cx) => {
        if (e.key === "escape" || e.key === "?" || e.key_char === "?") {
          closeKeysDialog();
          cx.stop_propagation();
        }
      })
      .child(
        h_flex()
          .items_center()
          .child(div().text_size(TYPE.title).font_medium().text_color(tk.textPrimary).child("Deck Shortcuts"))
          .child(div().flex_1())
          .child(
            HoverIconBtn({
              id: "deck-keys-close",
              icon: "x",
              label: "Close (Esc)",
              onClick: () => closeKeysDialog(),
            }),
          ),
      )
      .child(
        v_flex()
          .flex_1()
          .min_h(0)
          .gap(12)
          .overflow_y_scrollbar()
          .mode("hover")
          .children(
            groups.map((g) =>
              v_flex()
                .gap(5)
                .child(div().text_size(TYPE.caption).font_medium().text_color(tk.textTertiary).child(g.title))
                .children(
                  g.keys.map((item) =>
                    h_flex()
                      .items_center()
                      .gap(8)
                      .py(2)
                      .child(div().flex_1().text_size(TYPE.small).text_color(tk.textSecondary).child(item.label))
                      .child(h_flex().gap(4).children(item.caps.map((k) => Keycap(tk, k)))),
                  ),
                ),
            ),
          ),
      );
  }
}
