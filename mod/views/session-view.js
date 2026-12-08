// Calm, keyboard-first Session view: unified arrow nav across Plan -> Subagents -> Artifacts, tight Plan fade, focus-retaining split preview.
import { div } from "gpui-kit";
import { h_flex, v_flex } from "gpui-base";
import { agents, focused, hc, home, panes, run, setShared, shared, spaces, terminals } from "herdr";
import { openArtifact } from "../actions/open-artifact.js";
import {
  closeSubagentPreview,
  currentSidePane,
  openSubagentPreview,
  rawSidePane,
} from "../actions/preview-window.js";
import { RADIUS, SPACE, TYPE, deckTokens } from "./tokens.js";
import {
  EmptyHint,
  HoverIconBtn,
  Icon,
  MONO,
  ProgramIcon,
  QuietDot,
  SectionLabel,
  artifactIconName,
  formatArtifactPath,
} from "./ui.js";

function effectivePhase(term, state) {
  if (state?.phase && state.phase !== "idle") return state.phase;
  const s = term?.status;
  return s === "error" ? "blocked" : s === "done" ? "idle" : s || "idle";
}

function isActivePhase(phase) {
  return phase === "working" || phase === "thinking" || phase === "planning" || phase === "running";
}

function collectSubagents(allTerms, rootAddr, sidePane = null) {
  const byParent = new Map();
  const byAddr = new Map();
  for (const t of allTerms) {
    byAddr.set(t.address, t);
    if (t.state !== "live" || !t.parent) continue;
    let arr = byParent.get(t.parent);
    if (!arr) byParent.set(t.parent, (arr = []));
    arr.push(t);
  }
  const out = [];
  const seen = new Set();
  const walk = (addr, depth) => {
    for (const k of byParent.get(addr) ?? []) {
      if (seen.has(k.address)) continue;
      seen.add(k.address);
      out.push({ terminal: k, depth });
      walk(k.address, depth + 1);
    }
  };
  walk(rootAddr, 0);

  if (sidePane?.root === rootAddr && Array.isArray(sidePane.list)) {
    for (const addr of sidePane.list) {
      if (!addr || addr === rootAddr || seen.has(addr)) continue;
      const term = byAddr.get(addr);
      if (term && term.state === "live") {
        seen.add(addr);
        out.push({ terminal: term, depth: 0 });
      }
    }
  }
  return out;
}

function buildNavItems(plan, subs, artifacts) {
  const items = [];
  if (plan.length > 0) items.push({ kind: "plan", id: "plan" });
  for (let i = 0; i < subs.length; i++) {
    const t = subs[i].terminal;
    items.push({ kind: "subagent", id: `sub:${t.address}`, addr: t.address, terminal: t, subIdx: i });
  }
  for (let i = 0; i < artifacts.length; i++) {
    items.push({ kind: "artifact", id: `art:${i}`, artifact: artifacts[i], artIdx: i });
  }
  return items;
}

const SPACE_ROOT_KEY = "herdr-deck.spaceRoot";
const SESSION_UI_KEY = "herdr-deck.sessionUi";

export class SessionView {
  constructor(store, { onFlash = null, onFocusDeck = null, onKeepFocus = null } = {}) {
    this.store = store;
    this.onFlash = onFlash;
    this.onFocusDeck = onFocusDeck;
    this.onKeepFocus = onKeepFocus;
    this.cursorIdx = 0;
    this.lastSubAddr = null;
    this.lastRoot = null;
    this.lastValidRoot = null;
    this.lastTab = null;
    this.rootBySpace = new Map(Object.entries(shared(SPACE_ROOT_KEY) || {}));
    this.uiByRoot = new Map(Object.entries(shared(SESSION_UI_KEY) || {}));
    this.planExpanded = false;
    this.hoveredSub = null;
  }

