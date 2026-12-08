// 3-layer design tokens (primitive scale -> semantic -> component) derived from Herdr theme().
export const SPACE = {
  xs: 4,
  sm: 6,
  md: 8,
  lg: 12,
  xl: 16,
};

export const RADIUS = {
  sm: 6,
  md: 8,
  lg: 9,
  card: 10,
};

export const TYPE = {
  micro: 10.5,
  caption: 11,
  label: 11.5,
  small: 12,
  body: 12.5,
  title: 13,
};

export const MONO = "JetBrains Mono";

export function deckTokens(t) {
  return {
    panelBg: t.background,
    panelBorder: t.border,
    cardBg: t.surface,
    cardBorder: t.border,
    cardHover: t.hover,
    cardSelected: t.selected,
    stepDoneBg: t.background,
    stepActiveBg: t.raised,
    trackBg: t.raised,
    trackFill: t.foreground,
    trackDone: t.done ?? t.accent,
    textPrimary: t.foreground,
    textSecondary: t.muted,
    textTertiary: t.dim,
    statusBlocked: t.working ?? t.muted,
  };
}
