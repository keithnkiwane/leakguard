# Changelog

All notable changes to LeakGuard. All sample data is SYNTHETIC.

## v1.0.0 - 2026-12-16 (Stage 3: close and freeze)

- README rewritten as a case study: problem, why operators lose revenue, architecture diagram, design decisions, what broke and what was fixed, generated results, honest limits, future work on matching real data.
- Review guide and llms files: fixed items moved out of known weaknesses.
- 2-minute walkthrough script: `docs/walkthrough_script.md`.
- Roadmap FREEZE: no new packs or features unless a real client needs them.
- Stage 3 vs Stage 2 metrics diff: `evals/stage3_before_after.md`.

## Stage 2 - 2026-12-16 (evaluation story and rules, commit 82defdb)

- Evaluation page and README lead with precision and analyst workload (false-positive records, alerts per true leak, analyst hours under a labelled minutes-per-record assumption).
- Per-rule results first, with incidents and 95% Wilson intervals for recall; note that interconnect dominates the dollar total.
- Live telecom pack renamed "Telecom billing"; mobile-money checks linked to the offline full pipeline.
- Interconnect counterparties are carrier IDs; explicit `as_of` review date; `disputed` status excluded from uncollected and reported separately.
- Void/reversed/cancelled charges do not count as billed; waiver approvals validated; overbilling risk reported separately; tolerances configurable and printed; tolerance sweep.
- Optional columns `approved_at`, `beneficiary` and optional `approvers.csv`; older uploads still work.

## Stage 1 - 2026-12-16 (naming and honesty, commits e0207bd and 0ceb30b)

- Placeholder wording removed in favour of live / sample data / walkthrough; deployed folder renamed `site/`.
- Exact storage sentence on every page.
- Sample approvals relabeled.
- Canonical URL leakguard.bykeith.com added (DNS pending).
- Per-IP rate limiting with an optional API key.
- Unused `api/packs.py` and `api/schema.py` removed.

## Before Stage 1

- Live universal leakage engine with telecom, banking, airports and construction packs, JSON API on Vercel and a server-rendered site.
- Offline telecom full pipeline: synthetic generator, six detectors, agent, audit log, evals.