  _rememberSpaceRoot(spaceId, rootAddr) {
    if (!spaceId || !rootAddr) return;
    if (this.rootBySpace.get(spaceId) === rootAddr) return;
    this.rootBySpace.set(spaceId, rootAddr);
    setShared(SPACE_ROOT_KEY, Object.fromEntries(this.rootBySpace));
  }

  _saveUi(rootAddr = this.lastRoot) {
    if (!rootAddr) return;
    const prev = this.uiByRoot.get(rootAddr);
    const next = {
      planExpanded: Boolean(this.planExpanded),
      cursorIdx: this.cursorIdx,
      lastSubAddr: this.lastSubAddr,
    };
    if (
      prev &&
      prev.planExpanded === next.planExpanded &&
      prev.cursorIdx === next.cursorIdx &&
      prev.lastSubAddr === next.lastSubAddr
    ) {
      return;
    }
    this.uiByRoot.set(rootAddr, next);
    setShared(SESSION_UI_KEY, Object.fromEntries(this.uiByRoot));
  }

  _restoreUi(rootAddr) {
    const saved = rootAddr ? this.uiByRoot.get(rootAddr) : null;
    this.lastRoot = rootAddr;
    this.planExpanded = Boolean(saved?.planExpanded);
    this.cursorIdx = Number.isInteger(saved?.cursorIdx) && saved.cursorIdx >= 0 ? saved.cursorIdx : 0;
    this.lastSubAddr = saved?.lastSubAddr ?? null;
  }

  _resolveTarget(allTerms) {
    const f = focused();
    const tab = f?.tab ?? null;
    const spaceId = f?.space ?? spaces().find((s) => s.active)?.id ?? null;
    const sp = rawSidePane();
    const byAddr = new Map(allTerms.map((t) => [t.address, t]));

    const isLive = (addr) => Boolean(addr && byAddr.has(addr));
    const walkRoot = (addr) => {
      let cur = byAddr.get(addr);
      while (cur?.parent && byAddr.has(cur.parent)) {
        cur = byAddr.get(cur.parent);
      }
      return cur ? cur.address : addr;
    };
    const hasContent = (addr) => {
      if (!addr) return false;
      const st = this.store.states.get(addr);
      return (
        Boolean(st?.plan?.length) ||
        Boolean(st?.artifacts?.length) ||
        collectSubagents(allTerms, addr, sp).length > 0
      );
    };
    const pickSpaceAgent = () => {
      if (!spaceId) return null;
      const spaceAgents = agents().filter((a) => a.space === spaceId);
      const rich = spaceAgents.find((a) => hasContent(walkRoot(a.address)));
      if (rich) return walkRoot(rich.address);
      const rootAgent = spaceAgents.find((a) => !byAddr.get(a.address)?.parent);
      if (rootAgent) return rootAgent.address;
      return spaceAgents[0] ? walkRoot(spaceAgents[0].address) : null;
    };
    const spaceAgents = spaceId ? agents().filter((a) => a.space === spaceId) : [];
    const activeSpace = spaceId ? spaces().find((s) => s.id === spaceId) : spaces().find((s) => s.active);
    const spaceTabIds = new Set((activeSpace?.tabs || []).map((tb) => tb.id));
    const inSpace = (a) =>
      Boolean(a) &&
      (!spaceId ||
        spaceAgents.some((sa) => sa.address === a || walkRoot(sa.address) === walkRoot(a)) ||
        panes().some((p) => spaceTabIds.has(p.tab) && p.terminal && (p.terminal === a || walkRoot(p.terminal) === walkRoot(a))));

    if (
      sp?.root &&
      isLive(sp.root) &&
      inSpace(sp.root) &&
      (!f?.terminal ||
        f.terminal === sp.owner ||
        f.terminal === sp.showing ||
        (f?.pane && currentSidePane()?.pane === f.pane))
    ) {
      this._rememberSpaceRoot(spaceId, sp.root);
      this.lastValidRoot = sp.root;
      return sp.root;
    }

    const rawAddr = f?.terminal ?? (f?.agent && inSpace(f.agent) ? f.agent : null);
    const addr = rawAddr && inSpace(rawAddr) ? rawAddr : null;
    if (!addr) {
      const cached = spaceId ? this.rootBySpace.get(spaceId) : null;
      if (cached && inSpace(cached) && (isLive(cached) || hasContent(cached))) {
        this.lastValidRoot = cached;
        return cached;
      }
      const fromSpace = pickSpaceAgent();
      if (fromSpace) {
        this._rememberSpaceRoot(spaceId, fromSpace);
        this.lastValidRoot = fromSpace;
        return fromSpace;
      }
      return this.lastValidRoot && isLive(this.lastValidRoot) && inSpace(this.lastValidRoot)
        ? this.lastValidRoot
        : null;
    }

    const cur = byAddr.get(addr);
    let resolved = walkRoot(addr);

    if (!cur?.program?.agent && !hasContent(resolved)) {
      const tabAgent = tab
        ? panes().find((p) => p.tab === tab && p.terminal && p.program?.agent && p.terminal !== sp?.owner)
        : null;
      if (tabAgent?.terminal) {
        resolved = walkRoot(tabAgent.terminal);
      } else {
        const cached = spaceId ? this.rootBySpace.get(spaceId) : null;
        if (cached && inSpace(cached) && (isLive(cached) || hasContent(cached))) {
          resolved = cached;
        } else {
          const fromSpace = pickSpaceAgent();
          if (fromSpace) resolved = fromSpace;
        }
      }
    }

    if (spaceId && resolved && inSpace(resolved)) {
      this._rememberSpaceRoot(spaceId, resolved);
    }
    this.lastValidRoot = resolved;
    return resolved;
  }

