"use client";

import { useEffect, useState, type FormEvent } from "react";

import { InvestigationDossier } from "@/components/investigation-dossier";
import { parseEvidenceRequests } from "@/lib/evidence-requests";
import { parseArtifact, parseInvestigation } from "@/lib/receipt-parse";

const runner = process.env.NEXT_PUBLIC_DEMO_RUNNER_ORIGIN ?? "http://127.0.0.1:8765";
const jobs = "/v1/demo/jobs";

type Job = {
  id: string;
  mode: "live" | "replay";
  state: "running" | "cancelling" | "complete" | "partial" | "failed" | "cancelled";
  phase: "queued" | "collecting" | "analyzing" | "finished";
  progress: number;
  elapsed_seconds: number;
  has_result: boolean;
  error: string | null;
  slot_held: boolean;
};

type Bundle = {
  format: 1;
  machine_version: unknown;
  version_record_id: string | null;
  evidence_requests: unknown;
  run_result: {
    artifacts: unknown[];
    acquisitions: {
      requested_url: string;
      fetch_status: string;
      discovery_parent_url: string | null;
      failure: { message: string } | null;
    }[];
  };
};

const isActive = (job: Job | null) => job?.state === "running" || job?.state === "cancelling";

function message(code: string) {
  const labels: Record<string, string> = {
    capacity: "The demo runner is busy. Cancel the current job or wait for a slot.",
    invalid_public_url: "Enter a canonical public HTTPS article URL without a query or fragment.",
    seed_unavailable: "The original article could not be collected. See the acquisition trace.",
    collecting_timeout: "Collection exceeded its time limit.",
    analyzing_timeout: "Offline analysis exceeded its time limit.",
    collecting_failed: "The isolated collector could not complete its run.",
    analyzing_failed: "The offline analyzer could not complete its run.",
    cleanup_unverified: "Docker cleanup could not be verified. Retry cleanup to release the slot.",
    unknown_job: "This job is no longer available. Start a new run.",
  };
  return labels[code] ?? "The local demo runner could not complete the request.";
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(runner + path, {
    ...init,
    cache: "no-store",
    signal: AbortSignal.timeout(6000),
  });
  const body = await response.json();
  if (!response.ok) throw new Error(message(body.detail));
  return body as T;
}

function Result({ bundle, jobId }: { bundle: Bundle; jobId: string }) {
  const investigation = parseInvestigation(bundle.machine_version);
  const artifacts = bundle.run_result.artifacts.flatMap((raw) => parseArtifact(raw) ?? []);
  const texts = new Map(artifacts.map((artifact) => [artifact.version_id, artifact.text]));
  const gaps =
    investigation.kind === "ok" && bundle.version_record_id
      ? parseEvidenceRequests(bundle.evidence_requests, {
          recordId: bundle.version_record_id,
          version: investigation.version,
        })
      : null;
  return (
    <>
      {investigation.kind === "ok" ? (
        <InvestigationDossier
          version={investigation.version}
          dropped={investigation.dropped}
          machineVersion={null}
          artifactTexts={texts}
          readerBaseHref={`/live-demo/${jobId}/artifacts`}
        />
      ) : null}
      {gaps?.kind === "available" ? (
        <section className="demo-section" aria-label="Evidence requests">
          <h2>Evidence requests</h2>
          <ul>{gaps.requests.map((gap) => <li key={gap.id}>{gap.title}</li>)}</ul>
        </section>
      ) : null}
      <details className="demo-section">
        <summary>Acquisition trace</summary>
        <ul>
          {bundle.run_result.acquisitions.map((item, index) => (
            <li key={`${item.requested_url}-${index}`}>
              {item.fetch_status} · <a href={item.requested_url}>{item.requested_url}</a>
              {item.failure ? <p>{item.failure.message}</p> : null}
              {item.discovery_parent_url ? <p>Found through {item.discovery_parent_url}</p> : null}
            </li>
          ))}
        </ul>
      </details>
    </>
  );
}

