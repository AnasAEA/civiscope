"use client";

import { useRouter } from "next/navigation";
import { useEffect, useEffectEvent, useState, useTransition } from "react";

export function PollPublication({ pending }: { pending: boolean }) {
  const router = useRouter();
  const [refreshing, startTransition] = useTransition();
  const [cycle, setCycle] = useState(0);
  const [expired, setExpired] = useState(false);

  const checkIfVisible = useEffectEvent(() => {
    if (!document.hidden && !refreshing) {
      startTransition(() => router.refresh());
    }
  });

  useEffect(() => {
    if (!pending) {
      return;
    }
    const timer = window.setInterval(() => checkIfVisible(), 2500);
    const deadline = window.setTimeout(() => {
      window.clearInterval(timer);
      setExpired(true);
    }, 45_000);
    return () => {
      window.clearInterval(timer);
      window.clearTimeout(deadline);
    };
  }, [pending, cycle]);

  return (
    <div className="demo-refresh">
      <button type="button" className="button-secondary" disabled={refreshing} onClick={() => {
        if (expired) {
          setExpired(false);
          setCycle((count) => count + 1);
        }
        startTransition(() => router.refresh());
      }}>
        {refreshing ? "Checking…" : "Check for updates"}
      </button>
      {pending && expired ? (
        <p className="field-hint" role="status">
          Automatic checks stopped after 45 seconds. If it stays pending, ask the operator to check the worker.
        </p>
      ) : null}
    </div>
  );
}
