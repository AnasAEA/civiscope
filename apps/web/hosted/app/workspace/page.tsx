import { notFound } from "next/navigation";

import { workspaceConfig } from "../../lib/workspace-config";
import { Workspace } from "./workspace";

export const dynamic = "force-dynamic";
export const metadata = { title: "Citizen workspace" };

export default function WorkspacePage() {
  const config = workspaceConfig();
  if (!config) notFound();
  return (
    <main id="main" className="hosted-main">
      <header className="hosted-case-header">
        <p className="hosted-kicker">Participant access</p>
        <h1>Citizen workspace</h1>
        <p>{config.writes
          ? "Submit evidence and follow your private receipts. Your account determines which investigations you can open."
          : "Read the investigations and private receipts available to your account. This workspace is read-only."}</p>
      </header>
      <Workspace config={config.firebase} writes={config.writes} />
    </main>
  );
}
