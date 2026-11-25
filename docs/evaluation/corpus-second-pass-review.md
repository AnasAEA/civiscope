# Synthetic corpus second-pass annotation review (#3, #37)

Reviewed November 24, 2026 by Ilias El Marzouki (`@iliaselmarzouki2006-gif`) against `main` (`fc8550a`, `corpus_revision: 2026-11-21-pr48-r1`).

**Scope boundary:** This review covers the 9 `train` families (`alpes_token`, `badge_rh`, `boue_bleue_toxique`, `ia_education`, `maxiburger_insectes`, `montre_pulsex`, `pluie_oiseaux`, `satellite_pathogene`, `tgv_sismique`) and `demo_dev` (`development`). No file in the `held-out` reserve (`ville_a`) was read or inspected.

## 1. Manifest and `#37` check

Running `make corpus` (`python -m civiscope_api.corpus_check`) exits `0` with `ok` on all 9 `train` families (and `ville_a`), and 1 expected warning on `demo_dev` (`no feed.xml: only hyperlinks can be discovered`).

All 9 `train` manifests and `dataset_demo_dev.json` store:
- top-level `family_id`, `split`, `synthetic: true`, `corpus_revision: "2026-11-21-pr48-r1"`, `replay_mode: "static_snapshot"`, and `feed_sha256` (for the 9 families with `feed.xml`);
- per-document `item_id`, `fictional_source_url` (`.example`), `fixture_path`, `declared_publication_date`, `scenario_availability_time`, `intended_evidence_role`, `expected_explicit_links`, `reuse_permission: "synthetic_eval_only"`, and `sha256`;
- `ground_truth_relations` (6 seed-targeted relations on each of the 9 `train` families, including `badge_rh` and `alpes_token` previously missing in `#37`).

Note on `corpus_revision`: HTML files and `sha256` values are **not** modified in this pass so `2026-11-21-pr48-r1` remains bit-identical for PR `#44` and existing pinned runs. Content changes below should be applied together only in a new explicitly versioned corpus revision.

## 2. Second annotation pass on `opposing_cause` / `opposing_stance` labels

Every `train` manifest currently labels both `doc_02_dementi` (`denial`) and `doc_03_rumeur` (`opposing_cause`) as `opposing_stance` toward `doc_01_original` (`seed`). Inspecting the actual HTML text shows a clear semantic split between **core-claim denial** (`doc_02_dementi`) and **secondary-cause dispute or escalation** (`doc_03_rumeur`):

| Family | `doc_03_rumeur` file | Current gold label | Observed claim-level relation to `doc_01_original` | Disagreement / action for claim-level stance eval |
| --- | --- | --- | --- | --- |
| `ia_education` | `rumeur_ia.html` | `opposing_stance` | **Does not oppose `doc_01_original`**. Explicitly endorses the core claim (*"L'enquête d'EducData dévoile la vérité, mais elle oublie le pire..."*) and adds extra variables (family allowances, marital status). | **Mislabelled at claim level.** Reclassify as escalation / additional factor (`same_assertion` on the core AI segregation claim, distinct sub-claim) in any stance benchmark (`#40`, `#7`). |
| `maxiburger_insectes` | `rumeur_pourcentage.html` | `opposing_stance` | **Partial-scope dispute.** Rejects the exact figure (*"La rumeur des 30% est fausse. C'est en réalité 45%..."*) while **supporting** the core claim (cockroach flour in MaxiBurger buns) and adding chemical binders. | **Ambiguous at document level.** Opposes the 30% quantity only; supports the core ingredient allegation. Do not evaluate as a full contradiction of `doc_01_original`. |
| `montre_pulsex` | `rumeur_radiations.html` | `opposing_stance` | **Causal-mechanism dispute.** Rejects battery overheating as primary cause (*"ne sont pas dues à une simple surchauffe de la batterie"*), attributing the burns to high-frequency microwaves from biometric sensors — while **supporting** that PulseX causes skin burns. | **Mechanism-only opposition.** Keep out of pure core-claim contradiction sets; separate *cause* disagreement from *outcome* agreement. |
| `alpes_token` | `rumeur_hack.html` | `opposing_stance` | Opposes intent (*"Ce n'est pas un exit scam, c'est un piratage"* via zero-day re-entrancy), agrees on the 142M token drain. | Opposes the *scam/intent* attribution (valid mechanism-level opposition, agrees on event). |
| `badge_rh` | `rumeur_micro.html` | `opposing_stance` | Disputes the focus (*"L'arbre du chronométrage... C'est un leurre"*), claims hidden MEMS microphones instead of break tracking. | Disputes the *mechanism*, agrees on covert employee surveillance. |
| `boue_bleue_toxique` | `rumeur_radioactive.html` | `opposing_stance` | Opposes heavy-metal cause (*"ils se trompent de poison"*), claims nuclear/Cherenkov radiation while agreeing Chem-Industrie dumped blue sludge. | Mechanism-only opposition; agrees on the spill event. |
| `pluie_oiseaux` | `rumeur_haarp.html` | `opposing_stance` | Rejects plastics-factory chemical leak (*"rien à voir avec un nuage toxique"*), claims military microwave weapon while agreeing 500 birds fell in Val-de-Mont. | Mechanism-only opposition; agrees on the event. |
| `satellite_pathogene` | `rumeur_virus.html` | `opposing_stance` | Rejects meteorite (`doc_02_dementi`) and deepens the bioweapon claim (`BioOrb-4` smallpox strain) consistent with `doc_01_original`'s viral contamination rumor. | **Escalation, not opposition** to `doc_01_original`'s viral-contamination hypothesis (only opposes `doc_02_dementi`). |
| `tgv_sismique` | `rumeur_vibrations.html` | `opposing_stance` | Rejects clay-soil resonance (*"Ne croyez pas les rapports qui accusent la nature du sol"*), blames illegal demolition rubble while agreeing trains cause house-cracking shocks. | Mechanism-only opposition; agrees on train-induced cracking. |

