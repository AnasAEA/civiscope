import type { QuestionFindings } from "../../../lib/live-bundle";

export const questionFindingsFixture = {
  artifact: {
    version_id: "av_fixture_caf_fr",
    source_url: "https://example.org/caf-awards",
    language: "fr",
    text: "Résultats\nMeilleur club masculin\nLe gagnant : Mamelodi Sundowns (Afrique du Sud)\nFin.",
  },
  bundle: {
    question_findings: {
      contract: "question-findings-1",
      method: { name: "civiscope-question-findings", version: "1" },
      version_record_id: "8d85caa1-1b09-4d55-8574-642ecacbd77a",
      machine_version_id: "mv_fixture_caf_v1",
      question_ref: "cc2bb5b84f074c649a77686dfe7ab05e",
      status: "sufficient",
      reason: "direct_passages",
      passages: [{
        role: "answer",
        span: {
          artifact_version_id: "av_fixture_caf_fr",
          start: 10,
          end: 80,
          quote: "Meilleur club masculin\nLe gagnant : Mamelodi Sundowns (Afrique du Sud)",
        },
      }],
      actionable_request_ids: [],
    } satisfies QuestionFindings,
  },
};

export const insufficientQuestionFindingsFixture = {
  question_findings: {
    ...questionFindingsFixture.bundle.question_findings,
    status: "insufficient",
    reason: "no_direct_passage",
    passages: [],
    actionable_request_ids: ["erq_0d042b0d7df8483e81cf99b762ed39bf"],
  } satisfies QuestionFindings,
};
