"use client";

import { useRef, useState, type DragEvent } from "react";

import {
  IconDownload,
  IconFile,
  IconFolder,
  IconRefresh,
  IconDrive,
  IconUpload,
} from "@/components/Icons";
import { Button } from "@/components/ui/Button";
import { EmptyState } from "@/components/ui/EmptyState";
import { ProgressBar } from "@/components/ui/ProgressBar";
import { Skeleton } from "@/components/ui/Skeleton";
import { useToast } from "@/components/ui/Toast";
import {
  describeError,
  fileExtension,
  fileName,
  formatBytes,
  formatKb,
  formatRelativeTime,
} from "@/lib/format";
import { downloadSessionFile } from "@/lib/download";
import { uploadFile, type FileList } from "@/lib/api";
import { cn } from "@/lib/utils";

/** Client-side guard mirroring the API's 25 MB upload limit. */
export const MAX_UPLOAD_BYTES = 25 * 1024 * 1024;

export function FilePanel({
  sessionId,
  data,
  loading,
  error,
  expired,
  onUploaded,
  onRefresh,
}: {
  sessionId: string;
  data: FileList | null;
  loading: boolean;
  error: string | null;
  expired: boolean;
  onUploaded: () => void;
  onRefresh: () => void;
}) {
  const [dragging, setDragging] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [downloading, setDownloading] = useState<string | null>(null);
  const toast = useToast();
  const inputRef = useRef<HTMLInputElement>(null);

  const files = data?.files ?? [];
  const usedKb = data?.used_kb ?? 0;
  const quotaKb = data?.quota_kb ?? 0;

  const startUpload = async (list: File[]) => {
    setUploadError(null);
    for (const file of list) {
      if (file.size > MAX_UPLOAD_BYTES) {
        setUploadError(`${fileName(file.name)} vượt quá 25 MB nên đã bị bỏ qua.`);
        continue;
      }
      setBusy(file.name);
      try {
        await uploadFile(sessionId, file);
        onUploaded();
        toast.success(`Đã tải lên ${fileName(file.name)}`, "File nằm trong thư mục inputs/ của phiên này.");
      } catch (err) {
        setUploadError(describeError(err));
      } finally {
        setBusy(null);
      }
    }
    if (inputRef.current) inputRef.current.value = "";
  };

  const onDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    setDragging(false);
    if (expired) return;
    const dropped = Array.from(event.dataTransfer.files ?? []);
    if (dropped.length > 0) void startUpload(dropped);
  };

  const handleDownload = async (path: string) => {
    setDownloading(path);
    try {
      await downloadSessionFile(sessionId, path);
    } catch (err) {
      setUploadError(describeError(err));
    } finally {
      setDownloading(null);
    }
  };

  return (
    <section aria-label="File của phiên" className="card p-4">
      <header className="mb-3 flex items-center justify-between gap-2">
        <h2 className="panel-title">File trong phiên</h2>
        <Button
          variant="ghost"
          size="icon"
          onClick={onRefresh}
          aria-label="Tải lại danh sách file"
          title="Tải lại danh sách file"
          disabled={expired}
        >
          <IconRefresh size={15} />
        </Button>
      </header>

      {!expired ? (
        <div
          onDragOver={(event) => {
            event.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={onDrop}
          className={cn(
            "rounded-xl border border-dashed px-3 py-4 text-center transition-colors",
            dragging ? "border-accent bg-accent-soft" : "border-line bg-elevated",
          )}
        >
          <input
            ref={inputRef}
            id="file-upload"
            type="file"
            multiple
            className="sr-only"
            onChange={(event) => void startUpload(Array.from(event.target.files ?? []))}
          />
          <p className="text-xs text-muted">Kéo-thả file vào đây, hoặc</p>
          <Button
            variant="secondary"
            size="sm"
            className="mt-2"
            loading={busy !== null}
            onClick={() => inputRef.current?.click()}
          >
            <IconUpload size={14} />
            Chọn file (tối đa 25 MB)
          </Button>
        </div>
      ) : null}

      {uploadError ? (
        <p role="alert" className="mt-2 text-xs text-danger">
          {uploadError}
        </p>
      ) : null}

      <div className="mt-3 space-y-2">
        {loading ? (
          <div className="space-y-2" role="status" aria-label="Đang tải danh sách file">
            <Skeleton className="h-9 w-full" />
            <Skeleton className="h-9 w-5/6" />
            <Skeleton className="h-9 w-4/6" />
          </div>
        ) : error ? (
          <p role="alert" className="text-xs text-danger">
            {error}
          </p>
        ) : files.length === 0 ? (
          <EmptyState
            className="px-3 py-6"
            icon={<IconFile size={18} />}
            title="Chưa có file nào"
            description="File do agent tạo ra (Word, PDF, Excel, PowerPoint) và file bạn tải lên sẽ xuất hiện ở đây."
          />
        ) : (
          <ul className="space-y-1">
            {files.map((entry) => (
              <li
                key={entry.rel_path}
                className="flex items-center gap-2 rounded-xl border border-line bg-elevated px-2.5 py-1.5"
              >
                <span className="shrink-0 text-muted">
                  {entry.type === "dir" ? <IconFolder size={15} /> : <IconFile size={15} />}
                </span>
                <span className="min-w-0 flex-1">
                  <span className="block truncate font-mono text-[0.75rem] text-ink" title={entry.rel_path}>
                    {fileName(entry.rel_path)}
                  </span>
                  <span className="block truncate text-[0.65rem] text-faint">
                    {entry.type === "dir"
                      ? "thư mục"
                      : `${fileExtension(entry.rel_path).toUpperCase() || "FILE"} · ${formatBytes(entry.size)}`}
                    {entry.mtime ? ` · ${formatRelativeTime(entry.mtime)}` : ""}
                  </span>
                </span>
                {entry.type === "file" ? (
                  <Button
                    variant="ghost"
                    size="icon"
                    aria-label={`Tải ${fileName(entry.rel_path)}`}
                    title={`Tải ${fileName(entry.rel_path)}`}
                    loading={downloading === entry.rel_path}
                    disabled={expired}
                    onClick={() => void handleDownload(entry.rel_path)}
                  >
                    <IconDownload size={15} />
                  </Button>
                ) : null}
              </li>
            ))}
          </ul>
        )}
      </div>

      {data ? (
        <div className="mt-3 space-y-1.5">
          <div className="flex items-center justify-between text-[0.7rem] text-muted">
            <span className="inline-flex items-center gap-1.5">
              <IconDrive size={12} className="text-faint" />
              Đã dùng
            </span>
            <span className="font-mono">
              {formatKb(usedKb)} / {formatKb(quotaKb)}
            </span>
          </div>
          <ProgressBar value={usedKb} max={quotaKb || undefined} label="Dung lượng đã dùng" />
        </div>
      ) : null}
    </section>
  );
}
