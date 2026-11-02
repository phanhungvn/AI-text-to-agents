"use client";

import { useEffect, useState } from "react";
import Link from "next/link";

import { IconClose } from "@/components/Icons";
import { DEFAULT_SITE, useSite } from "@/lib/site";
import type { SiteLink } from "@/lib/api";
import { cn } from "@/lib/utils";

const DISMISS_KEY = "studio.announcement.dismissed";
const HOUR_MS = 3600_000;

interface DismissRecord {
  text: string;
  until: number;
}

/* Reading localStorage can throw in private mode or on malformed JSON. */
function readDismissal(): DismissRecord | null {
  try {
    const raw = window.localStorage.getItem(DISMISS_KEY);
    if (!raw) return null;
    const parsed: unknown = JSON.parse(raw);
    if (
      parsed &&
      typeof parsed === "object" &&
      typeof (parsed as DismissRecord).text === "string" &&
      typeof (parsed as DismissRecord).until === "number"
    ) {
      return parsed as DismissRecord;
    }
    return null;
  } catch {
    return null;
  }
}

const levelStyles: Record<string, string> = {
  info: "border-info/30 bg-info/10 text-info",
  warning: "border-warning/30 bg-warning/10 text-warning",
  success: "border-success/30 bg-success/10 text-success",
};

export function AnnouncementBanner() {
  const { site } = useSite();
  const [dismissed, setDismissed] = useState(false);

  const text = (site?.announcement_text ?? "").trim();
  const enabled = Boolean(site?.announcement_enabled && text);
  const level = site?.announcement_level ?? DEFAULT_SITE.announcement_level;
  const hours = Math.max(1, site?.announcement_dismiss_hours ?? DEFAULT_SITE.announcement_dismiss_hours);

  // Runs client-side only, so the initial render never mismatches the server.
  // A banner dismissed under the *same* text stays hidden until `until`.
  // A new text re-shows it immediately, because the stored record no longer matches.
  useEffect(() => {
    if (!enabled || !text) {
      setDismissed(false);
      return;
    }
    const record = readDismissal();
    setDismissed(record !== null && record.text === text && record.until > Date.now());
  }, [enabled, text]);

  if (!enabled || dismissed) return null;

  const onClose = () => {
    try {
      const record: DismissRecord = { text, until: Date.now() + hours * HOUR_MS };
      window.localStorage.setItem(DISMISS_KEY, JSON.stringify(record));
    } catch {
      /* storage unavailable — still hide for this session */
    }
    setDismissed(true);
  };

  return (
    <div
      role="region"
      aria-label="Thông báo hệ thống"
      className={cn("w-full border-b", levelStyles[level] ?? levelStyles.info)}
    >
      <div className="mx-auto flex w-full max-w-6xl items-start gap-3 px-4 py-1.5">
        <span className="mt-0.5 shrink-0 text-[0.7rem] font-semibold uppercase tracking-[0.12em]">
          Thông báo
        </span>
        <p className="min-w-0 flex-1 break-words text-[0.82rem] leading-snug">{text}</p>
        <button
          type="button"
          onClick={onClose}
          aria-label="Đóng thông báo"
          className="mt-0.5 shrink-0 rounded-lg p-1 opacity-70 transition hover:bg-black/5 hover:opacity-100"
        >
          <IconClose size={15} />
        </button>
      </div>
    </div>
  );
}

const linkClass =
  "rounded-md px-1.5 py-0.5 text-muted transition-colors hover:bg-elevated hover:text-ink";

/**
 * The server restricts hrefs to https/mailto/relative, but never build a link
 * from an unvalidated string here either. Anything else renders nothing.
 */
function FooterLink({ link }: { link: SiteLink }) {
  const label = (link.label ?? "").trim();
  const href = (link.href ?? "").trim();
  if (!label || !href) return null;

  if (href.startsWith("https://")) {
    return (
      <a href={href} target="_blank" rel="noopener noreferrer" className={linkClass}>
        {label}
      </a>
    );
  }
  if (href.startsWith("mailto:")) {
    return (
      <a href={href} className={linkClass}>
        {label}
      </a>
    );
  }
  if (href.startsWith("/") && !href.startsWith("//") && !href.startsWith("/\\")) {
    return (
      <Link href={href} className={linkClass}>
        {label}
      </Link>
    );
  }
  return null;
}

export function SiteFooter() {
  const { site } = useSite();
  const settings = site ?? DEFAULT_SITE;

  const text = (settings.footer_text ?? "").trim();
  const links = Array.isArray(settings.footer_links) ? settings.footer_links : [];
  const support = (settings.support_email ?? "").trim();

  if (!text && links.length === 0 && !support) return null;

  return (
    <footer id="site-footer" className="border-t border-line bg-panel/60">
      <div className="mx-auto flex w-full max-w-6xl flex-col gap-2 px-4 py-4 text-xs text-muted sm:flex-row sm:items-center sm:justify-between">
        {text ? <p className="min-w-0 break-words">{text}</p> : null}
        <nav aria-label="Liên kết chân trang" className="flex flex-wrap items-center gap-x-1 gap-y-1">
          {links.map((link, index) => (
            <FooterLink key={`${link.href}-${index}`} link={link} />
          ))}
          {support ? (
            <a href={`mailto:${support}`} className={linkClass}>
              {support}
            </a>
          ) : null}
        </nav>
      </div>
    </footer>
  );
}
