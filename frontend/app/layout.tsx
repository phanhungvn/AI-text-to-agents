import type { Metadata } from "next";
import type { ReactNode } from "react";

import "./globals.css";
import { AuthProvider } from "@/lib/auth";
import { SiteProvider } from "@/lib/site";
import { ThemeProvider, themeInitScript } from "@/lib/theme";
import { ToastProvider } from "@/components/ui/Toast";

export const metadata: Metadata = {
  title: {
    default: "Agent Studio — Không gian làm việc AI Agent",
    template: "%s · Agent Studio",
  },
  description:
    "Agent Studio: trò chuyện với AI agent để tạo tài liệu, viết và chạy mã trong môi trường tạm thời an toàn.",
  applicationName: "Agent Studio",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="vi" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: themeInitScript }} />
      </head>
      <body className="min-h-dvh bg-canvas text-ink">
        <a href="#main" className="skip-link">
          Bỏ qua điều hướng
        </a>
        <ThemeProvider>
          <AuthProvider>
            <SiteProvider>
              <ToastProvider>{children}</ToastProvider>
            </SiteProvider>
          </AuthProvider>
        </ThemeProvider>
      </body>
    </html>
  );
}
