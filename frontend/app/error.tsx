"use client";

import Link from "next/link";
import { IconAlert } from "@/components/Icons";
import { Button } from "@/components/ui/Button";

export default function AppError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <main id="main" className="grid min-h-dvh place-items-center px-4">
      <div className="card w-full max-w-md space-y-4 p-6 text-center">
        <span className="mx-auto grid h-11 w-11 place-items-center rounded-2xl bg-danger/10 text-danger">
          <IconAlert size={20} />
        </span>
        <div className="space-y-1">
          <h1 className="text-lg font-semibold">Trang gặp sự cố</h1>
          <p className="text-sm text-muted">
            Đã có lỗi khi tải trang này. Vui lòng thử lại; nếu vẫn lỗi, hãy quay lại danh sách phiên.
          </p>
        </div>
        {error.digest ? (
          <p className="font-mono text-[0.7rem] text-faint">Mã tham chiếu: {error.digest}</p>
        ) : null}
        <div className="flex flex-wrap justify-center gap-2">
          <Button onClick={reset}>Thử lại</Button>
          <Link
            href="/chat"
            className="inline-flex items-center rounded-xl border border-line px-4 py-2 text-sm text-muted hover:bg-elevated hover:text-ink"
          >
            Về danh sách phiên
          </Link>
        </div>
      </div>
    </main>
  );
}
