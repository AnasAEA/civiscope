import Link from "next/link";
import { SiteHeader } from "@/components/ui";

export default function MissingReceipt() {
  return (
    <div className="page-shell">
      <SiteHeader linkedLogo contextLabel="Private receipt" contextTone="neutral" />
      <main className="receipt-main">
        <h1>Receipt unavailable</h1>
        <p>Open your receipt in the browser you used to submit it. Local receipt access lasts 24 hours.</p>
        <Link href="/" className="back-link">Back to Civiscope</Link>
      </main>
    </div>
  );
}
