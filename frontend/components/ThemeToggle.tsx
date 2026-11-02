"use client";

import { useTheme } from "@/lib/theme";
import { IconMoon, IconSun } from "@/components/Icons";

export function ThemeToggle({ className }: { className?: string }) {
  const { theme, toggle } = useTheme();
  const next = theme === "dark" ? "Sáng" : "Tối";
  return (
    <button
      type="button"
      onClick={toggle}
      aria-label={`Chuyển sang chế độ ${next}`}
      title={`Chuyển sang chế độ ${next}`}
      className={
        "grid h-9 w-9 place-items-center rounded-xl border border-line bg-panel text-muted transition-colors hover:text-ink " +
        (className ?? "")
      }
    >
      {theme === "dark" ? <IconSun size={17} /> : <IconMoon size={17} />}
    </button>
  );
}
