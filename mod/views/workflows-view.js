// Calm, keyboard-first Workflows view: 3-layer tokens, soft dimming on done phases, zero red lines, hover-reveal actions.
import { div } from "gpui-kit";
import { h_flex, v_flex } from "gpui-base";
import { exec, readTextFile, terminals, writeTextFile } from "herdr";
import { openArtifact } from "../actions/open-artifact.js";
import { currentSidePane, openSubagentPreview, promoteToTab } from "../actions/preview-window.js";
import { RADIUS, SPACE, TYPE, deckTokens } from "./tokens.js";
import {
  EmptyHint,
  HoverIconBtn,
  Icon,
  MONO,
  QuietDot,
  ThinProgress,
  artifactIconName,
} from "./ui.js";

export class WorkflowsView {
  constructor(store) {
    this.store = store;
    this.selectedIdx = 0;
    this.expanded = new Set();
    this.collapsedByUser = new Set();
    this.expandedLogs = new Set();
    this.hoveredWf = null;
    this.hoveredAgent = null;
  }

  _isRunning(wfId) {
    return (this.store.workflows ?? []).some((w) => w.id === wfId && w.status === "running");
  }

  _toggle(wfId, cx) {
    const isOpen = this.expanded.has(wfId) || (!this.collapsedByUser.has(wfId) && this._isRunning(wfId));
    if (isOpen) {
      this.expanded.delete(wfId);
      this.collapsedByUser.add(wfId);
      cx.notify();
      return;
    }
    this.collapsedByUser.delete(wfId);
    this.expanded.add(wfId);
    cx.spawn(async (cx) => {
      await this.store.loadWorkflowDetail(wfId, cx);
    });
    cx.notify();
  }

  move(delta, cx) {
    const wfs = this.store.workflows ?? [];
    if (!wfs.length) return;
    this.selectedIdx = (this.selectedIdx + delta + wfs.length) % wfs.length;
    cx?.notify();
  }

  toggleSelected(cx) {
    const wfs = this.store.workflows ?? [];
    if (!wfs.length) return;
    const wf = wfs[Math.min(this.selectedIdx, wfs.length - 1)];
    if (wf?.id) this._toggle(wf.id, cx);
  }

  stopSelected(cx, onFlash = null) {
    const wfs = this.store.workflows ?? [];
    if (!wfs.length) return;
    const wf = wfs[Math.min(this.selectedIdx, wfs.length - 1)];
    if (!wf?.id || wf.status !== "running") return;
    cx.spawn(async () => {
      await exec("hc-deck", ["workflow", "stop", wf.id]);
    });
    onFlash?.(`Stopped ${wf.name || wf.id}`);
  }

  dismissSelected(cx, onFlash = null) {
    const wfs = this.store.workflows ?? [];
    if (!wfs.length) return;
    const wf = wfs[Math.min(this.selectedIdx, wfs.length - 1)];
    if (!wf?.id || wf.status === "running") return;
    this._dismiss(wf.id, cx);
    onFlash?.(`Dismissed ${wf.name || wf.id}`);
  }

  _dismiss(wfId, cx) {
    const idxPath = `${this.store.workflowsDir()}/index.json`;
    cx.spawn(async (cx) => {
      try {
        const raw = await readTextFile(idxPath);
        if (!raw) return;
        const parsed = JSON.parse(raw);
        if (!Array.isArray(parsed)) return;
        const next = parsed.filter((w) => w?.id !== wfId);
        await writeTextFile(idxPath, JSON.stringify(next, null, 2), raw);
        await this.store.refreshWorkflowIndex(cx);
      } catch {
        /* ignore */
      }
    });
  }

