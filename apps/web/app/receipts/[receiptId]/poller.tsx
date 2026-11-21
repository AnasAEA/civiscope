"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

const POLL_INTERVAL_MS = 750;
const POLL_TIMEOUT_MS = 120_000;

type ReceiptPollerProps = {
  // "unavailable": the last read of the receipt failed, so the status is not known.
  status: "queued" | "running" | "unavailable";
};

const TIMED_OUT_COPY: Record<ReceiptPollerProps["status"], string> = {
  queued: "Still queued. The background worker might not be running — reload the page to check again.",
  running: "Still collecting. Reload the page to check again.",
  unavailable: "The service still did not answer. Reload the page to try again.",
};

export function ReceiptPoller({ status }: ReceiptPollerProps) {
  const router = useRouter();
  const [timedOut, setTimedOut] = useState(false);

  useEffect(() => {
    const deadline = Date.now() + POLL_TIMEOUT_MS;

    function stopPolling() {
      window.clearInterval(intervalId);
      document.removeEventListener("visibilitychange", handleVisibilityChange);
      setTimedOut(true);
    }

    function pollIfVisible() {
      if (document.hidden) {
        return;
      }
      if (Date.now() >= deadline) {
        stopPolling();
        return;
      }
      router.refresh();
    }

    function handleVisibilityChange() {
      pollIfVisible();
    }

    // Re-runs the server component every 750 ms until a terminal status unmounts this poller.
    const intervalId = window.setInterval(pollIfVisible, POLL_INTERVAL_MS);
    document.addEventListener("visibilitychange", handleVisibilityChange);

    return () => {
      window.clearInterval(intervalId);
      document.removeEventListener("visibilitychange", handleVisibilityChange);
    };
  }, [router]);

  if (!timedOut) {
    return null;
  }

  return (
    <p className="note" role="alert">
      {TIMED_OUT_COPY[status]}
    </p>
  );
}
