# Vendored tk review

The implementation worker inspected all 1,510 lines of upstream `ticket` and the
MIT license before executing it. The tag and full revision were resolved with
`git ls-remote https://github.com/wedow/ticket.git HEAD 'refs/tags/*'`. The two
files were fetched as data from the pinned raw URLs in `UPSTREAM.json`; no install
script or upstream instructions were executed. SHA-256 values were calculated
locally and are checked by the repository adapter before each tk invocation. The
adapter retains the verified bytes, stages a private read-only script, unlinks it,
verifies the descriptor's contents and passes that descriptor to Bash. Replacement
of the vendor pathname after verification cannot substitute executed bytes.
The vendored files are unchanged. This source inspection does not replace the
required non-author coordination review recorded by the integration owner.

Version v0.3.2 is a self-contained Bash CLI, with no network operations, service,
credential loading, Git mutation, or dynamic plugin discovery. It invokes normal
POSIX tools and Bash; `query` filtering and `migrate-beads` use `jq`. The upstream
script remains non-executable in Git and is invoked explicitly with Bash by the
adapter. No global `tk` installation is needed.

Inspection found boundaries worth constraining:

- `ticket_path` accepts arbitrary and partial IDs; untrusted IDs could select
  paths outside `.tickets`. The adapter accepts safe ID characters and exact IDs.
- `TICKETS_DIR` can redirect writes, and parent-directory search can choose
  another checkout. The adapter always supplies an isolated temporary directory.
- `show` may invoke a configured pager and `edit` invokes an editor. The adapter
  disables pagers and does not expose `edit`, migration, query, or arbitrary commands.
- Frontmatter uses flat unquoted scalars and inline lists, not a full YAML parser.
  The validator enforces this tk subset, unique keys, valid field values,
  filename/ID agreement, existing references and acyclic dependencies/parents.
- Native write operations do not provide worktree arbitration, semantic validation,
  a multi-file transaction, or safe claim ownership. The adapter serializes its
  writes, stages them outside the checkout, validates the result and rechecks each
  source file immediately before replacing it. These checks are not atomic
  compare-and-swap with an external editor. Do not manually edit tickets while a
  tk mutation runs; inspect the final Git diff and validate before integration.
  Detected divergence preserves originals, attempted output and an applied-file
  manifest under git-common-dir/toyotascan-coordination/conflicts for manual review.
  A process failure
  during a multi-ticket link update can still leave a partial update; inspect the
  Git diff and rerun validation. Ticket source edits are the integration owner's
  responsibility. Claims use separate atomic state, not these file operations.
- Upstream dependency/link matching uses substring regular expressions. Prefer
  IDs without prefix collisions and inspect dependency/link diffs. Discovery,
  the board and claim eligibility use the validated Python graph with exact IDs.
- Native ready/blocked output splits on `|`, and query JSON does not fully escape
  scalars. The wrapper's normal discovery/board commands parse and escape data
  directly; `tk` output is only a convenience, never coordination evidence.

The wrapper clears `BASH_ENV`/`ENV`, never executes command strings through a
shell, and runs only the allowlisted built-ins. Hand editing local Markdown is
still supported. Git hooks and the executable search path remain the user's local
trust boundary; the coordination tools are for cooperating local workers, not
hostile users with write access to the same Git directory.

Updating upstream requires an explicit new revision, inspected source, license
and hash refresh, adapter review, and the focused ticket tests. No automatic
update or network access occurs during normal ticket/board/claim commands.
