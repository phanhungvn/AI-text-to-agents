"use client";

import { useParams } from "next/navigation";

import { RequireAuth } from "@/components/AuthGuard";
import { Workspace } from "@/components/workspace/Workspace";

export default function SessionWorkspacePage() {
  const params = useParams<{ id: string }>();
  const sessionId = String(params?.id ?? "");

  if (!sessionId) return null;

  return (
    <RequireAuth>
      <Workspace key={sessionId} sessionId={sessionId} />
    </RequireAuth>
  );
}
