# Context packet — atlas-workflow/v1
- Kind: context
- Project ID: harbor-library-demo
- Task ID: hold-expiry-reminder-job
- Scope: Implement the 48-hour hold expiry check and reminder notification logic without altering active desk policy.
## Context
- Constraints: Enforce the approved 48-hour pickup window; do not enable the unapproved 72-hour proposal.
- Decisions: Active holds return to circulation after 48 hours (`Decisions/hold-expiry.md`).
- Evidence: `Sources/Desk Policy.md#pickup-window` (approved 2026-01-15); `Sources/Board Proposal 2026-02.md#proposed-pickup-extension` (status: proposed only, limit: not ratified).
- Unknowns: Notification channel cadence (email vs. SMS) is outside this policy note.
- Acceptance criteria: Unit tests confirm expiry at 48 hours, preserve active holds at 47h59m, and confirm 72-hour behavior is disabled.
