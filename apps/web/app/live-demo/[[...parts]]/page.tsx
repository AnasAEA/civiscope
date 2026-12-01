import { cookies } from "next/headers";
import { notFound } from "next/navigation";

import { LiveArtifact, LivePublicWeb } from "@/components/live-public-web";

import { liveConfig, liveCookie, liveOpen, liveParticipant } from "@/lib/live-hosted-session";

function offset(value: string | string[] | undefined) {
  return typeof value === "string" && /^\d+$/.test(value) ? Number(value) : null;
}

function positiveInt(value: string | string[] | undefined) {
  return typeof value === "string" && /^[1-9]\d*$/.test(value) ? Number(value) : null;
}

function jobParam(value: string | string[] | undefined) {
  return typeof value === "string" && /^[a-f0-9]{32}$/.test(value) ? value : null;
}

export default async function LiveDemoPage({
  params,
  searchParams,
}: PageProps<"/live-demo/[[...parts]]">) {
  const [{ parts = [] }, query] = await Promise.all([params, searchParams]);
  const config = liveConfig();
  const version = positiveInt(query.v);
  const hosted = process.env.NEXT_PUBLIC_DEMO_RUNNER_ORIGIN === "/api/live";
  let participant: string | null = null;
  if (hosted) {
    if (!config || !liveOpen(config.stop)) notFound();
    participant = liveParticipant((await cookies()).get(liveCookie)?.value, config.inviteKey, "session");
    if (!participant) {
      return (
        <main className="live-page-root" id="main">
          <section className="live-panel">
            <h1>Investigate a public article</h1>
            <p>Enter your invitation code to start an investigation or contribute evidence.</p>
            {query.access === "invalid" ? <p role="alert">That invitation is invalid or expired.</p> : null}
            <form action="/api/live/session" method="post" className="live-form-section">
              <label htmlFor="live-invite">Invitation code</label>
              <input className="live-input" id="live-invite" name="invite" type="password"
                autoComplete="off" maxLength={120} required />
              <input type="hidden" name="job" value={jobParam(query.job) ?? ""} />
              <input type="hidden" name="version" value={version ?? ""} />
              <button type="submit" className="live-btn live-btn--primary">Continue</button>
            </form>
            <p><a className="quote-link" href="https://civiscope-citizen-web-667190067067.europe-west9.run.app">Back to Civiscope</a></p>
          </section>
        </main>
      );
    }
  }

  if (parts.length === 0) {
    return (
      <main id="main" tabIndex={-1}>
        <LivePublicWeb initialJobId={jobParam(query.job)} initialVersion={version} participant={participant} />
      </main>
    );
  }
  const [jobId, segment, versionId] = parts;
  if (parts.length !== 3 || segment !== "artifacts" || !/^[a-f0-9]{32}$/.test(jobId)) {
    notFound();
  }
  return (
    <main id="main" tabIndex={-1}>
      <LiveArtifact
        jobId={jobId}
        versionId={versionId}
        start={offset(query.start)}
        end={offset(query.end)}
        version={version}
      />
    </main>
  );
}
