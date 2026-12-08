// Herdr Deck: calm, keyboard-accessible right orchestrator panel with accent focus outline & focus-retaining split preview.
import { View, div } from "gpui-kit";
import { h_flex, v_flex } from "gpui-base";
import { checking, nextCommand, props, run, spaces, theme, window } from "herdr";
import {
  closeSubagentPreview,
  currentSidePane,
  isDeckPanelShown,
  openSubagentPreview,
  swipePreview,
} from "./actions/preview-window.js";
import { DeckStore } from "./state/store.js";
import { KeysDialog, handleDeckKey, keyName } from "./views/keys.js";
import { SessionView } from "./views/session-view.js";
import { WorkflowsView } from "./views/workflows-view.js";
import { RADIUS, TYPE, deckTokens } from "./views/tokens.js";
import { HoverIconBtn, Icon } from "./views/ui.js";

const FOCUS_TRANSFER_KEYS = new Set(["h", "left", "l", "right", "escape", "?"]);

export default class HerdrDeck extends View {
  init(given, cx) {
    const p = props() ?? given ?? {};
    if (p.view === "keys") {
      this.mode = "keys";
      this.keysDialog = new KeysDialog();
      this.keysDialog.init(given, cx);
      return;
    }

    this.mode = "deck";
    this.store = new DeckStore();
    this.store.init(cx);
    this.tab = "session"; // "session" | "workflows"
    this.handle = cx.focus_handle();
    this.viaApp = false;
    this._focusGen = 0;
    this.flashText = null;
    this.flashUntil = 0;
    this.sessionView = new SessionView(this.store, {
      onFlash: (msg) => this.setFlash(msg),
      onFocusDeck: () => this.handle.focus(),
      onKeepFocus: (cx, pendingSplit) => this.keepFocusAfterOpen(cx, pendingSplit),
    });
    this.workflowsView = new WorkflowsView(this.store);
    this._wasShown = false;
    this._lastSpace = null;

    if (checking()) return;

    cx.timer.every(350, (cx) => {
      if (!window()?.visible) return;
      const curSpace = spaces().find((s) => s.active)?.id ?? null;
      const spaceChanged = this._lastSpace !== null && curSpace !== this._lastSpace;
      this._lastSpace = curSpace;

      const shown = isDeckPanelShown();
      if (!spaceChanged && this._wasShown && !shown && currentSidePane()) {
        closeSubagentPreview();
      }
      this._wasShown = shown;

      if (this.tab === "workflows" && !(this.store.workflows ?? []).length) {
        this.tab = "session";
        cx.notify();
      }
      if (this.flashText && this.flashUntil > 0 && Date.now() >= this.flashUntil) {
        this.flashText = null;
        this.flashUntil = 0;
        cx.notify();
      }
    });

    cx.spawn(async (cx) => {
      for (;;) {
        const cmd = await nextCommand();
        if (cmd === "focus") {
          this.viaApp = true;
          this.handle.focus();
        } else if (cmd === "focus:panel") {
          run("layout.select", { stack: "panel-body", child: "deck" });
          run("layout.show", { id: "panel" });
          this.focusDeck(cx);
        } else if (cmd.startsWith("key:")) {
          const k = cmd.slice(4);
          if (FOCUS_TRANSFER_KEYS.has(k)) {
            ++this._focusGen;
          }
          handleDeckKey(this, k, cx);
        } else if (cmd === "tab:session") {
          this.tab = "session";
        } else if (cmd === "tab:workflows") {
          if ((this.store.workflows ?? []).length > 0) this.tab = "workflows";
        } else if (cmd === "plan:toggle") {
          this.sessionView.togglePlan(cx);
        } else if (cmd.startsWith("preview:open:")) {
          const tid = cmd.slice("preview:open:".length);
          const list = this.sessionView.getSubagentAddresses();
          const res = openSubagentPreview(tid, list.includes(tid) ? list : [tid], this.sessionView.getRootAddress());
          this.keepFocusAfterOpen(cx, res === "pending");
        } else if (cmd === "preview:close") {
          closeSubagentPreview();
        } else if (cmd === "preview:next") {
          swipePreview(1);
        } else if (cmd === "preview:prev") {
          swipePreview(-1);
        }
        cx.notify();
      }
    });
  }

  close() {
    this.store?.close();
  }

  showsFocus() {
    const has = this.handle.is_focused();
    if (!has) this.viaApp = false;
    return has && Boolean(this.viaApp);
  }

  focusDeck(cx) {
    if (this.showsFocus()) return;
    const gen = ++this._focusGen;
    this.viaApp = false;
    const sp = currentSidePane();
    if (sp?.pane) run("pane.focus", { pane: sp.pane });
    run("pane.go", { direction: "right" });
    cx.spawn(async (cx) => {
      for (let i = 0; i < 4; i++) {
        await cx.sleep(100);
        if (gen !== this._focusGen || this.showsFocus()) return;
        run("pane.go", { direction: "right" });
      }
    });
  }

