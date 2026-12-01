import { createHmac, timingSafeEqual } from "node:crypto";

export const liveCookie = "__Host-civiscope-live";
const tokenPattern = /^([a-f0-9]{32})\.([0-9]{10})\.([a-f0-9]{64})$/;

function sign(key: string, purpose: "invite" | "session", subject: string) {
  return createHmac("sha256", Buffer.from(key, "hex"))
    .update(`civiscope-live:${purpose}:${subject}`)
    .digest();
}

export function liveConfig() {
  if (process.env.NEXT_PUBLIC_DEMO_RUNNER_ORIGIN !== "/api/live") return null;
  const { LIVE_PUBLIC_ORIGIN: origin, LIVE_GATEWAY_ORIGIN: gateway,
    LIVE_INVITE_KEY: inviteKey, LIVE_PROXY_KEY: proxyKey, LIVE_STOP_EPOCH: stop } = process.env;
  const runOrigin = /^https:\/\/[a-z0-9][a-z0-9.-]*\.run\.app$/;
  const key = /^[a-f0-9]{64}$/;
  if (!origin || !runOrigin.test(origin) || !gateway || !runOrigin.test(gateway)
      || !inviteKey || !key.test(inviteKey) || !proxyKey || !key.test(proxyKey)
      || !stop || !/^\d{10}$/.test(stop)) return null;
  return { origin, gateway, inviteKey, proxyKey, stop: Number(stop) };
}

export function liveParticipant(token: string | undefined, key: string, purpose: "invite" | "session") {
  const match = tokenPattern.exec(token ?? "");
  if (!match) return null;
  const [, actor, expiry, signature] = match;
  if (Number(expiry) <= Date.now() / 1000) return null;
  return timingSafeEqual(sign(key, purpose, `${actor}.${expiry}`), Buffer.from(signature, "hex"))
    ? actor : null;
}

export function liveSession(key: string, actor: string, expiry: number) {
  const subject = `${actor}.${expiry}`;
  return `${subject}.${sign(key, "session", subject).toString("hex")}`;
}

export function liveOpen(stop: number) {
  return Date.now() / 1000 < stop;
}
