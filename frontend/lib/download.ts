import { resolveDownloadUrl } from "./api";

/**
 * Trigger a browser download. Uses the signed `/api/dl/{token}` URL when
 * available (see contract) and falls back to the cookie-authenticated content
 * endpoint.
 */
export async function downloadSessionFile(sessionId: string, relPath: string): Promise<void> {
  const url = await resolveDownloadUrl(sessionId, relPath);
  const link = document.createElement("a");
  link.href = url;
  link.rel = "noopener";
  link.download = relPath.split("/").pop() || "file";
  document.body.appendChild(link);
  link.click();
  link.remove();
}
