"use client";

import {
  createContext,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";

import { getSite, type SiteSettings } from "@/lib/api";

/**
 * Defaults mirror the backend `app/site.py` DEFAULTS so consumers can read any
 * field without null-checking, even before the request resolves or if it fails.
 */
export const DEFAULT_SITE: SiteSettings = {
  site_title: "Agent Studio",
  site_tagline: "Trợ lý AI làm việc trong môi trường tách biệt",
  announcement_enabled: false,
  announcement_text: "",
  announcement_level: "info",
  announcement_dismiss_hours: 24,
  footer_text: "Mọi phiên làm việc tự xoá sau 24 giờ.",
  footer_links: [],
  support_email: "",
  theme_default: "system",
};

/* Module-level cache so client-side navigation does not refetch /api/site.
 * A cold load resets the module, so the provider revalidates on its next mount. */
let cachedSite: SiteSettings | null = null;
let inflight: Promise<SiteSettings | null> | null = null;

function normalise(value: SiteSettings): SiteSettings {
  return {
    ...DEFAULT_SITE,
    ...value,
    footer_links: Array.isArray(value.footer_links) ? value.footer_links : [],
  };
}

function loadSite(): Promise<SiteSettings | null> {
  if (cachedSite !== null) return Promise.resolve(cachedSite);
  if (!inflight) {
    inflight = getSite()
      .then((value) => {
        cachedSite = normalise(value);
        inflight = null;
        return cachedSite;
      })
      .catch(() => {
        // /api/site is best-effort: the site stays usable if it errors.
        inflight = null;
        return null;
      });
  }
  return inflight;
}

interface SiteContextValue {
  site: SiteSettings | null;
  loading: boolean;
}

const SiteContext = createContext<SiteContextValue>({ site: null, loading: true });

export function SiteProvider({ children }: { children: ReactNode }) {
  const [site, setSite] = useState<SiteSettings | null>(cachedSite);
  const [loading, setLoading] = useState(cachedSite === null);

  useEffect(() => {
    if (cachedSite !== null) {
      setSite(cachedSite);
      setLoading(false);
      return;
    }
    let cancelled = false;
    loadSite().then((value) => {
      if (cancelled) return;
      setSite(value);
      setLoading(false);
    });
    return () => {
      cancelled = true;
    };
  }, []);

  const value = useMemo<SiteContextValue>(() => ({ site, loading }), [site, loading]);

  return <SiteContext.Provider value={value}>{children}</SiteContext.Provider>;
}

export function useSite(): SiteContextValue {
  return useContext(SiteContext);
}
