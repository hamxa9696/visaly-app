# Role research: project/delivery and BD/sales, 9 countries

Run on 2026-12-09 as five parallel research tracks. The usable results are encoded in `role-playbooks.yaml` (v0.1, not locked).

## Coverage

| Track | Quality | Best sources reached |
|---|---|---|
| PM/delivery: UK, IE, CA, QC | Thin | Randstad UK, Hays IE, Job Bank (NOC 21222/20012), quebec.ca. APM's pages returned 503 and PMI's returned 403. |
| PM/delivery: NL, FI, CH, IT, FR | Thin | Hays NL/CH, Randstad CH, jobs.ch, Barona FI, APEC (snippets only). No professional-body pages could be reached. |
| BD/sales: UK, IE, CA, QC | Moderate | Michael Page UK, Randstad UK, IrishJobs, Hays CA, Job Bank, Robert Half CA, quebec.ca 64101 |
| BD/sales: NL, FI, CH, IT, FR | Moderate | Hays NL, Randstad NL, Työmarkkinatori, Duunitori, UZH Career Services, Michael Page IT, APEC (snippets only) |
| Real job ads | 21 opened | Greenhouse, Lever, Ashby. Mostly UK, IE, NL, FR, CA. **Finland, Italy (PM roles) and Switzerland (PM roles): no ads could be opened.** |

**Gaps:**
- Professional bodies: APM, PMI chapters, IPMA national bodies, ISIPM, AFITEP. None of their pages were reachable.
- Local title ladders: Finland, Italy, and French- and Italian-speaking Switzerland.
- Cultural tolerance of self-promotion: no recruiter or official evidence in any market. The understated tone locked in `market-standards.yaml` still rests on ZHAW, Metropolia and Adecco IT.

**Next attempt:** rerun the blocked pages through the browser.

## Key findings with the biggest effect on output

1. **Implementation, onboarding and client-delivery titles are the realistic entry point into the project family.**
   - Ads asked 0–5 years and stressed client communication.
   - Certifications weren't required at mid level.
   - "Project Manager" ads skewed toward 4–9 years and more often named PRINCE2 or PMP.
2. **Sales roles in non-English markets usually require the local language.**
   - 6 of 8 opened ads required it (NL Dutch, FR French, IT Italian, Montreal French); one wanted Spanish, and only one (Zurich) was English-only.
   - Randstad NL confirms Dutch is essential for inside sales.
   - The language gate in the playbook rejects these unless the candidate meets the requirement.
3. **Sales ads are method- and CRM-heavy.**
   - MEDDPICC/MEDDIC appeared in 8 of 14, Salesforce in 8 of 14.
   - Project ads named few tools: only 3 of 7 named any.
   - So tool keywords are ranked only when the candidate's evidence contains them, never added to fill space.
4. **When there are no revenue figures,** state the scope and outcome instead and never invent numbers (Robert Half Canada).
5. **None of the 21 ads offered sponsorship outright.**
   - Fin sponsors "for some roles".
   - Oktopost and Telnyx say they can't, or won't by default.
   - Several only ask a work-authorisation question.

   This supports the A/B/C/D sponsorship classifier and register lookups in the plan rather than relying on ad text.
6. **Italy's privacy clause is still contested** (Gi Group says it's unnecessary; the University of Padova recommends it). The locked decision stands: on by default.