  _snapshot() {
    const allTerms = terminals();
    const rootAddr = this._resolveTarget(allTerms);
    const sp = rawSidePane();
    const st = rootAddr ? this.store.states.get(rootAddr) : null;
    const plan = Array.isArray(st?.plan) ? st.plan : [];
    const subs = rootAddr ? collectSubagents(allTerms, rootAddr, sp) : [];
    const subAddrs = subs.map((s) => s.terminal.address);
    const artifacts = Array.isArray(st?.artifacts) ? st.artifacts : [];
    const items = buildNavItems(plan, subs, artifacts);
    if (items.length > 0 && this.cursorIdx >= items.length) {
      this.cursorIdx = items.length - 1;
    } else if (items.length === 0) {
      this.cursorIdx = 0;
    }
    const selected = items[this.cursorIdx] ?? null;
    return { allTerms, rootAddr, sp, st, plan, subs, subAddrs, artifacts, items, selected };
  }

  getRootAddress() {
    return this._resolveTarget(terminals());
  }

  getSubagentAddresses() {
    return this._snapshot().subAddrs;
  }

  togglePlan(cx) {
    const { rootAddr } = this._snapshot();
    this.planExpanded = !this.planExpanded;
    this._saveUi(rootAddr);
    cx?.notify();
  }

  _openSubagentKeepingFocus(addr, subAddrs, rootAddr, cx) {
    this.lastSubAddr = addr;
    this._saveUi(rootAddr);
    const res = openSubagentPreview(addr, subAddrs, rootAddr);
    this.onKeepFocus?.(cx, res === "pending");
  }

  move(delta, cx) {
    const { items, subAddrs, rootAddr } = this._snapshot();
    if (!items.length) return null;
    this.cursorIdx = (this.cursorIdx + delta + items.length) % items.length;
    const item = items[this.cursorIdx];
    this._saveUi(rootAddr);
    if (item?.kind === "subagent") {
      this._openSubagentKeepingFocus(item.addr, subAddrs, rootAddr, cx);
      cx?.notify();
      return item.addr;
    }
    cx?.notify();
    return null;
  }

  moveSelection(delta, cx) {
    return this.move(delta, cx);
  }