  keepFocusAfterOpen(cx, pendingSplit = false) {
    const gen = ++this._focusGen;
    const startAt = Date.now();
    const maxWaitMs = pendingSplit ? 1400 : 500;
    if (pendingSplit) this.viaApp = false;
    cx.spawn(async (cx) => {
      let paneSeenAt = pendingSplit ? 0 : startAt;
      let stableTicks = 0;
      if (!pendingSplit && this.showsFocus()) {
        await cx.sleep(45);
      }
      while (Date.now() - startAt < maxWaitMs) {
        if (gen !== this._focusGen) return;
        const sp = currentSidePane();
        if (pendingSplit && !paneSeenAt) {
          if (sp?.pane) {
            paneSeenAt = Date.now();
          } else {
            await cx.sleep(50);
            continue;
          }
        }
        if (!this.showsFocus()) {
          stableTicks = 0;
          this.viaApp = false;
          if (sp?.pane) run("pane.focus", { pane: sp.pane });
          run("pane.go", { direction: "right" });
          cx.notify();
        } else {
          stableTicks++;
          const holdMs = pendingSplit ? 450 : 180;
          if (Date.now() - paneSeenAt >= holdMs && stableTicks >= 3) {
            return;
          }
        }
        await cx.sleep(60);
      }
    });
  }

  activeTab() {
    const hasWorkflows = (this.store?.workflows ?? []).length > 0;
    return hasWorkflows && this.tab === "workflows" ? "workflows" : "session";
  }

  setFlash(text) {
    this.flashText = text;
    this.flashUntil = Date.now() + 2400;
  }

  _tabItem(tk, id, label, active, dotColor, onClick) {
    return v_flex()
      .id(id)
      .h_full()
      .justify_center()
      .relative()
      .cursor_pointer()
      .on_mouse_down("left", (_e, cx) => cx.stop_propagation())
      .on_click(onClick)
      .child(
        h_flex()
          .gap(5)
          .items_center()
          .child(
            div()
              .text_size(TYPE.label)
              .when(active, (el) => el.font_medium().text_color(tk.textPrimary))
              .when(!active, (el) => el.text_color(tk.textTertiary).hover((s) => s.text_color(tk.textSecondary)))
              .child(label),
          )
          .when(Boolean(dotColor), (el) => el.child(div().size(5).rounded_full().bg(dotColor))),
      )
      .when(active, (el) =>
        el.child(div().absolute().bottom(0).left(0).right(0).h(1.5).bg(tk.textPrimary)),
      );
  }

  render(cx) {
    if (this.mode === "keys") {
      return this.keysDialog.render(cx);
    }

    const t = theme();
    const tk = deckTokens(t);
    const workflows = this.store.workflows ?? [];
    const hasWorkflows = workflows.length > 0;
    const hasRunningWf = workflows.some((w) => w.status === "running");
    const activeTab = this.activeTab();
    const sideOpen = Boolean(currentSidePane());
    const isFocused = this.showsFocus();

    const header = h_flex()
      .h(38)
      .px(12)
      .gap(14)
      .flex_none()
      .items_center()
      .bg(tk.panelBg)
      .border_b(1)
      .border_color(tk.panelBorder)
      .when(!hasWorkflows, (el) =>
        el
          .gap(7)
          .child(Icon("deck", 13).text_color(tk.textTertiary))
          .child(div().text_size(TYPE.label).font_medium().text_color(tk.textPrimary).child("Deck")),
      )
      .when(hasWorkflows, (el) =>
        el
          .child(
            this._tabItem(tk, "deck-tab-session", "Session", activeTab === "session", null, (_e, cx) => {
              this.tab = "session";
              cx.notify();
            }),
          )
          .child(
            this._tabItem(
              tk,
              "deck-tab-workflows",
              "Workflows",
              activeTab === "workflows",
              hasRunningWf ? tk.statusBlocked : null,
              (_e, cx) => {
                this.tab = "workflows";
                cx.notify();
              },
            ),
          ),
      )
      .child(div().flex_1())
      .when(Boolean(this.flashText), (el) =>
        el.child(div().text_size(TYPE.micro).text_color(tk.textTertiary).child(this.flashText)),
      )
      .when(sideOpen, (el) =>
        el.child(
          HoverIconBtn({
            id: "deck-close-preview",
            icon: "x",
            label: "Close split preview (Esc)",
            onClick: () => closeSubagentPreview(),
          }),
        ),
      );

    return v_flex()
      .id("herdr-deck-root")
      .size_full()
      .min_h(0)
      .rounded(RADIUS.card)
      .overflow_hidden()
      .bg(tk.panelBg)
      .border_1()
      .border_color(isFocused ? t.accent : tk.panelBorder)
      .track_focus(this.handle)
      .on_mouse_down("left", (_e, cx) => {
        this.focusDeck(cx);
        cx.notify();
      })
      .on_key_down((e, cx) => {
        const k = keyName(e);
        if (!k) return;
        if (FOCUS_TRANSFER_KEYS.has(k)) {
          ++this._focusGen;
        }
        if (handleDeckKey(this, k, cx)) {
          cx.stop_propagation();
          cx.notify();
        }
      })
      .child(header)
      .child(
        v_flex()
          .flex_1()
          .min_h(0)
          .when(activeTab === "session", (el) => el.child(this.sessionView.render(t, { deckFocused: isFocused })))
          .when(activeTab === "workflows", (el) => el.child(this.workflowsView.render(t, { deckFocused: isFocused }))),
      );
  }
}
