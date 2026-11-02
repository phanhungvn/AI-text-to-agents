import Link from "next/link";

import { IconSearch } from "@/components/Icons";

export default function NotFound() {
  return (
    <main id="main" className="grid min-h-dvh place-items-center px-4">
      <div className="card w-full max-w-md space-y-4 p-6 text-center">
        <span className="mx-auto grid h-11 w-11 place-items-center rounded-2xl bg-accent-soft text-accent">
          <IconSearch size={20} />
        </span>
        <div className="space-y-1">
          <h1 className="text-lg font-semibold">Không tìm thấy trang</h1>
          <p className="text-sm text-muted">
            Đường dẫn này không tồn tại hoặc phiên làm việc đã bị xóa.
          </p>
        </div>
        <Link
          href="/chat"
          className="inline-flex items-center rounded-xl bg-accent px-4 py-2 text-sm font-medium text-white hover:bg-accent-ink"
        >
          Về trang trò chuyện
        </Link>
      </div>
    </main>
  );
}