  jumpEdge(last, cx) {
    const { items, subAddrs, rootAddr } = this._snapshot();
    if (!items.length) return;
    this.cursorIdx = last ? items.length - 1 : 0;
    const item = items[this.cursorIdx];
    this._saveUi(rootAddr);
    if (item?.kind === "subagent") {
      this._openSubagentKeepingFocus(item.addr, subAddrs, rootAddr, cx);
    }
    cx?.notify();
  }

  switchSection(cx) {
    const { items, subAddrs, rootAddr } = this._snapshot();
    if (!items.length) return;
    const curKind = items[this.cursorIdx]?.kind;
    const order = ["plan", "subagent", "artifact"];
    const startAt = (order.indexOf(curKind) + 1) % order.length;
    for (let i = 0; i < order.length; i++) {
      const targetKind = order[(startAt + i) % order.length];
      const idx = items.findIndex((it) => it.kind === targetKind);
      if (idx >= 0) {
        this.cursorIdx = idx;
        this._saveUi(rootAddr);
        if (targetKind === "subagent") {
          this._openSubagentKeepingFocus(items[idx].addr, subAddrs, rootAddr, cx);
        }
        break;
      }
    }
    cx?.notify();
  }

  togglePreview(cx) {
    const { items, subAddrs, rootAddr } = this._snapshot();
    const item = items[this.cursorIdx];
    if (!item) return;
    if (item.kind === "plan") {
      this.togglePlan(cx);
      return;
    }
    if (item.kind === "artifact") {
      openArtifact(item.artifact, cx);
      return;
    }
    const sp = currentSidePane();
    const shown = sp ? sp.showing || sp.owner : null;
    if (sp && shown === item.addr) {
      closeSubagentPreview();
      this.onKeepFocus?.(cx, false);
    } else {
      this._openSubagentKeepingFocus(item.addr, subAddrs, rootAddr, cx);
    }
    cx?.notify();
  }

  activateSelected(cx) {
    const { items, rootAddr } = this._snapshot();
    const item = items[this.cursorIdx];
    if (!item) return;
    this._saveUi(rootAddr);
    if (item.kind === "plan") {
      this.togglePlan(cx);
    } else if (item.kind === "artifact") {
      openArtifact(item.artifact, cx);
    } else if (item.kind === "subagent") {
      this.togglePreview(cx);
    }
  }

  focusSidePane() {
    const sp = currentSidePane();
    if (sp?.pane) {
      run("pane.focus", { pane: sp.pane });
      return true;
    }
    return false;
  }

  _targetSubagent(explicitTid = null) {
    const { subs, selected } = this._snapshot();
    if (!subs.length) return null;
    const tid = explicitTid || (selected?.kind === "subagent" ? selected.addr : this.lastSubAddr) || subs[0].terminal.address;
    const entry = subs.find((s) => s.terminal.address === tid) ?? subs[0];
    const sst = this.store.states.get(entry.terminal.address);
    const title = sst?.title || entry.terminal.name || entry.terminal.program?.name || entry.terminal.address;
    return { tid: entry.terminal.address, title };
  }

  killSelected(cx, onFlash = null, explicitTid = null) {
    const { rootAddr } = this._snapshot();
    const target = this._targetSubagent(explicitTid);
    if (!target) return false;
    const tid = target.tid;
    const sp = currentSidePane() ?? rawSidePane();
    const shown = sp ? sp.showing || sp.owner : null;
    if (shown === tid || sp?.owner === tid) {
      closeSubagentPreview();
      this.onKeepFocus?.(cx, false);
    }
    if (this.lastSubAddr === tid) this.lastSubAddr = null;
    this._saveUi(rootAddr);
    cx.spawn(async () => {
      await hc(["kill", tid]);
      await hc(["rm", tid]);
    });
    (onFlash ?? this.onFlash)?.(`Closed ${tid}`);
    return true;
  }

