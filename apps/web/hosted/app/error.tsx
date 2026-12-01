"use client";

import Link from "next/link";

import { Button } from "@/components/primitives/button";
import { Card } from "@/components/primitives/card";

export default function ErrorPage({ reset }: { reset: () => void }) {
  return (
    <main id="main" tabIndex={-1} className="frame py-24">
      <Card role="alert" className="mx-auto max-w-xl items-start gap-3 px-8 py-10">
        <h1 className="text-h3">This page could not load</h1>
        <p className="text-[15px] text-fg-2">Something went wrong while reading it. Trying again usually works.</p>
        <div className="mt-3 flex flex-wrap gap-3">
          <Button onClick={reset}>Try again</Button>
          <Button asChild variant="outline"><Link href="/cases">Browse investigations</Link></Button>
        </div>
      </Card>
    </main>
  );
}
