# Releasing taskcat

A release takes two steps by a maintainer and a workflow that acts only after
both. The workflow uses no release branch, bumps no version, and does not
start from the text of a commit message.

## 1. Bump the version

Open an ordinary pull request that changes `version` in `pyproject.toml`.
Review and merge it like any other change. Nothing starts when it merges.

Use three numbers, such as `1.2.3`, without leading zeros.

## 2. Run the Release workflow

On `main`, after the version bump has merged and its checks are green:

1. Go to **Actions → Release → Run workflow**.
2. Confirm that **Use workflow from** is `main`.
3. Type the version that you are releasing, exactly as it is in
   `pyproject.toml`. This states your intent. It does not choose a version:
   the workflow refuses to run if the two differ.
4. Leave **dry_run** unchecked for a release. Check it to rehearse: the
   workflow builds a development version and publishes it to TestPyPI through
   the same `publish` job. It uploads nothing to PyPI and creates no tag or
   GitHub release.
5. Start the run.

The workflow then does this, in order:

- **check** refuses unless the run started from `main`, the typed version
  matches `pyproject.toml`, the version is higher than the previous release
  that this commit descends from, no tag for this version is on another
  commit, and Unit Tests, Static Tests and Workflow lint succeeded for the
  push of this exact commit. Its summary links the commit and those three
  runs.
- **build** builds the sdist and the wheel with tools pinned by hash and
  checks their names. Its summary lists the two files and their SHA-256.
- **publish** waits in the `release` environment for another maintainer's
  approval. Before you approve, read the summaries of `check` and `build` on
  the run page: they name the commit and the files that will be uploaded.
  After the approval, the job checks the settings of the environment, checks
  the files against the digests of the build, compares them with what PyPI has
  for this version, and uploads what is missing with PyPI trusted publishing.
  No publishing credential is stored in the repository.
- **tag** runs after `publish` succeeds. It creates the Git tag and the GitHub
  release if they are missing, with notes that start at the previous release.

### Rehearse before a release

Run one rehearsal before a release, and after any change to the workflow or
its setup. You can rehearse on `main` even when the version in `pyproject.toml`
has already been released. Type that version and check **dry_run**.

A rehearsal still requires the default branch, a matching typed version and
successful checks for the commit. It skips the two tag rules. In its own
checkout, `build` changes the version to `<version>.dev<run id>`, such as
`0.9.58.dev1658821493`, and reads it back before building. A release build
does not change the version. A separate development version prevents a
rehearsal from occupying a release's file names: neither index accepts a file
name twice, and the workflow refuses a new run for a version already on the
selected index.

The `publish` job uses the `testpypi` environment without waiting for a
reviewer. It checks that environment's branch restriction, downloads the
artifact, checks its digests, compares it with TestPyPI and uploads missing
files through trusted publishing. Both targets use the same comparison and
upload steps. Neither uses `skip-existing`, which could hide different bytes
under the same file name. A rehearsal stops after `publish`.

Before approving a release, check the rehearsal result as well as the release
run's summaries. A successful rehearsal exercises artifact download, digest
comparison and trusted publishing against TestPyPI. It does not test the PyPI
publisher or approval settings, or install the package. Its development-version
files are different from the release files.

### What stops a run early

- **Started from another branch.** `check` fails at its first step and names
  the branch that the run started from and the branch that it must start from.
- **The checks of the commit are not green.** `check` names the workflow that
  has no successful run for this commit. Wait for it, or fix it. A commit
  that was pushed with `[skip ci]` in its message has no runs and cannot be
  released. Merge another commit.
- **A second release is started while one waits.** Releases run one at a time.
  A second run waits for the first, and a third replaces the second. A run
  that waits for approval holds the queue until it is approved, rejected or
  canceled. Rehearsals do not queue with releases.

## One-time setup

A repository administrator and owners of the project on PyPI and TestPyPI do
this before the first rehearsal or release: create each environment on GitHub
before adding its trusted publisher on the corresponding index.

The order matters. PyPI trusts any run of `release.yml` in this repository
that names the environment `release`. GitHub creates a missing environment,
with no protection, the first time a workflow names it. A publisher that
exists before the protected environment would let an unreviewed run publish.