  _renderPhaseNode(t, tk, wfId, phase, idx, totalPhases, liveSet, shownAddr) {
    const pAgents = phase.agents ?? [];
    const doneAgents = pAgents.filter((a) => a.status === "done").length;
    const isRunning = phase.status === "running";
    const isDone = phase.status === "done";
    const isFailed = phase.status === "failed" || phase.status === "error";
    const isPending = !isRunning && !isDone && !isFailed;
    const isLast = idx === totalPhases - 1;
    const liveTids = pAgents.filter((a) => liveSet.has(a.tid)).map((a) => a.tid);

    return h_flex()
      .id(`wf-phase-${wfId}-${idx}`)
      .items_stretch()
      .gap(SPACE.md)
      .child(
        v_flex()
          .w(14)
          .flex_none()
          .items_center()
          .child(div().pt(2).child(QuietDot(t, phase.status)))
          .when(!isLast, (col) =>
            col.child(
              div()
                .w(1.5)
                .flex_1()
                .mt(3)
                .mb(2)
                .rounded(1)
                .bg(tk.cardBorder),
            ),
          ),
      )
      .child(
        v_flex()
          .flex_1()
          .min_w(0)
          .pb(isLast ? 2 : 10)
          .gap(5)
          .when(isDone, (el) => el.opacity(0.42))
          .when(isPending, (el) => el.opacity(0.58))
          .child(
            h_flex()
              .gap(SPACE.sm)
              .items_center()
              .child(
                div()
                  .flex_1()
                  .min_w(0)
                  .truncate()
                  .text_size(TYPE.small)
                  .font_medium()
                  .text_color(isRunning ? tk.textPrimary : tk.textSecondary)
                  .child(phase.name),
              )
              .when(pAgents.length > 0, (el) =>
                el.child(
                  div()
                    .font_family(MONO)
                    .text_size(TYPE.micro)
                    .text_color(tk.textTertiary)
                    .child(`${doneAgents}/${pAgents.length}`),
                ),
              ),
          )
          .when(pAgents.length > 1, (el) => el.child(ThinProgress(t, doneAgents, pAgents.length)))
          .when(pAgents.length > 0, (el) =>
            el.child(
              v_flex()
                .gap(3)
                .children(
                  pAgents.map((a, aidx) => {
                    const isLive = liveSet.has(a.tid);
                    const isShown = isLive && shownAddr === a.tid;
                    const ast = this.store.states.get(a.tid);
                    const label = ast?.title || a.name || a.role || a.tid;
                    const step = ast?.action && ast.action !== "Ready" && ast.action !== label ? ast.action : a.summary;
                    const agKey = `${wfId}:${idx}:${aidx}`;
                    const hovered = this.hoveredAgent === agKey;

                    return h_flex()
                      .id(`wf-ag-${wfId}-${idx}-${aidx}`)
                      .px(7)
                      .py(5)
                      .gap(7)
                      .rounded(RADIUS.sm)
                      .bg(isShown ? tk.cardSelected : tk.stepActiveBg)
                      .items_center()
                      .when(isLive, (row) =>
                        row
                          .cursor_pointer()
                          .hover((s) => s.bg(isShown ? tk.cardSelected : tk.cardHover))
                          .on_hover((h, cx) => {
                            const next = h ? agKey : this.hoveredAgent === agKey ? null : this.hoveredAgent;
                            if (next !== this.hoveredAgent) {
                              this.hoveredAgent = next;
                              cx.notify();
                            }
                          })
                          .on_click(() => openSubagentPreview(a.tid, liveTids)),
                      )
                      .child(QuietDot(t, a.status))
                      .child(
                        v_flex()
                          .flex_1()
                          .min_w(0)
                          .gap(1)
                          .child(
                            div()
                              .truncate()
                              .text_size(TYPE.small)
                              .font_medium()
                              .text_color(isLive ? tk.textPrimary : tk.textSecondary)
                              .child(label),
                          )
                          .when(Boolean(step), (el2) =>
                            el2.child(div().truncate().text_size(TYPE.micro).text_color(tk.textTertiary).child(step)),
                          ),
                      )
                      .when(isLive && hovered, (row) =>
                        row.child(
                          HoverIconBtn({
                            id: `wf-ag-tab-${wfId}-${idx}-${aidx}`,
                            icon: "tab",
                            label: "Open in dedicated tab",
                            onClick: (cx) => promoteToTab(a.tid, cx),
                          }),
                        ),
                      );
                  }),
                ),
            ),
          ),
      );
  }