  _renderPlanStep(tk, step) {
    const stp = step.status;
    const isDone = stp === "done" || stp === "completed" || stp === "skipped";
    const isCur = stp === "in_progress";
    const isFail = stp === "failed";

    if (isCur) {
      return h_flex()
        .px(SPACE.md)
        .py(3.5)
        .gap(7)
        .rounded(RADIUS.sm)
        .bg(tk.stepActiveBg)
        .border_1()
        .border_color(tk.cardBorder)
        .shadow_sm()
        .items_center()
        .child(Icon("spinner", 11).text_color(tk.textPrimary).spin(900))
        .child(div().flex_1().min_w(0).truncate().text_size(TYPE.small).font_medium().text_color(tk.textPrimary).child(step.title));
    }

    if (isFail) {
      return h_flex()
        .px(SPACE.md)
        .py(2.5)
        .gap(7)
        .rounded(RADIUS.sm)
        .bg(tk.stepActiveBg)
        .items_center()
        .child(div().size(5.5).flex_none().rounded_full().bg(tk.statusBlocked))
        .child(div().flex_1().min_w(0).truncate().text_size(TYPE.small).text_color(tk.textPrimary).child(step.title));
    }

    if (isDone) {
      return h_flex()
        .px(SPACE.md)
        .py(2.5)
        .gap(7)
        .rounded(RADIUS.sm)
        .items_center()
        .child(Icon("check", 10).text_color(tk.textTertiary))
        .child(
          div()
            .flex_1()
            .min_w(0)
            .truncate()
            .text_size(TYPE.small)
            .text_color(tk.textSecondary)
            .child(step.title),
        );
    }

    return h_flex()
      .px(SPACE.md)
      .py(2.5)
      .gap(7)
      .items_center()
      .child(
        h_flex()
          .w(10)
          .flex_none()
          .justify_center()
          .child(div().size(4.5).rounded_full().bg(tk.cardBorder)),
      )
      .child(div().flex_1().min_w(0).truncate().text_size(TYPE.small).text_color(tk.textSecondary).child(step.title));
  }

  _renderPlanCard(t, tk, plan, isKbSelected) {
    const doneCount = plan.filter((s) => s.status === "done" || s.status === "completed" || s.status === "skipped").length;
    const cardBg = tk.cardBg;
    const fadeHex = String(cardBg || "#18181b").slice(0, 7);

    let visibleSteps = plan;
    let activeIdx = 0;
    let fadeTop = false;
    let fadeBottom = false;

    if (!this.planExpanded && plan.length > 1) {
      activeIdx = plan.findIndex((s) => s.status === "in_progress");
      if (activeIdx < 0) activeIdx = plan.findIndex((s) => s.status === "pending");
      if (activeIdx < 0) activeIdx = plan.length - 1;

      const start = Math.max(0, Math.min(activeIdx - 1, Math.max(0, plan.length - 3)));
      const end = Math.min(plan.length, start + 3);
      visibleSteps = plan.slice(start, end);
      fadeTop = start > 0 || activeIdx > 0;
      fadeBottom = end < plan.length || (plan.length > 2 && activeIdx < plan.length - 1);
    }

    return v_flex()
      .id("deck-plan-card")
      .rounded(RADIUS.lg)
      .bg(cardBg)
      .border_1()
      .border_color(isKbSelected ? t.accent + "99" : tk.cardBorder)
      .shadow_2xs()
      .p(9)
      .gap(6)
      .cursor_pointer()
      .on_click((_e, cx) => {
        this.cursorIdx = 0;
        this.togglePlan(cx);
        this.onKeepFocus?.(cx, false);
      })
      .child(
        h_flex()
          .gap(SPACE.sm)
          .items_center()
          .child(Icon(this.planExpanded ? "chevron-down" : "chevron-right", 11).text_color(tk.textTertiary))
          .child(div().text_size(TYPE.small).font_medium().text_color(tk.textPrimary).child("Plan"))
          .child(div().flex_1())
          .child(
            div()
              .font_family(MONO)
              .text_size(TYPE.micro)
              .text_color(tk.textTertiary)
              .child(`${doneCount}/${plan.length}`),
          ),
      )
      .when(!this.planExpanded && plan.length === 1, (el) =>
        el.child(this._renderPlanStep(tk, plan[0])),
      )
      .when(!this.planExpanded && plan.length > 1, (el) =>
        el.child(
          v_flex()
            .relative()
            .overflow_hidden()
            .gap(1)
            .children(visibleSteps.map((step) => this._renderPlanStep(tk, step)))
            .when(fadeTop, (box) =>
              box.child(
                v_flex()
                  .absolute()
                  .top(0)
                  .left(0)
                  .right(0)
                  .child(div().h(4).w_full().bg(fadeHex + "f2"))
                  .child(div().h(4).w_full().bg(fadeHex + "b4"))
                  .child(div().h(4).w_full().bg(fadeHex + "52")),
              ),
            )
            .when(fadeBottom, (box) =>
              box.child(
                v_flex()
                  .absolute()
                  .bottom(0)
                  .left(0)
                  .right(0)
                  .child(div().h(4).w_full().bg(fadeHex + "52"))
                  .child(div().h(4).w_full().bg(fadeHex + "b4"))
                  .child(div().h(4).w_full().bg(fadeHex + "f2")),
              ),
            ),
        ),
      )
      .when(this.planExpanded, (el) =>
        el.child(
          v_flex()
            .gap(1)
            .children(plan.map((step) => this._renderPlanStep(tk, step))),
        ),
      );
  }