### 1. GitHub: the `release` environment

Create an environment named `release` with:

- **Required reviewers**: the maintainers who may approve a release.
- **Prevent self-review**: on, so that the person who starts a run cannot
  approve it. A release therefore needs two maintainers.
- **Allow administrators to bypass configured protection rules**: off.
- **Deployment branches and tags**: selected branches, with `main` as the only
  entry.

The `publish` job reads these four settings and stops unless all of them
hold. It reads them as they are when it runs. It cannot tell who approved, so
keep the list of reviewers to the people who should decide.

### 2. PyPI: the trusted publisher

On the `taskcat` project on PyPI, under **Publishing**, add a GitHub publisher
with:

- Owner: `aws-ia`
- Repository: `taskcat`
- Workflow name: `release.yml`
- Environment: `release`

Remove any publisher for this workflow that names no environment. PyPI
accepts an upload from any publisher that matches, so a looser one would let a
run outside the environment publish.

### 3. GitHub: the `testpypi` environment

Create an environment named `testpypi` with:

- **Deployment branches and tags**: selected branches, with `main` as the only
  entry.
- **Required reviewers**: none, so a rehearsal needs no second person.

The `publish` job requires the default-branch rule for this environment too.
Without it, a workflow on another branch could publish under the project's
name on TestPyPI.

### 4. TestPyPI: the trusted publisher

On the `taskcat` project on TestPyPI, under **Publishing**, add a GitHub
publisher with:

- Owner: `aws-ia`
- Repository: `taskcat`
- Workflow name: `release.yml`
- Environment: `testpypi`

Remove any publisher for this workflow that names no environment. Each index
must trust only its own environment name: PyPI trusts `release`, and TestPyPI
trusts `testpypi`. The identity token includes that name, so a mistake in one
target expression alone cannot send an upload to the other index.

A fork needs its own TestPyPI trusted publisher with the fork's owner and
repository, and a `testpypi` environment restricted to its default branch.

### 5. Retire the old publishing credential, later

If a PyPI API token was used for earlier releases, revoke it on PyPI after the
first release through this workflow has uploaded its files, and not before.
Until then it is the only other way to publish.

## If a run stops partway through

The same recovery rules apply to both indexes. For a rehearsal, the selected
index is TestPyPI. For a release, it is PyPI.

- **Before any upload**: `check` or `build` failed, or the approval was
  rejected or never given. Nothing was written. Fix the cause and start the
  workflow again.
- **After an upload to the selected index**: use **Re-run failed jobs** on that
  same run. Do not start a new run. A re-run keeps the commit and the built
  files of the run. A new run takes whatever is on `main` by then, and for a
  release would put the tag on a commit that the files on the index were not
  built from. The `publish` job refuses a new run for a version that the
  selected index already has.

What a re-run does:

- **Some files were uploaded and `publish` failed.** Neither index accepts a
  file name twice. The re-run compares each file's SHA-256 with what the index
  has, skips the files that are there and uploads the rest.
- **`publish` succeeded and `tag` failed.** The re-run creates the tag and the
  GitHub release, whichever is missing, and checks that what exists is on the
  commit of the run.

If the environment guard fails, correct the environment settings above. If
trusted publishing fails, check the publisher's owner, repository, workflow
and environment name on the selected index, then re-run the failed jobs.

Stop and look, instead of retrying, when `publish` reports any of these: a
file on the index with another SHA-256, a file that the run did not build,
or a yanked version. When `tag` finds the tag on another commit, or a
prerelease for this version, it stops too. Do not delete a public tag to get
past it: find out who made it first.

For a rehearsal with conflicting files on TestPyPI, start a new run to build
another development version. Do not try to replace the existing files.
Run IDs are unique within a repository, and if another repository's rehearsal
used the same development version, the comparison stops the run and a new
rehearsal gets a new number.

If the run can no longer be re-run, the files on PyPI are still the release.
Create the tag by hand on the commit of that run, and the GitHub release from
the tag.

## What the workflow does not do

It does not choose a version. It does not open, update or force-push a
branch. It does not run on a push to `main`.
