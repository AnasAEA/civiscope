"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

const POLL_INTERVAL_MS = 750;
const POLL_TIMEOUT_MS = 120_000;

type ReceiptPollerProps = {
  status: "queued" | "running";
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
      {status === "queued"
        ? "Still queued. The background worker might not be running — reload the page to check again."
        : "Still collecting. Reload the page to check again."}
    </p>
  );
}