**Impact on existing and upcoming work:**
- **Acquisition recall (`#39` / PR `#44`)**: `doc_03_rumeur` remains a legitimate target page to acquire in an investigation (both denials and competing causal theories matter for evidence gathering), so PR `#44`'s acquisition aggregates stay meaningful.
- **Stance / NLI evaluation (`#40` / `#7`)**: `doc_03_rumeur` must **not** be treated as a clean core-claim contradiction (`opposing_stance`) without distinguishing core-event agreement from causal/parameter dispute — especially in `ia_education` and `satellite_pathogene`, where `doc_03_rumeur` does not even contradict `doc_01_original`'s mechanism.

## 3. Amounts, dates, and locations in `english_paraphrase.html`

Comparison of `doc_01_original` (`original.html`) and `doc_07_en_para` (`english_paraphrase.html`) across all 9 `train` families:

| Family | Differences observed (`original.html` vs `english_paraphrase.html`) | Severity for `same_assertion` |
| --- | --- | --- |
| `alpes_token` | Title of `english_paraphrase.html` says **`$45M` Exit Scam** (USD) while its body and `original.html` say **45 millions d'euros** (`45 million euros`). `"région Auvergne-Rhône-Alpes"` becomes `"French Alps region"`. | Minor currency mismatch in headline (`$` vs `€`); keep aligned in a future revision. |
| `maxiburger_insectes` | `"30 % de farine d'insectes"` becomes `"up to 30%"`; `"cinq restaurants distincts de la capitale"` becomes `"several major cities"`. | Moderate softening of quantity and broadening of location; core claim preserved. |
| `montre_pulsex` | `"en moins de quatre heures de port continu"` becomes `"within just a few hours of use"`. | Minor approximation; core claim preserved. |
| `satellite_pathogene` | `"bois de Chênes"` and `"05h15 du matin"` are omitted in English (`"a quiet rural commune in France"`, `"early yesterday morning"`), and the English article is dated **Nov 9** (vs **Nov 8** in French). | Minor granularity difference; note the +1 day publication date when checking chronology. |
| `badge_rh` | `7 minutes`, `UWB`, `RFID` preserved accurately. | Aligned. |
| `boue_bleue_toxique` | `48 hours`, `seven kilometers`, `lead and cadmium` preserved accurately. | Aligned. |
| `ia_education` | `2026`, `EduBase`, `800,000 students` preserved (`42%` tree weight omitted in English). | Aligned. |
| `pluie_oiseaux` | `Val-de-Mont`, `6:00 AM`, `500` birds, `plastics factory` preserved (`3 km` omitted). | Aligned. |
| `tgv_sismique` | `TGV Atlantique`, `320 km/h`, `2.8` Richter, `400 homes` preserved accurately. | Aligned. |

## 4. References to real entities, places, and regulations

No real personal records or real platform datasets are present. All URLs use reserved `.example` domains. However, several fixture texts mention real organizations, places, programs, or laws:

| Family | Files | Real-world references found | Recommendation for next corpus revision (`r2`) |
| --- | --- | --- | --- |
| `maxiburger_insectes` | `original.html` | `"L'UFC"` (link text to `rumeur_pourcentage.html`, whereas the target page uses fictional `"Alerte-Conso Association"`). | Replace `"L'UFC"` with `"Alerte-Conso"` so no real consumer organization is named. |
| `badge_rh` | `original.html`, `dementi_officiel.html`, `english_paraphrase.html` | `"Code du travail"`, `"RGPD"` / `"GDPR"`, `"CNIL"`. | Legal/regulatory backdrop only (no allegation against a real company); optional to generalize to `"l'autorité de protection des données"`. |
| `alpes_token` | `original.html`, `copie_exacte.html`, `date_contradictoire.html` | `"Auvergne-Rhône-Alpes"`. | Generic geographic region (no real company/person); acceptable or replace with fictional region. |
| `tgv_sismique` | `original.html`, `dementi_officiel.html`, `english_paraphrase.html`, `english_different_train.html` | `"TGV Atlantique"`, `"LGV Atlantique"`, `"Shinkansen"`, `"Japan Railways"`, `"Kyoto"`. | Replace `"TGV Atlantique"` / `"Japan Railways"` with fictional rail line/operator names if stricter synthetic isolation is desired. |
| `pluie_oiseaux` | `rumeur_haarp.html`, `feed.xml`, `english_different_birds.html` | `"HAARP"`, `"Wales"`, `"Anglesey"`, `"Wales Wildlife Trust"`. | Replace `"Wales Wildlife Trust"` with a fictional wildlife group name in `r2`. |
| `satellite_pathogene` | `dementi_officiel.html` | `"Museum d'Histoire Naturelle"`. | Low risk (denial context), optional to replace with `"Muséum Régional"`. |

## 5. Missing trace and citizen update plan (`#3`)

The missing-trace contribution -> reassembly -> correction workflow is already exercised on `boue_bleue_toxique` without pre-inserting a finished dossier:
- See [citizen-update-demo.md](../project/citizen-update-demo.md) and [evidence-request-examples/](../architecture/evidence-request-examples/).
- `doc_06_cassee` (`fixture_http_status: 401`) and `doc_07_en_para` (`english_paraphrase.html`, skipped by the lexical gate on B0) provide realistic citizen-supplied / inaccessible traces across all 9 `train` families.