  _renderWorkflow(t, tk, summary, idx, liveSet, shownAddr, deckFocused) {
    const id = summary.id;
    const detail = this.store.workflowDetails.get(id);
    const open = this.expanded.has(id) || (summary.status === "running" && !this.collapsedByUser.has(id));
    const logsOpen = this.expandedLogs.has(id);
    const status = detail?.status ?? summary.status;
    const phases = detail?.phases ?? [];
    const logs = detail?.logs ?? [];
    const artifacts = detail?.artifacts ?? [];
    const hovered = this.hoveredWf === id;
    const isKbSelected = deckFocused && idx === this.selectedIdx;

    return v_flex()
      .id(`wf-card-${id}`)
      .p(11)
      .gap(SPACE.md)
      .rounded(RADIUS.lg)
      .bg(tk.cardBg)
      .border_1()
      .border_color(isKbSelected ? t.accent + "99" : tk.cardBorder)
      .shadow_2xs()
      .child(
        h_flex()
          .id(`wf-head-${id}`)
          .gap(7)
          .items_center()
          .cursor_pointer()
          .on_hover((h, cx) => {
            const next = h ? id : this.hoveredWf === id ? null : this.hoveredWf;
            if (next !== this.hoveredWf) {
              this.hoveredWf = next;
              cx.notify();
            }
          })
          .on_click((_e, cx) => {
            this.selectedIdx = idx;
            this._toggle(id, cx);
          })
          .child(Icon(open ? "chevron-down" : "chevron-right", 11).text_color(tk.textTertiary))
          .child(QuietDot(t, status))
          .child(
            div()
              .flex_1()
              .min_w(0)
              .truncate()
              .text_size(TYPE.body)
              .font_medium()
              .text_color(tk.textPrimary)
              .child(summary.name || id),
          )
          .when(status === "running" && hovered, (el) =>
            el.child(
              HoverIconBtn({
                id: `wf-stop-${id}`,
                icon: "stop",
                label: "Stop workflow (s)",
                warn: true,
                onClick: (cx) => {
                  cx.spawn(async () => {
                    await exec("hc-deck", ["workflow", "stop", id]);
                  });
                },
              }),
            ),
          )
          .when(status !== "running" && hovered, (el) =>
            el.child(
              HoverIconBtn({
                id: `wf-dismiss-${id}`,
                icon: "x",
                label: "Dismiss workflow (x)",
                onClick: (cx) => this._dismiss(id, cx),
              }),
            ),
          ),
      )
      .when(!open && Boolean(summary.current_phase), (el) =>
        el.child(div().pl(18).text_size(TYPE.caption).text_color(tk.textTertiary).child(summary.current_phase)),
      )
      .when(open, (el) =>
        el.child(
          v_flex()
            .gap(SPACE.md)
            .child(
              v_flex()
                .gap(0)
                .children(
                  phases.map((p, pIdx) =>
                    this._renderPhaseNode(t, tk, id, p, pIdx, phases.length, liveSet, shownAddr),
                  ),
                ),
            )
            .when(artifacts.length > 0, (el2) =>
              el2.child(
                v_flex()
                  .gap(2)
                  .children(
                    artifacts.map((art, aidx) =>
                      h_flex()
                        .id(`wf-art-${id}-${aidx}`)
                        .px(7)
                        .py(5)
                        .gap(7)
                        .rounded(RADIUS.sm)
                        .items_center()
                        .cursor_pointer()
                        .hover((s) => s.bg(tk.cardHover))
                        .on_click((_e, cx) => openArtifact(art, cx))
                        .child(Icon(artifactIconName(art.kind), 12).text_color(tk.textTertiary))
                        .child(div().flex_1().min_w(0).truncate().text_size(TYPE.small).text_color(tk.textPrimary).child(art.label || art.path)),
                    ),
                  ),
              ),
            )
            .when(logs.length > 0, (el2) =>
              el2.child(
                v_flex()
                  .gap(SPACE.xs)
                  .child(
                    h_flex()
                      .id(`wf-logs-btn-${id}`)
                      .gap(5)
                      .items_center()
                      .cursor_pointer()
                      .text_size(TYPE.micro)
                      .text_color(tk.textTertiary)
                      .on_click((_e, cx) => {
                        if (logsOpen) this.expandedLogs.delete(id);
                        else this.expandedLogs.add(id);
                        cx.notify();
                      })
                      .child(Icon(logsOpen ? "chevron-down" : "chevron-right", 10))
                      .child(`Logs (${logs.length})`),
                  )
                  .when(logsOpen, (el3) =>
                    el3.child(
                      v_flex()
                        .p(7)
                        .gap(2)
                        .rounded(RADIUS.sm)
                        .bg(tk.stepDoneBg)
                        .children(
                          logs
                            .slice(-15)
                            .map((l) => div().font_family(MONO).text_size(TYPE.micro).text_color(tk.textSecondary).child(l.text || "")),
                        ),
                    ),
                  ),
              ),
            )
            .when(Boolean(detail?.error), (el2) =>
              el2.child(
                div()
                  .w_full()
                  .min_w(0)
                  .p(7)
                  .rounded(RADIUS.sm)
                  .bg(tk.stepActiveBg)
                  .text_size(TYPE.caption)
                  .text_color(tk.statusBlocked)
                  .child(detail.error),
              ),
            ),
        ),
      );
  }

  render(t, { deckFocused = false } = {}) {
    const tk = deckTokens(t);
    const workflows = this.store.workflows ?? [];
    if (workflows.length === 0) {
      return EmptyHint(t, "No workflows", "Run hc-deck workflow run to track pipelines.");
    }

    if (this.selectedIdx >= workflows.length) this.selectedIdx = Math.max(0, workflows.length - 1);
    const liveSet = new Set(terminals().filter((x) => x.state === "live").map((x) => x.address));
    const sidePane = currentSidePane();
    const shownAddr = sidePane ? sidePane.showing || sidePane.owner : null;

    return v_flex()
      .id("deck-workflows-scroll")
      .flex_1()
      .min_h(0)
      .p(10)
      .gap(SPACE.md)
      .overflow_y_scrollbar()
      .mode("hover")
      .children(workflows.map((w, idx) => this._renderWorkflow(t, tk, w, idx, liveSet, shownAddr, deckFocused)));
  }
}
