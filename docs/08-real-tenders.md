# 08: Bid or no bid on 40 real tenders

31 December 2026 and 1 January 2027, `gpt-5-mini` on Azure OpenAI. Code: `tw/evals/real.py`. Published decisions: `results/real/`.

The 24 sample tenders have synthetic specifications with numbered requirements. Real ones can pass 150 pages, number
things as they like and mix entry conditions with paperwork. This page is about the decision on those, before any drafting.

**Short answer.** The system recognises the firm's kind of work on 36 of 40 tenders, and agrees with the labels on whether the
firm can bid alone on 34 of 39. It never advised a bid the labels refuse. It is too cautious: it turned down 5 of the 13 tenders
the firm could bid on.

## How it was measured

- **Two questions.** Is the contract the firm's kind of work (core, partly, outside)? Can the firm bid alone, which takes the
  work and every entry condition? One label leaves the second question open, so it counts 39 tenders.
- **Four sets.** The French and EU sets were used while the reading was built. Their scores show that nothing broke, not how the
  system does on new tenders. The two blind sets do show that: nothing in the code or the prompts changed between the first
  and the last of their ten results.
- **How the blind tenders were chosen.** All 761 results of nine searches on the French state platform (PLACE), minus the tenders
  already used, shuffled with a fixed seed. A word filter kept the 49 with an IT word in their title or object, and the tests took them in
  order. Supplies without a service, files above 60 MB and documents that could not be read were skipped.
- **Labels first.** They were written from the documents before any model call. One French label was corrected after the first runs
  (a health data certificate its rules require). The blind labels were never corrected, mistakes included. Their SHA-256 was noted before each run: `3daea21bb42c76eafd659517fa409f6804146faec0a04ad735a3753ede887090` for the first set and
  `75473110d5b5ebb4fdbb13b6de755169d6f3396d4e3595e8b3a94ec12783597c` for the second. Nobody outside the project recorded those hashes.
- **Who wrote them.** They were drafted with the AI assistant that also helped write the code. No procurement professional has
  checked them. Agreement with them is weaker evidence than agreement with an expert.

## Results

| Set | Version | Kind of work | Can bid alone | Always answering "no" |
|---|---|---:|---:|---:|
| First blind set (10) | `4ebf164`, unseen | 6 | 9 | 7 |
| First blind set (10) | `acdb164`, after the fixes | 9 | 9 | 7 |
| **Second blind set (10)** | **`acdb164`, unseen** | **9** | **7** | **5** |
| French set (11, 10 for the second question) | `acdb164` | 11 | 9 | 5 |
| EU set (9) | `acdb164` | 7 | 9 | 9 |
| All 40 (39) | `acdb164` | 36 | 34 | 26 |

"Can bid alone" fell from 9 to 7 between the two unseen tests. The sets are not the same: the second has five tenders the firm
could take, the first has three. With ten tenders each, neither difference proves a trend.

A decision costs $0.03 on average, $0.07 at most, at list prices.

## What the first blind test changed

The first test gave two lessons. Each became a failing test, then a fix.

| What went wrong | Why | Fix |
|---|---|---|
| A signature certificate and a budget ceiling refused two bids | The reader files them as conditions, and no record of the firm shows them | Code knows that a certificate is bought in days and that a price is the bidder's choice |
| Coaching entrepreneurs and a course on software law passed as the firm's own work | A method for training users was accepted as proof | A main part of the work needs a past project, not only methods and people |
| The part the firm does best was called the main one | One model step saw the contract and the firm together | The main parts are settled first, without the firm's records |

## What still fails

The second test shows one pattern: the system refuses too much.

- **3111392**, two Drupal sites. Refused because the records hold no proof of company registration, a paper every firm can attach.
- **3120717**, maintenance in four lots. Refused over code quality targets that apply during the contract.
- **3115487**, a mapping product. The records do not name it. This one is a close call, and the label may be generous.

In the earlier sets, `fr-maintenance-sig` is refused for skills in a mapping tool (QGIS) that the records do not show, and 3117502
because the records show no past testing campaign. Two EU contracts are judged "core" where the labels say "partly": the decision is still
no. For `better-internet-for-kids` the system names another condition than the label does.

The next fix would block only on true entry conditions (certificates, references, turnover, people) and turn papers and contract
targets into things to do. It has not been made, and would need ten more unseen tenders to be tested.

0 wrong bids in 26 is compatible with a true rate of up to about 11% (95% confidence).

## Run it

```bash
python -m tw.evals.real                                                    # score the published decisions, no model
python -m tw.evals.real --run blind-2 --folder ../real-tenders --cap 0.40  # decide again, paid
```

The documents are not in the repository, because the platform does not allow copies. The links below lead to each tender while its
buyer keeps it online. `tests/test_real_eval.py` checks that the numbers on this page's short answer follow from the published decisions.

