import { cookies } from "next/headers";
import { notFound } from "next/navigation";

import { BrandLogo } from "@/app/brand-logo";
import type { LiveFirebaseClientConfig } from "@/components/live-google-auth";
import { LiveInviteForm } from "@/components/live-invite-form";
import { LiveArtifact, LivePublicWeb } from "@/components/live-public-web";

import {
  liveConfig,
  liveCookie,
  liveFirebaseClientConfig,
  liveOpen,
  liveParticipant,
} from "@/lib/live-hosted-session";

const PUBLIC_WEB_ORIGIN = "https://civiscope-citizen-web-667190067067.europe-west9.run.app";

function offset(value: string | string[] | undefined) {
  return typeof value === "string" && /^\d+$/.test(value) ? Number(value) : null;
}

function positiveInt(value: string | string[] | undefined) {
  return typeof value === "string" && /^[1-9]\d*$/.test(value) ? Number(value) : null;
}

function jobParam(value: string | string[] | undefined) {
  return typeof value === "string" && /^[a-f0-9]{32}$/.test(value) ? value : null;
}

function viewParam(value: string | string[] | undefined): "directory" | "start" | "portal" | null {
  return value === "directory" || value === "start" || value === "portal" ? value : null;
}

function requestIdParam(value: string | string[] | undefined): string | null {
  return typeof value === "string" && /^[A-Za-z0-9_.:-]{1,128}$/.test(value) ? value : null;
}

export default async function LiveDemoPage({
  params,
  searchParams,
}: PageProps<"/live-demo/[[...parts]]">) {
  const [{ parts = [] }, query] = await Promise.all([params, searchParams]);
  const config = liveConfig();
  const version = positiveInt(query.v);
  const requestedJob = jobParam(query.job);
  const requestedView = viewParam(query.view);
  const requestedContribute = requestIdParam(query.contribute);
  const hosted = process.env.NEXT_PUBLIC_DEMO_RUNNER_ORIGIN === "/api/live";
  let participant: string | null = null;
  let firebaseAuth: LiveFirebaseClientConfig | null = null;
  let openParticipation = false;

  if (hosted) {
    if (!config || !liveOpen(config.stop)) notFound();
    participant = liveParticipant((await cookies()).get(liveCookie)?.value, config.inviteKey, "session");
    firebaseAuth = liveFirebaseClientConfig();
    openParticipation = firebaseAuth !== null;
    if (!participant && !openParticipation) {
      return (
        <main className="live-page-root" id="main" tabIndex={-1}>
          <section className="live-hero live-hero--compact" aria-labelledby="live-invite-title">
            <div className="live-hero-inner">
              <div className="live-topbar">
                <BrandLogo linked />
                <a className="live-hero-back" href={PUBLIC_WEB_ORIGIN}>
                  ← Back to Civiscope
                </a>
              </div>
              <p className="live-hero-kicker">Hosted live investigation · Invitation access</p>
              <h1 id="live-invite-title">Investigate a public article</h1>
              <p className="live-hero-lead">
                Enter your invitation code to start a live public-web investigation, inspect persistent versions, or contribute primary evidence to a shared investigation.
              </p>
            </div>
          </section>
          <div className="live-body-frame">
            <section className="live-panel live-invite-card" aria-label="Invitation sign-in">
              <h2>Sign in with an invitation code</h2>
              {requestedJob ? (
                <p className="live-banner live-banner--info" role="status">
                  You are opening a shared investigation (<code>{requestedJob}</code>
                  {version ? `, V${version}` : ""}). Enter your invitation code to continue.
                </p>
              ) : null}
              <LiveInviteForm
                requestedJob={requestedJob}
                version={version}
                initialInvalid={query.access === "invalid"}
              />
            </section>
          </div>
        </main>
      );
    }
  }

  if (parts.length === 0) {
    return (
      <main id="main" tabIndex={-1}>
        <LivePublicWeb
          initialJobId={requestedJob}
          initialVersion={version}
          participant={participant}
          openParticipation={openParticipation}
          firebaseAuth={firebaseAuth}
          initialView={requestedView}
          initialContributeRequestId={requestedContribute}
          initialInvalidInvite={query.access === "invalid"}
        />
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
