# LOVE 97,5 — Release checklist (feature branch only)

Do not merge or deploy before the active survey has finished and the owner approves the release.

- Verify the existing database and uploads, create a complete consistent backup and verify a restore in an isolated environment. Excel is useful but does not replace a SQLite backup.
- Railway production currently has no confirmed persistent volume. Plan and verify a data migration before mounting a new volume or redeploying. Mounting an empty volume over the old path can conceal existing files. Do not restart or change the service merely to check this.
- Set a new strong ADMIN_PASSWORD and a new stable SECRET_KEY in the deployment environment before release. ADMIN_USERNAME defaults to admin. The old hardcoded credentials must be considered exposed and rotated. No admin login is allowed without these two environment variables. Never commit their values.
- Test the new branch with synthetic data in the isolated CI workflow (python -m unittest discover -s tests -v). Review both test and live-form validation using phone and desktop.
- Verify archive scores and counts against exported results. Old archives without a verified survey ID deliberately omit individual participant data; do not guess historical links or invent dates.
- Check normal vote upload, duplicate prevention, all required answers, Excel, archived Excel, and test reset / invite invalidation. Do not use production for tests.
- Only after owner approval, confirmed backup and an isolated restore rehearsal, merge and deploy. Verify the restored/retained historical data before inviting listeners.

## Research 2.0 integration
- This branch is based on the deployed Research 2.0 test commit 4451c6f, not on the old mobile branch. The current test service uses a separate volume at /data. Do not copy production data into it.
- Run the unified branch CI before advancing feature/love-research-2 (which is connected to Railway and may auto-deploy). Verify or back up the existing test volume and set SECRET_KEY in the TEST environment first; the existing password can remain configured for test, but must be rotated if exposed. This release intentionally requires a configured secret for sign-in.
- The two menus now use one shared navigation; the legacy administration hashes for overview/results/archive re-route to the corresponding canonical screens. The archive exposes existing saved aggregate snapshots and their Excel, not historical individual participants.
- Import remains a preview, true multi-survey persistence and individual listener history remain separate future work. Powergold remains advisory, not a live integration.