  render(t, { deckFocused = false } = {}) {
    const tk = deckTokens(t);
    const { rootAddr, sp, plan, subs, subAddrs, artifacts, items, selected } = this._snapshot();
    if (!rootAddr) {
      return EmptyHint(t, "No active agent", "Focus a terminal or agent to inspect it.");
    }
    if (this.lastRoot !== rootAddr) {
      this._restoreUi(rootAddr);
    }

    if (!plan.length && !subs.length && !artifacts.length) {
      return EmptyHint(t, "Nothing active", "Subagents, plans, and attached files appear here.");
    }

    const sidePane = currentSidePane() ?? sp;
    const shownAddr = sidePane ? sidePane.showing || sidePane.owner : null;
    const homeDir = home();
    const planOffset = plan.length > 0 ? 1 : 0;
    const artOffset = planOffset + subs.length;

    const blocks = [];

    if (plan.length > 0) {
      const planSelected = deckFocused && selected?.kind === "plan";
      blocks.push(this._renderPlanCard(t, tk, plan, planSelected));
    }

    if (subs.length > 0) {
      blocks.push(
        v_flex()
          .gap(SPACE.sm)
          .child(SectionLabel(t, "Subagents"))
          .children(
            subs.map((s, idx) => {
              const k = s.terminal;
              const sst = this.store.states.get(k.address);
              const phase = effectivePhase(k, sst);
              const title = sst?.title || k.name || k.program?.name || k.address;
              const rawAction =
                sst?.action && sst.action !== "Ready" && sst.action !== title
                  ? sst.action
                  : sst?.summary && sst.summary !== title
                    ? sst.summary
                    : null;
              const isShown = shownAddr === k.address;
              const navIdx = planOffset + idx;
              const isKbSelected = deckFocused && this.cursorIdx === navIdx;
              const hovered = this.hoveredSub === k.address;
              const pic = ProgramIcon(k.program, 13, t);

              return h_flex()
                .id(`sess-sub-${k.address}`)
                .ml(s.depth * 10)
                .px(10)
                .py(8)
                .gap(9)
                .rounded(RADIUS.lg)
                .items_center()
                .cursor_pointer()
                .bg(isKbSelected || isShown ? tk.cardSelected : tk.cardBg)
                .border_1()
                .border_color(isKbSelected ? t.accent + "99" : isShown ? t.input : tk.cardBorder)
                .shadow_2xs()
                .hover((stHover) => stHover.bg(isKbSelected || isShown ? tk.cardSelected : tk.cardHover))
                .on_hover((h, cx) => {
                  const next = h ? k.address : this.hoveredSub === k.address ? null : this.hoveredSub;
                  if (next !== this.hoveredSub) {
                    this.hoveredSub = next;
                    cx.notify();
                  }
                })
                .on_click((_e, cx) => {
                  this.cursorIdx = navIdx;
                  this._openSubagentKeepingFocus(k.address, subAddrs, rootAddr, cx);
                  cx.notify();
                })
                .child(
                  h_flex()
                    .size(24)
                    .flex_none()
                    .rounded(RADIUS.sm)
                    .bg(isShown ? tk.stepActiveBg : tk.stepDoneBg)
                    .items_center()
                    .justify_center()
                    .child(pic ?? Icon("terminal", 12).text_color(tk.textTertiary)),
                )
                .child(
                  v_flex()
                    .flex_1()
                    .min_w(0)
                    .gap(1.5)
                    .child(
                      div()
                        .truncate()
                        .text_size(TYPE.body)
                        .font_medium()
                        .text_color(tk.textPrimary)
                        .child(title),
                    )
                    .when(Boolean(rawAction), (el) =>
                      el.child(div().truncate().text_size(TYPE.micro).text_color(tk.textTertiary).child(rawAction)),
                    ),
                )
                .when(!hovered, (el) => el.child(QuietDot(t, phase)))
                .when(hovered, (el) =>
                  el.child(
                    HoverIconBtn({
                      id: `sess-sub-kill-${k.address}`,
                      icon: "x",
                      label: "Close subagent (x)",
                      warn: true,
                      onClick: (cx) => this.killSelected(cx, null, k.address),
                    }),
                  ),
                );
            }),
          ),
      );
    }

    if (artifacts.length > 0) {
      blocks.push(
        v_flex()
          .gap(2)
          .child(SectionLabel(t, "Artifacts"))
          .children(
            artifacts.map((art, idx) => {
              const navIdx = artOffset + idx;
              const isKbArt = deckFocused && this.cursorIdx === navIdx;
              return h_flex()
                .id(`sess-art-${idx}`)
                .px(9)
                .py(SPACE.sm)
                .gap(9)
                .rounded(7)
                .items_center()
                .cursor_pointer()
                .border_1()
                .border_color(isKbArt ? t.accent + "99" : tk.panelBg)
                .when(isKbArt, (el) => el.bg(tk.cardSelected))
                .hover((stHover) => stHover.bg(isKbArt ? tk.cardSelected : tk.cardHover))
                .on_click((_e, cx) => {
                  this.cursorIdx = navIdx;
                  this._saveUi(rootAddr);
                  openArtifact(art, cx);
                })
                .child(
                  h_flex()
                    .size(22)
                    .flex_none()
                    .rounded(RADIUS.sm)
                    .bg(tk.cardBg)
                    .items_center()
                    .justify_center()
                    .child(Icon(artifactIconName(art.kind), 12).text_color(tk.textTertiary)),
                )
                .child(
                  v_flex()
                    .flex_1()
                    .min_w(0)
                    .gap(1)
                    .child(div().truncate().text_size(TYPE.small).font_medium().text_color(tk.textPrimary).child(art.label || art.path))
                    .child(
                      div()
                        .truncate()
                        .text_size(TYPE.micro)
                        .text_color(tk.textTertiary)
                        .child(formatArtifactPath(art.path, homeDir)),
                    ),
                );
            }),
          ),
      );
    }

    return v_flex()
      .id("deck-session-scroll")
      .flex_1()
      .min_h(0)
      .p(10)
      .gap(14)
      .overflow_y_scrollbar()
      .mode("hover")
      .children(blocks);
  }
}
