import { notFound } from "next/navigation";

import { citizenConfig, toCitizenClientConfig } from "../../lib/citizen-config";
import { AdminDashboard } from "./admin-dashboard";

export const dynamic = "force-dynamic";
export const metadata = {
  title: "Administrator console",
  description:
    "Civiscope P0 administrator console for accounts, moderation queue, actions, platform pause controls, and audit trail.",
};

export default function AdminPage() {
  const runtime = citizenConfig();
  if (!runtime) notFound();
  return (
    <main id="main" tabIndex={-1} className="hosted-main">
      <AdminDashboard config={toCitizenClientConfig(runtime)} />
    </main>
  );
}
