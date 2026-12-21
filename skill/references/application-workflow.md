# Job discovery and tracking

Pass the same candidate ID to each command. Discovery uses public employer job-board data. A seed contains the employer and job-board slug, plus a map from verified board location labels to structured locations. Seed only labels whose country and language you can verify. A seed file has this shape.

```json
{
  "boards": [{
    "adapter": "greenhouse",
    "board": "employer-public-board",
    "company": "Employer name",
    "locations": {
      "London, United Kingdom": {"city": "London", "country": "GB", "language": "en"}
    }
  }]
}
```

1. Run `ja discover --seeds FILE --candidate ID`. See per-board errors and new, changed, unchanged, and expired counts. Greenhouse, Lever, and Ashby are the first supported feeds. The SmartRecruiters, Recruitee and Workable parsers require payloads with sufficient evidence before a posting can enter the shortlist.
2. Run `ja rank --candidate ID`. It distinguishes a vacancy's sponsorship wording from a verified employer register entry. A seed may supply exact employer register evidence with `employer`, `source`, and `checked` fields. Add `--allow-unspecified` to include vacancies with no explicit support.
3. Read the vacancy with `ja job vacancy VACANCY_ID --candidate ID`. Prepare a structured extraction with `requirements` and `hiring_problem` based on the listing. Run `ja job enrich VACANCY_ID EXTRACTION.json --candidate ID`, then prepare the returned job ID.
4. Review the generated files with `ja application package APP_ID --candidate ID`. For employer URLs hosted on Greenhouse, Lever or Ashby, `ja application review APP_ID --candidate ID` inspects the form and suggests attachment matches. If a reviewed answer file is available, pass `--answers FILE` with form labels as JSON keys. Resolve ambiguous questions, sign-in, assessments and challenges in the employer portal.
5. Submit. When the candidate enabled automatic submission once at onboarding (`ja candidate policy --submission auto --consent`), run `ja application submit APP_ID --answers FILE --candidate ID` with no further confirmation. The review and the submission run in one browser session, and every automated check (supported host, form destination, required fields, document hashes, duplicate URL) must pass. In review mode, pass `--approved-review DIGEST` from an approved `ja application review`. A result of `uncertain` requires reconciliation before another submission; never resubmit blindly. Record a confirmation observed elsewhere with `ja application record APP_ID --status submitted --reference EMPLOYER_REF --observed DESCRIPTION --candidate ID`. Record later outcomes the same way, or use `ja application email APP_ID MESSAGE.eml --candidate ID` when the message includes the exact employer reference.
6. Run `ja report --markdown --candidate ID` for a local application digest.

Portal review is read-only. Imported email is matched against a recorded reference. Application packages and tracking data stay in the private candidate directory.
