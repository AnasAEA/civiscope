import type { ReactNode } from "react";
import { SiteHeader } from "@/components/ui";
import { requireLocalDemo } from "@/lib/demo-session";

export const dynamic = "force-dynamic";

export default async function DemoLayout({ children }: { children: ReactNode }) {
  await requireLocalDemo();
  return (
    <div className="page-shell">
      <SiteHeader linkedLogo contextLabel="Synthetic local demonstration" />
      <main className="receipt-main demo-main">{children}</main>
    </div>
  );
}
