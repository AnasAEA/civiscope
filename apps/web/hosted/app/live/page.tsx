import { notFound } from "next/navigation";

import { listLiveReplays, liveInvestigationConfig } from "../../lib/live-config";
import { LiveInvestigationClient } from "./live-investigation-client";

export const dynamic = "force-dynamic";

export const metadata = {
  title: "Live public-web investigation",
  description:
    "Isolated public-web link collection and offline dossier analysis, separate from the production citizen store.",
};

export default function LiveInvestigationPage() {
  const config = liveInvestigationConfig();
  if (!config) notFound();

  const replays = listLiveReplays(config).map(({ id, label }) => ({ id, label }));

  return (
    <LiveInvestigationClient
      liveRunnerAvailable={config.runnerScript !== null}
      replays={replays}
    />
  );
}
