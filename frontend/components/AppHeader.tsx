"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";

import { IconLogout, IconSettings, IconShield, IconSpark } from "@/components/Icons";
import { ThemeToggle } from "@/components/ThemeToggle";
import { Badge } from "@/components/ui/Badge";
import { useAuth } from "@/lib/auth";
import { DEFAULT_SITE, useSite } from "@/lib/site";
import { cn } from "@/lib/utils";

export function AppHeader({ active }: { active: "chat" | "settings" | "admin" }) {
  const { user, isAdmin, signOut } = useAuth();
  const { site } = useSite();
  const router = useRouter();

  const title = (site?.site_title ?? "").trim() || DEFAULT_SITE.site_title;
  const tagline = (site?.site_tagline ?? "").trim();

  const linkClass = (key: string) =>
    cn(
      "inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-sm transition-colors",
      active === key ? "bg-accent-soft text-accent-ink" : "text-muted hover:bg-elevated hover:text-ink",
    );

  return (
    <header className="sticky top-0 z-30 border-b border-line bg-panel/85 backdrop-blur">
      <div className="mx-auto flex w-full max-w-6xl items-center gap-2 px-4 py-2.5">
        <Link href="/chat" className="flex min-w-0 items-center gap-2" aria-label={title}>
          <span className="grid h-8 w-8 shrink-0 place-items-center rounded-xl bg-accent text-white">
            <IconSpark size={16} />
          </span>
          <span className="flex min-w-0 items-baseline gap-2">
            <span className="truncate text-sm font-semibold">{title}</span>
            {tagline ? (
              <span className="hidden min-w-0 truncate text-xs text-muted lg:inline">{tagline}</span>
            ) : null}
          </span>
        </Link>

        <nav aria-label="Điều hướng chính" className="ml-2 flex items-center gap-1">
          <Link href="/chat" className={linkClass("chat")}>
            Trò chuyện
          </Link>
          <Link href="/settings" className={linkClass("settings")} aria-label="Cài đặt tài khoản">
            <IconSettings size={14} />
            <span className="hidden sm:inline">Cài đặt</span>
          </Link>
          {isAdmin ? (
            <Link href="/admin" className={linkClass("admin")} aria-label="Trang quản trị">
              <IconShield size={14} />
              <span className="hidden sm:inline">Quản trị</span>
            </Link>
          ) : null}
        </nav>

        <div className="ml-auto flex items-center gap-2">
          <span className="hidden max-w-[14rem] truncate text-xs text-muted md:inline" title={user?.email}>
            {user?.email}
          </span>
          {user?.role === "admin" ? <Badge tone="accent">admin</Badge> : null}
          <ThemeToggle />
          <button
            type="button"
            onClick={() => {
              void signOut().then(() => router.push("/login"));
            }}
            className="inline-flex items-center gap-1.5 rounded-xl border border-line px-2.5 py-1.5 text-xs text-muted hover:bg-danger/10 hover:text-danger"
          >
            <IconLogout size={14} />
            <span className="hidden sm:inline">Đăng xuất</span>
          </button>
        </div>
      </div>
    </header>
  );
}
