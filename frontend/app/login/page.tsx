"use client";

import { useEffect, useState, type FormEvent } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";

import { IconAlert, IconEye, IconEyeOff, IconSpark } from "@/components/Icons";
import { AnnouncementBanner, SiteFooter } from "@/components/SiteChrome";
import { ThemeToggle } from "@/components/ThemeToggle";
import { Button } from "@/components/ui/Button";
import { Field, Input } from "@/components/ui/Input";
import { ApiError, login } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { describeError } from "@/lib/format";
import { DEFAULT_SITE, useSite } from "@/lib/site";

export default function LoginPage() {
  const router = useRouter();
  const { status, refresh } = useAuth();
  const { site } = useSite();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const title = (site?.site_title ?? "").trim() || DEFAULT_SITE.site_title;
  const tagline = (site?.site_tagline ?? "").trim() || DEFAULT_SITE.site_tagline;

  useEffect(() => {
    if (status === "authenticated") router.replace("/chat");
  }, [router, status]);

  const onSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (submitting) return;
    setError(null);
    setSubmitting(true);
    try {
      await login(email.trim(), password);
      await refresh();
      router.replace("/chat");
    } catch (err) {
      setError(
        err instanceof ApiError && err.status === 401
          ? "Email hoặc mật khẩu không đúng."
          : describeError(err),
      );
      setSubmitting(false);
    }
  };

  return (
    <>
      <AnnouncementBanner />
      <div className="flex min-h-dvh flex-col bg-canvas">
        <main id="main" className="relative grid flex-1 place-items-center px-4 py-10">
          <div className="absolute right-4 top-4">
            <ThemeToggle />
          </div>

          <div className="w-full max-w-sm animate-fade-in">
            <div className="mb-6 flex flex-col items-center gap-3 text-center">
              <span className="grid h-12 w-12 place-items-center rounded-2xl bg-accent text-white shadow-pop">
                <IconSpark size={22} />
              </span>
              <div className="space-y-1">
                <h1 className="text-xl font-semibold tracking-tight">{title}</h1>
                <p className="text-sm text-muted">{tagline}</p>
              </div>
            </div>

            <form className="card space-y-4 p-5" onSubmit={onSubmit} noValidate>
          {error ? (
            <p
              role="alert"
              className="flex items-start gap-2 rounded-xl border border-danger/35 bg-danger/5 px-3 py-2 text-sm text-danger"
            >
              <IconAlert size={15} className="mt-0.5 shrink-0" />
              <span>{error}</span>
            </p>
          ) : null}

          <Field label="Email" htmlFor="email">
            <Input
              id="email"
              name="email"
              type="email"
              autoComplete="email"
              required
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              placeholder="ban@vidu.com"
            />
          </Field>

          <Field label="Mật khẩu" htmlFor="password">
            <div className="relative">
              <Input
                id="password"
                name="password"
                type={showPassword ? "text" : "password"}
                autoComplete="current-password"
                required
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                placeholder="••••••••"
                className="pr-10"
              />
              <button
                type="button"
                onClick={() => setShowPassword((value) => !value)}
                aria-label={showPassword ? "Ẩn mật khẩu" : "Hiện mật khẩu"}
                className="absolute right-1.5 top-1/2 -translate-y-1/2 rounded-lg p-1.5 text-muted hover:bg-elevated hover:text-ink"
              >
                {showPassword ? <IconEyeOff size={16} /> : <IconEye size={16} />}
              </button>
            </div>
          </Field>

          <Button type="submit" className="w-full" size="lg" loading={submitting}>
            Đăng nhập
          </Button>

          <p className="text-center text-xs text-faint">
            Phiên làm việc kéo dài 24 giờ và tự động giải phóng môi trường tạm thời.{" "}
            <Link href="/chat" className="text-accent hover:underline">
              Về trang trò chuyện
            </Link>
          </p>
        </form>
        </div>
      </main>

      <SiteFooter />
      </div>
    </>
  );
}
