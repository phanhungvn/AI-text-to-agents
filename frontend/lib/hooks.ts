"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { formatCountdown } from "./format";

/** Ticking `Date.now()` for relative timestamps. */
export function useNow(intervalMs = 1000): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), intervalMs);
    return () => window.clearInterval(id);
  }, [intervalMs]);
  return now;
}

export interface Countdown {
  /** Seconds left, clamped at 0. */
  remaining: number;
  label: string;
  expired: boolean;
  /** Re-anchor the countdown after the server sends a fresh `remaining_seconds`. */
  reanchor: (remainingSeconds: number) => void;
}

/**
 * Live session countdown. `remaining_seconds` from the API is anchored to the
 * moment it was received and then decremented locally every second.
 */
export function useCountdown(remainingSeconds: number | undefined): Countdown {
  const [endsAt, setEndsAt] = useState<number | null>(null);
  const anchoredFor = useRef<number | undefined>(undefined);
  const now = useNow(1000);

  useEffect(() => {
    if (remainingSeconds === undefined) return;
    if (anchoredFor.current === remainingSeconds && endsAt !== null) return;
    anchoredFor.current = remainingSeconds;
    setEndsAt(Date.now() + Math.max(0, remainingSeconds) * 1000);
  }, [endsAt, remainingSeconds]);

  const reanchor = useCallback((value: number) => {
    anchoredFor.current = value;
    setEndsAt(Date.now() + Math.max(0, value) * 1000);
  }, []);

  if (endsAt === null) {
    const known = remainingSeconds !== undefined;
    const fallback = Math.max(0, remainingSeconds ?? 0);
    return {
      remaining: fallback,
      label: formatCountdown(fallback),
      expired: known && fallback <= 0,
      reanchor,
    };
  }

  const remaining = Math.max(0, Math.round((endsAt - now) / 1000));
  return { remaining, label: formatCountdown(remaining), expired: remaining <= 0, reanchor };
}

/** Media-query state, used for the responsive panel/Drawer switch. */
export function useMediaQuery(query: string): boolean {
  const [matches, setMatches] = useState(false);
  useEffect(() => {
    const media = window.matchMedia(query);
    setMatches(media.matches);
    const onChange = (event: MediaQueryListEvent) => setMatches(event.matches);
    media.addEventListener("change", onChange);
    return () => media.removeEventListener("change", onChange);
  }, [query]);
  return matches;
}
