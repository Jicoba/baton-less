import { useEffect, useState } from "react";
import { api, downloadUrl } from "../api";
import type { Citation, DocumentInfo, SegmentView } from "../types";
import { ErrorBox, KindBadge, Loading, highlight } from "../ui";

interface ChunkView {
  chunk: { id: number; label: string; text: string; heading: string };
  document: DocumentInfo;
  segments: SegmentView[];
}

/** 출처 확인 패널: 인용한 원문 위치와 앞뒤 문맥을 보여 주고 인용문을 강조한다. */
export default function SourcePanel({ citation, onClose }: { citation: Citation; onClose: () => void }) {
  const [data, setData] = useState<ChunkView | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [masked, setMasked] = useState(false);

  useEffect(() => {
    setData(null);
    setError(null);
    if (!citation.chunk_id) {
      setError(new Error("이 출처는 문서 단위로만 연결되어 있습니다. 문서 목록에서 원문을 확인하세요."));
      return;
    }
    api.get<ChunkView>(`/chunks/${citation.chunk_id}`).then(setData).catch(setError);
  }, [citation.chunk_id]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  useEffect(() => {
    document.querySelector(".src-seg mark")?.scrollIntoView({ block: "center" });
  }, [data]);

  return (
    <>
      <div className="drawer-backdrop" onClick={onClose} />
      <aside className="drawer" role="dialog" aria-label="출처 원문">
        <div className="drawer-head">
          <div className="grow" style={{ minWidth: 0 }}>
            <div className="small muted">출처 확인</div>
            <h2 className="ellipsis" title={data?.document.rel_path}>{data?.document.filename || citation.label}</h2>
            {data && (
              <div className="row small" style={{ marginTop: 6 }}>
                <KindBadge kind={data.document.doc_kind} />
                <span className="badge b-outline">{data.document.format_label}</span>
                <span className="muted">위치: {data.chunk.label}</span>
              </div>
            )}
          </div>
          <button className="btn ghost sm" onClick={onClose} aria-label="닫기">✕</button>
        </div>
        <div className="drawer-body">
          <ErrorBox error={error} />
          {!data && !error && <Loading />}
          {data && (
            <>
              {citation.quote && (
                <div className="notice info" style={{ marginBottom: 12 }}>
                  <div className="small" style={{ fontWeight: 700, marginBottom: 2 }}>인용문</div>
                  {citation.quote}
                </div>
              )}
              <div className="row" style={{ justifyContent: "space-between", marginBottom: 10 }}>
                <span className="small muted">파란 줄이 인용한 부분이고, 위아래는 앞뒤 문맥입니다.</span>
                <label className="row small" style={{ gap: 4 }}>
                  <input type="checkbox" checked={masked} onChange={(e) => setMasked(e.target.checked)} /> 개인정보 가리기
                </label>
              </div>
              {data.chunk.heading && <div className="small muted" style={{ marginBottom: 6 }}>소제목: {data.chunk.heading}</div>}
              {data.segments.map((s) => {
                const text = masked ? s.text_masked || s.text : s.text;
                return (
                  <div key={s.id} className={`src-seg ${s.in_chunk ? "in" : ""}`}>
                    <span className="lbl">{s.label}</span>
                    {s.in_chunk ? highlight(text, masked ? "" : citation.quote) : text}
                  </div>
                );
              })}
              <div className="row" style={{ marginTop: 14 }}>
                <a className="btn sm" href={downloadUrl(`/documents/${data.document.id}/original`)}>원본 파일 내려받기</a>
                <span className="small faint">{data.document.rel_path}</span>
              </div>
            </>
          )}
        </div>
      </aside>
    </>
  );
}
