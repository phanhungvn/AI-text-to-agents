"use client";

import { useState } from "react";

import { IconDownload } from "@/components/Icons";
import { Button } from "@/components/ui/Button";
import { describeError, formatBytes } from "@/lib/format";
import { downloadSessionFile } from "@/lib/download";
import type { Artifact } from "@/lib/api";
import { cn } from "@/lib/utils";

export function ArtifactList({
  artifacts,
  sessionId,
  compact = false,
  className,
}: {
  artifacts: Artifact[];
  sessionId: string;
  compact?: boolean;
  className?: string;
}) {
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  if (artifacts.length === 0) return null;

  const handle = async (path: string) => {
    setError(null);
    setBusy(path);
    try {
      await downloadSessionFile(sessionId, path);
    } catch (err) {
      setError(describeError(err));
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className={cn("space-y-1.5", className)}>
      <ul className="space-y-1.5">
        {artifacts.map((artifact) => (
          <li
            key={artifact.rel_path}
            className={cn(
              "flex items-center justify-between gap-3 rounded-xl border border-line bg-elevated px-3 py-2",
              compact && "py-1.5",
            )}
          >
            <span className="min-w-0">
              <span
                className="block truncate font-mono text-[0.78rem] text-ink"
                title={artifact.rel_path}
              >
                {artifact.rel_path}
              </span>
              <span className="text-[0.68rem] text-faint">
                {formatBytes(artifact.size)}
                {artifact.mime ? ` · ${artifact.mime}` : ""}
              </span>
            </span>
            <Button
              size="sm"
              variant="secondary"
              loading={busy === artifact.rel_path}
              onClick={() => void handle(artifact.rel_path)}
            >
              <IconDownload size={14} />
              {compact ? "Tải" : "Tải file"}
            </Button>
          </li>
        ))}
      </ul>
      {error ? (
        <p role="alert" className="text-xs text-danger">
          {error}
        </p>
      ) : null}
    </div>
  );
}
