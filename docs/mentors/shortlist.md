# Mentor shortlist

Based on the official mentor kit, version 04/11/26 (S2). Contact details and the kit itself are in
restricted storage, not here. This is a preparation document: **no mentor has been contacted**. The
priorities and questions are our suggestions, for the team to review.

The onboarding deck asks teams to define specific questions first, then reach out by email as a team.
Mentors are volunteers, so each request should be short and specific.

## Current design questions

The automated investigation direction changes the immediate priorities: Clément for defensible
relationships and discovery scope; Elsie for citizens' incremental evidence and usable dossiers;
Romain/Chloé before real-data collection. See [report section 21](../project/civiscope-project-and-implementation-report.md#21-three-mentor-conversations-that-change-the-design)
for focused questions, answer-dependent product changes and latest useful dates. Alexandre remains
valuable for contributor feedback; Eric for model grounding/robustness. These are recommendations;
no outreach is authorized or sent by repository maintenance.

## Suggested order

| Priority | Mentor | Organisation | Decision they could help with |
|---|---|---|---|
| Confirm first | Estebann Alegre | See note below | What support is available as our assigned mentor |
| 1 | Clément Hammel-Cazenave | Agoratlas | What is the one use case and demo to build? |
| 1 | Elsie Russier | VIGINUM | What should contributors do, and how does the network relate to institutions? |
| 2 | Alexandre Li | Arcep | How should reporting, feedback and governance work? |
| 1, before any real data | Romain Pialat | CNIL (LINC) | Which data and safeguards are technically acceptable? |
| 1, before any real data | Chloé Rousset | CNIL | What is the legal basis, and what redress is needed? |
| 3, once the MVP is defined | Eric Blaudez | Thales | How do we keep AI output traceable and robust? |

## Estebann Alegre

Reported by the team as assigned to Civiscope on Agorize. The team page needs a login and wasn't
reviewed, and there is no profile in the mentor kit, so expertise and role are unknown. The public
hackathon page lists an Artefact contact under this name for sponsorship questions, but that doesn't
establish the mentoring role. **First step:** Anas checks the team page and asks what support to expect.

## Clément Hammel-Cazenave, CEO of Agoratlas

- **Expertise:** social graph analysis, telling coordinated inauthentic behaviour apart from real
  mobilisation, building datasets despite fragmented platform access, and MVP scoping under hackathon
  constraints, with product experience at CodinGame.
- **Why it matters:** we risk building too much. This mentor can test our scope and whether a network
  claim would hold up.
- **Decision:** the single use case and demo for the prototype.
- **Questions:**
  1. Given Challenge 4, what would you cut from our proposed chain (intake, deduplication, clustering,
     graph, investigation view)?
  2. What is the simplest interface that lets a non-technical reviewer act on the results?
  3. What is a credible way to show coordination indicators without reliable platform access?
  4. Which ordinary events most often get mistaken for coordination?

## Elsie Russier, Head of the Academy for Countering Information Manipulation, VIGINUM

- **Expertise:** training, doctrine and capacity-building for public institutions and civil society, the
  four criteria of foreign interference, and official French and European terminology.
- **Why it matters:** this is the closest match to the human side of Challenge 4: what citizens can
  usefully do, and how their work can connect to institutions.
- **Decision:** the contributor's role and training, and the boundary between a citizen network and
  institutional work.
- **Questions:**
  1. What can trained citizens usefully contribute that institutions can't easily get themselves?
  2. What should a contributor be trained on first, and what should they not be asked to judge?
  3. How could a citizen network pass material to public services without looking like an arm of the
     State, or being infiltrated?
  4. Which terms should we use, and which should we avoid, in the product and pitch?

## Alexandre Li, Policy Officer and Data Analyst, Arcep

- **Expertise:** digital regulation, data pipelines, ML and NLP on unstructured data, crowdsourced
  reporting tools, transparency indicators, and the governance expectations of independent regulators.
- **Why it matters:** this mentor has hands-on experience of citizen-facing reporting, which is the
  nearest existing model for our intake and feedback loop. The official Resources page also lists the
  annual review of Arcep's reporting service.
- **Decision:** the design of intake, feedback to contributors, and transparency indicators.
- **Questions:**
  1. What have you learned about keeping citizens reporting over time?
  2. How do you handle low-quality or malicious reports at intake?
  3. What feedback is realistic to give to someone who reports?
  4. Which transparency indicators would a regulator expect from a system like this?

## Romain Pialat, R&D Engineer, LINC (CNIL)

- **Expertise:** privacy engineering, anonymisation, synthetic data, auditing platforms and AI systems,
  open-source civic tech, OSINT and re-identification.
- **Why it matters:** the project handles sensitive signals, and contributors and subjects both need
  protection. Decisions here affect the data model, so they should come early.
- **Decision:** what we store, for how long, and in what form, including whether behavioural metadata can
  replace identities.
- **Questions:**
  1. Which pseudonymisation approach is credible for accounts in a prototype?
  2. Where is the main re-identification risk in a repost graph?
  3. How do we protect contributors from being exposed by their own reports?
  4. Is a synthetic corpus enough for a convincing demo, or is there a safe way to use public data?

## Chloé Rousset, Legal Counsel, Digital Economy and Financial Sector Department (CNIL)

- **Expertise:** GDPR, the EU AI Act and DSA interplay, legal bases for processing social media data,
  sensitive data, transparency, redress and human oversight.
- **Why it matters:** reports and public posts can reveal political opinions and can harm people if
  wrong. Trust in the network depends on a credible answer here, and the jury may ask.
- **Decision:** legal basis, handling of sensitive data, and the redress mechanism.
- **Questions:**
  1. Which legal basis could apply if an association ran this network? And a public body?
  2. How should we handle reports that reveal a person's political opinions?
  3. What minimum notice and redress should someone named in a case file have?
  4. What should we document now, so the design holds up to institutional or jury scrutiny?

Consider asking for one combined session with Romain Pialat, as the legal and technical questions overlap.

## Eric Blaudez, Expert in AI, Thales

- **Expertise:** hybrid AI combining LLMs with knowledge graphs, retrieval, automated reasoning,
  explainability and traceability, robustness to adversarial manipulation and poisoned sources.
- **Why it matters:** if the MVP uses LLMs or retrieval, outputs must stay traceable and must not be
  taken for evidence.
- **Decision:** how to link machine output to sources, and how to test its robustness.
- **Questions:**
  1. What is the lightest design that keeps every generated statement tied to evidence?
  2. Is a knowledge graph justified at our scale, or would simple relational links do?
  3. How would you test the pipeline against poisoned sources in the time we have?
  4. How should uncertainty be shown to a non-expert reviewer?

## Others to consider

Not in the initial list, but relevant in the kit:

| Mentor | Organisation | Why |
|---|---|---|
| Paul-Antoine Chevalier | VIGINUM (Tech-Ops) | Evidentiary standards, and linking automated signals to human investigation |
| Raphaël Legoupil | Storyzy | OSINT tradecraft, and testing a prototype against real case studies |
| Ludovic Huth | DGA OSINT Campus | Traceability of analytic outputs, and life after the hackathon |
| Julie Demaline | Arcom | Governance combining detection with democratic oversight |
| Malika Elkharraz | Thales | Personas, workflows and measurable indicators |
| Giulia Cernicchiaro | Atos | Evaluation metrics and error analysis |

## Outreach draft (for review, not sent)

A generic template in French, to adapt for each mentor. Keep one or two questions from the lists above.

> **Objet :** Hackathon Adopt AI, équipe Civiscope (Challenge 4) : [sujet précis]
>
> Bonjour [Prénom Nom],
>
> Nous sommes quatre étudiants de l'Ensimag, sélectionnés pour le Challenge 4 du hackathon
> Désinformation et Souveraineté démocratique. Civiscope vise à relier des observations citoyennes dans
> des dossiers vérifiables grâce à une collecte et une analyse automatiques, avec des conclusions
> humaines justifiées et révisables. Le volume de
> signalements n'y établit jamais la vérité.
>
> Nous devons trancher une question à laquelle votre expérience pourrait nous aider : [décision à prendre].
>
> Nos questions :
> 1. [question]
> 2. [question]
>
> Auriez-vous 20 minutes en visio d'ici le [date] ? Nous pouvons aussi échanger par écrit si c'est plus
> simple pour vous, et nous enverrons un résumé d'une page en amont.
>
> Merci d'avance pour votre temps,
>
> [Prénom Nom], pour l'équipe Civiscope
