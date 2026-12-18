import { useEffect, useState, type FormEvent } from "react";

import { api } from "../api/client";
import { EmptyState, formatDate, PageHeader, Panel } from "../components/ui";
import type { StudyMaterial } from "../types/api";

export function MaterialsPage({
  token,
  notify,
}: {
  token: string;
  notify: (message: string, kind?: "success" | "error" | "info") => void;
}) {
  const [materials, setMaterials] = useState<StudyMaterial[]>([]);
  const [file, setFile] = useState<File | null>(null);
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(false);

  async function loadMaterials() {
    setLoading(true);
    try {
      setMaterials(await api.get<StudyMaterial[]>("/academic/materials", token));
    } catch (error) {
      notify(error instanceof Error ? error.message : "Could not load study materials.", "error");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void loadMaterials();
    // Load once per authenticated session.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token]);

  async function uploadMaterial(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    if (!file) return;
    if (!file.name.toLowerCase().endsWith(".pdf")) {
      notify("Choose a PDF study material.", "error");
      return;
    }
    if (file.size > 25 * 1024 * 1024) {
      notify("The PDF exceeds the backend's maximum configurable upload limit.", "error");
      return;
    }

    setUploading(true);
    try {
      const formData = new FormData();
      formData.append("file", file);
      const created = await api.upload<StudyMaterial>("/academic/materials", formData, token);
      setFile(null);
      form.reset();
      notify(`${created.filename} was validated and indexed.`, "success");
      await loadMaterials();
    } catch (error) {
      notify(error instanceof Error ? error.message : "The PDF could not be uploaded.", "error");
    } finally {
      setUploading(false);
    }
  }

  async function copyMaterialId(materialId: string) {
    try {
      await navigator.clipboard.writeText(materialId);
      notify("Material ID copied.", "success");
    } catch {
      notify("Clipboard access is unavailable in this browser.", "error");
    }
  }

  return (
    <>
      <PageHeader
        eyebrow="ACADEMIC KNOWLEDGE BASE"
        title="Study materials"
        description="Upload text-based PDFs for validated extraction, embeddings and grounded retrieval."
        action={<button className="button button-secondary" disabled={loading} onClick={() => void loadMaterials()} type="button">Refresh list</button>}
      />
      <Panel title="Add a study material" description="Only Faculty and Admin uploads are accepted. Original PDF bytes are not retained by the backend.">
        <form className="upload-row" onSubmit={uploadMaterial}>
          <label className="field upload-input">
            <span>PDF file</span>
            <input
              accept="application/pdf,.pdf"
              onChange={(event) => setFile(event.target.files?.[0] ?? null)}
              required
              type="file"
            />
          </label>
          <div className="upload-actions">
            <span className="field-help">Default server upload limit: 10 MiB. Scanned-image OCR is not supported.</span>
            <button className="button button-primary" disabled={uploading || !file} type="submit">
              {uploading ? "Indexing PDF…" : "Upload and index"}
            </button>
          </div>
        </form>
      </Panel>

      <Panel
        title={`Indexed materials${loading ? "" : ` · ${materials.length}`}`}
        description="Materials uploaded by staff are available to academic and assigned classroom workflows."
        className="spaced-panel"
      >
        {loading ? <div className="skeleton-line" /> : null}
        {!loading && materials.length === 0 ? (
          <EmptyState title="No study materials indexed" description="Upload a text-based PDF to enable grounded academic and classroom assistance." />
        ) : null}
        {!loading && materials.length > 0 ? (
          <div className="table-scroll">
            <table>
              <thead><tr><th>File</th><th>Pages</th><th>Text chunks</th><th>Uploaded</th><th>Material ID</th></tr></thead>
              <tbody>{materials.map((material) => (
                <tr key={material.id}>
                  <td><strong>{material.filename}</strong></td>
                  <td>{material.page_count}</td>
                  <td>{material.chunk_count}</td>
                  <td>{formatDate(material.created_at)}</td>
                  <td>
                    <button className="inline-button" onClick={() => void copyMaterialId(material.id)} type="button">
                      Copy ID
                    </button>
                  </td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        ) : null}
      </Panel>
    </>
  );
}
