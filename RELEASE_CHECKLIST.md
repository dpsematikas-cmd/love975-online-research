# LOVE 97,5 — Release checklist (feature branch only)

Do not merge or deploy before the active survey has finished and the owner approves the release.

- Verify the existing database and uploads, create a complete consistent backup and verify a restore in an isolated environment. Excel is useful but does not replace a SQLite backup.
- Railway production currently has no confirmed persistent volume. Plan and verify a data migration before mounting a new volume or redeploying. Mounting an empty volume over the old path can conceal existing files. Do not restart or change the service merely to check this.
- Set a new strong ADMIN_PASSWORD and a new stable SECRET_KEY in the deployment environment before release. ADMIN_USERNAME defaults to admin. The old hardcoded credentials must be considered exposed and rotated. No admin login is allowed without these two environment variables. Never commit their values.
- Test the new branch with synthetic data in the isolated CI workflow (python -m unittest discover -s tests -v). Review both test and live-form validation using phone and desktop.
- Verify archive scores and counts against exported results. Old archives without a verified survey ID deliberately omit individual participant data; do not guess historical links or invent dates.
- Check normal vote upload, duplicate prevention, all required answers, Excel, archived Excel, and test reset / invite invalidation. Do not use production for tests.
- Only after owner approval, confirmed backup and an isolated restore rehearsal, merge and deploy. Verify the restored/retained historical data before inviting listeners.
