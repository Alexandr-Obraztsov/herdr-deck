// Calm, minimal theme-aware UI primitives for herdr-deck (zero red lines, 3-layer tokens).
import { div, svg, image } from "gpui-kit";
import { h_flex, v_flex } from "gpui-base";
import { theme } from "herdr";
import { MONO, TYPE, deckTokens } from "./tokens.js";

export { MONO, TYPE as TEXT, deckTokens };

export const Icon = (name, size = 13) =>
  svg(`mods/herdr-deck/icons/${name}.svg`).size(size).flex_none();

export function ProgramIcon(program, size = 14, t) {
  if (!program?.icon) return null;
  return program.tint
    ? svg(program.icon).size(size).flex_none().text_color(t.muted)
    : image(program.icon).size(size).flex_none();
}

export function QuietDot(t, phase) {
  const tk = deckTokens(t);
  const st = phase || "idle";
  const active = st === "working" || st === "thinking" || st === "planning" || st === "running";
  const slot = h_flex().w(14).h(14).flex_none().items_center().justify_center();

  if (active) {
    return slot.child(Icon("spinner", 11).text_color(tk.textSecondary).spin(900));
  }
  if (st === "blocked" || st === "error" || st === "failed") {
    return slot.child(div().size(5.5).rounded_full().bg(tk.statusBlocked).opacity(0.9));
  }
  if (st === "done") {
    return slot.child(div().size(5.5).rounded_full().bg(tk.trackDone).opacity(0.6));
  }
  return slot.child(div().size(5).rounded_full().border(1).border_color(tk.cardBorder));
}

export function HoverIconBtn({ id, icon, label, onClick, warn = false }) {
  const t = theme();
  const tk = deckTokens(t);
  return div()
    .id(id)
    .size(20)
    .flex_none()
    .flex()
    .items_center()
    .justify_center()
    .rounded(5)
    .text_color(tk.textTertiary)
    .cursor_pointer()
    .tooltip(label)
    .hover((s) => s.bg(tk.stepActiveBg).text_color(warn ? tk.statusBlocked : tk.textPrimary))
    .on_mouse_down("left", (_e, cx) => cx.stop_propagation())
    .on_click((_e, cx) => {
      cx.stop_propagation();
      onClick(cx);
    })
    .child(Icon(icon, 12));
}

export function SectionLabel(t, text, rightEl = null) {
  const tk = deckTokens(t);
  return h_flex()
    .px(4)
    .pb(3)
    .gap(6)
    .items_center()
    .child(div().text_size(TYPE.caption).font_medium().text_color(tk.textTertiary).child(text))
    .child(div().flex_1())
    .when(Boolean(rightEl), (el) => el.child(rightEl));
}

export function ThinProgress(t, done, total) {
  const tk = deckTokens(t);
  const pct = total > 0 ? Math.min(100, Math.round((done / total) * 100)) : 0;
  const isDone = pct === 100;
  return h_flex()
    .w_full()
    .h(2.5)
    .rounded(2)
    .bg(tk.trackBg)
    .overflow_hidden()
    .when(pct > 0, (el) =>
      el.child(
        div()
          .h_full()
          .w(`${pct}%`)
          .rounded(2)
          .bg(isDone ? tk.trackDone : tk.trackFill)
          .when(!isDone, (bar) => bar.opacity(0.65)),
      ),
    );
}

export function artifactIconName(kind) {
  if (kind === "pr") return "git-pull-request";
  if (kind === "image") return "image";
  if (kind === "doc") return "doc";
  if (kind === "url" || kind === "preview") return "link";
  return "file";
}

export function formatArtifactPath(rawPath, homeDir = "") {
  const s = String(rawPath || "").trim();
  if (!s) return "";
  if (/^https?:\/\//i.test(s)) {
    return s.replace(/^https?:\/\//i, "");
  }
  if (homeDir && s.startsWith(homeDir + "/")) {
    return "~/" + s.slice(homeDir.length + 1);
  }
  return s;
}

export function EmptyHint(t, title, subtitle = null) {
  const tk = deckTokens(t);
  return v_flex()
    .flex_1()
    .w_full()
    .p(20)
    .gap(4)
    .items_center()
    .justify_center()
    .child(div().text_size(TYPE.body).font_medium().text_color(tk.textSecondary).child(title))
    .when(Boolean(subtitle), (el) =>
      el.child(div().text_size(TYPE.caption).text_color(tk.textTertiary).child(subtitle)),
    );
}
