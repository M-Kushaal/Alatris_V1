# Alatris — Documentation

## Source material

The canonical specification is a set of four engineering references (Confidential, v June 2026).
Read the **Master** first; the other three go deeper on specific layers. These are the inputs
the build works from and are referenced throughout the phase reports.

- [`Alatris_Master_Technical_Document.pdf`](Alatris_Master_Technical_Document.pdf) — **Master** (v2.0): full architecture, data flows, tech stack, design decisions, and the §8 phased plan. **Authoritative for scope and phase order.**
- [`Alatris_HLD.md`](Alatris_HLD.md) — **HLD**: system context, containers, components, the four sequence flows, non-functional requirements, integration contracts.
- [`Alatris_LLD.md`](Alatris_LLD.md) — **LLD**: full SQL DDL, Qdrant/Neo4j models, REST API contract, Celery task catalogue, chunking rules, confidence thresholds, prompt skeletons, error/retry policy, frontend route map. **Authoritative for the database schema.**
- [`Alatris_DevOps_Deployment.md`](Alatris_DevOps_Deployment.md) — **DevOps**: environments, Railway-vs-Render decision, production topology, CI/CD, secrets, observability, cost posture, scaling triggers, backup/security checklist.

> The Master is committed as the original PDF; the three companions are kept as markdown
> transcriptions (greppable, diffable, and linkable from code). If you later add the companion
> PDFs, keep the markdown as the working copy and update these links.

## Phase-end reports

The [`reports/`](reports/) directory holds one report per phase, written at the end
of that phase. Each report documents what was built, how to verify it locally, the
Definition-of-Done status, and known gaps.

- [`reports/TEMPLATE.md`](reports/TEMPLATE.md) — reusable phase-end report template.
- [`reports/PHASE_0_REPORT.md`](reports/PHASE_0_REPORT.md) — Phase 0 — Foundation.

When a phase wraps, copy `TEMPLATE.md` to `PHASE_<N>_REPORT.md` and fill it in.
