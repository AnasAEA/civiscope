import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, it } from "node:test";

import {
  buildSubmissionPhases,
  classifySubmissionError,
  DEFAULT_SUBMISSION_DRAFT,
  diagnoseSubmissionUrl,
  findSubmittedJob,
  isAmbiguousStartFailure,
  MAX_SUBMISSION_QUESTION_LENGTH,
  MAX_SUBMISSION_TITLE_LENGTH,
  parseSubmissionAttempt,
  parseSubmissionDraft,
  serializeSubmissionDraft,
  submissionVisibilityOptions,
  unconfirmedSubmissionFeedback,
  type SubmissionAttempt,
} from "../lib/investigation-submission.ts";
import type { MyLiveInvestigation } from "../../lib/live-participation.ts";
import { en } from "../../lib/i18n/en.ts";
import { createTranslator } from "../../lib/i18n/translator.ts";

const english = createTranslator("en", en);

describe("diagnoseSubmissionUrl", () => {
  it("accepts canonical public HTTPS article URLs", () => {
    const res = diagnoseSubmissionUrl("  https://www.nasa.gov/news-release/dart-impact/  ", english);
    assert.deepEqual(res, {
      ok: true,
      url: "https://www.nasa.gov/news-release/dart-impact/",
    });
  });

  it("explains how to fix empty input", () => {
    const res = diagnoseSubmissionUrl("   ", english);
    assert.equal(res.ok, false);
    if (!res.ok) {
      assert.equal(res.code, "empty");
      assert.equal(res.suggestedUrl, null);
      assert.match(res.howToFix, /https:\/\//);
    }
  });

  it("offers https:// fix when scheme is missing on a public host", () => {
    const res = diagnoseSubmissionUrl("www.nasa.gov/news-release/dart?utm_source=x#top", english);
    assert.equal(res.ok, false);
    if (!res.ok) {
      assert.equal(res.code, "missing_scheme");
      assert.equal(res.suggestedUrl, "https://www.nasa.gov/news-release/dart");
      assert.match(res.suggestedLabel ?? "", /https:\/\//);
    }
  });

  it("offers https:// upgrade when http:// is pasted", () => {
    const res = diagnoseSubmissionUrl("http://public.wmo.int/media/news/report", english);
    assert.equal(res.ok, false);
    if (!res.ok) {
      assert.equal(res.code, "insecure_http");
      assert.equal(res.suggestedUrl, "https://public.wmo.int/media/news/report");
    }
  });

  it("offers clean URL when query parameters or fragments are present", () => {
    const res = diagnoseSubmissionUrl(
      "https://public.wmo.int/media/news/report?utm_medium=social&ref=home#summary",
      english,
    );
    assert.equal(res.ok, false);
    if (!res.ok) {
      assert.equal(res.code, "query_or_fragment");
      assert.equal(res.suggestedUrl, "https://public.wmo.int/media/news/report");
      assert.match(res.message, /query parameters/i);
      assert.match(res.message, /section anchor/i);
    }
  });

  it("rejects private, loopback, and local network hosts without suggesting a fix", () => {
    const hosts = [
      "https://localhost/admin",
      "https://127.0.0.1/status",
      "https://192.168.1.20/panel",
      "https://10.0.0.5/internal",
      "https://172.16.0.9/api",
      "https://service.internal/report",
      "http://localhost:3000/page",
    ];
    for (const url of hosts) {
      const res = diagnoseSubmissionUrl(url, english);
      assert.equal(res.ok, false, `Expected rejection for ${url}`);
      if (!res.ok) {
        assert.equal(res.suggestedUrl, null, `Must not suggest fix for private host ${url}`);
      }
    }
  });

  it("rejects credentials embedded in URLs without suggesting a fix", () => {
    const res = diagnoseSubmissionUrl("https://user:secret" + "@" + "example.org/article", english);
    assert.equal(res.ok, false);
    if (!res.ok) {
      assert.equal(res.code, "credentials_in_url");
      assert.equal(res.suggestedUrl, null);
    }
  });

  it("rejects unsupported protocols such as javascript: or ftp:", () => {
    for (const url of ["ftp://files.example.org/doc.pdf", "javascript:alert(1)"]) {
      const res = diagnoseSubmissionUrl(url, english);
      assert.equal(res.ok, false);
      if (!res.ok) {
        assert.equal(res.code, "unsupported_protocol");
        assert.equal(res.suggestedUrl, null);
      }
    }
  });

  it("rejects overly long URLs", () => {
    const longUrl = `https://example.org/${"a".repeat(2050)}`;
    const res = diagnoseSubmissionUrl(longUrl, english);
    assert.equal(res.ok, false);
    if (!res.ok) {
      assert.equal(res.code, "too_long");
      assert.equal(res.suggestedUrl, null);
    }
  });
});

describe("submission draft persistence", () => {
  it("defaults visibility to private", () => {
    assert.equal(DEFAULT_SUBMISSION_DRAFT.visibility, "private");
    assert.equal(submissionVisibilityOptions(english)[0]?.value, "private");
    assert.equal(submissionVisibilityOptions(english)[0]?.badge, "Default");
  });

  it("round-trips valid draft values and falls back to private on invalid visibility", () => {
    const serialized = serializeSubmissionDraft({
      url: "https://www.nasa.gov/news-release/dart/",
      question: "Does NASA confirm the 32-minute orbital period change?",
      title: "NASA DART check",
      visibility: "public_open",
    });
    const parsed = parseSubmissionDraft(serialized);
    assert.deepEqual(parsed, {
      url: "https://www.nasa.gov/news-release/dart/",
      question: "Does NASA confirm the 32-minute orbital period change?",
      title: "NASA DART check",
      visibility: "public_open",
    });

    const malformedVis = parseSubmissionDraft(
      JSON.stringify({ url: "https://example.org/a", visibility: "everyone" })
    );
    assert.equal(malformedVis?.visibility, "private");
    assert.equal(parseSubmissionDraft("not-json"), null);
  });
});

describe("buildSubmissionPhases", () => {
  it("reflects real phases in order without fabricated progress percentages", () => {
    const collecting = buildSubmissionPhases({ phase: "collecting", state: "running", error: null }, english);
    assert.deepEqual(
      collecting.map((s) => [s.id, s.state]),
      [
        ["queued", "done"],
        ["collecting", "active"],
        ["analyzing", "pending"],
        ["finished", "pending"],
      ]
    );
  });

  it("marks every stage complete after a successful publication", () => {
    for (const state of ["complete", "partial"] as const) {
      const completed = buildSubmissionPhases({ phase: "finished", state, error: null }, english);
      assert.deepEqual(completed.map((step) => step.state), ["done", "done", "done", "done"]);
      assert.equal(completed.at(-1)?.label, "Ready");
    }
  });

  it("marks seed collection failed and later stages skipped for a finished failure", () => {
    const failed = buildSubmissionPhases({ phase: "finished", state: "failed", error: "seed_unavailable" }, english);
    assert.deepEqual(failed.map((step) => step.state), ["done", "failed", "skipped", "skipped"]);
    assert.equal(failed.at(-1)?.label, "Dossier publication");
  });

  it("does not mark the queue complete when a collector launch may have been rejected", () => {
    const failed = buildSubmissionPhases({ phase: "finished", state: "failed", error: "collecting_failed" }, english);
    assert.deepEqual(failed.map((step) => step.state), ["unknown", "failed", "skipped", "skipped"]);
  });

  it("marks analysis failed when the gateway identifies the stage", () => {
    const failed = buildSubmissionPhases({ phase: "finished", state: "failed", error: "analyzing_failed" }, english);
    assert.deepEqual(failed.map((step) => step.state), ["done", "unknown", "failed", "skipped"]);
  });

  it("keeps collection unconfirmed until a job publishes a usable result", () => {
    const analyzing = buildSubmissionPhases({ phase: "analyzing", state: "running", error: null }, english);
    assert.deepEqual(analyzing.map((step) => step.state), ["done", "unknown", "active", "pending"]);
  });

  it("leaves earlier phases unconfirmed when the gateway omitted the stopping stage", () => {
    for (const state of ["cancelled", "failed"] as const) {
      const stopped = buildSubmissionPhases({ phase: "finished", state, error: null }, english);
      assert.deepEqual(stopped.map((step) => step.state), ["unknown", "unknown", "unknown", "skipped"]);
    }
  });

  it("shows cancellation at the last stage when the gateway still names it", () => {
    const cancelled = buildSubmissionPhases({ phase: "collecting", state: "cancelled", error: null }, english);
    assert.deepEqual(cancelled.map((step) => step.state), ["done", "cancelled", "skipped", "skipped"]);
  });
});

describe("classifySubmissionError", () => {
  it("maps 401 to sign-in recovery preserving input", () => {
    const feedback = classifySubmissionError({ status: 401, code: "sign_in_required" }, english);
    assert.equal(feedback.kind, "auth");
    assert.equal(feedback.requiresSignIn, true);
    assert.equal(feedback.canRetry, false);
  });

  it("maps 422 to URL validation guidance with focusUrl", () => {
    const feedback = classifySubmissionError({
      status: 422,
      code: "invalid_public_url",
      message: "Enter a canonical public HTTPS article URL.",
    }, english);
    assert.equal(feedback.kind, "validation");
    assert.equal(feedback.focusUrl, true);
  });

  it("maps 429 rate limit with retryAfter to retryable guidance", () => {
    const feedback = classifySubmissionError({
      status: 429,
      code: "actor_rate_limit",
      retryAfter: "45",
    }, english);
    assert.equal(feedback.kind, "rate_limit");
    assert.equal(feedback.canRetry, true);
    assert.match(feedback.recoveryHint, /45 seconds/);
  });

  it("maps 503 service unavailable and live_window_closed appropriately", () => {
    const busy = classifySubmissionError({ status: 503, code: "live_backend_unavailable" }, english);
    assert.equal(busy.kind, "unavailable");
    assert.equal(busy.canRetry, true);

    const closed = classifySubmissionError({ status: 503, code: "live_window_closed" }, english);
    assert.equal(closed.kind, "closed");
    assert.equal(closed.canRetry, false);
  });
});

// K's #180 F1: what the tab remembers about a creation POST, and how it finds the job again.
describe("submission attempts", () => {
  const NOW = Date.UTC(2026, 11, 3, 12, 0, 0);
  const SEED = "https://www.who.int/news/item/cholera-situation-update";
  const pending: SubmissionAttempt = {
    state: "pending",
    uid: "citizen-a",
    request: { url: SEED, visibility: "private", title: null, question: "Is the case count right?" },
    startedAt: NOW,
    knownJobIds: ["a".repeat(32)],
  };

  function owned(id: string, seedUrl: string, updatedAt: number | null, role: "owner" | "contributor" = "owner") {
    return { id, seedUrl, updatedAt, role, status: "running" } as unknown as MyLiveInvestigation;
  }

  it("round-trips pending and accepted attempts", () => {
    assert.deepEqual(parseSubmissionAttempt(JSON.stringify(pending), NOW), pending);
    const accepted = { ...pending, state: "accepted", jobId: "job-sub-001" };
    assert.deepEqual(parseSubmissionAttempt(JSON.stringify(accepted), NOW), accepted);
  });

  it("drops attempts that are corrupt, stale or from the future", () => {
    assert.equal(parseSubmissionAttempt("{not json", NOW), null);
    assert.equal(parseSubmissionAttempt(JSON.stringify({ ...pending, state: "done" }), NOW), null);
    assert.equal(parseSubmissionAttempt(JSON.stringify({ ...pending, uid: "" }), NOW), null);
    assert.equal(parseSubmissionAttempt(JSON.stringify({ ...pending, state: "accepted" }), NOW), null);
    assert.equal(parseSubmissionAttempt(JSON.stringify({ ...pending, state: "accepted", jobId: "../x" }), NOW), null);
    assert.equal(parseSubmissionAttempt(JSON.stringify({ ...pending, startedAt: NOW - 25 * 3600_000 }), NOW), null);
    assert.equal(parseSubmissionAttempt(JSON.stringify({ ...pending, startedAt: NOW + 5 * 60_000 }), NOW), null);
    assert.equal(parseSubmissionAttempt(JSON.stringify({ ...pending, request: { ...pending.request, visibility: "everyone" } }), NOW), null);
    // A broken snapshot falls back to the time window instead of failing the whole record.
    assert.equal(parseSubmissionAttempt(JSON.stringify({ ...pending, knownJobIds: [1, 2] }), NOW)?.knownJobIds, null);
  });

  it("treats only answers that prove nothing was written as definitive", () => {
    for (const [status, code] of [
      [400, "invalid_request"],
      [401, "sign_in_required"],
      [403, "invalid_origin"],
      [409, "active_job_exists"],
      [413, "request_too_large"],
      [422, "invalid_request"],
      [429, "actor_rate_limit"],
      [503, "live_window_closed"],
    ] as const) {
      assert.equal(isAmbiguousStartFailure({ status, code }), false, `${status} ${code}`);
    }
    for (const [status, code] of [
      [null, null],
      [500, null],
      [502, null],
      [503, "live_backend_unavailable"],
      [503, "state_busy"],
      [504, null],
    ] as const) {
      assert.equal(isAmbiguousStartFailure({ status, code }), true, `${status} ${code}`);
    }
  });

  it("finds the new job by the pre-POST snapshot", () => {
    const mine = [
      owned("a".repeat(32), SEED, NOW / 1000 + 5),
      owned("b".repeat(32), SEED, NOW / 1000 + 10),
      owned("c".repeat(32), SEED, NOW / 1000 + 20, "contributor"),
      owned("d".repeat(32), "https://example.org/other", NOW / 1000 + 30),
    ];
    assert.equal(findSubmittedJob(pending, mine)?.id, "b".repeat(32));
    assert.equal(findSubmittedJob(pending, mine.slice(0, 1)), null);
  });

  it("falls back to a time window without a snapshot", () => {
    const attempt = { ...pending, knownJobIds: null };
    const old = owned("e".repeat(32), SEED, NOW / 1000 - 3600);
    const fresh = owned("f".repeat(32), SEED, NOW / 1000 - 60);
    assert.equal(findSubmittedJob(attempt, [old]), null);
    assert.equal(findSubmittedJob(attempt, [old, fresh])?.id, "f".repeat(32));
  });

  it("never offers a blind retry when the outcome is unknown", () => {
    for (const reason of ["not_listed", "lookup_failed"] as const) {
      const feedback = unconfirmedSubmissionFeedback(reason, english);
      assert.equal(feedback.kind, "unconfirmed");
      assert.equal(feedback.canRetry, false);
      assert.match(feedback.recoveryHint, /second copy/);
    }
  });
});

describe("submission limits", () => {
  // The gateway collapses whitespace and answers 422 past these lengths, which the form would
  // show as a generic rejection after the citizen has already signed in.
  const gateway = readFileSync(join(import.meta.dirname, "../../../api/evaluation/public_web_live.py"), "utf8");
  const limitOf = (field: string) => {
    const limits = [...gateway.matchAll(new RegExp(`clean_label\\(body\\.get\\("${field}"\\), (\\d+)\\)`, "g"))]
      .map((match) => Number(match[1]));
    assert.ok(limits.length > 0, `No gateway limit found for ${field}`);
    return Math.min(...limits);
  };

  it("never accepts a longer investigation focus than the gateway", () => {
    assert.ok(MAX_SUBMISSION_QUESTION_LENGTH <= limitOf("question"));
  });

  it("never accepts a longer custom title than the gateway", () => {
    assert.ok(MAX_SUBMISSION_TITLE_LENGTH <= limitOf("title"));
  });

  it("cuts a focus restored from an older, longer draft to the limit", () => {
    const parsed = parseSubmissionDraft(
      JSON.stringify({ url: "https://example.org/a", question: "x".repeat(500), title: "", visibility: "private" })
    );
    assert.equal(parsed?.question.length, MAX_SUBMISSION_QUESTION_LENGTH);
  });
});
