# Bid review fixes, 10 December 2026: before and after

A product review scored the drafts 3/10 against bid-management tools: buyers would have read internal ids and admissions of missing mandatory certifications, the heaviest award criterion got generic text, "covered" requirements gave no substance, the French was poor, there was no Word export and every sample tender was past its deadline. This page shows the Lyon (450105) and EMSA (458806) drafts before and after the fix.

The 24 recorded runs were regenerated with the new graph on `gpt-5-mini` (Azure OpenAI deployment, model `gpt-5-mini-2025-08-07`, $0.56 of recorded model cost). 452622 was re-recorded on its own after the writer's input started stating the language.

## What changed in the graph

- The writer's draft is now the internal review view (record ids, `[R-xx]` tags, statuses). The buyer gets `tw.buyer.buyer_text` of it: ids removed, lines about blocked requirements dropped, and the compliance matrix rewritten as a table of where each requirement is answered. `leaks()` fails any buyer text that still contains an internal id or "gap"; approval and Word export refuse it (HTTP 409).
- A deterministic `qualify` step runs before the writer (`tw.qualify.bid_decision`). A mandatory pass/fail requirement the firm profile does not meet (certification not held, turnover, reference count, or nothing in the knowledge base) becomes a blocker. The verdict is "no-go unless a partner or subcontractor covers it", shown to the bid manager and kept out of the buyer version. `admissions()` catches sentences that admit a shortfall.
- The top-weighted quality criterion is placed in the method section. The writer gets its sub-criteria and the tender context, and the reviewer sends the draft back if that section isn't the longest or has fewer than three sub-headings.
- `substantiate()` keeps "covered" only where the draft gives the concrete element asked for (a named lead with the years asked, the number of references, a date or duration). Otherwise the requirement is "open" for the bid manager.
- French drafts are checked for missing accents, English terms with a standard French equivalent and "certif." The buyer's own terms and glosses such as "carnet de produit (backlog)" are accepted. The reviewer also sends back a draft written in the wrong language.
- Word export (`GET /api/bids/{id}/export.docx`); deadline status in the list and on each bid; every sample is labelled an archived example.

## Scores on the recorded drafts (deterministic checks, gold labels, no model calls)

| | Before (test split, README v2) | After (test split, 19) | After (all 24) |
|---|---:|---:|---:|
| Requirement coverage | 0.984 | 0.989 | 0.992 |
| Fabrications | 0 | 0 | 0 |
| Gap honesty (strict) | 1.0 | 1.0 | 1.0 |
| All sections present | 19 / 19 | 19 / 19 | 24 / 24 |
| Right language | not measured | 19 / 19 | 24 / 24 |
| Drafts with Malformed characters | 1 | 0 | 0 |
| Certification promises | 2 | 0 | 0 |
| Buyer versions with an internal id | every draft (no buyer version) | 0 / 19 | 0 / 24 |
| Blockers matching the planted gaps | no bid/no-go step | 19 / 19 | 24 / 24 |

Coverage now counts only substantiated requirements. 454948 R-02 (a 60-point criterion the researcher marked as a gap) is the one uncovered requirement. 16 of 24 tenders are no-go unless a partner covers the blocker: every one is a certification the firm does not hold (SecNumCloud, ISO/IEC 20000-1, ISO 14001, HDS) or a service it does not do. These are the gaps planted in the dataset.

Left for the bid manager in the app: "reporting" in one French draft (462758). The six French drafts were re-recorded after the writer was given the checker's own list of English terms; two earlier "lead" findings were the certification title "ISO 27001 Lead Implementer", which the checker now accepts. Some English text keeps French terms ("comité de pilotage") that the checker does not catch.

## Lyon, Métropole de Lyon (450105, TMA Sign&Go)

Decision: no-go unless partner. R-12: the firm does not hold ISO/IEC 20000-1.

**Before** (what the buyer would have received):

> ## Équipe proposée
> (R-07, R-10)
> Responsable de prestation (R-07): nous désignons un responsable de prestation disposant d'au moins 10 ans d'expérience ; exemples de profils senior disponibles dans nos CV : Engagement Director 19 ans (CV-01), Application Maintenance Manager 14 ans (CV-02), Project Manager AMOA 15 ans (CV-10) [CV-01][CV-02][CV-10].

> ISO/IEC 20000-1 (R-12): écart (gap) identifié — Quorvelle ne dispose pas aujourd'hui de la certification ISO/IEC 20000-1. Proposition: mise en œuvre d'un projet de certification 20000-1 sur 12 mois […]

> Organisation et méthode de travail (R-01): nous proposons un cadre mixte ITIL pour la TMA et Scrum pour les évolutions. Les processus TMA sont décrits dans MET-001 (ITIL-based TMA, SLA, reversibilité, reporting mensuel) […]

**After** (buyer version):

> ## Équipe proposée
> - Directeur de mission / responsable de prestation: Hélène Varnier, 19 ans d'expérience, pilotage contractuel et animation du comité de pilotage.
> - Responsable TMA: Karim Delaunoy, 14 ans d'expérience, en charge du catalogue de services, des SLA et du reporting mensuel.
> - Architecte IAM: Sofia Martel-Brun, 12 ans d'expérience, expertise Keycloak et intégration SSO.

> ## Sécurité et protection des données
> Quorvelle Conseil dispose d'un système de management de la sécurité de l'information certifié ISO/IEC 27001 couvrant les services de conseil, développement et maintenance applicative et valable jusqu'en 2027. […]

> ## Méthodologie
> ### Organisation et gouvernance
> Nous établissons un dispositif de gouvernance clair comprenant un comité de pilotage mensuel présidé par le directeur de mission […]
> ### Livrables
> Livrables concrets: feuille de route initiale (M0–M1), plan de réversibilité et transfert de connaissances (trois mois de transfert documenté), carnet de produit et stock de demandes priorisé, plan de sprints, compte rendu mensuel et tableau de bord SLA […]

## EMSA, European Maritime Safety Agency (458806, Access Management System)

Decision: no-go unless partner. R-09: the firm does not hold ISO 14001.

**Before:**

> Addressing R-07. Quorvelle Conseil understands the contracting authority requires demonstrable expertise in identity and access management […] REF-009 (2024 EU agency: consolidation of access management) and REF-007 […]

> - R-09 (ISO 14001 environmental management): Status: gap. […] Quorvelle Conseil does not hold ISO 14001 today (MET-006).

**After** (buyer version):

> ## Proposed team
> - Engagement Director: Hélène Varnier, 19 years' experience, responsible for contract governance, escalations and steering-committee participation.
> - Lead Java Architect: Sofia Martel-Brun, 12 years' experience, Keycloak and microservices specialist, responsible for identity architecture, SSO and federation design.

> ## Methodology
> ### Deliverables
> Key recurrent and milestone deliverables will include: mobilisation dossier and project charter at M+1; monthly steering committee report and SLA dashboard; sprint release notes and deployment packages; security risk assessment reports and annual penetration test reports; reversibility dossier and knowledge-transfer records in the final three months.

## Word export

Samples exported from the review app, refreshed on 26 December 2026 with the [current drafts](../07-draft-quality.md): [Lyon](../samples/450105-2026-response.docx), [EMSA](../samples/458806-2026-response.docx). One heading per tender section; the compliance matrix is a table of the buyer's requirements and the section that answers each; no internal ids.
