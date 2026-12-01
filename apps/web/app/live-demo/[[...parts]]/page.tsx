import { notFound } from "next/navigation";

import { LiveArtifact, LivePublicWeb } from "@/components/live-public-web";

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
  const version = positiveInt(query.v);

  if (parts.length === 0) {
    return (
      <main id="main" tabIndex={-1}>
        <LivePublicWeb initialJobId={jobParam(query.job)} initialVersion={version} />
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
