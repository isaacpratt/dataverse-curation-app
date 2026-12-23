---
page_type: how-to
tgdp_template: How-to
audience: curator
---

# Respond to a dataset and export the record

Use these steps after you have [run the checks](run-checks.md) on a dataset.

## Steps

1. Choose the [ruleset](../reference/glossary.md) for the dataset. In the metadata check, pick **McMaster**, **Minimal**, or a custom profile. The results re-evaluate as soon as you change the profile.

2. To edit the rules themselves, open **Configure Rules** from the top nav (its page is titled **Review configuration**). Set each metadata field to **Required**, **Optional**, or **Not checked**, and manage text-search rules under **Content-based Rules**. A **Required** rule blocks approval under the active ruleset; an **Optional** rule is a recommendation and never blocks. Rulesets apply per Dataverse (`*` means all instances) and are stored in `requirements_profiles.json` beside `config.json`. Select **Save** to apply your edits or **Revert** to discard them.

3. Open the **Response** page. The letter on the left is assembled from the findings listed in **Recommendations** on the right: every incomplete metadata check and every failed file check. The whole letter — opening, paragraphs and closing — is one continuous text surface under a single outline, so you can click and drag to select across paragraph boundaries.

   - Switch a finding off to drop its paragraph from the letter.
   - Edit the text in place — edits are saved automatically for this dataset.
   - Pick a severity in the **Show** dropdown above the list to narrow it.
   - Turn on **Link highlights** to draw a line from each recommendation to its paragraph and highlight both when you hover or edit one.
   - Hide the list with the sidebar button, and use a finding's up and down arrows to change where its paragraph appears.

4. Use the letter's actions.

   - **Regenerate** rebuilds the letter from the findings still switched on and discards your edits.
   - **Copy** copies the letter as Markdown.
   - **Export** saves the letter as Markdown.

   **Reset templates**, above the recommendations, puts every paragraph back to its standard text.

5. Complete the sensitivity review in the **Dataset checks** card on the dataset page — the rows appear once the checks have run. Answer the five judgment calls: human participants, consent/REB documentation, direct-identifier risk (the automated scan does not count small cells, so check cell sizes yourself), Indigenous data (CARE), and restricted files under terms of use. Each row shows a score chip and an **Evidence** expander with the signals the scans found; record your answer in the row's disposition menu. Answers persist per dataset. If the active ruleset sets `requires_sensitivity` to `true`, approval stays blocked until a disposition is recorded for every question. When the instance supplies curation labels, those labels replace the generic decision options and this particular gate does not apply.

6. Record your decision and curation label in the Assessment controls. Choose a decision — the generic set is **Approve & Publish**, **Contact Author (Revisions Required)**, **Reject Submission**, and **Hold for Internal Review** — and select a [curation label](../reference/glossary.md) from the instance's own set when one is available. A decision that asks for revisions puts the dataset into a waiting state; when the depositor updates the draft, re-run the checks and continue from there. Any later decision closes the follow-up.

7. Select **Export record** in the dataset header. Dataverse Docent writes a dated `curation-record` folder beside the dataset's workspace folder. It contains the checks report in JSON and Markdown, the depositor response, the curation timeline, per-finding dispositions with notes, the sensitivity questionnaire, the recorded decision and curation label, and a `sha256sums.txt` manifest of the staged files. An `index.json` binds the artifacts together with their hashes.

8. Re-export as often as you need: a later record does not overwrite an earlier one.
