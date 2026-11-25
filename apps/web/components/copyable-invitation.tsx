"use client";

import { useId, useState } from "react";

export function CopyableInvitation({ label, token }: { label: string; token: string }) {
  const fieldId = useId();
  const [status, setStatus] = useState("");

  async function copy() {
    try {
      await navigator.clipboard.writeText(token);
      setStatus("Invitation code copied.");
    } catch {
      const field = document.getElementById(fieldId) as HTMLTextAreaElement | null;
      field?.focus();
      field?.select();
      setStatus("The code is selected. Use your device’s copy command.");
    }
  }

  return (
    <div className="field-group">
      <label className="field-label" htmlFor={fieldId}>{label}</label>
      <textarea id={fieldId} className="textarea-input" rows={3} value={token} readOnly
        style={{ overflowWrap: "anywhere", wordBreak: "break-all" }} spellCheck={false} onFocus={(event) => event.currentTarget.select()} />
      <button className="button-secondary" type="button" onClick={copy}>Copy invitation</button>
      {status ? <p role="status">{status}</p> : null}
    </div>
  );
}