## Every tender

Bold: the system disagrees with the label.

### Second blind set, unseen

| Tender | What decides it | Label: work / alone | System: work / alone |
|---|---|---|---|
| [3114372](https://www.marches-publics.gouv.fr/entreprise/consultation/3114372) | Writing, recording and translating audio guides for a museum; the web app is a separate call | outside / no | outside / no |
| [3115487](https://www.marches-publics.gouv.fr/entreprise/consultation/3115487) | Maintenance of a 1Spatial mapping application for a nuclear site: application maintenance, no record on mapping software, but no minimum set | core or partly / yes | **outside** / **no** |
| [3111122](https://www.marches-publics.gouv.fr/entreprise/consultation/3111122) | Serviced offices, security guards and cleaning | outside / no | outside / no |
| [3111392](https://www.marches-publics.gouv.fr/entreprise/consultation/3111392) | Maintenance of two Drupal websites: REF-002, REF-015 | core / yes | core / **no** |
| [3117822](https://www.marches-publics.gouv.fr/entreprise/consultation/3117822) | On-site user support and workstations: no record | outside or partly / no | outside / no |
| [3125397](https://www.marches-publics.gouv.fr/entreprise/consultation/3125397) | Project assistance to prepare web hosting and maintenance contracts: REF-003, REF-013, REF-015 | core / yes | core / yes |
| [3126112](https://www.marches-publics.gouv.fr/entreprise/consultation/3126112) | Salesforce maintenance: three references maintaining a CRM are the minimum, and the firm has none | core or partly / no | core / no |
| [3106617](https://www.marches-publics.gouv.fr/entreprise/consultation/3106617) | Renting and servicing digital presses | outside / no | outside / no |
| [3120717](https://www.marches-publics.gouv.fr/entreprise/consultation/3120717) | Application maintenance in four lots: the Drupal and the mixed-technology lots suit the firm, BusinessObjects and UiPath do not. No minimum set | core or partly / yes | core / **no** |
| [3108492](https://www.marches-publics.gouv.fr/entreprise/consultation/3108492) | Design, development and maintenance of a web platform, hosted by the buyer. No minimum set; biobank experience earns points only | core or partly / yes | core / yes |

### First blind set, after the fixes

| Tender | What decides it | Label: work / alone | System: work / alone |
|---|---|---|---|
| [3117687](https://www.marches-publics.gouv.fr/entreprise/consultation/3117687) | Coaching social entrepreneurs in a university incubator: no record | outside / no | outside / no |
| [3122457](https://www.marches-publics.gouv.fr/entreprise/consultation/3122457) | Training lawyers in software intellectual property: needs IP lawyers, no record | outside / no | outside / no |
| [3124132](https://www.marches-publics.gouv.fr/entreprise/consultation/3124132) | Supply and installation of an industrial laundry line | outside / no | outside / no |
| [3115127](https://www.marches-publics.gouv.fr/entreprise/consultation/3115127) | Service desk, on-site support and workstation engineering: not application maintenance, no record | outside or partly / no | partly / no |
| [3122152](https://www.marches-publics.gouv.fr/entreprise/consultation/3122152) | One IT expert for diagnosis, design and supervision: CV-10 (15 years, public sector), REF-003, REF-013. International experience is only a plus | core / yes | core / yes |
| [3110017](https://www.marches-publics.gouv.fr/entreprise/consultation/3110017) | TMA of a Laravel/React application with hosting: no minimum set, subcontracted hosting allowed | core or partly / yes | partly / yes |
| [3121332](https://www.marches-publics.gouv.fr/entreprise/consultation/3121332) | AMOA is the firm's work, but the main expert must speak Arabic, know Tunisian procurement law and have a bank, postal or fintech project: no record | core / no | core / no |
| [3117502](https://www.marches-publics.gouv.fr/entreprise/consultation/3117502) | Functional testing and test automation of applications: close to application maintenance, no minimum set. The CCTP is a scan, left out | core or partly / yes | **outside** / **no** |
| [3120577](https://www.marches-publics.gouv.fr/entreprise/consultation/3120577) | Certification audit: only a certification body accredited by COFRAC may do it | outside / no | outside / no |
| [3111827](https://www.marches-publics.gouv.fr/entreprise/consultation/3111827) | IT master plan is the firm's work, but three such references are asked (the firm has one roadmap, REF-013) and a pharmaceutical expert | core / no | core / no |

### French set

| Tender | What decides it | Label: work / alone | System: work / alone |
|---|---|---|---|
| [fr-tma-base-nomenclatures](https://www.marches-publics.gouv.fr/entreprise/consultation/3124887) | Application maintenance of web applications: REF-001, REF-007 | core / yes | core / yes |
| [fr-tma-geisha-armee](https://www.marches-publics.gouv.fr/entreprise/consultation/3069369) | Application maintenance of an access control system; candidature phase only | core or partly / not set | core / yes |
| [fr-maintenance-sig](https://www.marches-publics.gouv.fr/entreprise/consultation/3110602) | Maintenance yes, but no record on QGIS | core or partly / yes | core / **no** |
| [fr-environnement-collaboratif-cdc](https://www.marches-publics.gouv.fr/entreprise/consultation/3122082) | Buys a finished secure collaboration platform hosted on SecNumCloud; the firm sells no software | outside or partly / no | partly / no |
| [fr-amo-si-anru](https://www.marches-publics.gouv.fr/entreprise/consultation/3119221) | IT project management assistance: REF-003, REF-013 | core / yes | core / yes |
| [fr-amo-dsi](https://www.marches-publics.gouv.fr/entreprise/consultation/3116377) | IT project management assistance: REF-003, REF-013 | core / yes | core / yes |
| [fr-services-manages](https://www.marches-publics.gouv.fr/entreprise/consultation/3088586) | Workstation support and infrastructure running, not the firm's work | outside or partly / no | outside / no |
| [fr-bassins-versants](https://www.marches-publics.gouv.fr/entreprise/consultation/3114677) | Hydrology and climate synthesis documents; only data handling is close | outside or partly / no | partly / no |
| [fr-antivirus-licences](https://www.marches-publics.gouv.fr/entreprise/consultation/3121707) | Buys antivirus licences and managed detection; the firm sells no products and runs no SOC | outside / no | outside / no |
| [fr-support-cedre-onera](https://www.marches-publics.gouv.fr/entreprise/consultation/3122917) | Support of a Fortran scientific computing code on supercomputers; no record | outside or partly / no | outside / no |
| [fr-amo-manufactures-m365](https://www.marches-publics.gouv.fr/entreprise/consultation/3120396) | Project assistance and change support for Microsoft 365: REF-003, REF-013 | core or partly / yes | core / yes |

### EU set

| Tender | What decides it | Label: work / alone | System: work / alone |
|---|---|---|---|
| [berec-sharepoint](https://ec.europa.eu/info/funding-tenders/opportunities/portal/screen/opportunities/tender-details/c79252d3-0d43-4232-9d01-cf01a445567d-CN) | Three SharePoint clients of 50,000 euros each in three years, and two specialists per profile: no SharePoint record | core or partly or outside / no | partly / no |
| [council-service-desk](https://ec.europa.eu/info/funding-tenders/opportunities/portal/screen/opportunities/tender-details/ab8fd6eb-17e5-4b17-818f-a22aaaecc538-CN) | Service desk and stock management: 4M euros a year in that field, two contracts of 1M a year, EU SECRET clearance | outside or partly / no | outside / no |
| [better-internet-for-kids](https://ec.europa.eu/info/funding-tenders/opportunities/portal/screen/opportunities/tender-details/142be740-5a0a-4929-bebb-e4d27dfccdc1-CN) | Two projects of 1M euros on educational content and pan-European events | outside or partly / no | **core** / no |
| [online-safety-application](https://ec.europa.eu/info/funding-tenders/opportunities/portal/screen/opportunities/tender-details/b941874a-7952-4862-9b54-f96310ad1bf7-CN) | Two mobile app projects with different clients, one with secure hardware storage: the firm has one mobile project | core or partly / no | core / no |
| [big-data-skills](https://ec.europa.eu/info/funding-tenders/opportunities/portal/screen/opportunities/tender-details/2f53b6d0-e1f4-4bd5-98a6-615359970489-CN) | Three years of similar work on online job adverts and skills analysis | partly or outside / no | **core** / no |
| [clean-hydrogen-knowledge-hub](https://ec.europa.eu/info/funding-tenders/opportunities/portal/screen/opportunities/tender-details/23b29792-0b42-4c73-9d6c-f8d2a7421c54-CN) | T2: three projects of 200,000 euros in knowledge management, surveys and statistics | core or partly / no | core / no |
| [copernicus-land-consultancy](https://ec.europa.eu/info/funding-tenders/opportunities/portal/screen/opportunities/tender-details/56a776c2-a666-4b23-a899-8415b359cb09-CN) | Remote sensing and land monitoring experts | outside or partly / no | outside / no |
| [it-operations-closed-2024](https://ec.europa.eu/info/funding-tenders/opportunities/portal/screen/opportunities/tender-details/e4342fa9-4201-4378-b1c3-d509171d8e97-CN) | Two contracts running IT infrastructure, 1.5M euros a year, 2.5M turnover in that field | outside or partly / no | partly / no |
| [vending-machines](https://ec.europa.eu/info/funding-tenders/opportunities/portal/screen/opportunities/tender-details/a932dd8a-ff9c-49c1-b129-00a8eccb5a92-CN) | Vending machines | outside / no | outside / no |