// Shared by every lane endpoint so they enforce one byte-cap discipline.
// Files whose path segment starts with "_" are not routed by Pages Functions.
//
// The declared content-length is advisory: clients may omit it (chunked) or
// understate it. Enforce the cap on the stream itself and stop pulling as soon
// as the limit is crossed, so an oversized body is never fully buffered.
export async function readBoundedBody(request, maxBytes) {
  const reader = request.body?.getReader();
  if (!reader) return { ok: true, text: "" };
  const chunks = [];
  let total = 0;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      total += value.byteLength;
      if (total > maxBytes) {
        try { await reader.cancel(); } catch { /* stream already closed */ }
        return { ok: false };
      }
      chunks.push(value);
    }
  } finally {
    reader.releaseLock?.();
  }
  const bytes = new Uint8Array(total);
  let offset = 0;
  for (const chunk of chunks) {
    bytes.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return { ok: true, text: new TextDecoder("utf-8", { fatal: true }).decode(bytes) };
}
