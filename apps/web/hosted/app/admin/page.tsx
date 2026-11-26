import { notFound } from "next/navigation";

import { citizenPrototypeEnabled } from "../../lib/prototype-config";
import { AdminDashboard } from "./admin-dashboard";

export const dynamic = "force-dynamic";
export const metadata = {
  title: "Administrator console",
  description:
    "Civiscope administrator prototype for platform statistics, user management, moderation, investigation management, dispute resolution, worker health, and usage costs.",
};

export default function AdminPage() {
  if (!citizenPrototypeEnabled()) notFound();
  return (
    <main id="main" tabIndex={-1} className="hosted-main">
      <AdminDashboard />
    </main>
  );
}
