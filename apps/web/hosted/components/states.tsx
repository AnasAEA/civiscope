import Link from "next/link";

import { Button } from "@/components/primitives/button";
import { Card } from "@/components/primitives/card";

/** The catalog could not be read: say so plainly and offer the way back. */
export function Unavailable() {
  return (
    <main id="main" tabIndex={-1} className="frame py-24">
      <Card role="alert" className="mx-auto max-w-xl items-start gap-3 px-8 py-10">
        <h1 className="text-h3">Publications temporarily unavailable</h1>
        <p className="text-[15px] text-fg-2">The publication catalog could not be read. Please try again shortly.</p>
        <Button asChild variant="outline" className="mt-3"><Link href="/cases">Back to investigations</Link></Button>
      </Card>
    </main>
  );
}
