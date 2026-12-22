"use client";

import { useEffect, useState } from "react";
import { Upload } from "lucide-react";
import { apiFetch, type DocumentItem } from "@/lib/api";

export default function DocumentLibraryPage() {
  const [docs, setDocs] = useState<DocumentItem[]>([]);
  const [available, setAvailable] = useState(true);
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function refresh() {
    setLoading(true);
    try {
      const res = await apiFetch<{
        documents: DocumentItem[];
        available: boolean;
      }>("/api/documents");
      setDocs(res.documents);
      setAvailable(res.available);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Could not load document library.",
      );
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    refresh();
  }, []);

  async function handleUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    setError(null);
    setMessage(null);
    setUploading(true);
    try {
      const form = new FormData();
      form.append("file", file);
      const res = await apiFetch<{ title: string; passages_indexed: number }>(
        "/api/documents/upload",
        { method: "POST", body: form },
      );
      setMessage(
        `Indexed "${res.title}" (${res.passages_indexed} passage(s)) into pgvector.`,
      );
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed.");
    } finally {
      setUploading(false);
      e.target.value = "";
    }
  }

  return (
    <div className="mx-auto max-w-5xl px-5 py-10 sm:px-8">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="font-editorial text-3xl font-semibold text-[var(--ink)]">
            Document library
          </h1>
          <p className="mt-1 text-sm text-[var(--ink-muted)]">
            Local corpus indexed in PostgreSQL + pgvector via the AI Gateway
            embedding route.
          </p>
        </div>
        <label className="inline-flex cursor-pointer items-center gap-2 rounded-md bg-[var(--ink)] px-3.5 py-2 text-sm font-medium text-white hover:opacity-90">
          <Upload className="h-4 w-4" aria-hidden="true" />
          {uploading ? "Indexing…" : "Upload .md / .txt"}
          <input
            type="file"
            accept=".md,.txt"
            onChange={handleUpload}
            disabled={uploading}
            className="sr-only"
          />
        </label>
      </div>

      {message && (
        <p className="mt-4 rounded border border-[var(--supported)]/30 bg-[var(--supported-bg)] px-3 py-2 text-sm text-[var(--supported)]">
          {message}
        </p>
      )}
      {error && (
        <p className="mt-4 rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">
          {error}
        </p>
      )}
      {!available && (
        <p className="mt-4 rounded border border-[var(--rule)] bg-white px-3 py-2 text-sm text-[var(--ink-muted)]">
          PostgreSQL + pgvector is currently unavailable.
        </p>
      )}

      <div className="mt-6 overflow-x-auto rounded-lg border border-[var(--rule)] bg-white">
        {loading ? (
          <p className="p-6 text-sm text-[var(--ink-muted)]">Loading…</p>
        ) : docs.length === 0 ? (
          <p className="p-6 text-sm text-[var(--ink-muted)]">
            No documents indexed yet.
          </p>
        ) : (
          <table className="w-full min-w-[600px] text-left text-sm">
            <thead>
              <tr className="border-b border-[var(--rule)] bg-[var(--chrome)] text-xs text-[var(--ink-muted)]">
                <th className="px-4 py-2.5 font-medium">Title</th>
                <th className="px-4 py-2.5 font-medium">Publisher</th>
                <th className="px-4 py-2.5 font-medium">Passages</th>
                <th className="px-4 py-2.5 font-medium">Source URI</th>
              </tr>
            </thead>
            <tbody>
              {docs.map((doc) => (
                <tr
                  key={doc.document_id}
                  className="border-b border-[var(--rule)] last:border-b-0"
                >
                  <td className="px-4 py-3 font-medium text-[var(--ink)]">
                    {doc.title}
                  </td>
                  <td className="px-4 py-3 text-xs text-[var(--ink-muted)]">
                    {doc.publisher}
                  </td>
                  <td className="px-4 py-3 font-mono-id text-xs">
                    {doc.passage_count}
                  </td>
                  <td className="px-4 py-3 font-mono-id text-xs text-[var(--ink-muted)]">
                    {doc.source_uri}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
