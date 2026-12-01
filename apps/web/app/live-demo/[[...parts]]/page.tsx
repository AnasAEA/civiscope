import { notFound } from "next/navigation";

import { LiveArtifact, LivePublicWeb } from "@/components/live-public-web";

function offset(value: string | string[] | undefined) {
  return typeof value === "string" && /^\d+$/.test(value) ? Number(value) : null;
}

export default async function LiveDemoPage({
  params,
  searchParams,
}: PageProps<"/live-demo/[[...parts]]">) {
  const { parts = [] } = await params;
  if (parts.length === 0) {
    return (
      <main id="main" tabIndex={-1}>
        <LivePublicWeb />
      </main>
    );
  }
  const [jobId, segment, versionId] = parts;
  if (parts.length !== 3 || segment !== "artifacts" || !/^[a-f0-9]{32}$/.test(jobId)) {
    notFound();
  }
  const query = await searchParams;
  return (
    <main id="main" tabIndex={-1}>
      <LiveArtifact
        jobId={jobId}
        versionId={versionId}
        start={offset(query.start)}
        end={offset(query.end)}
      />
    </main>
  );
}