export function LivePublicWeb() {
  const [url, setUrl] = useState("");
  const [replays, setReplays] = useState<string[]>([]);
  const [replay, setReplay] = useState("");
  const [job, setJob] = useState<Job | null>(null);
  const [bundle, setBundle] = useState<Bundle | null>(null);
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const active = isActive(job);
  const jobId = job?.id;

  useEffect(() => {
    request<{ replays: string[] }>("/v1/demo/replays")
      .then(({ replays }) => {
        setReplays(replays);
        setReplay(replays[0] ?? "");
      })
      .catch(() => setError("Start the local demo runner to collect an article or replay a capture."));
  }, []);

  useEffect(() => {
    if (!jobId || !active) return;
    let disposed = false;
    let timer: ReturnType<typeof setTimeout>;
    let consecutiveFailures = 0;
    let resultLoaded = false;
    const deadline = Date.now() + 70_000;
    async function poll() {
      try {
        const status = await request<Job>(`${jobs}/${jobId}`);
        if (disposed) return;
        if (status.has_result && !resultLoaded) {
          const result = await request<Bundle>(`${jobs}/${jobId}/result`);
          if (disposed) return;
          setBundle(result);
          resultLoaded = true;
        }
        consecutiveFailures = 0;
        setJob(status);
        if (status.error) setError(message(status.error));
        if (isActive(status) && Date.now() < deadline) timer = setTimeout(poll, 450);
        else if (isActive(status)) setError("Progress polling reached its limit. You can cancel the job.");
      } catch {
        if (disposed) return;
        consecutiveFailures += 1;
        if (consecutiveFailures < 3 && Date.now() < deadline) timer = setTimeout(poll, 750);
        else setError("The local runner stopped responding. You can try to cancel the job.");
      }
    }
    void poll();
    return () => {
      disposed = true;
      clearTimeout(timer);
    };
  }, [jobId, active]);

  async function start(event: FormEvent, mode: "live" | "replay") {
    event.preventDefault();
    setSubmitting(true);
    setError("");
    setBundle(null);
    try {
      setJob(await request<Job>(jobs, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(mode === "live" ? { mode, url: url.trim() } : { mode, replay }),
      }));
    } catch (error) {
      setError(error instanceof Error ? error.message : message(""));
    } finally {
      setSubmitting(false);
    }
  }

  async function cancel() {
    try {
      const status = await request<Job>(`${jobs}/${jobId}`, { method: "DELETE" });
      if (status.has_result) setBundle(await request<Bundle>(`${jobs}/${jobId}/result`));
      setJob(status);
    } catch {
      setError("The local runner could not confirm cancellation.");
    }
  }

  return (
    <div className="demo-section">
      <form className="demo-form" onSubmit={(event) => void start(event, "live")}>
        <label htmlFor="public-url">Public article URL</label>
        <input id="public-url" type="url" required value={url} onChange={(event) => setUrl(event.target.value)} />
        <button className="button-primary" disabled={job?.slot_held || submitting}>Investigate live</button>
      </form>
      {replays.length ? (
        <form className="demo-form" onSubmit={(event) => void start(event, "replay")}>
          <label htmlFor="saved-run">Saved capture</label>
          <select id="saved-run" value={replay} onChange={(event) => setReplay(event.target.value)}>
            {replays.map((name) => <option key={name}>{name}</option>)}
          </select>
          <button className="button-secondary" disabled={job?.slot_held || submitting}>Replay offline</button>
        </form>
      ) : null}
      {job ? (
        <div className="demo-section">
          <p role="status">{job.mode} · {job.state === "running" ? job.phase : job.state} · {job.elapsed_seconds.toFixed(1)} s</p>
          <progress aria-label="Investigation progress" value={job.progress} max={100} />
          {active ? <button className="button-secondary" onClick={() => void cancel()} disabled={job.state === "cancelling"}>Cancel investigation</button> : null}
          {!active && job.slot_held ? <button className="button-secondary" onClick={() => void cancel()}>Retry cleanup</button> : null}
        </div>
      ) : null}
      {error ? <p role="alert">{error}</p> : null}
      {bundle && jobId ? <Result bundle={bundle} jobId={jobId} /> : null}
    </div>
  );
}

export function LiveArtifact({ jobId, versionId, start, end }: {
  jobId: string;
  versionId: string;
  start: number | null;
  end: number | null;
}) {
  const [artifact, setArtifact] = useState<ReturnType<typeof parseArtifact>>(null);
  const [error, setError] = useState(false);
  useEffect(() => {
    request<Bundle>(`${jobs}/${encodeURIComponent(jobId)}/result`)
      .then((bundle) => {
        const found = bundle.run_result.artifacts.map(parseArtifact)
          .find((item) => item?.version_id === versionId);
        if (found) setArtifact(found);
        else setError(true);
      })
      .catch(() => setError(true));
  }, [jobId, versionId]);
  if (error) return <p role="alert">This captured article is unavailable. Replay the investigation to collect it again.</p>;
  if (!artifact) return <p role="status">Opening captured article…</p>;
  const points = Array.from(artifact.text);
  const range = start !== null && end !== null && start >= 0 && start < end && end <= points.length;
  return (
    <>
      <h1>{artifact.title ?? "Captured article"}</h1>
      <p><a href={artifact.source_url}>Original source</a></p>
      <p style={{ whiteSpace: "pre-wrap" }}>
        {range ? <>
          {points.slice(0, start).join("")}
          <mark id="evidence-highlight">{points.slice(start, end).join("")}</mark>
          {points.slice(end).join("")}
        </> : artifact.text}
      </p>
    </>
  );
}
